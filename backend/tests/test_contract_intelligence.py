from __future__ import annotations

from fastapi.testclient import TestClient
from file_review.clauses import (
    compare_contract_versions,
    extract_contract_clauses,
    normalize_clause,
)
from file_review.parsing import parse_document

STANDARD_V1 = """第一条 付款
甲方应在收到合法有效发票后30日内付款。
第二条 责任限制
双方累计责任上限不超过合同总金额。
第三条 知识产权
双方各自背景知识产权归原权利人所有，项目交付不转让源代码。
第四条 续约
合同到期后由双方书面确认是否续约。
第五条 终止
双方均享有合理终止权。
第六条 争议解决
争议由乙方所在地有管辖权的人民法院处理。"""

UNLIMITED_V2 = STANDARD_V1.replace(
    "双方累计责任上限不超过合同总金额。",
    "乙方对任何损失承担无限责任。",
)


def _upload(
    client: TestClient,
    headers: dict[str, str],
    content: str,
    *,
    title: str,
    parent_review_id: str = "",
):
    return client.post(
        "/api/reviews",
        headers=headers,
        files={"file": (f"{title}.txt", content.encode(), "text/plain")},
        data={
            "title": title,
            "pack": "contract",
            "fields_json": "",
            "parent_review_id": parent_review_id,
        },
    )


def test_clause_extraction_normalizes_contract_domain_fields():
    parsed = parse_document("contract.txt", STANDARD_V1.encode())
    clauses = extract_contract_clauses(parsed.units)
    by_type = {clause["clause_type"]: clause for clause in clauses}

    assert {"payment", "liability", "ip", "renewal", "termination", "jurisdiction"} <= set(by_type)
    assert by_type["payment"]["normalized"] == {
        "payment_days": 30,
        "payment_trigger": "invoice_received",
    }
    assert by_type["liability"]["normalized"] == {"liability_cap": "contract_amount"}
    assert by_type["ip"]["normalized"] == {
        "background_ip_owner": "original_owner",
        "source_code_delivery": False,
    }
    assert by_type["jurisdiction"]["normalized"] == {"jurisdiction": "provider_location"}
    assert by_type["payment"]["locator"]["char_start"] >= 0

    assert normalize_clause("payment", "最终客户验收后180天付款") == {
        "payment_days": 180,
        "payment_trigger": "final_customer_acceptance",
    }
    assert normalize_clause("liability", "乙方承担无限责任") == {
        "liability_cap": "unlimited"
    }


def test_normalized_version_comparison_reports_only_changed_clause_types():
    old = extract_contract_clauses(parse_document("v1.txt", STANDARD_V1.encode()).units)
    new = extract_contract_clauses(parse_document("v2.txt", UNLIMITED_V2.encode()).units)
    comparison = compare_contract_versions(old, new)

    assert comparison["enabled"] is True
    assert comparison["changed_clause_types"] == ["liability"]
    assert comparison["text_changed_clause_types"] == ["liability"]
    assert comparison["reviewed_clause_types"] == ["liability"]
    assert comparison["unchanged_clause_types"] == [
        "ip",
        "jurisdiction",
        "payment",
        "renewal",
        "termination",
    ]
    liability = next(item for item in comparison["changes"] if item["clause_type"] == "liability")
    assert liability["change_type"] == "modified"
    assert liability["before"] == [{"liability_cap": "contract_amount"}]
    assert liability["after"] == [{"liability_cap": "unlimited"}]


