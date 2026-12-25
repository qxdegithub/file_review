from __future__ import annotations

import re
import uuid
from difflib import SequenceMatcher
from typing import Any

from .retrieval import tokenize


def split_clauses(units: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    clauses: list[dict[str, Any]] = []
    for unit in units:
        text = unit["text"].strip()
        # Keep tables intact; split prose at sentence boundaries and explicit article headings.
        if unit.get("kind") in {"table", "sheet", "json", "delimited"}:
            parts = [text]
        else:
            parts = [
                part.strip()
                for part in re.split(r"(?<=[。；;！？!?])\s*|\n{2,}", text)
                if part.strip()
            ]
        cursor = 0
        for part in parts:
            start = text.find(part, cursor)
            start = cursor if start < 0 else start
            cursor = start + len(part)
            if len(part) < 2:
                continue
            locator = dict(unit.get("locator") or {})
            locator["char_start"] = int(locator.get("char_start", 0)) + start
            locator["char_end"] = locator["char_start"] + len(part)
            clauses.append(
                {
                    "id": f"{prefix}{len(clauses) + 1}",
                    "text": part,
                    "unit_id": unit["id"],
                    "locator": locator,
                }
            )
    return clauses


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def _similarity(left: str, right: str) -> float:
    a = _normalize(left)
    b = _normalize(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    sequence = SequenceMatcher(None, a, b).ratio()
    left_tokens, right_tokens = set(tokenize(left)), set(tokenize(right))
    overlap = (
        len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
        if left_tokens and right_tokens
        else 0.0
    )
    return sequence * 0.65 + overlap * 0.35


def diff_documents(
    document_units: list[dict[str, Any]],
    template_units: list[dict[str, Any]],
    *,
    threshold: float = 0.42,
) -> list[dict[str, Any]]:
    source = split_clauses(document_units, "d")
    template = split_clauses(template_units, "t")
    if not template:
        return []
    candidates: list[tuple[float, int, int]] = []
    for t_index, t_clause in enumerate(template):
        for d_index, d_clause in enumerate(source):
            score = _similarity(t_clause["text"], d_clause["text"])
            if score >= threshold:
                candidates.append((score, t_index, d_index))
    candidates.sort(reverse=True)
    used_template: set[int] = set()
    used_document: set[int] = set()
    matches: dict[int, tuple[int, float]] = {}
    for score, t_index, d_index in candidates:
        if t_index in used_template or d_index in used_document:
            continue
        matches[t_index] = (d_index, score)
        used_template.add(t_index)
        used_document.add(d_index)
    rows: list[dict[str, Any]] = []
    for index, t_clause in enumerate(template):
        row_id = str(uuid.uuid4())
        if index not in matches:
            rows.append(
                {
                    "id": row_id,
                    "template_id": t_clause["id"],
                    "template_text": t_clause["text"],
                    "template_locator": t_clause["locator"],
                    "document_id": None,
                    "document_text": None,
                    "document_locator": None,
                    "similarity": 0.0,
                    "status": "missing",
                    "materiality": "high",
                }
            )
            continue
        d_index, score = matches[index]
        d_clause = source[d_index]
        exact = _normalize(t_clause["text"]) == _normalize(d_clause["text"])
        materiality = "none" if exact else ("low" if score >= 0.8 else "medium" if score >= 0.6 else "high")
        rows.append(
            {
                "id": row_id,
                "template_id": t_clause["id"],
                "template_text": t_clause["text"],
                "template_locator": t_clause["locator"],
                "document_id": d_clause["id"],
                "document_text": d_clause["text"],
                "document_locator": d_clause["locator"],
                "similarity": round(score, 4),
                "status": "equal" if exact else "modified",
                "materiality": materiality,
            }
        )
    for index, d_clause in enumerate(source):
        if index not in used_document:
            rows.append(
                {
                    "id": str(uuid.uuid4()),
                    "template_id": None,
                    "template_text": None,
                    "template_locator": None,
                    "document_id": d_clause["id"],
                    "document_text": d_clause["text"],
                    "document_locator": d_clause["locator"],
                    "similarity": 0.0,
                    "status": "added",
                    "materiality": "review",
                }
            )
    return rows


def make_suggestion(finding: dict[str, Any], diff: list[dict[str, Any]]) -> dict[str, Any]:
    if finding.get("recommendation_hint"):
        return {
            "summary": finding.get("explanation", ""),
            "recommended_wording": finding["recommendation_hint"],
            "basis": finding.get("basis", []),
            "original_quote": (finding.get("evidence") or [{}])[0].get("quote"),
            "status": "proposed",
        }
    status = finding.get("suggestion_kind")
    if status == "restore_template":
        relevant = next(
            (
                row
                for row in diff
                if row.get("template_text") == finding.get("evidence", [{}])[0].get("quote")
            ),
            None,
        )
        if relevant:
            wording = f"建议补充或恢复为：{relevant['template_text']}"
        else:
            wording = "建议按模板恢复缺失条款，并由业务人员确认适用范围。"
    elif status == "remove_forbidden":
        wording = "建议删除该措辞，或改为具体、可验证且经法务确认的义务表述。"
    elif status == "required_clause":
        wording = "建议补充缺失的必备条款，并明确适用条件、责任边界和处理期限。"
    else:
        wording = "建议保留原文含义的前提下补充明确证据，并交由审核人员确认。"
    return {
        "summary": finding.get("explanation", ""),
        "recommended_wording": wording,
        "basis": finding.get("basis", []),
        "original_quote": (finding.get("evidence") or [{}])[0].get("quote"),
        "status": "proposed",
    }
