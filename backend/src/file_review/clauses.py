from __future__ import annotations

import hashlib
import re
from typing import Any

CLAUSE_TYPES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("payment", ("付款", "支付", "结算", "账期", "发票")),
    ("liability", ("责任", "赔偿", "违约")),
    ("ip", ("知识产权", "源代码", "著作权", "算法", "专利", "商标")),
    ("renewal", ("续约", "续期", "自动延长")),
    ("termination", ("终止", "解除")),
    ("jurisdiction", ("争议解决", "管辖", "仲裁", "人民法院")),
    ("data_protection", ("个人信息", "隐私", "数据保护", "数据处理")),
    ("confidentiality", ("保密", "商业秘密")),
    ("force_majeure", ("不可抗力",)),
)
REQUIRED_CLAUSE_TYPES = ("payment", "liability", "ip", "jurisdiction")
CLAUSE_HEADING = re.compile(
    r"(?=(?:^|\n)\s*(?:第[一二三四五六七八九十百零〇\d]+条|Article\s+\d+|#{1,6}\s+))",
    re.IGNORECASE,
)


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _chinese_number(value: str) -> int | None:
    digits = {
        "零": 0,
        "〇": 0,
        "一": 1,
        "二": 2,
        "两": 2,
        "三": 3,
        "四": 4,
        "五": 5,
        "六": 6,
        "七": 7,
        "八": 8,
        "九": 9,
    }
    if value.isdigit():
        return int(value)
    if value == "十":
        return 10
    if "十" in value:
        left, right = value.split("十", 1)
        tens = digits.get(left, 1) if left else 1
        ones = digits.get(right, 0) if right else 0
        return tens * 10 + ones
    if len(value) == 1:
        return digits.get(value)
    return None


def _count(value: str | None) -> int | None:
    if value is None:
        return None
    return int(value) if value.isdigit() else _chinese_number(value)


def classify_clause(text: str, heading: str = "") -> str:
    haystack = f"{heading}\n{text}".lower()
    scores: list[tuple[int, str]] = []
    for clause_type, keywords in CLAUSE_TYPES:
        score = sum(1 for keyword in keywords if keyword in haystack)
        if score:
            scores.append((score, clause_type))
    if not scores:
        return "general"
    scores.sort(reverse=True)
    return scores[0][1]


def _normalize_payment(text: str) -> dict[str, Any]:
    match = re.search(
        r"(\d+|[零〇一二两三四五六七八九十]+)(?:个)?(?:工作)?(?:日|天)",
        text,
    )
    if "最终客户" in text or "最终验收" in text:
        trigger = "final_customer_acceptance"
    elif "发票" in text:
        trigger = "invoice_received"
    else:
        trigger = "unknown"
    return {"payment_days": _count(match.group(1) if match else None), "payment_trigger": trigger}


def _normalize_liability(text: str) -> dict[str, Any]:
    unlimited_words = ("无限责任", "全部损失", "任何损失", "承担一切责任")
    capped_words = ("累计责任上限", "责任上限", "不超过合同总金额", "以合同总金额为限")
    if any(word in text for word in unlimited_words):
        cap = "unlimited"
    elif any(word in text for word in capped_words):
        cap = "contract_amount"
    else:
        cap = "unknown"
    return {"liability_cap": cap}


def _normalize_ip(text: str) -> dict[str, Any]:
    customer_owned = bool(
        re.search(
            r"(?:全部|所有)?(?:背景)?知识产权(?:均)?归(?:甲方|客户)(?:所有|享有)?",
            text,
        )
    )
    explicitly_not_delivered = any(
        phrase in text
        for phrase in ("不转让源代码", "不交付源代码", "无需交付源代码", "不提供源代码")
    )
    delivers_source = (
        "源代码" in text
        and not explicitly_not_delivered
        and any(word in text for word in ("交付", "提交", "提供"))
    )
    return {
        "background_ip_owner": "customer" if customer_owned else "original_owner",
        "source_code_delivery": delivers_source,
    }


def _normalize_renewal(text: str) -> dict[str, Any]:
    auto = any(word in text for word in ("自动续约", "自动续期", "自动延长"))
    month_match = re.findall(r"(\d+|[零〇一二两三四五六七八九十]+)个月", text)
    notice_match = re.search(
        r"(?:前|提前)(\d+|[零〇一二两三四五六七八九十]+)(?:日|天)",
        text,
    )
    return {
        "auto_renewal": auto,
        "renewal_months": _count(month_match[-1]) if month_match else 0,
        "notice_days": _count(notice_match.group(1)) if notice_match else 0,
    }


def _normalize_termination(text: str) -> dict[str, Any]:
    customer_only = any(
        phrase in text
        for phrase in ("甲方有权单方", "客户有权单方", "仅甲方有权解除", "仅客户有权终止")
    )
    return {"unilateral_termination_customer_only": customer_only and "双方" not in text}


