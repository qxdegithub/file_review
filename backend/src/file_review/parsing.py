from __future__ import annotations

import csv
import hashlib
import io
import json
import mimetypes
import re
import zipfile
from dataclasses import dataclass, field
from email import policy
from email.parser import BytesParser
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

OFFICE_EXTENSIONS = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}
TEXT_EXTENSIONS = {
    ".txt",
    ".md",
    ".markdown",
    ".log",
    ".csv",
    ".tsv",
    ".json",
    ".xml",
    ".yaml",
    ".yml",
    ".html",
    ".htm",
    ".eml",
    ".py",
    ".js",
    ".ts",
    ".java",
    ".sql",
}
UNSUPPORTED_EXTENSIONS = {".exe", ".dll", ".so", ".dylib", ".bin", ".class", ".pyc"}


class ParseError(Exception):
    pass


@dataclass
class ParsedDocument:
    format: str
    mime_type: str
    markdown: str
    units: list[dict[str, Any]]
    metadata: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def canonical(self) -> dict[str, Any]:
        return {
            "format": self.format,
            "mime_type": self.mime_type,
            "metadata": self.metadata,
            "units": self.units,
            "warnings": self.warnings,
        }


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._ignored_depth = 0

    def handle_data(self, data: str) -> None:
        if self._ignored_depth == 0 and data.strip():
            self.parts.append(data.strip())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() in {"script", "style", "noscript"}:
            self._ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in {"script", "style", "noscript"} and self._ignored_depth:
            self._ignored_depth -= 1


