from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from docx import Document as DocxDocument
from file_review.parsing import ParseError, parse_document
from openpyxl import Workbook
from PIL import Image
from pptx import Presentation
from pypdf import PdfReader, PdfWriter

pytestmark = [
    pytest.mark.unit,
    pytest.mark.whitebox,
    pytest.mark.boundary,
    pytest.mark.compatibility,
    pytest.mark.regression,
]


def _make_pdf(pages: list[str]) -> bytes:
    """Build a small valid text PDF so native extraction is tested without an external fixture."""
    page_count = len(pages)
    font_object = 3 + page_count * 2
    kids = " ".join(f"{3 + index * 2} 0 R" for index in range(page_count))
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: f"<< /Type /Pages /Kids [{kids}] /Count {page_count} >>".encode(),
        font_object: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    for index, text in enumerate(pages):
        page_object = 3 + index * 2
        content_object = page_object + 1
        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = (
            f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1")
            if text
            else b""
        )
        objects[page_object] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 {font_object} 0 R >> >> "
            f"/Contents {content_object} 0 R >>"
        ).encode()
        objects[content_object] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )

    output = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0] * (font_object + 1)
    for object_id in range(1, font_object + 1):
        offsets[object_id] = len(output)
        output.extend(f"{object_id} 0 obj\n".encode())
        output.extend(objects[object_id])
        output.extend(b"\nendobj\n")
    xref_offset = len(output)
    output.extend(f"xref\n0 {font_object + 1}\n".encode())
    output.extend(b"0000000000 65535 f \n")
    for object_id in range(1, font_object + 1):
        output.extend(f"{offsets[object_id]:010d} 00000 n \n".encode())
    output.extend(
        (
            f"trailer\n<< /Size {font_object + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode()
    )
    return bytes(output)


def _docx_bytes() -> bytes:
    document = DocxDocument()
    document.add_paragraph("第一条 服务范围")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "项目"
    table.cell(0, 1).text = "金额"
    table.cell(1, 0).text = "咨询"
    table.cell(1, 1).text = "100"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _xlsx_bytes() -> bytes:
    workbook = Workbook()
    quote = workbook.active
    quote.title = "报价"
    quote.append(["项目", "金额"])
    quote.append(["咨询", 100])
    summary = workbook.create_sheet("汇总")
    summary.append(["状态", "通过"])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _pptx_bytes() -> bytes:
    presentation = Presentation()
    for index, text in enumerate(("项目汇报", "风险说明"), start=1):
        slide = presentation.slides.add_slide(presentation.slide_layouts[6])
        box = slide.shapes.add_textbox(100000, 100000, 5000000, 1000000)
        box.text_frame.text = f"{text} {index}"
    buffer = io.BytesIO()
    presentation.save(buffer)
    return buffer.getvalue()


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def _with_encrypted_flag(archive_bytes: bytes) -> bytes:
    data = bytearray(archive_bytes)
    central = data.find(b"PK\x01\x02")
    assert central >= 0
    flags = int.from_bytes(data[central + 8 : central + 10], "little")
    data[central + 8 : central + 10] = (flags | 1).to_bytes(2, "little")
    return bytes(data)


def test_tc_md_001_plain_text_paragraphs_and_character_locators():
    source = "第一段内容\n继续第一段\n\n第二段内容"
    parsed = parse_document("memo.log", source.encode("utf-8"))
    assert parsed.format == "text"
    assert parsed.mime_type == "text/plain"
    assert [unit["text"] for unit in parsed.units] == [
        "第一段内容\n继续第一段",
        "第二段内容",
    ]
    assert parsed.units[0]["locator"]["char_start"] == 0
    assert parsed.units[1]["locator"]["char_start"] == source.index("第二段内容")
    assert parsed.markdown.count("<!-- loc:") == 2


def test_tc_md_002_markdown_keeps_markup_and_is_identified_as_markdown():
    source = "# 审核规范\n\n- 核对付款期限\n- 核对验收条件"
    parsed = parse_document("guide.md", source.encode("utf-8"))
    assert parsed.format == "markdown"
    assert parsed.mime_type == "text/markdown"
    assert "# 审核规范" in parsed.markdown
    assert "- 核对付款期限" in parsed.markdown
    assert parsed.units[0]["kind"] == "paragraph"


def test_tc_md_003_html_extracts_visible_text_and_ignores_script_style():
    source = (
        "<html><head><style>.x{color:red}</style></head><body>"
        "<h1>审核手册</h1><p>付款条款必须清晰。</p>"
        "<script>alert('hidden')</script></body></html>"
    )
    parsed = parse_document("page.html", source.encode())
    assert parsed.format == "html"
    assert parsed.mime_type == "text/html"
    assert "审核手册" in parsed.markdown
    assert "付款条款必须清晰" in parsed.markdown
    assert "<h1>" not in parsed.markdown
    assert "alert" not in parsed.markdown
    assert "color:red" not in parsed.markdown


def test_tc_md_004_json_is_validated_and_pretty_printed():
    parsed = parse_document("config.json", b'{"name":"review","enabled":true}')
    assert parsed.format == "json"
    assert '"name": "review"' in parsed.markdown
    assert '"enabled": true' in parsed.markdown
    assert parsed.units[0]["kind"] == "json"


@pytest.mark.parametrize(
    ("filename", "content", "expected_format"),
    [
        pytest.param(
            "prices.csv",
            "项目,金额\n咨询,100\n部署,200\n",
            "delimited",
            id="csv",
        ),
        pytest.param(
            "prices.tsv",
            "项目\t金额\n咨询\t100\n",
            "delimited",
            id="tsv",
        ),
    ],
)
def test_tc_md_005_delimited_files_become_valid_markdown_tables(
    filename: str, content: str, expected_format: str
):
    parsed = parse_document(filename, content.encode())
    assert parsed.format == expected_format
    assert "| 项目 | 金额 |" in parsed.markdown
    assert "| --- | --- |" in parsed.markdown
    assert "| 咨询 | 100 |" in parsed.markdown
    assert parsed.units[0]["locator"]["row_start"] == 1
    assert parsed.metadata["columns"] == 2


def test_tc_md_006_native_pdf_has_page_units_and_page_locators():
    parsed = parse_document(
        "contract.pdf",
        _make_pdf(["First page clause", "Second page clause"]),
    )
    assert parsed.format == "pdf"
    assert parsed.metadata["pages"] == 2
    assert [unit["locator"]["page"] for unit in parsed.units] == [1, 2]
    assert "First page clause" in parsed.markdown
    assert "Second page clause" in parsed.markdown
    assert parsed.warnings == []


def test_tc_md_007_scanned_pdf_uses_ocr_fallback_and_records_warning(monkeypatch):
    monkeypatch.setattr(
        "file_review.parsing._ocr_pdf_page",
        lambda page: "OCR recognized clause",
    )
    parsed = parse_document("scan.pdf", _make_pdf([""]))
    assert parsed.format == "pdf"
    assert "OCR recognized clause" in parsed.markdown
    assert parsed.units[0]["locator"]["page"] == 1
    assert parsed.warnings == ["第 1 页使用 OCR"]


def test_tc_md_008_pdf_without_text_or_ocr_result_is_rejected(monkeypatch):
    monkeypatch.setattr("file_review.parsing._ocr_pdf_page", lambda page: "")
    with pytest.raises(ParseError, match="没有可提取文字"):
        parse_document("empty-scan.pdf", _make_pdf([""]))


def test_tc_md_009_encrypted_pdf_is_rejected():
    reader = PdfReader(io.BytesIO(_make_pdf(["Secret clause"])))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt("secret")
    buffer = io.BytesIO()
    writer.write(buffer)
    with pytest.raises(ParseError, match="加密 PDF"):
        parse_document("encrypted.pdf", buffer.getvalue())


def test_tc_md_010_docx_paragraphs_and_table_become_locatable_markdown():
    parsed = parse_document("contract.docx", _docx_bytes())
    assert parsed.format == "docx"
    assert "第一条 服务范围" in parsed.markdown
    assert parsed.units[0]["locator"]["paragraph"] == 1
    table = next(unit for unit in parsed.units if unit["kind"] == "table")
    assert table["locator"]["table"] == 1
    assert "| 项目 | 金额 |" in table["text"]
    assert "| --- | --- |" in table["text"]
    assert "| 咨询 | 100 |" in table["text"]


def test_tc_md_011_xlsx_sheets_become_headed_markdown_tables():
    parsed = parse_document("quote.xlsx", _xlsx_bytes())
    assert parsed.format == "xlsx"
    assert len(parsed.units) == 2
    assert "### 报价" in parsed.markdown
    assert "### 汇总" in parsed.markdown
    assert "| --- | --- |" in parsed.markdown
    assert parsed.units[0]["locator"]["sheet"] == "报价"
    assert parsed.units[1]["locator"]["sheet"] == "汇总"


def test_tc_md_012_pptx_slides_preserve_slide_numbers():
    parsed = parse_document("deck.pptx", _pptx_bytes())
    assert parsed.format == "pptx"
    assert [unit["locator"]["slide"] for unit in parsed.units] == [1, 2]
    assert "项目汇报 1" in parsed.markdown
    assert "风险说明 2" in parsed.markdown


def test_tc_md_013_eml_headers_and_body_become_separate_units():
    message = (
        b"From: alice@example.com\r\n"
        b"To: reviewer@example.com\r\n"
        b"Subject: Contract review\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"Please review this contract.\r\n"
    )
    parsed = parse_document("mail.eml", message)
    assert parsed.format == "eml"
    assert parsed.metadata["subject"] == "Contract review"
    assert "- subject: Contract review" in parsed.markdown
    assert "Please review this contract." in parsed.markdown
    assert [unit["kind"] for unit in parsed.units] == ["email_headers", "email_body"]


def test_tc_md_014_image_ocr_result_and_dimensions_are_recorded(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (32, 18), "white").save(buffer, format="PNG")
    monkeypatch.setattr(
        "pytesseract.image_to_string",
        lambda image, lang: "图片中的付款条款",
    )
    parsed = parse_document("receipt.png", buffer.getvalue())
    assert parsed.format == "image"
    assert parsed.metadata["ocr"] is True
    assert "图片中的付款条款" in parsed.markdown
    assert parsed.units[0]["locator"]["image_width"] == 32
    assert parsed.units[0]["locator"]["image_height"] == 18


def test_tc_md_015_image_ocr_failure_is_rejected(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buffer, format="PNG")

    def unavailable(*args, **kwargs):
        raise RuntimeError("tesseract unavailable")

    monkeypatch.setattr("pytesseract.image_to_string", unavailable)
    with pytest.raises(ParseError, match="OCR 不可用"):
        parse_document("receipt.png", buffer.getvalue())


def test_tc_md_016_zip_extracts_supported_entries_and_warns_for_skipped_files():
    packed = _zip_bytes(
        {
            "合同.txt": "第一条 保密义务".encode(),
            "metadata.json": json.dumps({"version": 1}).encode(),
            "payload.bin": b"MZ\x00\x01",
        }
    )
    parsed = parse_document("bundle.zip", packed)
    assert parsed.format == "zip"
    assert "## 合同.txt" in parsed.markdown
    assert "## metadata.json" in parsed.markdown
    assert "第一条 保密义务" in parsed.markdown
    assert any("payload.bin" in warning for warning in parsed.warnings)
    assert parsed.units[0]["locator"]["entry"] == "合同.txt"


def test_tc_md_017_zip_rejects_traversal_encryption_and_nested_archives():
    traversal = _zip_bytes({"../escape.txt": b"blocked"})
    with pytest.raises(ParseError, match="不安全路径"):
        parse_document("unsafe.zip", traversal)

    encrypted = _with_encrypted_flag(_zip_bytes({"secret.txt": b"blocked"}))
    with pytest.raises(ParseError, match="不支持加密压缩包"):
        parse_document("encrypted.zip", encrypted)

    inner = _zip_bytes({"inner.txt": b"content"})
    nested = _zip_bytes({"inner.zip": inner})
    with pytest.raises(ParseError, match="压缩包中没有可解析文件"):
        parse_document("nested.zip", nested)


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        pytest.param("empty.txt", b"", "文件为空", id="empty"),
        pytest.param("large.txt", b"12345", "超过允许大小", id="oversize"),
        pytest.param("fake.pdf", b"not a pdf", "PDF 文件头无效", id="bad-pdf"),
        pytest.param("broken.zip", b"PK\x03\x04broken", "损坏的压缩包", id="corrupt-zip"),
        pytest.param(
            "broken.docx",
            b"PK\x03\x04broken",
            "损坏的 Office 压缩结构",
            id="corrupt-office",
        ),
        pytest.param(
            "legacy.doc",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64,
            "无法可靠识别的二进制文件",
            id="legacy-office",
        ),
        pytest.param("payload.bin", b"MZ\x00\x01", "可执行二进制", id="executable"),
    ],
)
def test_tc_md_018_invalid_oversized_or_unsafe_inputs_fail_closed(
    filename: str, content: bytes, message: str
):
    max_bytes = 4 if filename == "large.txt" else 25 * 1024 * 1024
    with pytest.raises(ParseError, match=message):
        parse_document(filename, content, max_bytes=max_bytes)


def test_tc_md_019_macro_enabled_office_is_blocked():
    macro = _zip_bytes(
        {
            "word/document.xml": b"<document/>",
            "word/vbaProject.bin": b"macro",
        }
    )
    with pytest.raises(ParseError, match="包含宏"):
        parse_document("dangerous.docm", macro)


def test_tc_md_020_invalid_json_is_rejected_with_line_information():
    with pytest.raises(ParseError, match=r"JSON 格式无效：第 1 行"):
        parse_document("broken.json", b'{"missing": }')


def test_tc_md_021_conversion_keeps_locator_anchors_without_modifying_source(
    tmp_path: Path,
):
    # Exercise a real temporary path as an integration guard: conversion is pure and
    # must not create or modify the original source file.
    source = tmp_path / "source.txt"
    raw = "第一条 付款\n\n第二条 验收".encode()
    source.write_bytes(raw)
    parsed = parse_document(source.name, source.read_bytes())
    assert parsed.markdown.count("<!-- loc:") == 2
    assert source.read_bytes() == raw
