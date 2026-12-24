from __future__ import annotations

import hashlib
import math
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import can_view_knowledge
from .models import KnowledgeItem, KnowledgeVersion
from .security import Principal

EMBEDDING_DIM = 256


def tokenize(text: str) -> list[str]:
    text = text.lower()
    latin = re.findall(r"[a-z0-9][a-z0-9_.-]*", text)
    chinese_runs = re.findall(r"[\u3400-\u9fff]+", text)
    chinese: list[str] = []
    for run in chinese_runs:
        chinese.extend(run)
        chinese.extend(run[i : i + 2] for i in range(max(0, len(run) - 1)))
    return latin + chinese


def embed(text: str) -> list[float]:
    vector = [0.0] * EMBEDDING_DIM
    for token in tokenize(text):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        value = int.from_bytes(digest, "big")
        index = value % EMBEDDING_DIM
        sign = 1.0 if (value >> 8) & 1 else -1.0
        vector[index] += sign
    norm = math.sqrt(sum(value * value for value in vector))
    if norm:
        vector = [value / norm for value in vector]
    return vector


def cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=True))


def lexical_overlap(query: str, content: str) -> float:
    query_tokens = set(tokenize(query))
    if not query_tokens:
        return 0.0
    content_tokens = set(tokenize(content))
    return len(query_tokens & content_tokens) / len(query_tokens)


def search_knowledge(
    db: Session,
    principal: Principal,
    *,
    kinds: tuple[str, ...],
    query: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    items = list(
        db.scalars(
            select(KnowledgeItem).where(
                KnowledgeItem.tenant_id == principal.tenant_id,
                KnowledgeItem.status == "published",
                KnowledgeItem.kind.in_(kinds),
            )
        )
    )
    query_embedding = embed(query)
    results: list[dict[str, Any]] = []
    for item in items:
        if not can_view_knowledge(principal, item) or not item.current_version_id:
            continue
        version = db.get(KnowledgeVersion, item.current_version_id)
        if not version or version.status != "published":
            continue
        semantic = max(0.0, cosine(query_embedding, version.embedding or []))
        lexical = lexical_overlap(query, f"{item.title}\n{item.category}\n{version.content}")
        score = semantic * 0.7 + lexical * 0.3
        results.append(
            {
                "item_id": item.id,
                "version_id": version.id,
                "version": version.version,
                "kind": item.kind,
                "title": item.title,
                "category": item.category,
                "scope": item.scope,
                "content": version.content,
                "markdown": version.markdown,
                "content_hash": hashlib.sha256(version.content.encode()).hexdigest(),
                "score": round(score, 6),
                "semantic_score": round(semantic, 6),
                "lexical_score": round(lexical, 6),
            }
        )
    results.sort(key=lambda row: (row["score"], row["title"]), reverse=True)
    return results[:limit]
