from __future__ import annotations

import asyncio
import copy
import hashlib
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from .analysis import diff_documents, make_suggestion
from .clauses import compare_contract_versions, extract_contract_clauses
from .config import Settings
from .db import Database
from .extraction import (
    DEFAULT_CONTRACT_FIELDS,
    ModelGateway,
    normalize_field,
    render_extracted_markdown,
)
from .models import (
    ApprovalTask,
    Document,
    KnowledgeVersion,
    Membership,
    Review,
    ReviewAssignment,
    RuleDefinition,
    TraceSpan,
)
from .observability import add_span, audit, new_trace_id, timed_span
from .retrieval import search_knowledge
from .rules import SEVERITY_POINTS, evaluate_rule, score_findings
from .security import Principal
from .storage import LocalArtifactStore


class ReviewState(TypedDict, total=False):
    pack: str
    canonical: dict[str, Any]
    template_hits: list[dict[str, Any]]
    policy_hits: list[dict[str, Any]]
    template_metrics: dict[str, Any]
    policy_metrics: dict[str, Any]
    extraction: dict[str, Any]
    extraction_prompt: dict[str, Any]
    template: dict[str, Any] | None
    diff: list[dict[str, Any]]
    rules: list[dict[str, Any]]
    findings: list[dict[str, Any]]
    rule_results: list[dict[str, Any]]
    review_items: list[dict[str, Any]]
    risk: dict[str, Any]
    gate_reasons: list[str]
    requires_legal_review: bool
    manifest: dict[str, Any]
    clauses: list[dict[str, Any]]
    incremental: dict[str, Any]
    scope_types: list[str] | None


@dataclass
class WorkflowContext:
    db: Database
    session: Session
    settings: Settings
    store: LocalArtifactStore
    principal: Principal
    review_id: str
    document: Document
    trace_id: str
    root_span_id: str
    parent_context: dict[str, Any] | None = None


def _clause_evidence(units: list[dict[str, Any]], quote: str) -> list[dict[str, Any]]:
    for unit in units:
        start = unit["text"].find(quote)
        if start >= 0:
            locator = dict(unit.get("locator") or {})
            locator["char_start"] = int(locator.get("char_start", 0)) + start
            locator["char_end"] = locator["char_start"] + len(quote)
            return [{"unit_id": unit["id"], "quote": quote, "locator": locator}]
    return [{"quote": quote}]


def _template_units(version: Any) -> list[dict[str, Any]]:
    units = (version.metadata_json or {}).get("units")
    if isinstance(units, list) and units:
        return units
    return [
        {
            "id": f"t{index}",
            "kind": "paragraph",
            "text": part.strip(),
            "locator": {"unit": index},
        }
        for index, part in enumerate(version.content.split("\n\n"), start=1)
        if part.strip()
    ]


def _reviewer_for(db: Session, tenant_id: str) -> Membership | None:
    return db.scalar(
        select(Membership)
        .where(Membership.tenant_id == tenant_id, Membership.role == "legal_reviewer")
        .order_by(Membership.id)
    )


def _approver_for(db: Session, tenant_id: str) -> Membership | None:
    return db.scalar(
        select(Membership)
        .where(Membership.tenant_id == tenant_id, Membership.role == "approver")
        .order_by(Membership.id)
    )


def _assign_approval_if_needed(db: Session, review: Review) -> None:
    existing = db.scalar(
        select(ApprovalTask).where(
            ApprovalTask.tenant_id == review.tenant_id,
            ApprovalTask.review_id == review.id,
            ApprovalTask.status == "pending",
        )
    )
    if existing:
        return
    approver = _approver_for(db, review.tenant_id)
    if approver:
        db.add(
            ApprovalTask(
                tenant_id=review.tenant_id,
                review_id=review.id,
                assignee_id=approver.user_id,
            )
        )


