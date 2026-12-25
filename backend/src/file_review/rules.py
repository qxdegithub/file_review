from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

SEVERITY_POINTS = {"low": 10, "medium": 25, "high": 50, "critical": 75}
RISK_THRESHOLDS = (("critical", 75), ("high", 50), ("medium", 25), ("low", 0))


@dataclass(frozen=True)
class CompiledRequirement:
    kind: str
    definition: dict[str, Any]
    explanation: str


def compile_requirement(requirement: str, severity: str = "medium") -> CompiledRequirement:
    """Compile simple, auditable requirements; semantic requirements stay model criteria."""
    text = requirement.strip()
    quoted = re.findall(r"[“\"「『]([^”\"」』]{1,80})[”\"」』]", text)
    if any(word in text for word in ("禁止", "不得", "不能", "严禁", "不允许")):
        if quoted:
            return CompiledRequirement(
                kind="deterministic",
                definition={"op": "forbidden_any", "values": quoted},
                explanation="当文件出现禁止措辞时命中风险。",
            )
    if any(word in text for word in ("必须", "应当", "需要", "应包含")) and quoted:
        return CompiledRequirement(
            kind="deterministic",
            definition={"op": "required_all", "values": quoted},
            explanation="文件缺少必需条款或措辞时命中风险。",
        )
    match = re.search(r"(\d+(?:\.\d+)?)\s*(天|日|个月|年|%|元|万元)", text)
    if match and any(word in text for word in ("不超过", "不得高于", "最多")):
        units = {"天": "days", "日": "days", "个月": "months", "年": "years", "%": "percent", "元": "currency", "万元": "currency_10k"}
        return CompiledRequirement(
            kind="deterministic",
            definition={
                "op": "numeric_limit",
                "metric": units[match.group(2)],
                "maximum": float(match.group(1)),
            },
            explanation="从提取字段读取对应数值并与阈值比较。",
        )
    if "电子邮箱" in text or ("邮箱" in text and quote_check(text)):
        return CompiledRequirement(
            kind="deterministic",
            definition={"op": "regex_absent", "pattern": r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}"},
            explanation="文件出现电子邮箱地址时命中风险。",
        )
    if "付款" in text and any(word in text for word in ("及时", "合理", "公平")):
        return CompiledRequirement(
            kind="criterion",
            definition={
                "rubric": "审查付款安排是否清晰、期限是否合理、是否存在单方面任意变更。",
                "evidence_required": True,
                "keywords": ["付款", "支付", "结算", "账期"],
            },
            explanation="该要求需要语义判断，保存为带证据要求的模型辅助标准。",
        )
    return CompiledRequirement(
        kind="criterion",
        definition={
            "rubric": text,
            "evidence_required": True,
            "keywords": _keywords(text),
        },
        explanation="未发现可无歧义计算的条件，已保存为模型辅助标准而非确定性规则。",
    )


def quote_check(text: str) -> bool:
    return "不得" in text or "不应" in text or "禁止" in text


def _keywords(text: str) -> list[str]:
    words = re.findall(r"[\u3400-\u9fff]{2,8}", text)
    stop = {"要求", "应当", "必须", "不得", "文件中", "内容"}
    return [word for word in words if word not in stop][:8]


