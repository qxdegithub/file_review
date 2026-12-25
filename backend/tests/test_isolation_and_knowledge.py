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


def test_private_and_explicitly_shared_knowledge(
    client: TestClient,
    alice: dict[str, str],
    bob: dict[str, str],
    other_tenant: dict[str, str],
):
    draft = client.post(
        "/api/knowledge",
        headers=alice,
        data={
            "title": "Alice 的私有模板草稿",
            "kind": "template",
            "category": "合同/采购",
            "tags": "采购",
            "scope": "private",
            "content": "第一条 采购标的\n\n第二条 交付验收",
        },
    )
    assert draft.status_code == 201, draft.text
    item_id = draft.json()["id"]
    assert client.get("/api/knowledge", headers=alice).json()["items"]

    # Draft is invisible to every other user, including the same tenant.
    assert item_id not in {
        item["id"] for item in client.get("/api/knowledge", headers=bob).json()["items"]
    }
    assert client.post(f"/api/knowledge/{item_id}/publish", headers=bob).status_code == 404

    # Private publication remains private.
    published = client.post(f"/api/knowledge/{item_id}/publish", headers=alice)
    assert published.status_code == 200
    assert published.json()["status"] == "published"
    assert item_id not in {
        item["id"] for item in client.get("/api/knowledge", headers=bob).json()["items"]
    }

    # Team scope is an explicit share to matching team members only.
    team_item = client.post(
        "/api/knowledge",
        headers=alice,
        data={
            "title": "Demo 团队审核手册",
            "kind": "handbook",
            "category": "手册/团队",
            "tags": "",
            "scope": "team",
            "content": "交付物必须经过验收。",
        },
    ).json()
    assert client.post(f"/api/knowledge/{team_item['id']}/publish", headers=alice).status_code == 200
    bob_items = {item["id"] for item in client.get("/api/knowledge", headers=bob).json()["items"]}
    other_items = {
        item["id"] for item in client.get("/api/knowledge", headers=other_tenant).json()["items"]
    }
    assert team_item["id"] in bob_items
    assert team_item["id"] not in other_items


def test_cross_tenant_rule_draft_and_trace_are_hidden(
    client: TestClient,
    admin: dict[str, str],
    alice: dict[str, str],
    other_tenant: dict[str, str],
):
    draft = client.post(
        "/api/rules/draft",
        headers=admin,
        json={
            "name": "禁止绝对化保证",
            "requirement": "合同禁止出现“绝对保证”",
            "category": "收益承诺",
            "severity": "critical",
            "gate_required": True,
        },
    )
    assert draft.status_code == 201, draft.text
    assert draft.json()["kind"] == "deterministic"
    assert draft.json()["compiled"]["op"] == "forbidden_any"
    rule_id = draft.json()["id"]
    assert client.post(f"/api/rules/{rule_id}/publish", headers=alice).status_code == 403
    assert client.post(f"/api/rules/{rule_id}/publish", headers=admin).status_code == 200
    assert rule_id in {rule["id"] for rule in client.get("/api/rules", headers=alice).json()["items"]}
    assert rule_id not in {
        rule["id"] for rule in client.get("/api/rules", headers=other_tenant).json()["items"]
    }

    knowledge = client.get("/api/knowledge", headers=alice).json()["items"]
    template = next(item for item in knowledge if item["title"] == "通用合同模板")
    traces = client.get(
        "/api/traces",
        headers=alice,
        params={"knowledge_item_id": template["id"]},
    ).json()["items"]
    assert traces
    trace_id = traces[0]["trace_id"]
    assert client.get(f"/api/traces/{trace_id}", headers=alice).status_code == 200
    assert client.get(f"/api/traces/{trace_id}", headers=other_tenant).status_code == 404
