from __future__ import annotations

import math

import pytest
from fastapi.testclient import TestClient
from file_review.analysis import diff_documents, make_suggestion, split_clauses
from file_review.models import KnowledgeItem
from file_review.retrieval import cosine, embed, lexical_overlap, search_knowledge, tokenize
from file_review.rules import compile_requirement, evaluate_rule, risk_level, score_findings
from file_review.security import Principal

pytestmark = [
    pytest.mark.unit,
    pytest.mark.whitebox,
    pytest.mark.boundary,
    pytest.mark.regression,
]


def test_tokenization_embeddings_and_similarity_are_deterministic():
    tokens = tokenize("采购合同 Contract-2026 付款")
    assert "contract-2026" in tokens
    assert "合同" in tokens
    assert tokenize("采购合同 Contract-2026 付款") == tokens

    first = embed("采购合同付款条款")
    second = embed("采购合同付款条款")
    unrelated = embed("董事会会议纪要")
    assert first == second
    assert len(first) == 256
    assert math.isclose(sum(value * value for value in first), 1.0, rel_tol=1e-7)
    assert cosine(first, second) == 1.0
    assert cosine(first, unrelated) < cosine(first, second)
    assert lexical_overlap("付款 条款 验收", "付款条件与验收安排") > 0


def test_search_never_crosses_user_or_tenant_visibility(
    client: TestClient,
    alice: dict[str, str],
    bob: dict[str, str],
    other_tenant: dict[str, str],
):
    private = client.post(
        "/api/knowledge",
        headers=alice,
        data={
            "title": "独角兽私有模板",
            "kind": "template",
            "category": "合同/私有",
            "tags": "独角兽",
            "scope": "private",
            "content": "第一条 独角兽私有验收条款。",
        },
    ).json()
    assert client.post(f"/api/knowledge/{private['id']}/publish", headers=alice).status_code == 200

    team = client.post(
        "/api/knowledge",
        headers=alice,
        data={
            "title": "独角兽团队手册",
            "kind": "handbook",
            "category": "手册/团队",
            "tags": "",
            "scope": "team",
            "content": "第一条 团队独角兽复核要求。",
        },
    ).json()
    assert client.post(f"/api/knowledge/{team['id']}/publish", headers=alice).status_code == 200

    bob_profile = client.get("/api/auth/me", headers=bob).json()
    other_profile = client.get("/api/auth/me", headers=other_tenant).json()
    alice_profile = client.get("/api/auth/me", headers=alice).json()
    bob_principal = Principal(
        user_id=bob_profile["user_id"],
        email=bob_profile["email"],
        display_name=bob_profile["display_name"],
        tenant_id=bob_profile["tenant_id"],
        roles=tuple(bob_profile["roles"]),
        team=bob_profile["team"],
    )
    other_principal = Principal(
        user_id=other_profile["user_id"],
        email=other_profile["email"],
        display_name=other_profile["display_name"],
        tenant_id=other_profile["tenant_id"],
        roles=tuple(other_profile["roles"]),
        team=other_profile["team"],
    )
    alice_principal = Principal(
        user_id=alice_profile["user_id"],
        email=alice_profile["email"],
        display_name=alice_profile["display_name"],
        tenant_id=alice_profile["tenant_id"],
        roles=tuple(alice_profile["roles"]),
        team=alice_profile["team"],
    )
    with client.app.state.db.session_factory() as session:
        alice_hits = search_knowledge(
            session,
            alice_principal,
            kinds=("template", "handbook"),
            query="独角兽",
            limit=20,
        )
        bob_hits = search_knowledge(
            session,
            bob_principal,
            kinds=("template", "handbook"),
            query="独角兽",
            limit=20,
        )
        other_hits = search_knowledge(
            session,
            other_principal,
            kinds=("template", "handbook"),
            query="独角兽",
            limit=20,
        )
    alice_ids = {hit["item_id"] for hit in alice_hits}
    bob_ids = {hit["item_id"] for hit in bob_hits}
    other_ids = {hit["item_id"] for hit in other_hits}
    assert {private["id"], team["id"]} <= alice_ids
    assert private["id"] not in bob_ids
    assert team["id"] in bob_ids
    assert private["id"] not in other_ids
    assert team["id"] not in other_ids

    # Drafts remain invisible even to a matching team member.
    with client.app.state.db.session_factory() as session:
        item = session.get(KnowledgeItem, private["id"])
        assert item and item.status == "published"


def test_diff_classifies_equal_modified_missing_and_added_with_locators():
    template_units = [
        {
            "id": "u1",
            "kind": "paragraph",
            "text": "第一条 双方应遵守保密义务。\n\n第二条 争议由甲方所在地法院处理。",
            "locator": {"unit": 1, "paragraph": 1},
        }
    ]
    document_units = [
        {
            "id": "u1",
            "kind": "paragraph",
            "text": "第一条 双方应严格遵守保密义务。\n\n第三条 合同金额另行确认。",
            "locator": {"unit": 1, "paragraph": 1},
        }
    ]
    rows = diff_documents(document_units, template_units)
    statuses = {row["status"] for row in rows}
    assert {"modified", "missing", "added"} <= statuses
    modified = next(row for row in rows if row["status"] == "modified")
    assert modified["document_locator"]["char_start"] >= 0
    assert 0 < modified["similarity"] < 1
    missing = next(row for row in rows if row["status"] == "missing")
    assert missing["document_text"] is None

    equal_rows = diff_documents(document_units, document_units)
    assert equal_rows
    assert all(row["status"] == "equal" for row in equal_rows)
    assert diff_documents(document_units, []) == []

    clauses = split_clauses(template_units, "t")
    assert len(clauses) == 2
    assert clauses[1]["locator"]["char_start"] > clauses[0]["locator"]["char_start"]