def _build_graph(ctx: WorkflowContext):
    def route(state: ReviewState) -> dict[str, Any]:
        with timed_span(
            ctx.session,
            trace_id=ctx.trace_id,
            tenant_id=ctx.principal.tenant_id,
            owner_id=ctx.principal.user_id,
            resource_type="review",
            resource_id=ctx.review_id,
            kind="workflow.route",
            name="Review Router 选择领域包",
            review_id=ctx.review_id,
            parent_span_id=ctx.root_span_id,
        ) as span:
            full_text = "\n".join(unit["text"] for unit in state["canonical"]["units"])
            review = ctx.session.get(Review, ctx.review_id)
            requested_pack = review.pack if review else "auto"
            if requested_pack != "auto":
                pack = review.pack
            else:
                pack = "contract" if any(word in full_text[:20_000] for word in ("合同", "协议", "甲方", "乙方")) else "generic"
                if review:
                    review.pack = pack
            trace_span = (
                ctx.session.query(TraceSpan).filter(TraceSpan.span_id == span["span_id"]).one()
            )
            trace_span.attributes = {
                "pack": pack,
                "route_source": "manual" if requested_pack != "auto" else "router",
            }
        return {"pack": pack}

    async def retrieve_templates(state: ReviewState) -> dict[str, Any]:
        return await asyncio.to_thread(_retrieve_templates_thread, ctx, state)

    async def retrieve_policies(state: ReviewState) -> dict[str, Any]:
        return await asyncio.to_thread(_retrieve_policies_thread, ctx, state)

    def extract_and_diff(state: ReviewState) -> dict[str, Any]:
        review = ctx.session.get(Review, ctx.review_id)
        canonical = state["canonical"]
        units = canonical["units"]
        for kind, name, metrics in (
            ("retrieval.template", "检索相似文件模板", state.get("template_metrics", {})),
            (
                "retrieval.policy",
                "检索规范、政策与审核手册",
                state.get("policy_metrics", {}),
            ),
        ):
            add_span(
                ctx.session,
                trace_id=ctx.trace_id,
                tenant_id=ctx.principal.tenant_id,
                owner_id=ctx.principal.user_id,
                resource_type="review",
                resource_id=ctx.review_id,
                review_id=ctx.review_id,
                parent_span_id=ctx.root_span_id,
                kind=kind,
                name=name,
                duration_ms=metrics.get("duration_ms"),
                attributes=metrics.get("attributes", {}),
            )
        with timed_span(
            ctx.session,
            trace_id=ctx.trace_id,
            tenant_id=ctx.principal.tenant_id,
            owner_id=ctx.principal.user_id,
            resource_type="review",
            resource_id=ctx.review_id,
            review_id=ctx.review_id,
            parent_span_id=ctx.root_span_id,
            kind="document.extract",
            name="按字段定义抽取并校验证据",
            attributes={"field_count": len(state.get("manifest", {}).get("fields", []))},
        ):
            gateway = ModelGateway(ctx.settings)
            fields = state.get("manifest", {}).get("fields", [])
            extraction, prompt = gateway.extract_fields(fields, units, pack=state["pack"])
        with timed_span(
            ctx.session,
            trace_id=ctx.trace_id,
            tenant_id=ctx.principal.tenant_id,
            owner_id=ctx.principal.user_id,
            resource_type="review",
            resource_id=ctx.review_id,
            review_id=ctx.review_id,
            parent_span_id=ctx.root_span_id,
            kind="document.clauses",
            name="识别合同条款并归一化领域字段",
            attributes={"pack": state["pack"]},
        ) as span:
            clauses = extract_contract_clauses(units)
            current_types = sorted(
                {clause["clause_type"] for clause in clauses if clause["clause_type"] != "general"}
            )
            if ctx.parent_context:
                parent_clauses = ctx.parent_context.get("clauses") or extract_contract_clauses(
                    ctx.parent_context.get("canonical", {}).get("units", [])
                )
                incremental = compare_contract_versions(parent_clauses, clauses)
                scope_types: list[str] | None = incremental["reviewed_clause_types"]
            else:
                incremental = {
                    "enabled": False,
                    "changed_clause_types": [],
                    "text_changed_clause_types": [],
                    "reviewed_clause_types": current_types,
                    "unchanged_clause_types": [],
                    "changes": [],
                }
                scope_types = None
            trace_span = (
                ctx.session.query(TraceSpan).filter(TraceSpan.span_id == span["span_id"]).one()
            )
            trace_span.attributes = {
                "clause_count": len(clauses),
                "clause_types": current_types,
                "incremental": incremental["enabled"],
                "reviewed_clause_types": incremental["reviewed_clause_types"],
            }
        template_hit = (state.get("template_hits") or [None])[0]
        template: dict[str, Any] | None = None
        diffs: list[dict[str, Any]] = []
        if template_hit and float(template_hit.get("score", 0)) >= 0.02:
            template = {
                key: template_hit[key]
                for key in ("item_id", "version_id", "title", "category", "score", "content_hash", "version")
            }
            units_t = template_hit.get("units")
            if not units_t:
                # Retrieval output intentionally carries a compact copy for deterministic readers.
                units_t = [
                    {"id": f"t{i}", "kind": "paragraph", "text": p, "locator": {"unit": i}}
                    for i, p in enumerate(template_hit["content"].split("\n\n"), start=1)
                    if p.strip()
                ]
            with timed_span(
                ctx.session,
                trace_id=ctx.trace_id,
                tenant_id=ctx.principal.tenant_id,
                owner_id=ctx.principal.user_id,
                resource_type="review",
                resource_id=ctx.review_id,
                review_id=ctx.review_id,
                parent_span_id=ctx.root_span_id,
                kind="analysis.diff",
                name="逐条对齐模板并生成 Diff",
                attributes={"template_version_id": template["version_id"]},
            ):
                diffs = diff_documents(units, units_t)
        manifest = dict(state.get("manifest", {}))
        manifest.update(
            {
                "pack": state["pack"],
                "template": template,
                "policy_hits": [
                    {
                        "item_id": hit["item_id"],
                        "version_id": hit["version_id"],
                        "version": hit["version"],
                        "title": hit["title"],
                        "score": hit["score"],
                        "content_hash": hit["content_hash"],
                    }
                    for hit in state.get("policy_hits", [])
                ],
            }
        )
        if review:
            review.manifest = manifest
        return {
            "extraction": extraction,
            "extraction_prompt": prompt,
            "template": template,
            "diff": diffs,
            "manifest": manifest,
            "clauses": clauses,
            "incremental": incremental,
            "scope_types": scope_types,
        }

    def evaluate_rules(state: ReviewState) -> dict[str, Any]:
        units = state["canonical"]["units"]
        full_text = "\n".join(unit["text"] for unit in units)
        clauses = state.get("clauses", [])
        incremental = state.get("incremental", {})
        is_incremental = bool(incremental.get("enabled"))
        raw_scope = state.get("scope_types")
        scope_types = set(raw_scope) if raw_scope is not None else None
        scoped_clauses = (
            [
                clause
                for clause in clauses
                if scope_types is not None and clause.get("clause_type") in scope_types
            ]
            if is_incremental
            else clauses
        )
        rule_text = "\n\n".join(clause["text"] for clause in scoped_clauses)
        field_values = {
            f"extracted.{field['key']}": field.get("normalized_value")
            for field in state["extraction"].get("fields", [])
            if field.get("normalized_value") is not None
        }
        rules = list(
            ctx.session.scalars(
                select(RuleDefinition)
                .where(
                    RuleDefinition.tenant_id == ctx.principal.tenant_id,
                    RuleDefinition.status == "published",
                    RuleDefinition.scope == "tenant",
                )
                .order_by(RuleDefinition.created_at)
            )
        )
        results: list[dict[str, Any]] = []
        findings: list[dict[str, Any]] = []
        review_items: list[dict[str, Any]] = []
        with timed_span(
            ctx.session,
            trace_id=ctx.trace_id,
            tenant_id=ctx.principal.tenant_id,
            owner_id=ctx.principal.user_id,
            resource_type="review",
            resource_id=ctx.review_id,
            review_id=ctx.review_id,
            parent_span_id=ctx.root_span_id,
            kind="decision.rules",
            name="执行确定性规则和模型辅助标准",
            attributes={"rule_count": len(rules)},
        ):
            for rule in rules:
                rule_data = {
                    "id": rule.id,
                    "version": rule.version,
                    "name": rule.name,
                    "category": rule.category,
                    "kind": rule.kind,
                    "compiled": rule.compiled,
                    "severity": rule.severity,
                    "points": rule.points,
                    "gate_required": rule.gate_required,
                }
                op = rule.compiled.get("op")
                if is_incremental and op in {
                    "required_all",
                    "numeric_limit",
                    "template_clause_present",
                }:
                    outcome = {
                        "status": "not_applicable",
                        "evidence": [],
                        "explanation": "全局完整性规则已在初始版本执行，本次不重复检查。",
                    }
                else:
                    outcome = evaluate_rule(
                        rule_data,
                        text=rule_text if is_incremental else full_text,
                        fields=field_values,
                        diff=state.get("diff", []),
                        clauses=clauses,
                        scope_types=scope_types if is_incremental else None,
                    )
                results.append(
                    {
                        "rule_id": rule.id,
                        "rule_version": rule.version,
                        "rule_code": rule.compiled.get("code"),
                        "name": rule.name,
                        "category": rule.category,
                        "kind": rule.kind,
                        "severity": rule.severity,
                        "gate_required": rule.gate_required,
                        **outcome,
                    }
                )
                if rule.kind == "deterministic" and outcome["status"] == "hit":
                    evidence = []
                    for item in outcome["evidence"]:
                        quote = item.get("quote", "")
                        matched = _clause_evidence(units, quote)
                        for entry in matched:
                            evidence.append(
                                {
                                    **entry,
                                    **{
                                        key: item[key]
                                        for key in ("locator", "clause_type", "fact_value")
                                        if key in item
                                    },
                                    "missing": bool(item.get("missing")),
                                }
                            )
                    findings.append(
                        {
                            "id": uuid.uuid4().hex,
                            "dedup_key": f"{rule.id}:{rule.compiled.get('op')}",
                            "source": "rule",
                            "rule_id": rule.id,
                            "rule_code": rule.compiled.get("code"),
                            "rule_version": rule.version,
                            "rule_name": rule.name,
                            "category": rule.category,
                            "severity": rule.severity,
                            "points": rule.points
                            or SEVERITY_POINTS.get(rule.severity, 25),
                            "status": "active",
                            "gate_required": rule.gate_required,
                            "explanation": outcome["explanation"],
                            "evidence": evidence,
                            "basis": _basis(state.get("policy_hits", [])),
                            "recommendation_hint": rule.compiled.get("recommendation"),
                            "suggestion_kind": {
                                "forbidden_any": "remove_forbidden",
                                "required_all": "required_clause",
                                "template_clause_present": "restore_template",
                                "clause_missing": "required_clause",
                            }.get(op, "default"),
                        }
                    )
                elif rule.kind == "criterion" and outcome["status"] == "candidate":
                    review_items.append({**results[-1], "status": "needs_confirmation"})
                elif outcome["status"] == "unknown":
                    review_items.append({**results[-1], "status": "unknown"})
            missing = [row for row in state.get("diff", []) if row["status"] == "missing"]
            if missing and not is_incremental:
                findings.append(
                    {
                        "id": uuid.uuid4().hex,
                        "dedup_key": "template:missing",
                        "source": "template",
                        "rule_id": "template-deviation",
                        "rule_version": 1,
                        "rule_name": "模板缺失条款",
                        "category": "template",
                        "severity": "medium",
                        "points": 25,
                        "status": "active",
                        "gate_required": False,
                        "explanation": f"与匹配模板相比，发现 {len(missing)} 条缺失内容。",
                        "evidence": [
                            {
                                "quote": row["template_text"],
                                "locator": row.get("template_locator"),
                                "missing": True,
                            }
                            for row in missing[:10]
                        ],
                        "basis": _basis(state.get("template_hits", [])[:1], template=True),
                        "suggestion_kind": "restore_template",
                    }
                )
        return {
            "rules": [
                {
                    "id": rule.id,
                    "version": rule.version,
                    "name": rule.name,
                    "category": rule.category,
                    "kind": rule.kind,
                }
                for rule in rules
            ],
            "rule_results": results,
            "findings": findings,
            "review_items": review_items,
        }

    def calculate_risk(state: ReviewState) -> dict[str, Any]:
        scored = score_findings(state.get("findings", []))
        gate_reasons: list[str] = []
        if scored["level"] in {"high", "critical"}:
            gate_reasons.append(f"风险等级为 {scored['level']}（{scored['score']} 分）")
        for finding in state.get("findings", []):
            if finding.get("status") == "active" and finding.get("gate_required"):
                gate_reasons.append(f"规则要求人工复核：{finding['rule_name']}")
        for result in state.get("rule_results", []):
            if result.get("gate_required") and result.get("status") == "unknown":
                gate_reasons.append(f"阻断性规则无法判断：{result['name']}")
        requires = bool(gate_reasons)
        add_span(
            ctx.session,
            trace_id=ctx.trace_id,
            tenant_id=ctx.principal.tenant_id,
            owner_id=ctx.principal.user_id,
            resource_type="review",
            resource_id=ctx.review_id,
            review_id=ctx.review_id,
            parent_span_id=ctx.root_span_id,
            kind="decision.risk",
            name="风险计分与人工分流",
            duration_ms=0,
            attributes={**scored, "gate_reasons": gate_reasons, "requires_legal_review": requires},
        )
        return {
            "risk": scored,
            "gate_reasons": gate_reasons,
            "requires_legal_review": requires,
        }

    def recommend(state: ReviewState) -> dict[str, Any]:
        findings = []
        for finding in state.get("findings", []):
            item = dict(finding)
            if item.get("status") == "active":
                item["suggestion"] = make_suggestion(item, state.get("diff", []))
            findings.append(item)
        return {"findings": findings}

    def finalize(state: ReviewState) -> dict[str, Any]:
        review = ctx.session.get(Review, ctx.review_id)
        if not review:
            return {}
        status = "legal_review" if state["requires_legal_review"] else "approval_pending"
        review.status = status
        review.score = state["risk"]["score"]
        review.risk_level = state["risk"]["level"]
        review.requires_legal_review = state["requires_legal_review"]
        review.updated_at = datetime.now(UTC)
        extraction = state["extraction"]
        result = {
            "pack": state["pack"],
            "summary": {
                "score": review.score,
                "risk_level": review.risk_level,
                "requires_legal_review": review.requires_legal_review,
                "gate_reasons": state["gate_reasons"],
                "finding_count": len(state.get("findings", [])),
            },
            "extraction": extraction,
            "extraction_prompt": state["extraction_prompt"],
            "clauses": state.get("clauses", []),
            "incremental": state.get(
                "incremental",
                {
                    "enabled": False,
                    "changed_clause_types": [],
                    "reviewed_clause_types": [],
                    "text_changed_clause_types": [],
                    "unchanged_clause_types": [],
                    "changes": [],
                },
            ),
            "reviewed_clause_types": state.get("incremental", {}).get(
                "reviewed_clause_types", []
            ),
            "markdown": render_extracted_markdown(
                extraction, ctx.store.get_text(ctx.document.markdown_key)
            ),
            "template": state.get("template"),
            "diff": state.get("diff", []),
            "policy_hits": state.get("policy_hits", []),
            "rule_results": state.get("rule_results", []),
            "review_items": state.get("review_items", []),
            "findings": state.get("findings", []),
            "risk": state["risk"],
            "gate_reasons": state["gate_reasons"],
            "resolutions": {},
            "trace_id": ctx.trace_id,
            "manifest": state.get("manifest", {}),
        }
        review.result = result
        if not review.original_result:
            review.original_result = copy.deepcopy(result)
        if review.requires_legal_review:
            existing = ctx.session.scalar(
                select(ReviewAssignment).where(
                    ReviewAssignment.review_id == review.id,
                    ReviewAssignment.status == "active",
                )
            )
            reviewer = _reviewer_for(ctx.session, review.tenant_id)
            if reviewer and not existing:
                ctx.session.add(
                    ReviewAssignment(
                        tenant_id=review.tenant_id,
                        review_id=review.id,
                        assignee_id=reviewer.user_id,
                        purpose="legal_review",
                        granted_by=review.owner_id,
                    )
                )
        else:
            _assign_approval_if_needed(ctx.session, review)
        audit(
            ctx.session,
            tenant_id=review.tenant_id,
            actor_id=ctx.principal.user_id,
            action="review.completed",
            resource_type="review",
            resource_id=review.id,
            attributes={
                "status": status,
                "score": review.score,
                "risk_level": review.risk_level,
                "trace_id": ctx.trace_id,
            },
        )
        return {}

    graph = StateGraph(ReviewState)
    graph.add_node("route", route)
    graph.add_node("retrieve_templates", retrieve_templates)
    graph.add_node("retrieve_policies", retrieve_policies)
    graph.add_node("extract_and_diff", extract_and_diff)
    graph.add_node("evaluate_rules", evaluate_rules)
    graph.add_node("calculate_risk", calculate_risk)
    graph.add_node("recommend", recommend)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "route")
    graph.add_edge("route", "retrieve_templates")
    graph.add_edge("route", "retrieve_policies")
    graph.add_edge(["retrieve_templates", "retrieve_policies"], "extract_and_diff")
    graph.add_edge("extract_and_diff", "evaluate_rules")
    graph.add_edge("evaluate_rules", "calculate_risk")
    graph.add_edge("calculate_risk", "recommend")
    graph.add_edge("recommend", "finalize")
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=InMemorySaver())


