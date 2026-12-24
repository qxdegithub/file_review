from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .access import forbidden, require_knowledge
from .models import KnowledgeItem, KnowledgeVersion
from .observability import add_span, audit
from .parsing import parse_document
from .retrieval import embed
from .security import Principal, can_publish_knowledge
from .storage import LocalArtifactStore

ALLOWED_KINDS = {"template", "policy", "handbook", "rule_source"}
ALLOWED_SCOPES = {"private", "team", "tenant"}


def create_knowledge(
    db: Session,
    store: LocalArtifactStore,
    principal: Principal,
    *,
    title: str,
    kind: str,
    category: str,
    tags: list[str],
    scope: str,
    content: str | None = None,
    filename: str | None = None,
    file_data: bytes | None = None,
    trace_id: str,
) -> KnowledgeItem:
    if kind not in ALLOWED_KINDS:
        raise ValueError("不支持的知识类型")
    if scope not in ALLOWED_SCOPES:
        raise ValueError("不支持的可见范围")
    if scope == "team" and principal.team and principal.team not in tags:
        tags = [*tags, principal.team]
    if scope not in {"private", "team"} and not can_publish_knowledge(principal, scope):
        # Tenant publication requires an explicit tenant publishing role.
        if not principal.has_role("admin"):
            raise PermissionError("只有管理员可以把资料直接发布到组织范围")
    original_key: str | None = None
    if file_data is not None and filename:
        parsed = parse_document(filename, file_data)
        markdown, text, filename_saved = parsed.markdown, "\n\n".join(u["text"] for u in parsed.units), filename
        original_key = None
    elif content and content.strip():
        parsed = parse_document("requirement.md", content.encode("utf-8"))
        markdown, text, filename_saved = parsed.markdown, content.strip(), None
    else:
        raise ValueError("请上传文件或填写要求内容")
    item = KnowledgeItem(
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        kind=kind,
        title=title.strip()[:300],
        category=category.strip()[:200] or "未分类",
        tags=list(dict.fromkeys(tags)),
        scope=scope,
        status="draft",
    )
    db.add(item)
    db.flush()
    if original_key:
        # Move the private object into the item's final generated ID namespace.
        final_key = store.private_key(
            principal.tenant_id, "knowledge-originals", item.id, filename_saved or "source"
        )
        store.put_bytes(final_key, file_data or b"")
        original_key = final_key
    version_no = (
        db.scalar(select(func.max(KnowledgeVersion.version)).where(KnowledgeVersion.item_id == item.id))
        or 0
    ) + 1
    version = KnowledgeVersion(
        item_id=item.id,
        version=version_no,
        filename=filename_saved,
        content=text,
        markdown=markdown,
        embedding=embed(f"{title}\n{category}\n{text}"),
        metadata_json={
            "units": parsed.units,
            "format": parsed.format,
            **({"original_key": original_key} if original_key else {}),
        },
        status="draft",
        created_by=principal.user_id,
    )
    db.add(version)
    db.flush()
    add_span(
        db,
        trace_id=trace_id,
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        resource_type="knowledge",
        resource_id=item.id,
        kind="knowledge.ingest",
        name="解析知识资料并创建草稿",
        duration_ms=0,
        attributes={
            "kind": kind,
            "category": category,
            "scope": scope,
            "version_id": version.id,
            "version": version.version,
            "chunks": 1,
            "embedding_dim": len(version.embedding),
            "published": False,
        },
    )
    audit(
        db,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        action="knowledge.draft_created",
        resource_type="knowledge",
        resource_id=item.id,
        attributes={"version_id": version.id, "scope": scope, "trace_id": trace_id},
    )
    return item


def publish_knowledge(
    db: Session,
    principal: Principal,
    item_id: str,
    *,
    trace_id: str,
) -> KnowledgeItem:
    item = require_knowledge(db, principal, item_id)
    if item.owner_id != principal.user_id:
        raise forbidden("只有资料所有者可以发布此版本")
    if not can_publish_knowledge(principal, item.scope):
        raise forbidden("当前角色不能发布到该范围")
    version = db.get(KnowledgeVersion, item.current_version_id) if item.current_version_id else None
    if not version:
        version = db.scalar(
            select(KnowledgeVersion)
            .where(KnowledgeVersion.item_id == item.id)
            .order_by(KnowledgeVersion.version.desc())
        )
    if not version:
        raise ValueError("资料缺少版本")
    if version.status == "published":
        return item
    version.status = "published"
    version.published_by = principal.user_id
    version.published_at = datetime.now(UTC)
    item.current_version_id = version.id
    item.status = "published"
    item.updated_at = datetime.now(UTC)
    add_span(
        db,
        trace_id=trace_id,
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        resource_type="knowledge",
        resource_id=item.id,
        kind="knowledge.publish",
        name="发布知识快照",
        status="ok",
        duration_ms=0,
        attributes={
            "version_id": version.id,
            "version": version.version,
            "scope": item.scope,
            "content_hash": __import__("hashlib").sha256(version.content.encode()).hexdigest(),
            "index_snapshot": version.id,
        },
    )
    audit(
        db,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        action="knowledge.published",
        resource_type="knowledge",
        resource_id=item.id,
        attributes={
            "version_id": version.id,
            "version": version.version,
            "scope": item.scope,
            "trace_id": trace_id,
        },
    )
    return item