def test_requirement_compiler_handles_all_supported_deterministic_shapes():
    forbidden = compile_requirement('合同禁止出现“保证收益”“绝对收益”')
    assert forbidden.kind == "deterministic"
    assert forbidden.definition == {
        "op": "forbidden_any",
        "values": ["保证收益", "绝对收益"],
    }

    required = compile_requirement('合同必须包含“违约责任”“争议解决”')
    assert required.definition == {
        "op": "required_all",
        "values": ["违约责任", "争议解决"],
    }

    numeric = compile_requirement("付款期限不超过30天")
    assert numeric.definition == {"op": "numeric_limit", "metric": "days", "maximum": 30.0}

    regex = compile_requirement("文件中不得出现电子邮箱")
    assert regex.definition["op"] == "regex_absent"
    assert "pattern" in regex.definition

    semantic = compile_requirement("付款安排应当清晰、公平合理")
    assert semantic.kind == "criterion"
    assert semantic.definition["evidence_required"] is True


def test_rule_evaluators_cover_hit_not_hit_and_unknown():
    forbidden = {
        "kind": "deterministic",
        "compiled": {"op": "forbidden_any", "values": ["保证收益", "保本"]},
    }
    assert evaluate_rule(forbidden, text="保证收益", fields={}, diff=[])["status"] == "hit"
    assert evaluate_rule(forbidden, text="普通收益", fields={}, diff=[])["status"] == "not_hit"

    required = {
        "kind": "deterministic",
        "compiled": {"op": "required_all", "values": ["违约责任", "争议解决"]},
    }
    missing = evaluate_rule(required, text="仅有违约责任", fields={}, diff=[])
    assert missing["status"] == "hit"
    assert missing["evidence"][0]["missing"] is True
    assert evaluate_rule(required, text="违约责任及争议解决", fields={}, diff=[])["status"] == "not_hit"

    regex = {
        "kind": "deterministic",
        "compiled": {"op": "regex_absent", "pattern": r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"},
    }
    assert evaluate_rule(regex, text="a@example.com", fields={}, diff=[])["status"] == "hit"
    assert evaluate_rule(regex, text="无地址", fields={}, diff=[])["status"] == "not_hit"

    numeric = {
        "kind": "deterministic",
        "compiled": {"op": "numeric_limit", "metric": "days", "maximum": 30},
    }
    assert evaluate_rule(numeric, text="", fields={}, diff=[])["status"] == "unknown"
    assert (
        evaluate_rule(numeric, text="", fields={"extracted.days": 60}, diff=[])["status"]
        == "hit"
    )
    assert (
        evaluate_rule(numeric, text="", fields={"extracted.days": 20}, diff=[])["status"]
        == "not_hit"
    )

    template = {
        "kind": "deterministic",
        "compiled": {"op": "template_clause_present"},
    }
    diff = [{"status": "missing", "template_text": "争议解决条款"}]
    assert evaluate_rule(template, text="", fields={}, diff=diff)["status"] == "hit"

    criterion = {
        "kind": "criterion",
        "compiled": {"keywords": ["付款", "账期"], "rubric": "公平合理"},
    }
    assert evaluate_rule(criterion, text="没有关键词", fields={}, diff=[])["status"] == "unknown"
    assert evaluate_rule(criterion, text="付款安排", fields={}, diff=[])["status"] == "candidate"


def test_score_deduplication_caps_thresholds_and_suggestions():
    findings = [
        {
            "status": "active",
            "category": "term",
            "severity": "critical",
            "points": 75,
            "dedup_key": "a",
        },
        {
            "status": "active",
            "category": "term",
            "severity": "critical",
            "points": 75,
            "dedup_key": "a",
        },
        {
            "status": "active",
            "category": "privacy",
            "severity": "high",
            "points": 50,
            "dedup_key": "b",
        },
        {
            "status": "false_positive",
            "category": "other",
            "severity": "critical",
            "points": 75,
            "dedup_key": "c",
        },
    ]
    scored = score_findings(findings, {"category_caps": {"term": 70}})
    assert scored["category_scores"] == {"term": 70, "privacy": 50}
    assert scored["score"] == 100
    assert scored["level"] == "critical"
    assert [risk_level(value) for value in (0, 25, 50, 75)] == [
        "low",
        "medium",
        "high",
        "critical",
    ]

    diff = [
        {
            "status": "missing",
            "template_text": "第六条 争议解决",
        }
    ]
    restore = make_suggestion(
        {
            "suggestion_kind": "restore_template",
            "evidence": [{"quote": "第六条 争议解决"}],
            "explanation": "缺少模板条款",
        },
        diff,
    )
    assert "第六条 争议解决" in restore["recommended_wording"]
    assert restore["status"] == "proposed"
    assert (
        make_suggestion({"suggestion_kind": "remove_forbidden"}, [])[
            "recommended_wording"
        ]
        .startswith("建议删除")
    )
