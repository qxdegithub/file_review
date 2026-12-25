from __future__ import annotations

import io
import zipfile

import pytest
from file_review.analysis import diff_documents
from file_review.parsing import ParseError, parse_document, sha256_hex
from file_review.rules import SEVERITY_POINTS, compile_requirement, evaluate_rule, score_findings

pytestmark = [
    pytest.mark.unit,
    pytest.mark.whitebox,
    pytest.mark.boundary,
    pytest.mark.regression,
]


def test_rule_compiler_separates_deterministic_and_semantic_requirements():
    deterministic = compile_requirement('合同禁止出现“保证收益”“绝对收益”')
    assert deterministic.kind == "deterministic"
    assert deterministic.definition == {
        "op": "forbidden_any",
        "values": ["保证收益", "绝对收益"],
    }
    semantic = compile_requirement("付款安排应当清晰、公平合理")
    assert semantic.kind == "criterion"
    assert semantic.definition["evidence_required"] is True


def test_rule_execution_and_deterministic_scoring():
    rule = {
        "kind": "deterministic",
        "compiled": {"op": "forbidden_any", "values": ["保证收益", "无限责任"]},
    }
    result = evaluate_rule(rule, text="乙方保证收益并承担无限责任", fields={}, diff=[])
    assert result["status"] == "hit"
    assert {item["quote"] for item in result["evidence"]} == {"保证收益", "无限责任"}
    findings = [
        {"status": "active", "category": "term", "severity": "critical", "points": 75},
        {"status": "active", "category": "term", "severity": "critical", "points": 75},
        {"status": "false_positive", "category": "privacy", "severity": "high", "points": 50},
    ]
    scored = score_findings(findings)
    assert scored["score"] == 75
    assert scored["level"] == "critical"
    assert SEVERITY_POINTS["high"] == 50


def test_docx_xlsx_pptx_markdown_locators():
    from docx import Document as DocxDocument
    from openpyxl import Workbook
    from pptx import Presentation

    docx_buffer = io.BytesIO()
    document = DocxDocument()
    document.add_paragraph("第一条 合同范围")
    document.save(docx_buffer)
    docx = parse_document("contract.docx", docx_buffer.getvalue())
    assert docx.format == "docx"
    assert "第一条 合同范围" in docx.markdown
    assert '"paragraph":1' in docx.markdown

    xlsx_buffer = io.BytesIO()
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "报价"
    sheet.append(["项目", "金额"])
    sheet.append(["咨询", 100])
    workbook.save(xlsx_buffer)
    xlsx = parse_document("quote.xlsx", xlsx_buffer.getvalue())
    assert "| 项目 | 金额 |" in xlsx.markdown
    assert xlsx.units[0]["locator"]["sheet"] == "报价"

    pptx_buffer = io.BytesIO()
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "项目汇报"
    presentation.save(pptx_buffer)
    pptx = parse_document("deck.pptx", pptx_buffer.getvalue())
    assert "项目汇报" in pptx.markdown
    assert pptx.units[0]["locator"]["slide"] == 1


def test_zip_safety_and_text_detection():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("合同.txt", "第一条 保密义务")
    parsed = parse_document("bundle.zip", buffer.getvalue())
    assert "第一条 保密义务" in parsed.markdown

    unsafe = io.BytesIO()
    with zipfile.ZipFile(unsafe, "w") as archive:
        archive.writestr("../escape.txt", "bad")
    with pytest.raises(ParseError, match="不安全路径"):
        parse_document("unsafe.zip", unsafe.getvalue())
    assert sha256_hex(b"abc").startswith("ba7816bf")


def test_clause_diff_classifies_modified_and_added():
    template = [
        {"id": "u1", "kind": "paragraph", "text": "甲方应在三十日内付款。", "locator": {"unit": 1}}
    ]
    document = [
        {
            "id": "u1",
            "kind": "paragraph",
            "text": "甲方应在六十日内付款。\n\n本协议另含补充条款。",
            "locator": {"unit": 1},
        }
    ]
    rows = diff_documents(document, template)
    assert rows[0]["status"] == "modified"
    assert any(row["status"] == "added" for row in rows)
