from __future__ import annotations

from typing import TypeVar

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .models import (
    ApprovalTask,
    Document,
    KnowledgeItem,
    Review,
    ReviewAssignment,
    RuleDefinition,
    TraceSpan,
)
from .security import Principal

T = TypeVar("T")


def not_found() -> HTTPException:
    # Resource-specific authorization failures deliberately look like missing resources.
    return HTTPException(status_code=404, detail="资源不存在")


def forbidden(detail: str = "没有执行此操作的权限") -> HTTPException:
    return HTTPException(status_code=403, detail=detail)


def active_assignment(
    db: Session, tenant_id: str, review_id: str, user_id: str, purpose: str | None = None
) -> ReviewAssignment | None:
    query = select(ReviewAssignment).where(
        ReviewAssignment.tenant_id == tenant_id,
        ReviewAssignment.review_id == review_id,
        ReviewAssignment.assignee_id == user_id,
        ReviewAssignment.status == "active",
    )
    if purpose:
        query = query.where(ReviewAssignment.purpose == purpose)
    return db.scalar(query)


def can_view_review(db: Session, principal: Principal, review: Review) -> bool:
    if review.tenant_id != principal.tenant_id:
        return False
    if review.owner_id == principal.user_id:
        return True
    if active_assignment(db, principal.tenant_id, review.id, principal.user_id):
        return True
    approval = db.scalar(
        select(ApprovalTask).where(
            ApprovalTask.tenant_id == principal.tenant_id,
            ApprovalTask.review_id == review.id,
            ApprovalTask.assignee_id == principal.user_id,
            ApprovalTask.status == "pending",
        )
    )
    return approval is not None


def require_review(db: Session, principal: Principal, review_id: str) -> Review:
    review = db.get(Review, review_id)
    if not review or not can_view_review(db, principal, review):
        raise not_found()
    return review


def can_view_document(db: Session, principal: Principal, document: Document) -> bool:
    if document.tenant_id != principal.tenant_id:
        return False
    if document.owner_id == principal.user_id:
        return True
    # Access through a review is checked at the review boundary, not independently here.
    return False


def require_document(db: Session, principal: Principal, document_id: str) -> Document:
    document = db.get(Document, document_id)
    if not document or not can_view_document(db, principal, document):
        raise not_found()
    return document


def can_view_knowledge(principal: Principal, item: KnowledgeItem) -> bool:
    if item.tenant_id != principal.tenant_id:
        return False
    if item.owner_id == principal.user_id:
        return True
    if item.status != "published":
        return False
    if item.scope == "tenant":
        return True
    if item.scope == "team" and principal.team and principal.team == item.category.split("/")[0]:
        return True
    # Team visibility is stored as an explicit metadata tag with the same team slug.
    return item.scope == "team" and principal.team is not None and principal.team in (item.tags or [])


def require_knowledge(db: Session, principal: Principal, item_id: str) -> KnowledgeItem:
    item = db.get(KnowledgeItem, item_id)
    if not item or not can_view_knowledge(principal, item):
        raise not_found()
    return item


def can_view_rule(principal: Principal, rule: RuleDefinition) -> bool:
    if rule.tenant_id != principal.tenant_id:
        return False
    if rule.owner_id == principal.user_id:
        return True
    return rule.status == "published" and rule.scope == "tenant"


def visible_review_query(principal: Principal):
    assigned_ids = select(ReviewAssignment.review_id).where(
        ReviewAssignment.tenant_id == principal.tenant_id,
        ReviewAssignment.assignee_id == principal.user_id,
        ReviewAssignment.status == "active",
    )
    approval_ids = select(ApprovalTask.review_id).where(
        ApprovalTask.tenant_id == principal.tenant_id,
        ApprovalTask.assignee_id == principal.user_id,
        ApprovalTask.status == "pending",
    )
    return select(Review).where(
        Review.tenant_id == principal.tenant_id,
        or_(
            Review.owner_id == principal.user_id,
            Review.id.in_(assigned_ids),
            Review.id.in_(approval_ids),
        ),
    )


def can_view_trace(db: Session, principal: Principal, span: TraceSpan) -> bool:
    if span.tenant_id != principal.tenant_id:
        return False
    if span.owner_id == principal.user_id:
        return True
    if span.review_id:
        review = db.get(Review, span.review_id)
        return bool(review and can_view_review(db, principal, review))
    if span.resource_type == "knowledge":
        item = db.get(KnowledgeItem, span.resource_id)
        return bool(item and can_view_knowledge(principal, item))
    return False
