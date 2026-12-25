from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.functional,
    pytest.mark.security,
    pytest.mark.graybox,
    pytest.mark.regression,
]

RISKY = """甲方：星河科技
乙方：远山服务
乙方保证收益，并承担无限责任。
联系邮箱：legal@example.com
"""


def _upload(client: TestClient, headers: dict[str, str], content: str = RISKY):
    response = client.post(
        "/api/reviews",
        headers=headers,
        files={"file": ("合同.txt", content.encode(), "text/plain")},
        data={"title": "人工分支测试", "pack": "contract", "fields_json": ""},
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    ("action", "expected_status", "expected_decision"),
    [
        ("return", "returned", "returned"),
        ("reject", "rejected", "rejected"),
    ],
)
def test_legal_return_and_reject_require_reason_and_revoke_assignment(
    client: TestClient,
    alice: dict[str, str],
    reviewer: dict[str, str],
    action: str,
    expected_status: str,
    expected_decision: str,
):
    review = _upload(client, alice)
    review_id = review["id"]

    missing_reason = client.post(
        f"/api/reviews/{review_id}/legal-decision",
        headers=reviewer,
        json={"action": action, "reason": ""},
    )
    assert missing_reason.status_code == 422

    decided = client.post(
        f"/api/reviews/{review_id}/legal-decision",
        headers=reviewer,
        json={"action": action, "reason": "理由充分且可审计"},
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == expected_status
    assert decided.json()["result"]["legal_review"]["decision"] == expected_decision
    assert decided.json()["result"]["legal_review"]["reason"] == "理由充分且可审计"
    assert decided.json()["original_result"]["summary"]["score"] == review["score"]

    # Completed assignments no longer grant either content or trace access.
    assert client.get(f"/api/reviews/{review_id}", headers=reviewer).status_code == 404
    assert client.get(f"/api/traces/{review['trace_id']}", headers=reviewer).status_code == 404
    assert client.get(f"/api/reviews/{review_id}", headers=alice).json()["status"] == expected_status


def test_finding_resolution_is_scoped_and_requires_reason(
    client: TestClient,
    alice: dict[str, str],
    bob: dict[str, str],
    reviewer: dict[str, str],
):
    review = _upload(client, alice)
    target = next(
        finding
        for finding in review["result"]["findings"]
        if finding["rule_name"] == "禁止保证收益"
    )
    path = f"/api/reviews/{review['id']}/findings/{target['id']}/resolution"

    assert (
        client.post(
            path,
            headers=bob,
            json={"resolution": "accepted", "reason": "越权确认"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            path,
            headers=reviewer,
            json={"resolution": "accepted", "reason": ""},
        ).status_code
        == 422
    )
    accepted = client.post(
        path,
        headers=reviewer,
        json={"resolution": "accepted", "reason": "核对原文后确认风险"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["score"] == review["score"]
    assert target["id"] in accepted.json()["result"]["resolutions"]

    # The same finding cannot be silently reclassified.
    duplicate = client.post(
        path,
        headers=reviewer,
        json={"resolution": "false_positive", "reason": "重复处理"},
    )
    assert duplicate.status_code == 422


def test_approval_assignee_reason_and_terminal_state(
    client: TestClient,
    alice: dict[str, str],
    approver: dict[str, str],
):
    from file_review.seed import CONTRACT_TEMPLATE

    review = _upload(client, alice, CONTRACT_TEMPLATE)
    assert review["status"] == "approval_pending"
    tasks = client.get("/api/approvals", headers=approver).json()["items"]
    task = next(item for item in tasks if item["review"]["id"] == review["id"])

    # Only the assigned approver can act; being the uploader is insufficient.
    assert (
        client.post(
            f"/api/approvals/{task['id']}/decision",
            headers=alice,
            json={"decision": "approved", "reason": "自批"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/approvals/{task['id']}/decision",
            headers=approver,
            json={"decision": "changes_requested", "reason": ""},
        ).status_code
        == 422
    )
    changed = client.post(
        f"/api/approvals/{task['id']}/decision",
        headers=approver,
        json={"decision": "changes_requested", "reason": "请补充验收标准"},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["decision"] == "changes_requested"

    owner_view = client.get(f"/api/reviews/{review['id']}", headers=alice).json()
    assert owner_view["status"] == "changes_requested"
    assert owner_view["result"]["approval"]["reason"] == "请补充验收标准"
    assert client.get("/api/approvals", headers=approver).json()["items"] == []
    assert client.get(f"/api/reviews/{review['id']}", headers=approver).status_code == 404
