from __future__ import annotations

import json
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .access import (
    can_view_knowledge,
    can_view_rule,
    can_view_trace,
    forbidden,
    not_found,
    require_review,
    visible_review_query,
)
from .config import Settings
from .db import Database
from .documents import ingest_document
from .evaluation import EVALUATION_CASES, run_rule_evaluation
from .human import approval_decision, legal_decision, resolve_finding
from .knowledge import create_knowledge, publish_knowledge
from .models import (
    ApprovalTask,
    BadCase,
    Document,
    ExtractionProfile,
    KnowledgeItem,
    KnowledgeVersion,
    Review,
    ReviewAssignment,
    RuleDefinition,
    TraceSpan,
)
from .observability import audit, new_trace_id
from .parsing import ParseError
from .rules import SEVERITY_POINTS, compile_requirement
from .security import Principal, authenticate, decode_token, issue_token
from .seed import DEMO_PASSWORD, DEMO_USERS, seed_builtin_rule_catalog, seed_demo
from .storage import LocalArtifactStore
from .workflow import run_review

bearer = HTTPBearer(auto_error=False)


class LoginBody(BaseModel):
    email: str
    password: str


class FieldDefinition(BaseModel):
    key: str | None = None
    name: str
    type: str = "string"
    required: bool = False
    description: str = ""
    instruction: str = ""


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    fields: list[FieldDefinition]