def _basis(hits: list[dict[str, Any]], *, template: bool = False) -> list[dict[str, Any]]:
    basis = []
    for hit in hits[:3]:
        basis.append(
            {
                "item_id": hit["item_id"],
                "version_id": hit["version_id"],
                "version": hit["version"],
                "title": hit["title"],
                "score": hit["score"],
                "content_hash": hit["content_hash"],
                "kind": "template" if template else hit.get("kind", "policy"),
            }
        )
    return basis


def _query_for(state: ReviewState) -> str:
    units = state["canonical"]["units"]
    title = units[0]["text"].splitlines()[0][:160] if units else ""
    body = "\n".join(unit["text"] for unit in units)[:6000]
    return f"{title}\n{body}"


def _retrieve_templates_thread(ctx: WorkflowContext, state: ReviewState) -> dict[str, Any]:
    started = time.perf_counter()
    query = _query_for(state)
    with ctx.db.session_factory() as db:
        hits = search_knowledge(
            db,
            ctx.principal,
            kinds=("template",),
            query=query,
            limit=3,
        )
        for hit in hits:
            version = db.get(KnowledgeVersion, hit["version_id"])
            hit["units"] = _template_units(version) if version else []
            hit["content"] = version.content if version else hit["content"]
            hit["markdown"] = version.markdown if version else hit["markdown"]
    metrics = {
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
        "attributes": {
                "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
                "query_chars": len(query),
                "hits": [
                    {
                        "item_id": hit["item_id"],
                        "version_id": hit["version_id"],
                        "score": hit["score"],
                    }
                    for hit in hits
                ],
            },
    }
    return {"template_hits": hits, "template_metrics": metrics}