def _decode(data: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace"), "latin-1"


def detect_format(filename: str, data: bytes) -> tuple[str, str]:
    ext = Path(filename.lower()).suffix
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image", "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image", "image/jpeg"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "image", "image/tiff"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
        except zipfile.BadZipFile as exc:
            message = "损坏的 Office 压缩结构" if ext in OFFICE_EXTENSIONS else "损坏的压缩包"
            raise ParseError(message) from exc
        if any("vbaproject" in name.lower() for name in names):
            raise ParseError("包含宏的 Office 文件已阻断")
        if ext in OFFICE_EXTENSIONS:
            if "word/document.xml" in names:
                return "docx", OFFICE_EXTENSIONS[".docx"]
            if "xl/workbook.xml" in names:
                return "xlsx", OFFICE_EXTENSIONS[".xlsx"]
            if "ppt/presentation.xml" in names:
                return "pptx", OFFICE_EXTENSIONS[".pptx"]
        return "zip", "application/zip"
    if ext == ".pdf":
        raise ParseError("PDF 文件头无效")
    if ext in IMAGE_EXTENSIONS:
        return "image", mimetypes.guess_type(filename)[0] or "image/*"
    if ext == ".eml":
        return "eml", "message/rfc822"
    if ext in {".html", ".htm"}:
        return "html", "text/html"
    if ext in {".md", ".markdown"}:
        return "markdown", "text/markdown"
    if ext in {".csv", ".tsv"}:
        return "delimited", "text/csv"
    if ext == ".json":
        return "json", "application/json"
    if ext in {".txt", ".log", ".xml", ".yaml", ".yml", ".py", ".js", ".ts", ".java", ".sql"}:
        return "text", mimetypes.guess_type(filename)[0] or "text/plain"
    if ext in UNSUPPORTED_EXTENSIONS:
        raise ParseError("可执行二进制或无法安全解析的文件格式")
    if b"\x00" in data[:4096]:
        raise ParseError("无法可靠识别的二进制文件")
    return "text", "text/plain"


def parse_document(
    filename: str,
    data: bytes,
    *,
    max_bytes: int = 25 * 1024 * 1024,
    max_units: int = 50_000,
    zip_depth: int = 0,
) -> ParsedDocument:
    if not data:
        raise ParseError("文件为空")
    if len(data) > max_bytes:
        raise ParseError("文件超过允许大小")
    format_name, mime_type = detect_format(filename, data)
    if format_name == "pdf":
        return _parse_pdf(data)
    if format_name == "docx":
        return _parse_docx(data)
    if format_name == "xlsx":
        return _parse_xlsx(data)
    if format_name == "pptx":
        return _parse_pptx(data)
    if format_name == "image":
        return _parse_image(data, mime_type)
    if format_name == "eml":
        return _parse_eml(data)
    if format_name == "zip":
        return _parse_zip(filename, data, max_bytes, max_units, zip_depth)
    if format_name == "html":
        return _parse_html(data)
    if format_name == "delimited":
        return _parse_delimited(filename, data)
    if format_name == "json":
        return _parse_json(data)
    if format_name == "markdown":
        return _parse_plain(data, format_name="markdown", mime_type="text/markdown")
    return _parse_plain(data)


def _result(
    format_name: str,
    mime_type: str,
    sections: list[tuple[str, str, dict[str, Any]]],
    *,
    metadata: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> ParsedDocument:
    units: list[dict[str, Any]] = []
    markdown_parts: list[str] = []
    for index, (kind, raw_text, locator) in enumerate(sections, start=1):
        text = re.sub(r"[ \t]+\n", "\n", raw_text).strip()
        if not text:
            continue
        unit_id = f"u{len(units) + 1}"
        full_locator = {"unit": index, **locator}
        units.append(
            {
                "id": unit_id,
                "kind": kind,
                "text": text,
                "locator": full_locator,
            }
        )
        locator_text = json.dumps(full_locator, ensure_ascii=False, separators=(",", ":"))
        markdown_parts.append(f"<!-- loc:{locator_text} -->\n\n{text}\n")
    if not markdown_parts:
        raise ParseError("文件中没有可提取的文字内容")
    return ParsedDocument(
        format=format_name,
        mime_type=mime_type,
        markdown="\n".join(markdown_parts),
        units=units,
        metadata=metadata or {},
        warnings=warnings or [],
    )


def _parse_plain(
    data: bytes,
    *,
    format_name: str = "text",
    mime_type: str = "text/plain",
) -> ParsedDocument:
    text, encoding = _decode(data)
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    if not paragraphs:
        paragraphs = [text]
    sections: list[tuple[str, str, dict[str, Any]]] = []
    offset = 0
    cursor = 0
    for paragraph in paragraphs:
        start = text.find(paragraph, cursor)
        if start < 0:
            start = offset
        end = start + len(paragraph)
        sections.append(("paragraph", paragraph, {"char_start": start, "char_end": end}))
        cursor = end
        offset = end
    return _result(format_name, mime_type, sections, metadata={"encoding": encoding})


def _parse_html(data: bytes) -> ParsedDocument:
    text, encoding = _decode(data)
    extractor = _TextExtractor()
    extractor.feed(text)
    joined = "\n\n".join(extractor.parts)
    return _parse_plain(joined.encode()).__class__(
        format="html",
        mime_type="text/html",
        markdown=_markdown_from_text(joined, "html"),
        units=_units_from_text(joined, "html"),
        metadata={"encoding": encoding},
    )


def _markdown_from_text(text: str, kind: str) -> str:
    units = _units_from_text(text, kind)
    return "\n".join(
        f"<!-- loc:{json.dumps(unit['locator'], ensure_ascii=False)} -->\n\n{unit['text']}\n"
        for unit in units
    )


def _units_from_text(text: str, kind: str) -> list[dict[str, Any]]:
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()] or [text]
    units: list[dict[str, Any]] = []
    cursor = 0
    for paragraph in paragraphs:
        start = text.find(paragraph, cursor)
        if start < 0:
            start = cursor
        end = start + len(paragraph)
        units.append(
            {
                "id": f"u{len(units) + 1}",
                "kind": kind,
                "text": paragraph,
                "locator": {"unit": len(units) + 1, "char_start": start, "char_end": end},
            }
        )
        cursor = end
    return units


def _parse_json(data: bytes) -> ParsedDocument:
    text, _ = _decode(data)
    try:
        pretty = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
    except json.JSONDecodeError as exc:
        raise ParseError(f"JSON 格式无效：第 {exc.lineno} 行") from exc
    return _result("json", "application/json", [("json", pretty, {"char_start": 0, "char_end": len(pretty)})])


def _parse_delimited(filename: str, data: bytes) -> ParsedDocument:
    text, encoding = _decode(data)
    delimiter = "\t" if filename.lower().endswith(".tsv") else ","
    try:
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
    except csv.Error as exc:
        raise ParseError(f"分隔文本格式无效：{exc}") from exc
    if not rows:
        raise ParseError("表格为空")
    width = max(len(row) for row in rows)
    normalized = [row + [""] * (width - len(row)) for row in rows]
    markdown = _markdown_table(normalized)
    return _result(
        "delimited",
        "text/csv",
        [("table", markdown, {"row_start": 1, "row_end": len(normalized)})],
        metadata={"encoding": encoding, "rows": len(rows), "columns": width},
    )


def _escape_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")


def _markdown_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    normalized = [row + [""] * (width - len(row)) for row in rows]
    header, *body = normalized
    lines = ["| " + " | ".join(_escape_cell(cell) for cell in header) + " |"]
    lines.append("| " + " | ".join("---" for _ in header) + " |")
    lines.extend(
        "| " + " | ".join(_escape_cell(cell) for cell in row) + " |" for row in body
    )
    return "\n".join(lines)


def _parse_pdf(data: bytes) -> ParsedDocument:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ParseError("加密 PDF 无法解析，需要先移除密码")
        sections: list[tuple[str, str, dict[str, Any]]] = []
        warnings: list[str] = []
        for page_no, page in enumerate(reader.pages, start=1):
            text = (page.extract_text() or "").strip()
            if not text:
                text = _ocr_pdf_page(page)
                if text:
                    warnings.append(f"第 {page_no} 页使用 OCR")
            if text:
                sections.append(("page", text, {"page": page_no}))
        if not sections:
            raise ParseError("PDF 没有可提取文字，OCR 未识别到内容")
        return _result(
            "pdf",
            "application/pdf",
            sections,
            metadata={"pages": len(reader.pages)},
            warnings=warnings,
        )
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"PDF 解析失败：{exc}") from exc


