from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .clauses import extract_contract_clauses
from .models import RuleDefinition
from .parsing import parse_document
from .rules import SEVERITY_POINTS, evaluate_rule, score_findings

EVALUATION_CASES: tuple[dict[str, Any], ...] = (
    {
        "id": "EVAL-001",
        "title": "标准服务合同",
        "content": (
            "第一条 付款\n甲方应在收到合法有效发票后30日内付款。\n"
            "第二条 责任限制\n双方累计责任上限不超过合同总金额。\n"
            "第三条 知识产权\n双方各自背景知识产权归原权利人所有，项目交付不转让源代码。\n"
            "第四条 续约\n合同到期后由双方书面确认是否续约。\n"
            "第五条 终止\n双方均享有合理终止权。\n"
            "第六条 争议解决\n争议由乙方所在地有管辖权的人民法院处理。"
        ),
        "expected_level": "low",
        "expected_legal": False,
        "required_issue": None,
    },
    {
        "id": "EVAL-002",
        "title": "付款周期180天",
        "content": (
            "第一条 付款\n甲方应在收到合法有效发票后180日内付款。\n"
            "第二条 责任限制\n双方累计责任上限不超过合同总金额。\n"
            "第三条 知识产权\n双方背景知识产权归原权利人所有。\n"
            "第四条 争议解决\n争议由乙方所在地法院处理。"
        ),
        "expected_level": "high",
        "expected_legal": True,
        "required_issue": "LEGAL-PAY-001",
    },
    {
        "id": "EVAL-003",
        "title": "无限责任与源代码交付",
        "content": (
            "第一条 付款\n甲方应在收到发票后30日内付款。\n"
            "第二条 责任条款\n乙方对任何损失承担无限责任。\n"
            "第三条 知识产权\n乙方应交付全部源代码，全部背景知识产权归甲方所有。\n"
            "第四条 争议解决\n争议由乙方所在地法院处理。"
        ),
        "expected_level": "critical",
        "expected_legal": True,
        "required_issue": "LEGAL-LIAB-001",
    },
    {
        "id": "EVAL-004",
        "title": "自动续约36个月",
        "content": (
            "第一条 付款\n甲方应在收到发票后30日内付款。\n"
            "第二条 责任限制\n双方累计责任上限不超过合同总金额。\n"
            "第三条 知识产权\n双方背景知识产权归原权利人所有。\n"
            "第四条 续约\n任一方未提出异议则自动续约36个月。\n"
            "第五条 争议解决\n争议由乙方所在地法院处理。"
        ),
        "expected_level": "high",
        "expected_legal": True,
        "required_issue": "LEGAL-RENEW-001",
    },
    {
        "id": "EVAL-005",
        "title": "缺少责任限制条款",
        "content": (
            "第一条 付款\n甲方应在收到发票后30日内付款。\n"
            "第二条 知识产权\n双方背景知识产权归原权利人所有。\n"
            "第三条 争议解决\n争议由乙方所在地法院处理。"
        ),
        "expected_level": "medium",
        "expected_legal": False,
        "required_issue": "LEGAL-MISSING-LIABILITY",
    },
)


def run_rule_evaluation(session: Session, tenant_id: str) -> dict[str, Any]:
    rules = [
        rule
        for rule in session.scalars(
            select(RuleDefinition)
            .where(
                RuleDefinition.tenant_id == tenant_id,
                RuleDefinition.status == "published",
                RuleDefinition.scope == "tenant",
                RuleDefinition.kind == "deterministic",
            )
            .order_by(RuleDefinition.created_at)
        )
        if (rule.compiled or {}).get("evaluation_scope") == "clause"
    ]
    results: list[dict[str, Any]] = []
    for case in EVALUATION_CASES:
        parsed = parse_document("evaluation.txt", case["content"].encode("utf-8"))
        clauses = extract_contract_clauses(parsed.units)
        findings: list[dict[str, Any]] = []
        for rule in rules:
            outcome = evaluate_rule(
                {
                    "id": rule.id,
                    "version": rule.version,
                    "name": rule.name,
                    "category": rule.category,
                    "kind": rule.kind,
                    "compiled": rule.compiled,
                    "severity": rule.severity,
                    "points": rule.points,
                    "gate_required": rule.gate_required,
                },
                text=case["content"],
                fields={},
                diff=[],
                clauses=clauses,
            )
            if outcome["status"] == "hit":
                findings.append(
                    {
                        "status": "active",
                        "dedup_key": rule.compiled.get("code") or rule.id,
                        "category": rule.category,
                        "severity": rule.severity,
                        "points": rule.points or SEVERITY_POINTS[rule.severity],
                        "gate_required": rule.gate_required,
                    }
                )
        scored = score_findings(findings)
        issue_codes = sorted(
            {
                str(rule.compiled.get("code"))
                for rule in rules
                if (rule.compiled or {}).get("code")
                and any(item["dedup_key"] == rule.compiled["code"] for item in findings)
            }
        )
        legal_required = (
            scored["level"] in {"high", "critical"}
            or any(item.get("gate_required") for item in findings)
        )
        passed = (
            scored["level"] == case["expected_level"]
            and legal_required == case["expected_legal"]
            and (
                case["required_issue"] is None
                or case["required_issue"] in issue_codes
            )
        )
        results.append(
            {
                "id": case["id"],
                "title": case["title"],
                "input_preview": case["content"],
                "expected": {
                    "risk_level": case["expected_level"],
                    "requires_legal_review": case["expected_legal"],
                    "required_issue": case["required_issue"],
                },
                "actual": {
                    "risk_level": scored["level"],
                    "score": scored["score"],
                    "requires_legal_review": legal_required,
                    "issue_codes": issue_codes,
                    "clauses": [
                        {
                            "clause_type": clause["clause_type"],
                            "normalized": clause["normalized"],
                        }
                        for clause in clauses
                        if clause["clause_type"] != "general"
                    ],
                },
                "passed": passed,
            }
        )
    return {
        "run_id": f"eval-{uuid.uuid4().hex[:12]}",
        "created_at": datetime.now(UTC).isoformat(),
        "rule_catalog_version": "contract-v1",
        "passed": sum(1 for result in results if result["passed"]),
        "total": len(results),
        "results": results,
    }