def _normalize_jurisdiction(text: str) -> dict[str, Any]:
    if any(word in text for word in ("甲方所在地", "客户所在地", "买方所在地")):
        location = "customer_location"
    elif any(word in text for word in ("乙方所在地", "我方所在地", "服务提供方所在地", "卖方所在地")):
        location = "provider_location"
    else:
        location = "neutral_or_unspecified"
    return {"jurisdiction": location}


_CLAUSE_NORMALIZERS = {
    "payment": _normalize_payment,
    "liability": _normalize_liability,
    "ip": _normalize_ip,
    "renewal": _normalize_renewal,
    "termination": _normalize_termination,
    "jurisdiction": _normalize_jurisdiction,
}


def normalize_clause(clause_type: str, text: str) -> dict[str, Any]:
    normalizer = _CLAUSE_NORMALIZERS.get(clause_type)
    return normalizer(_normalize_text(text)) if normalizer else {}


def _split_segments(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    segments: list[dict[str, Any]] = []
    for unit in units:
        text = str(unit.get("text") or "").strip()
        if not text:
            continue
        parts = [part.strip() for part in CLAUSE_HEADING.split(text) if part.strip()]
        if len(parts) <= 1:
            parts = [part.strip() for part in re.split(r"\n{2,}", text) if part.strip()]
        base = dict(unit.get("locator") or {})
        cursor = 0
        for part in parts:
            start = text.find(part, cursor)
            start = cursor if start < 0 else start
            end = start + len(part)
            cursor = end
            locator = dict(base)
            locator["char_start"] = int(base.get("char_start", 0)) + start
            locator["char_end"] = int(base.get("char_start", 0)) + end
            segments.append(
                {
                    "text": part,
                    "locator": locator,
                    "unit_id": unit.get("id"),
                }
            )
    return segments


def extract_contract_clauses(units: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clauses: list[dict[str, Any]] = []
    for segment in _split_segments(units):
        text = segment["text"]
        first_line = text.splitlines()[0].strip()
        heading_match = re.match(
            r"^(第[一二三四五六七八九十百零〇\d]+条|Article\s+\d+|#{1,6}\s+.+)$",
            first_line,
            re.IGNORECASE,
        )
        heading = heading_match.group(1) if heading_match else ""
        clause_type = classify_clause(text, heading)
        normalized = normalize_clause(clause_type, text)
        clauses.append(
            {
                "id": f"c{len(clauses) + 1}",
                "clause_type": clause_type,
                "heading": heading.lstrip("#").strip(),
                "text": text,
                "text_hash": hashlib.sha256(_normalize_text(text).encode()).hexdigest(),
                "locator": segment["locator"],
                "unit_id": segment["unit_id"],
                "normalized": normalized,
            }
        )
    return clauses


def compare_contract_versions(
    parent_clauses: list[dict[str, Any]], current_clauses: list[dict[str, Any]]
) -> dict[str, Any]:
    def grouped(clauses: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        result: dict[str, list[dict[str, Any]]] = {}
        for clause in clauses:
            clause_type = clause.get("clause_type", "general")
            if clause_type == "general":
                continue
            result.setdefault(clause_type, []).append(clause)
        return result

    before, after = grouped(parent_clauses), grouped(current_clauses)
    changed: list[str] = []
    wording_changed: list[str] = []
    changes: list[dict[str, Any]] = []
    for clause_type in sorted(set(before) | set(after)):
        old, new = before.get(clause_type, []), after.get(clause_type, [])
        old_facts = [item.get("normalized", {}) for item in old]
        new_facts = [item.get("normalized", {}) for item in new]
        old_hashes = [item.get("text_hash") for item in old]
        new_hashes = [item.get("text_hash") for item in new]
        if not old:
            change_type = "added"
        elif not new:
            change_type = "removed"
        elif old_facts != new_facts:
            change_type = "modified"
        elif old_hashes != new_hashes:
            change_type = "wording_changed"
        else:
            change_type = "unchanged"
        if change_type in {"added", "removed", "modified"}:
            changed.append(clause_type)
        if change_type in {"added", "removed", "modified", "wording_changed"}:
            wording_changed.append(clause_type)
        changes.append(
            {
                "clause_type": clause_type,
                "change_type": change_type,
                "before": old_facts,
                "after": new_facts,
            }
        )
    assessed = sorted(before) if before else sorted(after)
    reviewed = changed if before else assessed
    return {
        "enabled": True,
        "changed_clause_types": changed,
        "text_changed_clause_types": wording_changed,
        "reviewed_clause_types": reviewed,
        "unchanged_clause_types": sorted(set(assessed) - set(changed)),
        "changes": changes,
    }