def test_incremental_review_uses_parent_version_and_stable_rule_code(
    client: TestClient,
    alice: dict[str, str],
    bob: dict[str, str],
):
    first_response = _upload(client, alice, STANDARD_V1, title="合同V1")
    assert first_response.status_code == 201, first_response.text
    first = first_response.json()
    assert first["result"]["incremental"]["enabled"] is False
    assert len(first["result"]["clauses"]) == 6
    assert first["result"]["reviewed_clause_types"] == [
        "ip",
        "jurisdiction",
        "liability",
        "payment",
        "renewal",
        "termination",
    ]

    second_response = _upload(
        client,
        alice,
        UNLIMITED_V2,
        title="合同V2",
        parent_review_id=first["id"],
    )
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()
    assert second["result"]["incremental"]["enabled"] is True
    assert second["result"]["incremental"]["changed_clause_types"] == ["liability"]
    assert second["result"]["reviewed_clause_types"] == ["liability"]
    assert second["manifest"]["review_mode"] == "incremental"
    assert second["manifest"]["parent_review_id"] == first["id"]
    assert second["status"] == "legal_review"

    issue_codes = {
        finding.get("rule_code") for finding in second["result"]["findings"]
    }
    assert "LEGAL-LIAB-001" in issue_codes
    structured = next(
        finding
        for finding in second["result"]["findings"]
        if finding.get("rule_code") == "LEGAL-LIAB-001"
    )
    assert structured["severity"] == "critical"
    assert structured["evidence"][0]["clause_type"] == "liability"
    assert "无限责任" in structured["evidence"][0]["quote"]
    assert "累计责任上限" in structured["suggestion"]["recommended_wording"]

    trace = client.get(
        "/api/traces",
        headers=alice,
        params={"trace_id": second["trace_id"]},
    ).json()["items"][0]
    clause_span = next(
        span for span in trace["spans"] if span["kind"] == "document.clauses"
    )
    assert clause_span["attributes"]["incremental"] is True
    assert clause_span["attributes"]["reviewed_clause_types"] == ["liability"]

    # A parent review cannot be attached across users or tenants.
    denied = _upload(
        client,
        bob,
        UNLIMITED_V2,
        title="越权增量",
        parent_review_id=first["id"],
    )
    assert denied.status_code == 404


def test_golden_evaluation_returns_input_and_actual_results(
    client: TestClient,
    alice: dict[str, str],
):
    cases = client.get("/api/evals/cases", headers=alice)
    assert cases.status_code == 200
    assert len(cases.json()["items"]) == 5
    assert all(item["input"] for item in cases.json()["items"])

    response = client.post("/api/evals/run", headers=alice)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["passed"] == 5
    assert result["total"] == 5
    assert all(item["passed"] for item in result["results"])
    critical = next(item for item in result["results"] if item["id"] == "EVAL-003")
    assert critical["expected"]["risk_level"] == "critical"
    assert critical["actual"]["risk_level"] == "critical"
    assert "LEGAL-LIAB-001" in critical["actual"]["issue_codes"]
    assert critical["input_preview"]


def test_bad_case_feedback_is_user_isolated_and_audited(
    client: TestClient,
    alice: dict[str, str],
    bob: dict[str, str],
    admin: dict[str, str],
):
    review = _upload(client, alice, STANDARD_V1, title="反馈来源审查").json()
    created = client.post(
        "/api/bad-cases",
        headers=alice,
        json={
            "title": "付款天数归一化遗漏中文数字",
            "category": "clause_extraction",
            "description": "三十日未归一化为30日，需要补充中文数字转换。",
            "source_review_id": review["id"],
        },
    )
    assert created.status_code == 201, created.text
    case = created.json()
    assert case["status"] == "open"
    assert case["source_review_id"] == review["id"]

    # Bad-case descriptions can contain private review details, so they remain owner-only.
    assert [item["id"] for item in client.get("/api/bad-cases", headers=alice).json()["items"]] == [
        case["id"]
    ]
    assert client.get("/api/bad-cases", headers=bob).json()["items"] == []
    assert client.get("/api/bad-cases", headers=admin).json()["items"] == []
    assert (
        client.patch(
            f"/api/bad-cases/{case['id']}",
            headers=bob,
            json={"status": "resolved", "resolution": "越权处理"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/bad-cases/{case['id']}",
            headers=alice,
            json={"status": "resolved", "resolution": ""},
        ).status_code
        == 422
    )
    resolved = client.patch(
        f"/api/bad-cases/{case['id']}",
        headers=alice,
        json={"status": "resolved", "resolution": "补充中文数字归一化并添加回归样例。"},
    )
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"
    assert resolved.json()["resolution"].startswith("补充中文数字")
