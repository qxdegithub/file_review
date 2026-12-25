from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

pytestmark = [
    pytest.mark.integration,
    pytest.mark.functional,
    pytest.mark.security,
    pytest.mark.graybox,
    pytest.mark.regression,
]

SECRET_CONTRACT = """甲方（委托方）：星河科技有限公司
乙方（受托方）：远山服务有限公司
乙方保证收益，并承担无限责任。本文包含敏感标记：PROJECT-ORCHID-8848。
"""


def _upload(
    client: TestClient,
    headers: dict[str, str],
    *,
    pack: str = "contract",
):
    return client.post(
        "/api/reviews",
        headers=headers,
        files={"file": ("合同审阅.txt", SECRET_CONTRACT.encode(), "text/plain")},
        data={"title": "合同审阅", "pack": pack, "fields_json": ""},
    )


def test_repeated_workflow_is_deterministic_and_pins_versions(
    client: TestClient, alice: dict[str, str]
):
    first = _upload(client, alice).json()
    second = _upload(client, alice).json()
    assert first["id"] != second["id"]
    assert first["score"] == second["score"]
    assert first["risk_level"] == second["risk_level"]
    assert first["status"] == second["status"]
    first_findings = {
        (item["rule_id"], item["status"], item["points"])
        for item in first["result"]["findings"]
    }
    second_findings = {
        (item["rule_id"], item["status"], item["points"])
        for item in second["result"]["findings"]
    }
    assert first_findings == second_findings

    manifest = first["manifest"]
    assert manifest["pack"] == "contract"
    assert manifest["scoring_policy"] == "default-v1"
    assert manifest["model"] == "heuristic-local"
    assert manifest["template"]["version_id"]
    assert manifest["policy_hits"]

    extraction_keys = {
        field["key"] for field in first["result"]["extraction"]["fields"]
    }
    assert {"party_a", "party_b", "amount"} <= extraction_keys
    assert first["result"]["extraction_prompt"]["mode"] == "heuristic"


def test_auto_router_selects_contract_pack(client: TestClient, alice: dict[str, str]):
    review = _upload(client, alice, pack="auto")
    assert review.status_code == 201, review.text
    body = review.json()
    assert body["pack"] == "contract"
    assert body["manifest"]["pack"] == "contract"
    route = next(
        span
        for span in client.get(
            "/api/traces",
            headers=alice,
            params={"trace_id": body["trace_id"], "kind": "workflow.route"},
        ).json()["items"][0]["spans"]
        if span["kind"] == "workflow.route"
    )
    assert route["attributes"]["route_source"] == "router"
    assert route["attributes"]["pack"] == "contract"


def test_trace_contains_business_lineage_but_not_document_body(
    client: TestClient, alice: dict[str, str]
):
    review = _upload(client, alice).json()
    response = client.get(
        "/api/traces",
        headers=alice,
        params={"trace_id": review["trace_id"]},
    )
    assert response.status_code == 200
    group = response.json()["items"][0]
    kinds = {span["kind"] for span in group["spans"]}
    assert {
        "workflow.root",
        "workflow.route",
        "document.intake",
        "document.parse",
        "document.markdown",
        "retrieval.template",
        "retrieval.policy",
        "document.extract",
        "analysis.diff",
        "decision.rules",
        "decision.risk",
    } <= kinds

    serialized = json.dumps(group, ensure_ascii=False)
    assert "PROJECT-ORCHID-8848" not in serialized
    assert "星河科技有限公司" not in serialized
    retrieval_span = next(span for span in group["spans"] if span["kind"] == "retrieval.policy")
    assert len(retrieval_span["attributes"]["query_sha256"]) == 64
    assert retrieval_span["attributes"]["query_chars"] > 0


def test_trace_kind_filter_sse_and_original_artifact_integrity(
    client: TestClient, alice: dict[str, str]
):
    review = _upload(client, alice).json()
    filtered = client.get(
        "/api/traces",
        headers=alice,
        params={"review_id": review["id"], "kind": "decision"},
    ).json()["items"][0]["spans"]
    assert filtered
    assert all(span["kind"].startswith("decision.") for span in filtered)

    sse = client.get(f"/api/reviews/{review['id']}/events", headers=alice)
    assert sse.status_code == 200
    assert sse.headers["content-type"].startswith("text/event-stream")
    assert '"status": "legal_review"' in sse.text

    original = client.get(f"/api/reviews/{review['id']}/original", headers=alice)
    assert original.status_code == 200
    assert original.content == SECRET_CONTRACT.encode()
    markdown = client.get(f"/api/reviews/{review['id']}/markdown", headers=alice)
    assert markdown.status_code == 200
    assert "PROJECT-ORCHID-8848" in markdown.text
    assert "<!-- loc:" in markdown.text