def _ocr_pdf_page(page: Any) -> str:
    try:
        import pytesseract

        texts = []
        for image_file in page.images:
            image = image_file.image
            texts.append(pytesseract.image_to_string(image, lang="chi_sim+eng"))
        return "\n".join(texts).strip()
    except Exception:
        return ""


def _parse_docx(data: bytes) -> ParsedDocument:
    try:
        from docx import Document as DocxDocument

        document = DocxDocument(io.BytesIO(data))
        sections: list[tuple[str, str, dict[str, Any]]] = []
        for index, paragraph in enumerate(document.paragraphs, start=1):
            if paragraph.text.strip():
                sections.append(("paragraph", paragraph.text, {"paragraph": index}))
        for t_index, table in enumerate(document.tables, start=1):
            rows = [[cell.text.strip() for cell in row.cells] for row in table.rows]
            if rows:
                markdown = _markdown_table(rows)
                sections.append(("table", markdown, {"table": t_index}))
        return _result("docx", OFFICE_EXTENSIONS[".docx"], sections)
    except Exception as exc:
        raise ParseError(f"DOCX 解析失败：{exc}") from exc


def _parse_xlsx(data: bytes) -> ParsedDocument:
    try:
        from openpyxl import load_workbook

        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sections: list[tuple[str, str, dict[str, Any]]] = []
        for sheet in workbook.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                values = ["" if value is None else str(value) for value in row]
                if any(values):
                    rows.append(values)
            if rows:
                markdown = _markdown_table(rows)
                sections.append(
                    (
                        "sheet",
                        f"### {sheet.title}\n\n{markdown}",
                        {"sheet": sheet.title, "row_start": 1, "row_end": len(rows)},
                    )
                )
        return _result("xlsx", OFFICE_EXTENSIONS[".xlsx"], sections)
    except Exception as exc:
        raise ParseError(f"XLSX 解析失败：{exc}") from exc


