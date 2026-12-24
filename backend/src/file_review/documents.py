from __future__ import annotations

import time
import uuid

from sqlalchemy.orm import Session

from .config import Settings
from .models import Document
from .observability import add_span, audit, new_trace_id
from .parsing import ParseError, parse_document, sha256_hex
from .security import Principal
from .storage import LocalArtifactStore


def ingest_document(
    db: Session,
    store: LocalArtifactStore,
    settings: Settings,
    principal: Principal,
    *,
    filename: str,
    data: bytes,
    trace_id: str | None = None,
) -> tuple[Document, str]:
    trace_id = trace_id or new_trace_id()
    started = time.perf_counter()
    if len(data) > settings.max_upload_bytes:
        raise ParseError("文件超过允许大小")
    document_id = str(uuid.uuid4())
    original_key = store.private_key(principal.tenant_id, "documents/originals", document_id, filename)
    markdown_key = store.private_key(principal.tenant_id, "documents/markdown", document_id, "content.md")
    store.put_bytes(original_key, data)
    add_span(
        db,
        trace_id=trace_id,
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        resource_type="document",
        resource_id=document_id,
        kind="document.intake",
        name="接收原始文件并写入租户私有存储",
        duration_ms=round((time.perf_counter() - started) * 1000, 3),
        attributes={
            "filename": filename,
            "size_bytes": len(data),
            "sha256": sha256_hex(data),
            "original_key": original_key,
        },
    )
    parse_started = time.perf_counter()
    try:
        parsed = parse_document(filename, data, max_bytes=settings.max_upload_bytes)
    except ParseError as exc:
        add_span(
            db,
            trace_id=trace_id,
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            resource_type="document",
            resource_id=document_id,
            kind="document.parse",
            name="文件格式检查与解析",
            status="error",
            duration_ms=round((time.perf_counter() - parse_started) * 1000, 3),
            error=str(exc),
            attributes={"filename": filename},
        )
        db.commit()
        raise
    store.put_text(markdown_key, parsed.markdown)
    document = Document(
        id=document_id,
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        filename=filename[:512],
        mime_type=parsed.mime_type,
        sha256=sha256_hex(data),
        size_bytes=len(data),
        original_key=original_key,
        markdown_key=markdown_key,
        canonical=parsed.canonical(),
        warnings=parsed.warnings,
    )
    db.add(document)
    add_span(
        db,
        trace_id=trace_id,
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        resource_type="document",
        resource_id=document_id,
        kind="document.parse",
        name="适配文件格式并生成规范文档",
        duration_ms=round((time.perf_counter() - parse_started) * 1000, 3),
        attributes={
            "format": parsed.format,
            "mime_type": parsed.mime_type,
            "units": len(parsed.units),
            "warnings": parsed.warnings,
        },
    )
    add_span(
        db,
        trace_id=trace_id,
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        resource_type="document",
        resource_id=document_id,
        kind="document.markdown",
        name="生成带来源定位的 Markdown",
        duration_ms=0,
        attributes={"markdown_key": markdown_key, "anchors": len(parsed.units)},
    )
    audit(
        db,
        tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        action="document.uploaded",
        resource_type="document",
        resource_id=document_id,
        attributes={"filename": filename, "sha256": document.sha256, "trace_id": trace_id},
    )
    return document, trace_id
