from __future__ import annotations

import json
import os
import sys
from datetime import UTC, datetime

import httpx

RISKY_CONTRACT = """甲方（委托方）：星河科技有限公司
乙方（受托方）：远山服务有限公司

第一条 服务内容
乙方提供咨询服务。

第二条 付款安排
甲方应在三十日内付款。

第三条 收益承诺
乙方保证收益，并承担无限责任。

联系邮箱：docker-smoke@example.com
"""


def _expect(response: httpx.Response, status: int) -> httpx.Response:
    assert response.status_code == status, (
        f"{response.request.method} {response.request.url} returned "
        f"{response.status_code}, expected {status}: {response.text}"
    )
    return response


def _login(client: httpx.Client, email: str) -> dict[str, str]:
    response = _expect(
        client.post(
            "/api/auth/login",
            json={"email": email, "password": "demo-password"},
        ),
        200,
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def main() -> None:
    web_url = os.getenv("WEB_URL", "http://web").rstrip("/")
    api_health_url = os.getenv("API_HEALTH_URL", "http://api:8000/health")
    existing_review_id = os.getenv("EXISTING_REVIEW_ID")

    with httpx.Client(base_url=web_url, timeout=120.0) as client:
        health = _expect(client.get("/health"), 200).json()
        assert health["status"] == "ok"
        page = _expect(client.get("/"), 200)
        assert "文件审查台" in page.text

        alice = _login(client, "alice@demo.local")
        bob = _login(client, "bob@demo.local")
        reviewer = _login(client, "reviewer@demo.local")
        approver = _login(client, "dana@demo.local")

        if existing_review_id:
            persisted = _expect(
                client.get(f"/api/reviews/{existing_review_id}", headers=alice),
                200,
            ).json()
            assert persisted["status"] == "approved"
            assert persisted["result"]["approval"]["decision"] == "approved"

        created = _expect(
            client.post(
                "/api/reviews",
                headers=alice,
                files={"file": ("docker-contract.txt", RISKY_CONTRACT.encode(), "text/plain")},
                data={
                    "title": f"Docker Compose E2E {datetime.now(UTC).isoformat()}",
                    "pack": "contract",
                    "fields_json": "",
                },
            ),
            201,
        ).json()
        review_id = created["id"]
        trace_id = created["trace_id"]
        assert created["status"] == "legal_review"
        assert created["requires_legal_review"] is True
        assert created["score"] >= 50
        assert created["result"]["diff"]
        assert "<!-- loc:" in created["result"]["markdown"]

        markdown = _expect(client.get(f"/api/reviews/{review_id}/markdown", headers=alice), 200)
        assert "保证收益" in markdown.text
        original = _expect(client.get(f"/api/reviews/{review_id}/original", headers=alice), 200)
        assert original.content == RISKY_CONTRACT.encode()

        _expect(client.get(f"/api/reviews/{review_id}", headers=bob), 404)
        _expect(client.get(f"/api/traces/{trace_id}", headers=bob), 404)

        trace = _expect(
            client.get("/api/traces", headers=alice, params={"trace_id": trace_id}),
            200,
        ).json()["items"][0]
        kinds = {span["kind"] for span in trace["spans"]}
        assert {"workflow.root", "retrieval.template", "retrieval.policy", "decision.risk"} <= kinds

        legal_tasks = _expect(client.get("/api/legal/tasks", headers=reviewer), 200).json()["items"]
        assert review_id in {task["id"] for task in legal_tasks}
        approved = _expect(
            client.post(
                f"/api/reviews/{review_id}/legal-decision",
                headers=reviewer,
                json={"action": "approve", "reason": "Docker E2E：确认并接受剩余风险"},
            ),
            200,
        ).json()
        assert approved["status"] == "approval_pending"

        approval_tasks = _expect(client.get("/api/approvals", headers=approver), 200).json()["items"]
        task = next(item for item in approval_tasks if item["review"]["id"] == review_id)
        decided = _expect(
            client.post(
                f"/api/approvals/{task['id']}/decision",
                headers=approver,
                json={"decision": "approved", "reason": "Docker E2E 审批通过"},
            ),
            200,
        ).json()
        assert decided["decision"] == "approved"

        final = _expect(client.get(f"/api/reviews/{review_id}", headers=alice), 200).json()
        assert final["status"] == "approved"
        assert final["result"]["legal_review"]["decision"] == "approved_with_risk"
        assert final["result"]["approval"]["decision"] == "approved"

        _expect(client.get(f"/api/reviews/{review_id}", headers=reviewer), 404)
        _expect(client.get(f"/api/reviews/{review_id}", headers=approver), 404)

        evaluation = _expect(client.post("/api/evals/run", headers=alice), 200).json()
        assert evaluation["passed"] == 5 and evaluation["total"] == 5

        corrected_contract = RISKY_CONTRACT.replace(
            "乙方保证收益，并承担无限责任。",
            "乙方提供咨询服务并遵守适用法律。",
        )
        incremental = _expect(
            client.post(
                "/api/reviews",
                headers=alice,
                files={
                    "file": (
                        "docker-contract-v2.txt",
                        corrected_contract.encode(),
                        "text/plain",
                    )
                },
                data={
                    "title": f"Docker Compose 增量版本 {datetime.now(UTC).isoformat()}",
                    "pack": "contract",
                    "fields_json": "",
                    "parent_review_id": review_id,
                },
            ),
            201,
        ).json()
        assert incremental["result"]["incremental"]["enabled"] is True
        assert incremental["result"]["reviewed_clause_types"] == ["liability"]
        assert incremental["manifest"]["parent_review_id"] == review_id
        incremental_codes = {
            item.get("rule_code") for item in incremental["result"]["findings"]
        }
        assert "LEGAL-MISSING-LIABILITY" in incremental_codes
        assert "LEGAL-LIAB-001" not in incremental_codes

        bad_case = _expect(
            client.post(
                "/api/bad-cases",
                headers=alice,
                json={
                    "title": "Docker E2E 条款归一化样本",
                    "category": "clause_extraction",
                    "description": "验证增量版本缺失责任条款后能够记录 Bad Case 并完成治理。",
                    "source_review_id": incremental["id"],
                },
            ),
            201,
        ).json()
        resolved = _expect(
            client.patch(
                f"/api/bad-cases/{bad_case['id']}",
                headers=alice,
                json={
                    "status": "resolved",
                    "resolution": "已确认 LEGAL-MISSING-LIABILITY 命中并完成回归。",
                },
            ),
            200,
        ).json()
        assert resolved["status"] == "resolved"
        _expect(
            client.patch(
                f"/api/bad-cases/{bad_case['id']}",
                headers=bob,
                json={"status": "open"},
            ),
            404,
        )

    with httpx.Client(timeout=20.0) as direct:
        direct_health = direct.get(api_health_url)
        direct_health.raise_for_status()
        assert direct_health.json()["service"] == "file-review-api"

    print(
        json.dumps(
            {
                "status": "passed",
                "review_id": review_id,
                "trace_id": trace_id,
                "score": created["score"],
                "risk_level": created["risk_level"],
                "final_status": final["status"],
                "trace_spans": len(trace["spans"]),
                "persistence_checked_review_id": existing_review_id,
                "evaluation": f"{evaluation['passed']}/{evaluation['total']}",
                "incremental_review_id": incremental["id"],
                "incremental_reviewed_clause_types": incremental["result"][
                    "reviewed_clause_types"
                ],
                "bad_case_id": bad_case["id"],
                "checks": [
                    "nginx frontend",
                    "nginx api proxy",
                    "postgres persistence",
                    "document upload and markdown",
                    "parallel retrieval and trace",
                    "user isolation",
                    "legal review handoff",
                    "approval handoff",
                    "assignment revocation",
                    "golden evaluation",
                    "incremental parent review",
                    "structured rule codes",
                    "bad case create and resolve",
                    *(["restart persistence"] if existing_review_id else []),
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"compose smoke failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        raise