def _parse_pptx(data: bytes) -> ParsedDocument:
    try:
        from pptx import Presentation

        presentation = Presentation(io.BytesIO(data))
        sections: list[tuple[str, str, dict[str, Any]]] = []
        for slide_no, slide in enumerate(presentation.slides, start=1):
            texts = []
            for shape in slide.shapes:
                if hasattr(shape, "text") and shape.text.strip():
                    texts.append(shape.text.strip())
            if texts:
                sections.append(("slide", "\n\n".join(texts), {"slide": slide_no}))
        return _result("pptx", OFFICE_EXTENSIONS[".pptx"], sections)
    except Exception as exc:
        raise ParseError(f"PPTX 解析失败：{exc}") from exc


def _parse_image(data: bytes, mime_type: str) -> ParsedDocument:
    try:
        import pytesseract
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        text = pytesseract.image_to_string(image, lang="chi_sim+eng").strip()
        if not text:
            raise ParseError("OCR 未识别到文字")
        return _result(
            "image",
            mime_type,
            [("ocr", text, {"image_width": image.width, "image_height": image.height})],
            metadata={"ocr": True},
        )
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError(f"图片 OCR 不可用或识别失败：{exc}") from exc


def _parse_eml(data: bytes) -> ParsedDocument:
    try:
        message = BytesParser(policy=policy.default).parsebytes(data)
        sections: list[tuple[str, str, dict[str, Any]]] = []
        headers = {
            "subject": str(message.get("subject", "")),
            "from": str(message.get("from", "")),
            "to": str(message.get("to", "")),
            "date": str(message.get("date", "")),
        }
        header_text = "\n".join(f"- {key}: {value}" for key, value in headers.items() if value)
        if header_text:
            sections.append(("email_headers", header_text, {"part": "headers"}))
        plain = None
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == "text/plain":
                    plain = part.get_content()
                    break
        else:
            plain = message.get_content()
        if plain:
            sections.append(("email_body", str(plain), {"part": "body"}))
        return _result("eml", "message/rfc822", sections, metadata=headers)
    except Exception as exc:
        raise ParseError(f"邮件解析失败：{exc}") from exc


def _parse_zip(
    filename: str,
    data: bytes,
    max_bytes: int,
    max_units: int,
    depth: int,
) -> ParsedDocument:
    if depth >= 1:
        raise ParseError("压缩包嵌套超过允许深度")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ParseError("损坏的压缩包") from exc
    infos = archive.infolist()
    if len(infos) > 200:
        raise ParseError("压缩包文件数量超过限制")
    total = 0
    parsed_sections: list[tuple[str, str, dict[str, Any]]] = []
    warnings: list[str] = []
    for info in infos:
        if info.is_dir():
            continue
        path = Path(info.filename)
        if path.is_absolute() or ".." in path.parts:
            raise ParseError("压缩包包含不安全路径")
        if info.flag_bits & 0x1:
            raise ParseError("不支持加密压缩包")
        total += info.file_size
        if info.file_size > max_bytes or total > max_bytes * 2:
            raise ParseError("压缩包解压大小超过限制")
        if info.file_size == 0:
            continue
        member_data = archive.read(info)
        try:
            member = parse_document(
                info.filename,
                member_data,
                max_bytes=max_bytes,
                max_units=max_units,
                zip_depth=depth + 1,
            )
        except ParseError as exc:
            warnings.append(f"{info.filename}: {exc}")
            continue
        flattened = "\n\n".join(unit["text"] for unit in member.units)
        parsed_sections.append(("archive_entry", f"## {info.filename}\n\n{flattened}", {"entry": info.filename}))
    if not parsed_sections:
        raise ParseError("压缩包中没有可解析文件")
    return _result(
        "zip",
        "application/zip",
        parsed_sections,
        metadata={"entries": len(infos)},
        warnings=warnings,
    )


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
