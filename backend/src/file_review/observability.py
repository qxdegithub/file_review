from __future__ import annotations

import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Iterator

from sqlalchemy.orm import Session

from .models import AuditEvent, TraceSpan


def new_trace_id() -> str:
    return uuid.uuid4().hex


def new_span_id() -> str:
    return uuid.uuid4().hex[:16]


def add_span(
    db: Session,
    *,
    trace_id: str,
    tenant_id: str,
    owner_id: str,
    resource_type: str,
    resource_id: str,
    kind: str,
    name: str,
    review_id: str | None = None,
    parent_span_id: str | None = None,
    causation_id: str | None = None,
    status: str = "ok",
    attributes: dict[str, Any] | None = None,
    duration_ms: float | None = None,
    error: str | None = None,
    span_id: str | None = None,
) -> TraceSpan:
    now = datetime.now(UTC)
    span = TraceSpan(
        trace_id=trace_id,
        span_id=span_id or new_span_id(),
        parent_span_id=parent_span_id,
        causation_id=causation_id,
        tenant_id=tenant_id,
        owner_id=owner_id,
        resource_type=resource_type,
        resource_id=resource_id,
        review_id=review_id,
        kind=kind,
        name=name,
        status=status,
        started_at=now,
        ended_at=now if duration_ms is not None else None,
        duration_ms=duration_ms,
        attributes=attributes or {},
        error=error,
    )
    db.add(span)
    return span


@contextmanager
def timed_span(
    db: Session,
    *,
    trace_id: str,
    tenant_id: str,
    owner_id: str,
    resource_type: str,
    resource_id: str,
    kind: str,
    name: str,
    review_id: str | None = None,
    parent_span_id: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> Iterator[dict[str, Any]]:
    started = time.perf_counter()
    span = add_span(
        db,
        trace_id=trace_id,
        tenant_id=tenant_id,
        owner_id=owner_id,
        resource_type=resource_type,
        resource_id=resource_id,
        kind=kind,
        name=name,
        review_id=review_id,
        parent_span_id=parent_span_id,
        attributes=attributes,
    )
    context: dict[str, Any] = {"span_id": span.span_id}
    try:
        yield context
    except Exception as exc:
        span.status = "error"
        span.error = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        span.duration_ms = round((time.perf_counter() - started) * 1000, 3)
        span.ended_at = datetime.now(UTC)


def audit(
    db: Session,
    *,
    tenant_id: str,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    reason: str | None = None,
    attributes: dict[str, Any] | None = None,
) -> None:
    db.add(
        AuditEvent(
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            reason=reason,
            attributes=attributes or {},
        )
    )