class RuleDraftBody(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    requirement: str = Field(min_length=2)
    category: str = "general"
    severity: str = "medium"
    gate_required: bool = False


class ResolutionBody(BaseModel):
    resolution: str
    reason: str = ""


class DecisionBody(BaseModel):
    action: str
    reason: str = ""


class ApprovalBody(BaseModel):
    decision: str
    reason: str = ""


class BadCaseCreateBody(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    category: str = Field(default="general", max_length=100)
    description: str = Field(min_length=2)
    source_review_id: str | None = None


class BadCaseUpdateBody(BaseModel):
    status: str
    resolution: str = ""


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _db(request: Request):
    session = request.app.state.db.session_factory()
    try:
        yield session
    finally:
        session.close()


def _store(request: Request) -> LocalArtifactStore:
    return request.app.state.store


def _principal(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Principal:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="未登录")
    try:
        return decode_token(credentials.credentials, _settings(request))
    except Exception as exc:
        raise HTTPException(status_code=401, detail="登录状态无效或已过期") from exc


def _profile_out(profile: ExtractionProfile) -> dict[str, Any]:
    return {
        "id": profile.id,
        "name": profile.name,
        "fields": profile.fields,
        "version": profile.version,
        "created_at": profile.created_at,
    }


def _review_summary(review: Review) -> dict[str, Any]:
    summary = (review.result or {}).get("summary", {})
    return {
        "id": review.id,
        "title": review.title,
        "pack": review.pack,
        "status": review.status,
        "score": review.score,
        "risk_level": review.risk_level,
        "requires_legal_review": review.requires_legal_review,
        "summary": summary,
        "document_id": review.document_id,
        "owner_id": review.owner_id,
        "trace_id": (review.result or {}).get("trace_id"),
        "incremental": (review.result or {}).get("incremental", {"enabled": False}),
        "reviewed_clause_types": (review.result or {}).get("reviewed_clause_types", []),
        "created_at": review.created_at,
        "updated_at": review.updated_at,
    }


def _review_detail(review: Review) -> dict[str, Any]:
    return {
        **_review_summary(review),
        "result": review.result,
        "original_result": review.original_result,
        "manifest": review.manifest,
    }


def _knowledge_out(item: KnowledgeItem, version: KnowledgeVersion | None) -> dict[str, Any]:
    return {
        "id": item.id,
        "title": item.title,
        "kind": item.kind,
        "category": item.category,
        "tags": item.tags,
        "scope": item.scope,
        "status": item.status,
        "owner_id": item.owner_id,
        "current_version_id": item.current_version_id,
        "version": version.version if version else None,
        "filename": version.filename if version else None,
        "content": version.content if version else None,
        "markdown": version.markdown if version else None,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def _rule_out(rule: RuleDefinition) -> dict[str, Any]:
    return {
        "id": rule.id,
        "name": rule.name,
        "category": rule.category,
        "requirement": rule.requirement,
        "compiled": rule.compiled,
        "kind": rule.kind,
        "severity": rule.severity,
        "points": rule.points,
        "gate_required": rule.gate_required,
        "scope": rule.scope,
        "status": rule.status,
        "version": rule.version,
        "owner_id": rule.owner_id,
        "created_at": rule.created_at,
        "published_at": rule.published_at,
    }


def _span_out(span: TraceSpan) -> dict[str, Any]:
    return {
        "id": span.id,
        "trace_id": span.trace_id,
        "span_id": span.span_id,
        "parent_span_id": span.parent_span_id,
        "resource_type": span.resource_type,
        "resource_id": span.resource_id,
        "review_id": span.review_id,
        "kind": span.kind,
        "name": span.name,
        "status": span.status,
        "started_at": span.started_at,
        "ended_at": span.ended_at,
        "duration_ms": span.duration_ms,
        "attributes": span.attributes,
        "error": span.error,
    }


def _bad_case_out(item: BadCase) -> dict[str, Any]:
    return {
        "id": item.id,
        "title": item.title,
        "category": item.category,
        "description": item.description,
        "status": item.status,
        "source_review_id": item.source_review_id,
        "resolution": item.resolution,
        "created_at": item.created_at,
        "updated_at": item.updated_at,
    }


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    db = Database(settings.database_url)
    store = LocalArtifactStore(settings.storage_dir)
    db.create_all()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        seed_demo(db, store, settings)
        seed_builtin_rule_catalog(db)
        yield

    app = FastAPI(
        title="File Review Platform API",
        version="0.1.0",
        description="可追溯、多租户用户隔离的文件审查平台",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.store = store
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(ParseError)
    async def parse_error_handler(_: Request, exc: ParseError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(PermissionError)
    async def permission_error_handler(_: Request, exc: PermissionError):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def value_error_handler(_: Request, exc: ValueError):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.get("/health")
    def health(session: Session = Depends(_db)):
        try:
            session.execute(text("SELECT 1"))
        except Exception as exc:
            raise HTTPException(status_code=503, detail="数据库不可用") from exc
        return {
            "status": "ok",
            "service": "file-review-api",
            "version": "0.1.0",
            "database": "ok",
        }

    @app.get("/api/auth/demo-accounts")
    def demo_accounts():
        if not settings.seed_demo:
            return {"items": []}
        return {
            "password": DEMO_PASSWORD,
            "items": [
                {"email": email, "display_name": name, "tenant": tenant, "role": role}
                for email, name, tenant, role, _ in DEMO_USERS
            ],
        }

    @app.post("/api/auth/login")
    def login(body: LoginBody, session: Session = Depends(_db)):
        try:
            user, memberships = authenticate(session, body.email, body.password, settings)
        except ValueError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        token = issue_token(user, memberships, settings)
        return {
            "access_token": token,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "email": user.email,
                "display_name": user.display_name,
            },
            "memberships": [
                {"tenant_id": m.tenant_id, "role": m.role, "team": m.team} for m in memberships
            ],
        }

    @app.get("/api/auth/me")
    def me(principal: Principal = Depends(_principal)):
        return {
            "user_id": principal.user_id,
            "email": principal.email,
            "display_name": principal.display_name,
            "tenant_id": principal.tenant_id,
            "roles": list(principal.roles),
            "team": principal.team,
        }

    @app.get("/api/extraction-profiles")
    def list_profiles(
        principal: Principal = Depends(_principal), session: Session = Depends(_db)
    ):
        profiles = session.scalars(
            select(ExtractionProfile)
            .where(
                ExtractionProfile.tenant_id == principal.tenant_id,
                ExtractionProfile.owner_id == principal.user_id,
            )
            .order_by(ExtractionProfile.created_at.desc())
        )
        return {"items": [_profile_out(profile) for profile in profiles]}

    @app.post("/api/extraction-profiles", status_code=201)
    def create_profile(
        body: ProfileBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        profile = ExtractionProfile(
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            name=body.name.strip(),
            fields=[field.model_dump() for field in body.fields],
        )
        session.add(profile)
        session.flush()
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="profile.created",
            resource_type="extraction_profile",
            resource_id=profile.id,
        )
        session.commit()
        return _profile_out(profile)

    @app.post("/api/reviews", status_code=201)
    def create_review(
        file: UploadFile = File(...),
        title: str = Form(""),
        pack: str = Form("auto"),
        fields_json: str = Form(""),
        profile_id: str = Form(""),
        parent_review_id: str = Form(""),
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        if pack not in {"auto", "generic", "contract"}:
            raise ValueError("pack 必须是 auto、generic 或 contract")
        data = file.file.read(settings.max_upload_bytes + 1)
        if len(data) > settings.max_upload_bytes:
            raise ParseError("文件超过允许大小")
        fields: list[dict[str, Any]] = []
        if profile_id:
            profile = session.get(ExtractionProfile, profile_id)
            if (
                not profile
                or profile.tenant_id != principal.tenant_id
                or profile.owner_id != principal.user_id
            ):
                raise not_found()
            fields = profile.fields
        if fields_json.strip():
            try:
                parsed_fields = json.loads(fields_json)
            except json.JSONDecodeError as exc:
                raise ValueError("fields_json 不是有效 JSON") from exc
            if isinstance(parsed_fields, dict):
                parsed_fields = parsed_fields.get("fields", [])
            if not isinstance(parsed_fields, list):
                raise ValueError("字段定义必须是数组")
            fields = parsed_fields
        if not isinstance(fields, list) or any(not isinstance(item, dict) for item in fields):
            raise ValueError("字段定义格式错误")
        parent_context: dict[str, Any] | None = None
        if parent_review_id:
            parent = require_review(session, principal, parent_review_id)
            if parent.owner_id != principal.user_id:
                raise forbidden("只能基于自己的审查创建增量版本")
            if parent.status == "failed":
                raise ValueError("失败版本不能作为增量审查基线")
            parent_document = session.get(Document, parent.document_id)
            if not parent_document or parent_document.tenant_id != principal.tenant_id:
                raise not_found()
            parent_context = {
                "review_id": parent.id,
                "document_id": parent_document.id,
                "canonical": parent_document.canonical,
                "clauses": (parent.result or {}).get("clauses", []),
            }
        filename = file.filename or "upload.bin"
        document, shared_trace_id = ingest_document(
            session,
            store,
            settings,
            principal,
            filename=filename,
            data=data,
        )
        review = run_review(
            db,
            session,
            settings,
            store,
            principal,
            document=document,
            title=title.strip() or filename,
            pack=pack,
            fields=fields,
            profile_id=profile_id or None,
            trace_id=shared_trace_id,
            parent_context=parent_context,
        )
        if review.status == "failed":
            raise HTTPException(status_code=500, detail="审查执行失败，请根据 Trace 排查")
        return _review_detail(review)

    @app.get("/api/reviews")
    def list_reviews(
        status: str | None = None,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        query = visible_review_query(principal).order_by(Review.created_at.desc())
        if status:
            query = query.where(Review.status == status)
        reviews = list(session.scalars(query))
        return {
            "items": [_review_summary(review) for review in reviews],
            "count": len(reviews),
        }

    @app.get("/api/reviews/{review_id}")
    def get_review(
        review_id: str,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        return _review_detail(require_review(session, principal, review_id))

    @app.get("/api/reviews/{review_id}/markdown")
    def review_markdown(
        review_id: str,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        review = require_review(session, principal, review_id)
        markdown = (review.result or {}).get("markdown")
        if not markdown:
            raise not_found()
        return Response(
            markdown,
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="review-{review.id}.md"'},
        )

    @app.get("/api/reviews/{review_id}/original")
    def review_original(
        review_id: str,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
        store: LocalArtifactStore = Depends(_store),
    ):
        review = require_review(session, principal, review_id)
        document = session.get(Document, review.document_id)
        if not document:
            raise not_found()
        return Response(
            store.get_bytes(document.original_key),
            media_type=document.mime_type,
            headers={"Content-Disposition": 'attachment; filename="source-file"'},
        )

    @app.get("/api/reviews/{review_id}/events")
    def review_events(
        review_id: str,
        request: Request,
        principal: Principal = Depends(_principal),
    ):
        require_review(request.app.state.db.session_factory(), principal, review_id)

        async def generate():
            with request.app.state.db.session_factory() as session:
                review = require_review(session, principal, review_id)
                payload = {"review_id": review.id, "status": review.status, "summary": _review_summary(review)}
                yield f"event: status\ndata: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")

    @app.get("/api/legal/tasks")
    def legal_tasks(
        principal: Principal = Depends(_principal), session: Session = Depends(_db)
    ):
        assigned = select(ReviewAssignment.review_id).where(
            ReviewAssignment.tenant_id == principal.tenant_id,
            ReviewAssignment.assignee_id == principal.user_id,
            ReviewAssignment.purpose == "legal_review",
            ReviewAssignment.status == "active",
        )
        reviews = session.scalars(
            select(Review)
            .where(
                Review.tenant_id == principal.tenant_id,
                Review.status == "legal_review",
                Review.id.in_(assigned),
            )
            .order_by(Review.updated_at.desc())
        )
        return {"items": [_review_summary(review) for review in reviews]}

    @app.post("/api/reviews/{review_id}/findings/{finding_id}/resolution")
    def resolve(
        review_id: str,
        finding_id: str,
        body: ResolutionBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        review = resolve_finding(
            session,
            principal,
            review_id,
            finding_id,
            resolution=body.resolution,
            reason=body.reason,
        )
        session.commit()
        return _review_detail(review)

    @app.post("/api/reviews/{review_id}/legal-decision")
    def decide_legal(
        review_id: str,
        body: DecisionBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        review = legal_decision(
            session, principal, review_id, action=body.action, reason=body.reason
        )
        session.commit()
        return _review_detail(review)

    @app.get("/api/approvals")
    def approvals(
        principal: Principal = Depends(_principal), session: Session = Depends(_db)
    ):
        tasks = list(
            session.scalars(
                select(ApprovalTask)
                .where(
                    ApprovalTask.tenant_id == principal.tenant_id,
                    ApprovalTask.assignee_id == principal.user_id,
                    ApprovalTask.status == "pending",
                )
                .order_by(ApprovalTask.created_at.desc())
            )
        )
        items = []
        for task in tasks:
            review = session.get(Review, task.review_id)
            if review:
                items.append(
                    {
                        "id": task.id,
                        "status": task.status,
                        "created_at": task.created_at,
                        "review": _review_summary(review),
                    }
                )
        return {"items": items}

    @app.post("/api/approvals/{task_id}/decision")
    def decide_approval(
        task_id: str,
        body: ApprovalBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        task = approval_decision(
            session,
            principal,
            task_id,
            decision=body.decision,
            reason=body.reason,
        )
        session.commit()
        return {"id": task.id, "status": task.status, "decision": task.decision}

    @app.get("/api/knowledge")
    def list_knowledge(
        kind: str | None = None,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        query = (
            select(KnowledgeItem)
            .where(KnowledgeItem.tenant_id == principal.tenant_id)
            .order_by(KnowledgeItem.updated_at.desc())
        )
        if kind:
            query = query.where(KnowledgeItem.kind == kind)
        items = []
        for item in session.scalars(query):
            if not can_view_knowledge(principal, item):
                continue
            version = (
                session.get(KnowledgeVersion, item.current_version_id)
                if item.current_version_id
                else session.scalar(
                    select(KnowledgeVersion)
                    .where(KnowledgeVersion.item_id == item.id)
                    .order_by(KnowledgeVersion.version.desc())
                )
            )
            items.append(_knowledge_out(item, version))
        return {"items": items}

    @app.post("/api/knowledge", status_code=201)
    async def upload_knowledge(
        title: str = Form(...),
        kind: str = Form(...),
        category: str = Form("未分类"),
        tags: str = Form(""),
        scope: str = Form("private"),
        content: str = Form(""),
        file: UploadFile | None = File(default=None),
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
        store: LocalArtifactStore = Depends(_store),
    ):
        tag_list = [tag.strip() for tag in tags.split(",") if tag.strip()]
        trace_id = new_trace_id()
        if file and file.filename:
            data = await file.read(settings.max_upload_bytes + 1)
        else:
            data = None
        item = create_knowledge(
            session,
            store,
            principal,
            title=title,
            kind=kind,
            category=category,
            tags=tag_list,
            scope=scope,
            content=content or None,
            filename=file.filename if file else None,
            file_data=data,
            trace_id=trace_id,
        )
        session.commit()
        version = session.scalar(
            select(KnowledgeVersion)
            .where(KnowledgeVersion.item_id == item.id)
            .order_by(KnowledgeVersion.version.desc())
        )
        return _knowledge_out(item, version)

    @app.post("/api/knowledge/{item_id}/publish")
    def publish(
        item_id: str,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        item = publish_knowledge(session, principal, item_id, trace_id=new_trace_id())
        session.commit()
        version = session.get(KnowledgeVersion, item.current_version_id) if item.current_version_id else None
        return _knowledge_out(item, version)

    @app.get("/api/rules")
    def list_rules(
        principal: Principal = Depends(_principal), session: Session = Depends(_db)
    ):
        rules = session.scalars(
            select(RuleDefinition)
            .where(RuleDefinition.tenant_id == principal.tenant_id)
            .order_by(RuleDefinition.created_at.desc())
        )
        return {"items": [_rule_out(rule) for rule in rules if can_view_rule(principal, rule)]}

    @app.post("/api/rules/draft", status_code=201)
    def draft_rule(
        body: RuleDraftBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        if body.severity not in SEVERITY_POINTS:
            raise ValueError("severity 必须是 low、medium、high 或 critical")
        compiled = compile_requirement(body.requirement, body.severity)
        rule = RuleDefinition(
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            name=body.name.strip(),
            category=body.category.strip() or "general",
            requirement=body.requirement.strip(),
            compiled=compiled.definition,
            kind=compiled.kind,
            severity=body.severity,
            points=SEVERITY_POINTS[body.severity],
            gate_required=body.gate_required,
            scope="tenant",
            status="draft",
            version=1,
        )
        session.add(rule)
        session.flush()
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="rule.draft_created",
            resource_type="rule",
            resource_id=rule.id,
            attributes={"kind": rule.kind, "compiled": rule.compiled},
        )
        session.commit()
        return {**_rule_out(rule), "compile_explanation": compiled.explanation}

    @app.post("/api/rules/{rule_id}/publish")
    def publish_rule(
        rule_id: str,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        rule = session.get(RuleDefinition, rule_id)
        if not rule or rule.tenant_id != principal.tenant_id:
            raise not_found()
        if not principal.has_role("admin"):
            raise forbidden("只有管理员可以发布可执行规则")
        if rule.status != "draft":
            raise ValueError("只有草稿规则可以发布")
        rule.status = "published"
        rule.published_at = datetime.now(UTC)
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="rule.published",
            resource_type="rule",
            resource_id=rule.id,
            attributes={"version": rule.version, "kind": rule.kind},
        )
        session.commit()
        return _rule_out(rule)

    @app.get("/api/traces")
    def list_traces(
        trace_id: str | None = None,
        review_id: str | None = None,
        kind: str | None = None,
        status: str | None = None,
        document_hash: str | None = None,
        knowledge_item_id: str | None = None,
        limit: int = Query(default=30, ge=1, le=100),
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        query = select(TraceSpan).where(TraceSpan.tenant_id == principal.tenant_id)
        if trace_id:
            query = query.where(TraceSpan.trace_id == trace_id)
        if review_id:
            query = query.where(TraceSpan.review_id == review_id)
        if kind:
            query = query.where(TraceSpan.kind.like(f"{kind}%"))
        if status:
            query = query.where(TraceSpan.status == status)
        spans = [
            span
            for span in session.scalars(query.order_by(TraceSpan.started_at.asc()))
            if can_view_trace(session, principal, span)
        ]
        if document_hash:
            allowed_reviews: set[str] = set()
            for review in session.scalars(select(Review).where(Review.tenant_id == principal.tenant_id)):
                document = session.get(Document, review.document_id)
                if document and document.sha256 == document_hash:
                    allowed_reviews.add(review.id)
            spans = [
                span
                for span in spans
                if span.review_id in allowed_reviews
                or (
                    span.resource_type == "document"
                    and getattr(
                        session.get(Document, span.resource_id),
                        "sha256",
                        None,
                    )
                    == document_hash
                )
            ]
        if knowledge_item_id:
            spans = [
                span
                for span in spans
                if span.resource_type == "knowledge" and span.resource_id == knowledge_item_id
            ]
        if isinstance(limit, int):
            pass
        grouped: dict[str, list[TraceSpan]] = defaultdict(list)
        for span in spans:
            grouped[span.trace_id].append(span)
        ordered = sorted(
            grouped.items(),
            key=lambda pair: min(span.started_at for span in pair[1]),
            reverse=True,
        )[:limit]
        items = []
        for trace, trace_spans in ordered:
            root = next((span for span in trace_spans if span.kind == "workflow.root"), trace_spans[0])
            items.append(
                {
                    "trace_id": trace,
                    "resource_type": root.resource_type,
                    "resource_id": root.resource_id,
                    "review_id": root.review_id,
                    "status": root.status,
                    "root_name": root.name,
                    "started_at": min(span.started_at for span in trace_spans),
                    "duration_ms": root.duration_ms,
                    "span_count": len(trace_spans),
                    "spans": [_span_out(span) for span in trace_spans],
                }
            )
        return {"items": items}

    @app.get("/api/traces/{trace_id}")
    def get_trace(
        trace_id: str,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        spans = [
            span
            for span in session.scalars(
                select(TraceSpan)
                .where(
                    TraceSpan.tenant_id == principal.tenant_id,
                    TraceSpan.trace_id == trace_id,
                )
                .order_by(TraceSpan.started_at)
            )
            if can_view_trace(session, principal, span)
        ]
        if not spans:
            raise not_found()
        return {"trace_id": trace_id, "spans": [_span_out(span) for span in spans]}

    @app.get("/api/evals/cases")
    def evaluation_cases(principal: Principal = Depends(_principal)):
        return {
            "rule_catalog_version": "contract-v1",
            "items": [
                {
                    "id": case["id"],
                    "title": case["title"],
                    "input": case["content"],
                    "expected": {
                        "risk_level": case["expected_level"],
                        "requires_legal_review": case["expected_legal"],
                        "required_issue": case["required_issue"],
                    },
                }
                for case in EVALUATION_CASES
            ],
        }

    @app.post("/api/evals/run")
    def evaluation_run(
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        result = run_rule_evaluation(session, principal.tenant_id)
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="evaluation.run",
            resource_type="evaluation",
            resource_id=result["run_id"],
            attributes={"passed": result["passed"], "total": result["total"]},
        )
        session.commit()
        return result

    @app.get("/api/bad-cases")
    def list_bad_cases(
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        items = session.scalars(
            select(BadCase)
            .where(
                BadCase.tenant_id == principal.tenant_id,
                BadCase.owner_id == principal.user_id,
            )
            .order_by(BadCase.created_at.desc())
        )
        return {"items": [_bad_case_out(item) for item in items]}

    @app.post("/api/bad-cases", status_code=201)
    def create_bad_case(
        body: BadCaseCreateBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        if body.source_review_id:
            require_review(session, principal, body.source_review_id)
        item = BadCase(
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            title=body.title.strip(),
            category=body.category.strip() or "general",
            description=body.description.strip(),
            source_review_id=body.source_review_id,
        )
        session.add(item)
        session.flush()
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="bad_case.created",
            resource_type="bad_case",
            resource_id=item.id,
            attributes={
                "category": item.category,
                "source_review_id": item.source_review_id,
            },
        )
        session.commit()
        return _bad_case_out(item)

    @app.patch("/api/bad-cases/{case_id}")
    def update_bad_case(
        case_id: str,
        body: BadCaseUpdateBody,
        principal: Principal = Depends(_principal),
        session: Session = Depends(_db),
    ):
        item = session.get(BadCase, case_id)
        if (
            not item
            or item.tenant_id != principal.tenant_id
            or item.owner_id != principal.user_id
        ):
            raise not_found()
        if body.status not in {"open", "investigating", "resolved"}:
            raise ValueError("status 必须是 open、investigating 或 resolved")
        resolution = body.resolution.strip()
        if body.status == "resolved" and not resolution:
            raise ValueError("解决 Bad Case 时必须填写治理方案")
        item.status = body.status
        item.resolution = resolution or item.resolution
        item.updated_at = datetime.now(UTC)
        audit(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            action="bad_case.updated",
            resource_type="bad_case",
            resource_id=item.id,
            reason=item.resolution,
            attributes={"status": item.status},
        )
        session.commit()
        return _bad_case_out(item)

    return app


app = create_app()
