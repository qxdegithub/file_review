from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.api,
    pytest.mark.security,
    pytest.mark.graybox,
    pytest.mark.regression,
]


def _minimal_contract() -> bytes:
    return "甲方：星河科技\n乙方：远山服务\n合同金额：100元".encode()


def test_authentication_required_and_invalid_tokens_rejected(client: TestClient):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/reviews").status_code == 401
    assert client.get("/api/reviews", headers={"Authorization": "Bearer invalid"}).status_code == 401

    wrong_password = client.post(
        "/api/auth/login",
        json={"email": "alice@demo.local", "password": "wrong"},
    )
    assert wrong_password.status_code == 401
    unknown_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@demo.local", "password": "demo-password"},
    )
    assert unknown_email.status_code == 401

    success = client.post(
        "/api/auth/login",
        json={"email": "ALICE@demo.local", "password": "demo-password"},
    )
    assert success.status_code == 200
    assert success.json()["memberships"][0]["tenant_id"] == "demo"


def test_admin_role_does_not_bypass_private_review_access(
    client: TestClient, alice: dict[str, str], admin: dict[str, str]
):
    uploaded = client.post(
        "/api/reviews",
        headers=alice,
        files={"file": ("private.txt", _minimal_contract(), "text/plain")},
        data={"title": "Alice 私有文件", "pack": "contract", "fields_json": ""},
    )
    assert uploaded.status_code == 201, uploaded.text
    review_id = uploaded.json()["id"]

    # Governance role is not a global read capability.
    for path in (
        f"/api/reviews/{review_id}",
        f"/api/reviews/{review_id}/markdown",
        f"/api/reviews/{review_id}/original",
        f"/api/traces/{uploaded.json()['trace_id']}",
    ):
        assert client.get(path, headers=admin).status_code == 404
    assert review_id not in {
        item["id"] for item in client.get("/api/reviews", headers=admin).json()["items"]
    }


def test_role_restrictions_for_tenant_knowledge_and_rule_publication(
    client: TestClient, alice: dict[str, str], admin: dict[str, str]
):
    tenant_knowledge = client.post(
        "/api/knowledge",
        headers=alice,
        data={
            "title": "普通用户尝试直接共享组织",
            "kind": "policy",
            "category": "规范/合同",
            "tags": "",
            "scope": "tenant",
            "content": "不能直接发布。",
        },
    )
    assert tenant_knowledge.status_code == 403

    draft = client.post(
        "/api/rules/draft",
        headers=alice,
        json={
            "name": "普通用户规则草稿",
            "requirement": "合同禁止出现“绝对保证”",
            "category": "收益承诺",
            "severity": "critical",
            "gate_required": True,
        },
    )
    assert draft.status_code == 201
    rule_id = draft.json()["id"]
    assert client.post(f"/api/rules/{rule_id}/publish", headers=alice).status_code == 403
    assert client.post(f"/api/rules/{rule_id}/publish", headers=admin).status_code == 200


def test_upload_validation_fails_closed(client: TestClient, alice: dict[str, str]):
    invalid_pack = client.post(
        "/api/reviews",
        headers=alice,
        files={"file": ("file.txt", b"content", "text/plain")},
        data={"pack": "unknown"},
    )
    assert invalid_pack.status_code == 422

    invalid_fields = client.post(
        "/api/reviews",
        headers=alice,
        files={"file": ("file.txt", b"content", "text/plain")},
        data={"pack": "generic", "fields_json": "{bad-json"},
    )
    assert invalid_fields.status_code == 422

    empty = client.post(
        "/api/reviews",
        headers=alice,
        files={"file": ("empty.txt", b"", "text/plain")},
        data={"pack": "generic"},
    )
    assert empty.status_code == 422

    executable = client.post(
        "/api/reviews",
        headers=alice,
        files={"file": ("payload.bin", b"MZ\x00\x01\x02", "application/octet-stream")},
        data={"pack": "generic"},
    )
    assert executable.status_code == 422
    assert "无法安全解析" in executable.json()["detail"]

    # Rejected uploads do not appear as review tasks.
    assert client.get("/api/reviews", headers=alice).json()["items"] == []


def test_health_and_demo_account_discovery_are_public(client: TestClient):
    assert client.get("/health").json()["status"] == "ok"
    accounts = client.get("/api/auth/demo-accounts").json()
    assert accounts["password"] == "demo-password"
    assert {item["role"] for item in accounts["items"]} >= {
        "user",
        "legal_reviewer",
        "approver",
        "admin",
    }


def test_extraction_profile_is_private_and_can_drive_upload(
    client: TestClient, alice: dict[str, str], bob: dict[str, str]
):
    created = client.post(
        "/api/extraction-profiles",
        headers=alice,
        json={
            "name": "采购字段方案",
            "fields": [
                {
                    "key": "contract_title",
                    "name": "合同标题",
                    "type": "string",
                    "required": True,
                    "description": "合同文件标题",
                }
            ],
        },
    )
    assert created.status_code == 201, created.text
    profile_id = created.json()["id"]
    assert profile_id in {
        item["id"] for item in client.get("/api/extraction-profiles", headers=alice).json()["items"]
    }
    assert client.get("/api/extraction-profiles", headers=bob).json()["items"] == []

    forbidden_profile = client.post(
        "/api/reviews",
        headers=bob,
        files={"file": ("合同.txt", _minimal_contract(), "text/plain")},
        data={"pack": "generic", "profile_id": profile_id},
    )
    assert forbidden_profile.status_code == 404

    review = client.post(
        "/api/reviews",
        headers=alice,
        files={"file": ("采购合同.txt", _minimal_contract(), "text/plain")},
        data={"pack": "generic", "profile_id": profile_id},
    )
    assert review.status_code == 201, review.text
    fields = review.json()["result"]["extraction"]["fields"]
    assert [field["key"] for field in fields] == ["contract_title"]
    assert fields[0]["status"] in {"found", "missing"}
    if fields[0]["status"] == "found":
        assert fields[0]["evidence"]
