from __future__ import annotations

import copy
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .access import forbidden, require_review
from .models import ApprovalTask, Review, ReviewAssignment, TraceSpan
from .observability import audit, new_span_id
from .rules import score_findings
from .security import Principal
from .workflow import _assign_approval_if_needed


def _trace_span(
    db: Session,
    review: Review,
    *,
    actor: Principal,
    kind: str,
    name: str,
    attributes: dict,
) -> None:
    trace_id = (review.result or {}).get("trace_id") or "human-" + review.id
    root = db.scalar(
        select(TraceSpan).where(
            TraceSpan.trace_id == trace_id, TraceSpan.kind == "workflow.root"
        )
    )
    db.add(
        TraceSpan(
            trace_id=trace_id,
            span_id=new_span_id(),
            parent_span_id=root.span_id if root else None,
            causation_id=None,
            tenant_id=review.tenant_id,
            owner_id=review.owner_id,
            resource_type="review",
            resource_id=review.id,
            review_id=review.id,
            kind=kind,
            name=name,
            status="ok",
            started_at=datetime.now(UTC),
            ended_at=datetime.now(UTC),
            duration_ms=0,
            attributes=attributes,
        )
    )
    audit(
        db,
        tenant_id=review.tenant_id,
        actor_id=actor.user_id,
        action=kind,
        resource_type="review",
        resource_id=review.id,
        reason=attributes.get("reason"),
        attributes={**attributes, "trace_id": trace_id},
    )


def _require_legal_assignment(db: Session, principal: Principal, review_id: str) -> Review:
    review = require_review(db, principal, review_id)
    if review.owner_id == principal.user_id:
        raise forbidden("上传者不能审核自己的文件")
    assignment = db.scalar(
        select(ReviewAssignment).where(
            ReviewAssignment.tenant_id == principal.tenant_id,
            ReviewAssignment.review_id == review.id,
            ReviewAssignment.assignee_id == principal.user_id,
            ReviewAssignment.purpose == "legal_review",
            ReviewAssignment.status == "active",
        )
    )
    if not assignment:
        raise forbidden("当前用户没有该任务的有效法务复核授权")
    return review


def resolve_finding(
    db: Session,
    principal: Principal,
    review_id: str,
    finding_id: str,
    *,
    resolution: str,
    reason: str,
) -> Review:
    if resolution not in {"accepted", "false_positive"}:
        raise ValueError("resolution 必须是 accepted 或 false_positive")
    if not reason.strip():
        raise ValueError("确认或误报操作必须填写理由")
    review = _require_legal_assignment(db, principal, review_id)
    if review.status != "legal_review":
        raise ValueError("当前审查不在法务复核状态")
    result = copy.deepcopy(review.result or {})
    finding = next(
        (item for item in result.get("findings", []) if item.get("id") == finding_id), None
    )
    if not finding:
        raise ValueError("风险发现不存在")
    if finding.get("status") != "active" or finding_id in result.get("resolutions", {}):
        raise ValueError("该发现已处理")
    finding["status"] = "active" if resolution == "accepted" else "false_positive"
    result.setdefault("resolutions", {})[finding_id] = {
        "resolution": resolution,
        "reason": reason.strip(),
        "reviewer_id": principal.user_id,
        "resolved_at": datetime.now(UTC).isoformat(),
    }
    scored = score_findings(result.get("findings", []))
    active_findings = [item for item in result.get("findings", []) if item.get("status") == "active"]
    gates = []
    if scored["level"] in {"high", "critical"}:
        gates.append(f"风险等级为 {scored['level']}（{scored['score']} 分）")
    gates.extend(
        f"规则要求人工复核：{item['rule_name']}"
        for item in active_findings
        if item.get("gate_required")
    )
    gates.extend(
        f"阻断性规则无法判断：{item['name']}"
        for item in result.get("rule_results", [])
        if item.get("gate_required") and item.get("status") == "unknown"
    )
    result["risk"] = scored
    result["gate_reasons"] = gates
    result["summary"] = {
        **result.get("summary", {}),
        "score": scored["score"],
        "risk_level": scored["level"],
        "requires_legal_review": bool(gates),
        "gate_reasons": gates,
        "finding_count": len(active_findings),
    }
    review.result = result
    review.score = scored["score"]
    review.risk_level = scored["level"]
    review.requires_legal_review = bool(gates)
    review.updated_at = datetime.now(UTC)
    _trace_span(
        db,
        review,
        actor=principal,
        kind="human.finding_resolved",
        name="人工确认风险发现",
        attributes={
            "finding_id": finding_id,
            "resolution": resolution,
            "reason": reason.strip(),
            "score_after": scored["score"],
            "risk_level_after": scored["level"],
        },
    )
    return review


