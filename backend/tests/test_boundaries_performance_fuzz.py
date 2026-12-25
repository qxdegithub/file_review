from __future__ import annotations

import random
import re
import time
from pathlib import Path

import pytest
from file_review.analysis import diff_documents
from file_review.parsing import ParseError, parse_document
from file_review.retrieval import tokenize
from file_review.rules import compile_requirement, evaluate_rule, score_findings

pytestmark = [
    pytest.mark.boundary,
]


@pytest.mark.performance
def test_exact_size_and_numeric_threshold_boundaries():
    exact = parse_document("exact.txt", b"1234", max_bytes=4)
    assert exact.units[0]["text"] == "1234"

    numeric_rule = {
        "kind": "deterministic",
        "compiled": {"op": "numeric_limit", "metric": "days", "maximum": 30},
    }
    evaluated = evaluate_rule(
        numeric_rule,
        text="",
        fields={"extracted.days": 30},
        diff=[],
    )
    assert evaluated["status"] == "not_hit"

    heavy = [
        {
            "status": "active",
            "category": f"category-{index % 20}",
            "severity": "medium",
            "points": 25,
            "dedup_key": str(index),
        }
        for index in range(1500)
    ]
    started = time.perf_counter()
    scored = score_findings(heavy)
    elapsed = time.perf_counter() - started
    assert scored["score"] == 100
    assert elapsed < 1.0


@pytest.mark.parametrize(
    "filename",
    [
        "fuzz.txt",
        "fuzz.md",
        "fuzz.html",
        "fuzz.json",
        "fuzz.csv",
        "fuzz.eml",
        "fuzz.pdf",
        "fuzz.docx",
        "fuzz.xlsx",
        "fuzz.pptx",
        "fuzz.zip",
        "fuzz.bin",
    ],
)
def test_deterministic_fuzz_inputs_never_raise_unexpected_exceptions(filename: str):
    generator = random.Random(filename)
    for _ in range(12):
        size = generator.randint(0, 512)
        payload = generator.randbytes(size)
        try:
            document = parse_document(filename, payload)
        except ParseError:
            continue
        # If an adapter accepts the input, it must still return the canonical shape.
        assert document.markdown
        assert document.units
        assert document.canonical()["format"] == document.format


@pytest.mark.performance
def test_large_but_bounded_tokenization_and_diff_performance():
    text = "付款条款 验收条件 违约责任 争议解决 " * 10_000
    started = time.perf_counter()
    tokens = tokenize(text)
    tokenize_elapsed = time.perf_counter() - started
    assert len(tokens) > 100_000
    assert tokenize_elapsed < 2.0

    template_units = [
        {
            "id": "u1",
            "kind": "paragraph",
            "text": "\n".join(
                f"第{index}条 甲方应在第{index}阶段完成验收并提交书面报告。"
                for index in range(1, 61)
            ),
            "locator": {"unit": 1},
        }
    ]
    document_units = [
        {
            "id": "u1",
            "kind": "paragraph",
            "text": "\n".join(
                f"第{index}条 甲方应在第{index}阶段完成验收并提交电子报告。"
                if index % 3
                else f"第{index}条 本阶段内容被删除。"
                for index in range(1, 61)
            ),
            "locator": {"unit": 1},
        }
    ]
    started = time.perf_counter()
    rows = diff_documents(document_units, template_units)
    diff_elapsed = time.perf_counter() - started
    assert len(rows) >= 60
    assert diff_elapsed < 5.0


@pytest.mark.security
def test_requirement_text_cannot_execute_code():
    marker = Path("/tmp/file-review-injection-marker")
    marker.unlink(missing_ok=True)
    payload = f"__import__('pathlib').Path('{marker}').write_text('pwned')"
    compiled = compile_requirement(payload)
    assert compiled.kind == "criterion"
    assert payload in compiled.definition["rubric"]
    assert not marker.exists()


@pytest.mark.security
@pytest.mark.static
def test_source_has_no_dynamic_code_execution_or_html_injection_sinks():
    root = Path(__file__).resolve().parents[2]
    backend_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (root / "backend/src/file_review").glob("*.py")
    )
    frontend_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (root / "frontend/src").rglob("*.tsx")
    )
    assert not re.search(r"\b(?:eval|exec)\s*\(", backend_text)
    assert "pickle.loads" not in backend_text
    assert "dangerouslySetInnerHTML" not in frontend_text