def _retrieve_policies_thread(ctx: WorkflowContext, state: ReviewState) -> dict[str, Any]:
    started = time.perf_counter()
    query = _query_for(state)
    with ctx.db.session_factory() as db:
        hits = search_knowledge(
            db,
            ctx.principal,
            kinds=("policy", "handbook", "rule_source"),
            query=query,
            limit=5,
        )
    metrics = {
        "duration_ms": round((time.perf_counter() - started) * 1000, 3),
        "attributes": {
                "query_sha256": hashlib.sha256(query.encode("utf-8")).hexdigest(),
                "query_chars": len(query),
                "hits": [
                    {
                        "item_id": hit["item_id"],
                        "version_id": hit["version_id"],
                        "score": hit["score"],
                        "title": hit["title"],
                    }
                    for hit in hits
                ],
            },
    }
    return {"policy_hits": hits, "policy_metrics": metrics}


def run_review(
    db: Database,
    session: Session,
    settings: Settings,
    store: LocalArtifactStore,
    principal: Principal,
    *,
    document: Document,
    title: str,
    pack: str,
    fields: list[dict[str, Any]],
    profile_id: str | None = None,
    trace_id: str | None = None,
    parent_context: dict[str, Any] | None = None,
) -> Review:
    normalized_fields = [
        normalize_field(field, index) for index, field in enumerate(fields or [])
    ]
    if pack in {"contract", "auto"} and not normalized_fields:
        normalized_fields = [normalize_field(field, i) for i, field in enumerate(DEFAULT_CONTRACT_FIELDS)]
    trace_id = trace_id or new_trace_id()
    root_span_id = uuid.uuid4().hex[:16]
    review = Review(
        tenant_id=principal.tenant_id,
        owner_id=principal.user_id,
        document_id=document.id,
        title=title or document.filename,
        pack=pack,
        status="running",
        manifest={
            "profile_id": profile_id,
            "fields": normalized_fields,
            "pack": pack,
            "rules_version": "tenant-published",
            "scoring_policy": "default-v1",
            "model": settings.model_name if settings.model_base_url else "heuristic-local",
            "review_mode": "incremental" if parent_context else "full",
            "parent_review_id": parent_context.get("review_id") if parent_context else None,
            "parent_document_id": parent_context.get("document_id") if parent_context else None,
        },
    )
    session.add(review)
    session.flush()
    root = add_span(
        session,
        trace_id=trace_id,
        owner_id=principal.user_id,
        tenant_id=principal.tenant_id,
        resource_type="review",
        resource_id=review.id,
        review_id=review.id,
        kind="workflow.root",
        name="文件智能审查",
        span_id=root_span_id,
        attributes={
            "document_id": document.id,
            "pack": pack,
            "review_mode": "incremental" if parent_context else "full",
        },
    )
    session.commit()
    started = time.perf_counter()
    ctx = WorkflowContext(
        db=db,
        session=session,
        settings=settings,
        store=store,
        principal=principal,
        review_id=review.id,
        document=document,
        trace_id=trace_id,
        root_span_id=root_span_id,
        parent_context=parent_context,
    )
    graph = _build_graph(ctx)
    try:
        final_state: ReviewState = asyncio.run(
            graph.ainvoke(
                {"canonical": document.canonical, "manifest": review.manifest},
                config={"configurable": {"thread_id": review.id}},
            )
        )
        session.expire_all()
        review = session.get(Review, review.id)
        if review and "risk" in final_state:
            # finalize writes the complete result; store summary for API consumers.
            review.result = review.result or {}
        if review:
            root = session.get_one(TraceSpan, root.id)
            root.ended_at = datetime.now(UTC)
            root.duration_ms = round((time.perf_counter() - started) * 1000, 3)
            root.attributes = {
                **(root.attributes or {}),
                "status": review.status,
                "score": review.score,
                "risk_level": review.risk_level,
            }
        session.commit()
        return review
    except Exception as exc:
        session.rollback()
        review = session.get(Review, review.id)
        if review:
            review.status = "failed"
            review.updated_at = datetime.now(UTC)
        root = session.get_one(TraceSpan, root.id)
        root.status = "error"
        root.error = f"{type(exc).__name__}: {exc}"
        root.ended_at = datetime.now(UTC)
        root.duration_ms = round((time.perf_counter() - started) * 1000, 3)
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="review.failed",
            resource_type="review",
            resource_id=review.id,
            attributes={"error": root.error, "trace_id": trace_id},
        )
        session.commit()
        raise