def legal_decision(
    db: Session,
    principal: Principal,
    review_id: str,
    *,
    action: str,
    reason: str,
) -> Review:
    allowed = {"approve", "return", "reject"}
    if action not in allowed:
        raise ValueError("action 必须是 approve、return 或 reject")
    review = _require_legal_assignment(db, principal, review_id)
    if review.status != "legal_review":
        raise ValueError("当前审查不在法务复核状态")
    reason = reason.strip()
    if action in {"return", "reject"} and not reason:
        raise ValueError("退回或拒绝必须填写理由")
    high_or_risk = (review.score or 0) >= 50 or review.requires_legal_review
    if action == "approve" and high_or_risk and not reason:
        raise ValueError("存在剩余风险时批准必须填写接受理由")
    if action == "approve":
        review.status = "approval_pending"
        result = copy.deepcopy(review.result or {})
        result.setdefault("legal_review", {}).update(
            {
                "decision": "approved_with_risk",
                "reason": reason or "确认风险已处理并批准",
                "reviewer_id": principal.user_id,
                "decided_at": datetime.now(UTC).isoformat(),
                "score_at_decision": review.score,
                "risk_level_at_decision": review.risk_level,
            }
        )
        review.result = result
        _assign_approval_if_needed(db, review)
    elif action == "return":
        review.status = "returned"
        _record_legal_result(review, "returned", reason, principal)
    else:
        review.status = "rejected"
        _record_legal_result(review, "rejected", reason, principal)
    assignments = db.scalars(
        select(ReviewAssignment).where(
            ReviewAssignment.review_id == review.id, ReviewAssignment.status == "active"
        )
    )
    for assignment in assignments:
        assignment.status = "completed"
    review.updated_at = datetime.now(UTC)
    _trace_span(
        db,
        review,
        actor=principal,
        kind="human.legal_decision",
        name="法务复核决定",
        attributes={
            "action": action,
            "reason": reason,
            "status_after": review.status,
            "score_preserved": review.score,
        },
    )
    return review


def _record_legal_result(review: Review, decision: str, reason: str, principal: Principal) -> None:
    result = copy.deepcopy(review.result or {})
    result.setdefault("legal_review", {}).update(
        {
            "decision": decision,
            "reason": reason,
            "reviewer_id": principal.user_id,
            "decided_at": datetime.now(UTC).isoformat(),
            "score_at_decision": review.score,
            "risk_level_at_decision": review.risk_level,
        }
    )
    review.result = result


def approval_decision(
    db: Session,
    principal: Principal,
    task_id: str,
    *,
    decision: str,
    reason: str,
) -> ApprovalTask:
    if decision not in {"approved", "rejected", "changes_requested"}:
        raise ValueError("不支持的审批决定")
    if decision != "approved" and not reason.strip():
        raise ValueError("拒绝或要求修改必须填写理由")
    task = db.get(ApprovalTask, task_id)
    if (
        not task
        or task.tenant_id != principal.tenant_id
        or task.assignee_id != principal.user_id
        or task.status != "pending"
    ):
        raise forbidden("审批任务不存在或当前用户不是有效审批人")
    review = db.get(Review, task.review_id)
    if not review or review.status != "approval_pending":
        raise ValueError("审查状态不允许审批")
    task.decision = decision
    task.reason = reason.strip() or None
    task.status = "completed"
    task.decided_at = datetime.now(UTC)
    review.status = {
        "approved": "approved",
        "rejected": "rejected",
        "changes_requested": "changes_requested",
    }[decision]
    review.updated_at = datetime.now(UTC)
    result = copy.deepcopy(review.result or {})
    result["approval"] = {
        "decision": decision,
        "reason": task.reason,
        "approver_id": principal.user_id,
        "decided_at": task.decided_at.isoformat(),
    }
    review.result = result
    _trace_span(
        db,
        review,
        actor=principal,
        kind="approval.decision",
        name="审批决定",
        attributes={
            "approval_task_id": task.id,
            "decision": decision,
            "reason": task.reason,
            "status_after": review.status,
        },
    )
    return task
