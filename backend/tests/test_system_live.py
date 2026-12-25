from __future__ import annotations

import os

import httpx
import pytest

BASE_URL = os.getenv("SYSTEM_BASE_URL", "").rstrip("/")

pytestmark = [
    pytest.mark.system,
    pytest.mark.functional,
    pytest.mark.blackbox,
    pytest.mark.smoke,
    pytest.mark.skipif(
        not BASE_URL,
        reason="设置 SYSTEM_BASE_URL 后对真实运行的整套服务执行黑盒系统测试",
    ),
]


def _login(client: httpx.Client, email: str) -> dict[str, str]:
    response = client.post(
        f"{BASE_URL}/api/auth/login",
        json={"email": email, "password": "demo-password"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_blackbox_business_flow_and_user_isolation_on_live_system():
    with httpx.Client(timeout=30) as client:
        assert client.get(f"{BASE_URL}/health").json()["status"] == "ok"
        alice = _login(client, "alice@demo.local")
        bob = _login(client, "bob@demo.local")
        reviewer = _login(client, "reviewer@demo.local")

        uploaded = client.post(
            f"{BASE_URL}/api/reviews",
            headers=alice,
            files={
                "file": (
                    "实时系统合同.txt",
                    (
                        "甲方：星河科技\n乙方：远山服务\n"
                        "乙方保证收益并承担无限责任。"
                    ).encode(),
                    "text/plain",
                )
            },
            data={"title": "实时黑盒验收", "pack": "contract"},
        )
        assert uploaded.status_code == 201, uploaded.text
        review = uploaded.json()
        assert review["status"] == "legal_review"
        assert review["requires_legal_review"] is True
        review_id = review["id"]

        # Same-tenant other user sees neither content nor trace existence.
        assert client.get(
            f"{BASE_URL}/api/reviews/{review_id}", headers=bob
        ).status_code == 404
        assert client.get(
            f"{BASE_URL}/api/traces/{review['trace_id']}", headers=bob
        ).status_code == 404

        tasks = client.get(f"{BASE_URL}/api/legal/tasks", headers=reviewer)
        assert tasks.status_code == 200
        assert review_id in {item["id"] for item in tasks.json()["items"]}
        assert client.get(
            f"{BASE_URL}/api/reviews/{review_id}/markdown", headers=reviewer
        ).status_code == 200

        trace = client.get(
            f"{BASE_URL}/api/traces", headers=alice, params={"trace_id": review["trace_id"]}
        )
        assert trace.status_code == 200
        assert trace.json()["items"][0]["span_count"] >= 10

        decided = client.post(
            f"{BASE_URL}/api/reviews/{review_id}/legal-decision",
            headers=reviewer,
            json={"action": "approve", "reason": "黑盒系统测试确认接受剩余风险并转审批"},
        )
        assert decided.status_code == 200, decided.text
        assert decided.json()["status"] == "approval_pending"
        assert client.get(
            f"{BASE_URL}/api/reviews/{review_id}", headers=reviewer
        ).status_code == 404

        owner_view = client.get(f"{BASE_URL}/api/reviews/{review_id}", headers=alice)
        assert owner_view.status_code == 200
        assert owner_view.json()["status"] == "approval_pending"
