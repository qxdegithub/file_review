from __future__ import annotations

import io
import zipfile

import pytest
from file_review.extraction import (
    DEFAULT_CONTRACT_FIELDS,
    ModelGateway,
    heuristic_extract,
    normalize_field,
    render_extracted_markdown,
)
from file_review.parsing import ParseError, parse_document
from file_review.storage import LocalArtifactStore

pytestmark = [
    pytest.mark.unit,
    pytest.mark.whitebox,
    pytest.mark.security,
    pytest.mark.boundary,
]


def test_artifact_store_uses_tenant_prefix_and_blocks_path_traversal(
    store: LocalArtifactStore,
):
    key = store.private_key("tenant-a", "documents", "doc-1", "../../报告 final?.pdf")
    assert key.startswith("tenants/tenant-a/documents/doc-1/")
    assert ".." not in key

    store.put_text(key, "tenant-a content")
    assert store.get_text(key) == "tenant-a content"
    assert store.get_bytes(key) == b"tenant-a content"

    other_key = store.private_key("tenant-b", "documents", "doc-1", "same.txt")
    assert other_key != key
    store.put_text(other_key, "tenant-b content")
    assert store.get_text(key) == "tenant-a content"

    for unsafe in ("../secret", "/etc/passwd", "tenants/tenant-a/../../secret"):
        with pytest.raises(ValueError, match="invalid|escapes"):
            store.get_text(unsafe)


def test_text_encoding_html_csv_eml_and_json_errors():
    gb18030 = "第一条 中文编码测试".encode("gb18030")
    text = parse_document("legacy.txt", gb18030)
    assert "中文编码测试" in text.markdown
    assert text.metadata["encoding"] == "gb18030"

    html = parse_document(
        "page.html",
        "<html><body><h1>审核手册</h1><p>付款条款必须清晰。</p></body></html>".encode(),
    )
    assert html.format == "html"
    assert "付款条款必须清晰" in html.markdown
    assert "<h1>" not in html.markdown

    csv_doc = parse_document("prices.csv", "项目,金额\n咨询,100\n".encode())
    assert "| 项目 | 金额 |" in csv_doc.markdown
    assert "| 咨询 | 100 |" in csv_doc.markdown
    assert csv_doc.metadata["rows"] == 2

    eml = parse_document(
        "mail.eml",
        b"From: a@example.com\r\nTo: b@example.com\r\nSubject: Review\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\nPlease review.\r\n",
    )
    assert "Review" in eml.markdown
    assert "Please review" in eml.markdown

    with pytest.raises(ParseError, match="JSON 格式无效"):
        parse_document("broken.json", b'{"missing": }')


def test_parser_size_empty_macro_nested_zip_and_corruption_guards():
    with pytest.raises(ParseError, match="文件为空"):
        parse_document("empty.txt", b"")
    with pytest.raises(ParseError, match="超过允许大小"):
        parse_document("large.txt", b"12345", max_bytes=4)
    with pytest.raises(ParseError, match="PDF 文件头无效"):
        parse_document("fake.pdf", b"not a pdf")

    macro = io.BytesIO()
    with zipfile.ZipFile(macro, "w") as archive:
        archive.writestr("word/document.xml", "<document/>")
        archive.writestr("word/vbaProject.bin", "macro")
    with pytest.raises(ParseError, match="包含宏"):
        parse_document("dangerous.docm", macro.getvalue())

    nested = io.BytesIO()
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as archive:
        archive.writestr("inner.txt", "content")
    with zipfile.ZipFile(nested, "w") as archive:
        archive.writestr("inner.zip", inner.getvalue())
    with pytest.raises(ParseError, match="压缩包中没有可解析文件"):
        parse_document("outer.zip", nested.getvalue())

    with pytest.raises(ParseError, match="损坏的压缩包"):
        parse_document("broken.zip", b"PK\x03\x04broken")


def test_heuristic_extraction_returns_values_evidence_and_unknowns():
    source = """甲方（委托方）：星河科技有限公司
乙方（受托方）：远山服务有限公司
生效日期：2026年12月24日
合同金额：人民币 125,000 元
付款期限：30个工作日
"""
    parsed = parse_document("合同.txt", source.encode())
    result = heuristic_extract(DEFAULT_CONTRACT_FIELDS, parsed.units, pack="contract")
    by_key = {field["key"]: field for field in result["fields"]}

    assert by_key["party_a"]["value"] == "星河科技有限公司"
    assert by_key["party_a"]["status"] == "found"
    assert by_key["party_a"]["evidence"][0]["quote"].startswith("甲方（委托方）")
    assert by_key["party_a"]["evidence"][0]["locator"]["char_start"] >= 0
    assert by_key["effective_date"]["normalized_value"] == "2026年12月24日"
    assert by_key["amount"]["normalized_value"] == 125000
    assert by_key["payment_days"]["normalized_value"] == 30

    custom = [
        normalize_field(
            {"key": "governing_law", "name": "适用法律", "required": True},
            0,
        )
    ]
    missing = heuristic_extract(custom, parsed.units, pack="generic")
    assert missing["fields"][0]["value"] is None
    assert missing["fields"][0]["status"] == "missing"
    assert missing["fields"][0]["evidence"] == []


def test_extraction_prompt_markdown_and_local_gateway(settings, tmp_path):
    parsed = parse_document("合同.txt", "甲方：星河科技\n金额：100元".encode())
    fields = [normalize_field(field, index) for index, field in enumerate(DEFAULT_CONTRACT_FIELDS)]
    extraction, prompt = ModelGateway(settings).extract_fields(fields, parsed.units, pack="contract")
    assert prompt["mode"] == "heuristic"
    assert prompt["model"] is None
    assert "party_a" in prompt["prompt"]["field_schema"]
    markdown = render_extracted_markdown(extraction, parsed.markdown)
    assert "# 文件审查 Markdown" in markdown
    assert "**甲方**" in markdown
    assert "<!-- loc:" in markdown