def evaluate_rule(
    rule: dict[str, Any],
    *,
    text: str,
    fields: dict[str, Any],
    diff: list[dict[str, Any]],
    clauses: list[dict[str, Any]] | None = None,
    scope_types: set[str] | None = None,
) -> dict[str, Any]:
    definition = rule["compiled"]
    kind = rule["kind"]
    if kind == "criterion":
        keywords = definition.get("keywords") or []
        matched = [keyword for keyword in keywords if keyword in text]
        # A semantic criterion without enough retrieved evidence is unknown, never a pass.
        return {
            "status": "unknown" if not matched else "candidate",
            "matched_keywords": matched,
            "evidence": [],
            "explanation": "模型辅助标准尚待模型分析及引用校验。" if matched else "缺少可核验证据，需人工确认。",
        }
    op = definition["op"]
    if op == "forbidden_any":
        hits = [value for value in definition["values"] if value.lower() in text.lower()]
        return {
            "status": "hit" if hits else "not_hit",
            "evidence": [{"quote": value} for value in hits],
            "explanation": f"发现禁止措辞：{'、'.join(hits)}" if hits else "未发现禁止措辞。",
        }
    if op == "required_all":
        missing = [value for value in definition["values"] if value.lower() not in text.lower()]
        return {
            "status": "hit" if missing else "not_hit",
            "evidence": [{"quote": value, "missing": True} for value in missing],
            "explanation": f"缺少必备措辞：{'、'.join(missing)}" if missing else "必备措辞均已出现。",
        }
    if op == "regex_absent":
        matches = re.findall(definition["pattern"], text)
        return {
            "status": "hit" if matches else "not_hit",
            "evidence": [{"quote": match} for match in matches],
            "explanation": "发现匹配该模式的敏感内容。" if matches else "未发现匹配内容。",
        }
    if op == "numeric_limit":
        metric = definition["metric"]
        values = [
            float(value)
            for key, value in fields.items()
            if key == f"extracted.{metric}" or key.endswith(f".{metric}")
        ]
        if not values:
            return {"status": "unknown", "evidence": [], "explanation": f"未提取到指标 {metric}。"}
        exceeded = [value for value in values if value > float(definition["maximum"])]
        return {
            "status": "hit" if exceeded else "not_hit",
            "evidence": [{"quote": str(value)} for value in exceeded],
            "explanation": "数值超过规则阈值。" if exceeded else "数值在规则阈值内。",
        }
    if op == "template_clause_present":
        missing = [row for row in diff if row["status"] == "missing"]
        return {
            "status": "hit" if missing else "not_hit",
            "evidence": [{"quote": row["template_text"]} for row in missing[:5]],
            "explanation": "提交文件缺少模板中的若干条款。" if missing else "未发现模板条款缺失。",
        }
    if clauses is not None and op.startswith("clause_"):
        scope = None if scope_types is None else set(scope_types)
        clause_type = definition.get("clause_type")
        candidates = [
            clause
            for clause in clauses
            if clause.get("clause_type") == clause_type
            and (scope is None or clause_type in scope)
        ]
        if op == "clause_missing":
            if scope is not None and clause_type not in scope:
                return {
                    "status": "not_applicable",
                    "evidence": [],
                    "explanation": "该条款未发生变化，不重复检查。",
                }
            if candidates:
                return {
                    "status": "not_hit",
                    "evidence": [],
                    "explanation": f"已包含 {clause_type} 条款。",
                }
            label = definition.get("label") or clause_type
            return {
                "status": "hit",
                "evidence": [{"quote": f"缺少必备条款：{label}", "missing": True}],
                "explanation": f"缺少必备条款：{label}。",
            }
        if not candidates:
            return {
                "status": "not_hit",
                "evidence": [],
                "explanation": f"未发现 {clause_type} 条款。",
            }
        field = definition.get("field")
        if op in {"clause_numeric_gt", "clause_numeric_between"}:
            matched = []
            unknown = []
            for clause in candidates:
                value = (clause.get("normalized") or {}).get(field)
                if value is None:
                    unknown.append(clause)
                elif (
                    float(value) > float(definition["value"])
                    if op == "clause_numeric_gt"
                    else float(definition["minimum"]) <= float(value) <= float(definition["maximum"])
                ):
                    matched.append((clause, value))
            if matched:
                values = "、".join(str(value) for _, value in matched)
                return {
                    "status": "hit",
                    "evidence": [
                        {
                            "quote": clause["text"],
                            "locator": clause.get("locator"),
                            "clause_type": clause_type,
                            "fact_value": value,
                        }
                        for clause, value in matched
                    ],
                    "explanation": (
                        f"{clause_type}.{field} 为 {values}，超过阈值 {definition['value']}。"
                        if op == "clause_numeric_gt"
                        else f"{clause_type}.{field} 为 {values}，处于需业务确认区间 {definition['minimum']}–{definition['maximum']}。"
                    ),
                }
            if unknown and len(unknown) == len(candidates):
                return {
                    "status": "unknown",
                    "evidence": [],
                    "explanation": f"未能从 {clause_type} 条款中归一化字段 {field}。",
                }
            return {
                "status": "not_hit",
                "evidence": [],
                "explanation": f"{clause_type}.{field} 未命中阈值规则。",
            }
        if op in {"clause_equals", "clause_boolean"}:
            expected = definition.get("value")
            matched = [
                clause
                for clause in candidates
                if (clause.get("normalized") or {}).get(field) == expected
            ]
            return {
                "status": "hit" if matched else "not_hit",
                "evidence": [
                    {
                        "quote": clause["text"],
                        "locator": clause.get("locator"),
                        "clause_type": clause_type,
                        "fact_value": expected,
                    }
                    for clause in matched
                ],
                "explanation": (
                    f"{clause_type}.{field} 命中风险值 {expected!r}。"
                    if matched
                    else f"{clause_type}.{field} 未命中风险值 {expected!r}。"
                ),
            }
    return {"status": "unknown", "evidence": [], "explanation": "不支持的规则操作。"}


def risk_level(score: int) -> str:
    for name, threshold in RISK_THRESHOLDS:
        if score >= threshold:
            return name
    return "low"


def score_findings(findings: list[dict[str, Any]], policy: dict[str, Any] | None = None) -> dict[str, Any]:
    policy = policy or {}
    thresholds = policy.get("thresholds", {"low": 0, "medium": 25, "high": 50, "critical": 75})
    category_caps = policy.get("category_caps", {})
    active = [finding for finding in findings if finding.get("status", "active") == "active"]
    category_scores: dict[str, int] = {}
    unique: set[str] = set()
    for finding in active:
        key = finding.get("dedup_key") or f"{finding.get('rule_id')}:{finding.get('category')}"
        if key in unique:
            continue
        unique.add(key)
        category = finding.get("category", "general")
        points = int(finding.get("points", SEVERITY_POINTS.get(finding.get("severity", "medium"), 25)))
        category_scores[category] = category_scores.get(category, 0) + points
        if category in category_caps:
            category_scores[category] = min(category_scores[category], int(category_caps[category]))
    score = min(100, sum(category_scores.values()))
    level = "low"
    for name in ("critical", "high", "medium", "low"):
        if score >= int(thresholds[name]):
            level = name
            break
    return {"score": score, "level": level, "category_scores": category_scores}
