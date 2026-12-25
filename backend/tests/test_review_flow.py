from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.functional,
    pytest.mark.graybox,
    pytest.mark.smoke,
    pytest.mark.regression,
]

RISKY_CONTRACT = """甲方（委托方）：星河科技有限公司
乙方（受托方）：远山服务有限公司

第一条 服务内容
乙方提供咨询服务。

第二条 付款安排
甲方应在三十日内付款。

第三条 收益承诺
乙方保证收益，并承担无限责任。

联系邮箱：legal@example.com
"""


def _upload(client: TestClient, headers: dict[str, str], content: str = RISKY_CONTRACT):
    return client.post(
        "/api/reviews",
        headers=headers,
        files={"file": ("合同.txt", content.encode("utf-8"), "text/plain")},
        data={"title": "付款咨询合同", "pack": "contract", "fields_json": ""},
    )


def test_risky_review_trace_isolation_and_human_flow(
    client: TestClient,
    alice: dict[str, str],
    bob: dict[str, str],
    reviewer: dict[str, str],
    approver: dict[str, str],
    other_tenant: dict[str, str],
):
    response = _upload(client, alice)
    assert response.status_code == 201, response.text
    review = response.json()
    review_id = review["id"]
    trace_id = review["trace_id"]
    assert review["status"] == "legal_review"
    assert review["score"] >= 50
    assert review["requires_legal_review"] is True
    assert any(item["rule_name"] == "禁止保证收益" for item in review["result"]["findings"])
    assert review["result"]["diff"]
    assert "<!-- loc:" in client.get(f"/api/reviews/{review_id}/markdown", headers=alice).text
    assert any(
        field["key"] == "party_a" and field["status"] == "found"
        for field in review["result"]["extraction"]["fields"]
    )

    # Another user and another tenant cannot tell that the review exists.
    for outsider in (bob, other_tenant):
        assert client.get(f"/api/reviews/{review_id}", headers=outsider).status_code == 404
        assert client.get(f"/api/reviews/{review_id}/markdown", headers=outsider).status_code == 404
        assert client.get(f"/api/reviews/{review_id}/original", headers=outsider).status_code == 404
        assert (
            client.get(f"/api/traces/{trace_id}", headers=outsider).status_code == 404
        )
        listed = client.get("/api/reviews", headers=outsider).json()["items"]
        assert review_id not in {item["id"] for item in listed}

    # Trace Explorer is useful to the owner and contains the full business chain.
    traces = client.get("/api/traces", headers=alice, params={"trace_id": trace_id})
    assert traces.status_code == 200
    item = traces.json()["items"][0]
    kinds = {span["kind"] for span in item["spans"]}
    assert {"workflow.root", "workflow.route", "retrieval.template", "retrieval.policy"} <= kinds
    assert {"document.extract", "analysis.diff", "decision.rules", "decision.risk"} <= kinds

    # The reviewer sees only an explicitly assigned task.
    tasks = client.get("/api/legal/tasks", headers=reviewer).json()["items"]
    assert review_id in {task["id"] for task in tasks}
    assert client.get(f"/api/reviews/{review_id}", headers=reviewer).status_code == 200
    assert client.get(f"/api/reviews/{review_id}/original", headers=reviewer).status_code == 200

    # Uploader cannot approve their own file.
    forbidden = client.post(
        f"/api/reviews/{review_id}/legal-decision",
        headers=alice,
        json={"action": "approve", "reason": "self approval"},
    )
    assert forbidden.status_code == 403

    # Approving with residual risk requires an explicit acceptance reason.
    missing_reason = client.post(
        f"/api/reviews/{review_id}/legal-decision",
        headers=reviewer,
        json={"action": "approve", "reason": ""},
    )
    assert missing_reason.status_code == 422
    approved = client.post(
        f"/api/reviews/{review_id}/legal-decision",
        headers=reviewer,
        json={"action": "approve", "reason": "已与业务确认，剩余风险接受并升级审批"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approval_pending"

    # Access from the completed legal assignment is revoked.
    assert client.get(f"/api/reviews/{review_id}", headers=reviewer).status_code == 404
    assert client.get(f"/api/traces/{trace_id}", headers=reviewer).status_code == 404

    approval_tasks = client.get("/api/approvals", headers=approver).json()["items"]
    task = next(item for item in approval_tasks if item["review"]["id"] == review_id)
    final = client.post(
        f"/api/approvals/{task['id']}/decision",
        headers=approver,
        json={"decision": "approved", "reason": "审批通过"},
    )
    assert final.status_code == 200, final.text
    owner_view = client.get(f"/api/reviews/{review_id}", headers=alice).json()
    assert owner_view["status"] == "approved"
    assert owner_view["result"]["approval"]["decision"] == "approved"
    assert owner_view["result"]["legal_review"]["decision"] == "approved_with_risk"

    # Approver loses access when the pending task is completed.
    assert client.get(f"/api/reviews/{review_id}", headers=approver).status_code == 404


def test_low_risk_document_routes_directly_to_approval(
    client: TestClient, alice: dict[str, str], approver: dict[str, str]
):
    from file_review.seed import CONTRACT_TEMPLATE

    response = _upload(client, alice, CONTRACT_TEMPLATE)
    assert response.status_code == 201, response.text
    review = response.json()
    assert review["requires_legal_review"] is False
    assert review["status"] == "approval_pending"
    assert review["risk_level"] in {"low", "medium"}
    tasks = client.get("/api/approvals", headers=approver).json()["items"]
    assert review["id"] in {task["review"]["id"] for task in tasks}


def test_reviewer_can_mark_finding_false_positive_and_recompute(
    client: TestClient,
    alice: dict[str, str],
    reviewer: dict[str, str],
):
    review = _upload(client, alice).json()
    target = next(
        finding for finding in review["result"]["findings"] if finding["rule_name"] == "敏感联系方式"
    )
    response = client.post(
        f"/api/reviews/{review['id']}/findings/{target['id']}/resolution",
        headers=reviewer,
        json={"resolution": "false_positive", "reason": "测试邮箱不是真实联系方式"},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    resolved = next(
        finding
        for finding in updated["result"]["findings"]
        if finding["id"] == target["id"]
    )
    assert resolved["status"] == "false_positive"
    original = next(
        finding
        for finding in updated["result"]["findings"]
        if finding["id"] == target["id"]
    )
    assert updated["original_result"]["findings"]
    assert updated["score"] <= review["score"]
    assert original["status"] == "false_positive"
