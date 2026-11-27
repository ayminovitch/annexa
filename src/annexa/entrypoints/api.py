import json
import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Form, Header, Request, Response, status
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from langchain_core.runnables.config import RunnableConfig
from langgraph.checkpoint.memory import MemorySaver
from pydantic import BaseModel, Field

from annexa.assessment.application.workflow import build_assessment_graph
from annexa.assessment.domain.state import AssessmentState
from annexa.config.settings import settings
from annexa.drift.application.service import (
    AnalyzePrDriftCommand,
    DriftImpactService,
)
from annexa.drift.domain.bom import BomSnapshot
from annexa.drift.infrastructure.github import (
    InvalidWebhookSignatureError,
    PayloadTooLargeError,
    verify_github_signature,
)
from annexa.entrypoints import dashboard_view
from annexa.entrypoints.dependencies import get_current_user
from annexa.entrypoints.di import Container, get_container
from annexa.entrypoints.exception_handlers import domain_error_handler
from annexa.evidence.application.service import (
    EvidenceLedgerService,
    IngestEvidenceCommand,
)
from annexa.identity.domain.entities import User
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.rules.application.engine import evaluate_obligations, load_rulepack
from annexa.rules.domain.models import RulePack
from annexa.shared.domain.exceptions import DomainError
from annexa.shared.domain.ids import SystemId, TenantId
from annexa.shared.infrastructure.logging import setup_logging

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
STATIC_DIR = Path(__file__).resolve().parent / "static"
RULEPACK_PATH = (
    Path(__file__).resolve().parents[3] / "rulepacks" / "ai_act_omnibus_2026.yaml"
)
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    setup_logging()
    yield


app = FastAPI(
    title="Annexa API",
    description="EU AI Act Compliance-as-Code Platform",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_exception_handler(DomainError, domain_error_handler)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class HealthResponse(BaseModel):
    status: str
    timestamp: datetime


@app.get("/health", response_model=HealthResponse, tags=["Platform"])
def health_check(container: Container = Depends(get_container)) -> HealthResponse:
    now = container.clock.now()
    return HealthResponse(status="ok", timestamp=now)


@lru_cache(maxsize=1)
def _dashboard_rulepack() -> RulePack:
    return load_rulepack(RULEPACK_PATH)


@app.get("/dashboard", response_class=HTMLResponse, tags=["Dashboard"])
def dashboard_page(
    request: Request, container: Container = Depends(get_container)
) -> HTMLResponse:
    rulepack = _dashboard_rulepack()
    today = container.clock.now().date()
    rows = dashboard_view.build_system_rows(
        dashboard_view.DEMO_SYSTEMS, rulepack, today
    )
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "org_name": "NordHR GmbH",
            "rulepack_version": rulepack.version,
            "today_label": dashboard_view.format_day(today),
            "today_pos": dashboard_view.ruler_position(today),
            "systems": rows,
            "milestones": dashboard_view.build_milestones(rulepack, today),
            "years": dashboard_view.ruler_years(),
            "next_deadline": dashboard_view.soonest_upcoming(rows),
            "needs_review": sum(1 for r in rows if r.state == "stale"),
        },
    )


@app.post("/dashboard/classify", response_class=HTMLResponse, tags=["Dashboard"])
def dashboard_classify(
    request: Request,
    description: str = Form(..., min_length=3, max_length=2000),
    container: Container = Depends(get_container),
) -> HTMLResponse:
    graph = build_assessment_graph().compile(
        checkpointer=MemorySaver(), interrupt_before=["human_review"]
    )
    thread: RunnableConfig = {"configurable": {"thread_id": "dashboard-preview"}}
    initial: AssessmentState = {
        "system_id": "dashboard-preview",
        "description": description,
    }
    for _event in graph.stream(initial, thread):
        pass

    state = graph.get_state(thread)
    risk_tier = RiskTier(state.values.get("risk_tier", RiskTier.MINIMAL_RISK))
    role = ProviderRole(state.values.get("role", ProviderRole.DEPLOYER))
    rulepack = _dashboard_rulepack()
    obligations = evaluate_obligations(role, risk_tier, rulepack)
    today = container.clock.now().date()

    return templates.TemplateResponse(
        request=request,
        name="classify_result.html",
        context={
            "description": description,
            "risk_tier": risk_tier.value,
            "tier_label": dashboard_view.TIER_LABELS[risk_tier],
            "role_label": dashboard_view.ROLE_LABELS[role],
            "justification": state.values.get("justification", ""),
            "obligations": dashboard_view.obligation_rows(obligations, today),
            "rulepack_version": rulepack.version,
        },
    )


class AskRequest(BaseModel):
    prompt: str


@app.post("/ask-the-act", tags=["Regulation"])
async def ask_the_act(
    request: AskRequest,
    container: Container = Depends(get_container),
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    async def sse_generator() -> AsyncGenerator[str]:
        stream = container.llm_provider.generate_text_stream(request.prompt)
        async for text_chunk in stream:
            yield f"data: {text_chunk}\n\n"

        yield "data: [DONE]\n\n"

    return StreamingResponse(sse_generator(), media_type="text/event-stream")


class IngestEvidenceRequest(BaseModel):
    system_id: uuid.UUID
    model: str = Field(min_length=1, max_length=100)
    model_version: str = Field(min_length=1, max_length=100)
    latency_ms: int = Field(ge=0)
    tokens_used: int = Field(ge=0)
    decision_outcome: str = Field(min_length=1, max_length=100)
    human_override: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


class IngestEvidenceResponse(BaseModel):
    id: uuid.UUID
    system_id: uuid.UUID
    sequence_no: int
    entry_hash: str
    prev_hash: str
    deduplicated: bool


class VerifyLedgerResponse(BaseModel):
    valid: bool
    entry_count: int
    merkle_root: str
    broken_at_sequence: int | None
    reason: str | None


@app.post(
    "/evidence",
    response_model=IngestEvidenceResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Evidence"],
)
async def ingest_evidence(
    request: IngestEvidenceRequest,
    response: Response,
    idempotency_key: str = Header(..., alias="Idempotency-Key", min_length=1),
    container: Container = Depends(get_container),
    user: User = Depends(get_current_user),
) -> IngestEvidenceResponse:
    cmd = IngestEvidenceCommand(
        tenant_id=user.tenant_id,
        system_id=SystemId(request.system_id),
        idempotency_key=idempotency_key,
        model=request.model,
        model_version=request.model_version,
        latency_ms=request.latency_ms,
        tokens_used=request.tokens_used,
        decision_outcome=request.decision_outcome,
        human_override=request.human_override,
        payload=request.payload,
    )

    async with container.evidence_uow_factory() as uow:
        service = EvidenceLedgerService(repo=uow.evidence, clock=container.clock)
        result = await service.ingest(cmd)
        await uow.commit()

    if result.deduplicated:
        response.status_code = status.HTTP_200_OK

    return IngestEvidenceResponse(
        id=result.entry.id,
        system_id=result.entry.system_id,
        sequence_no=result.entry.sequence_no,
        entry_hash=result.entry.entry_hash,
        prev_hash=result.entry.prev_hash,
        deduplicated=result.deduplicated,
    )


@app.get(
    "/systems/{system_id}/ledger/verify",
    response_model=VerifyLedgerResponse,
    tags=["Evidence"],
)
async def verify_system_ledger(
    system_id: uuid.UUID,
    container: Container = Depends(get_container),
    user: User = Depends(get_current_user),
) -> VerifyLedgerResponse:
    async with container.evidence_uow_factory() as uow:
        service = EvidenceLedgerService(repo=uow.evidence, clock=container.clock)
        result = await service.verify_system_ledger(user.tenant_id, SystemId(system_id))

    return VerifyLedgerResponse(
        valid=result.valid,
        entry_count=result.entry_count,
        merkle_root=result.merkle_root,
        broken_at_sequence=result.broken_at_sequence,
        reason=result.reason,
    )


class GitHubDriftPayload(BaseModel):
    tenant_id: uuid.UUID
    system_id: uuid.UUID
    repository: str
    pr_number: int = Field(ge=1)
    head_sha: str = Field(min_length=7)
    ai_bom: dict[str, Any]


class GitHubWebhookResponse(BaseModel):
    has_drift: bool
    marked_stale: bool
    added_count: int
    removed_count: int
    changed_count: int
    comment_body: str


@app.post(
    "/webhooks/github",
    response_model=GitHubWebhookResponse,
    status_code=status.HTTP_200_OK,
    tags=["Drift"],
)
async def github_webhook(
    request: Request,
    x_hub_signature_256: str | None = Header(default=None, alias="X-Hub-Signature-256"),
    container: Container = Depends(get_container),
) -> GitHubWebhookResponse:
    raw_body = await request.body()
    if len(raw_body) > settings.max_webhook_bytes:
        raise PayloadTooLargeError(settings.max_webhook_bytes)

    if not verify_github_signature(
        raw_body, x_hub_signature_256, settings.github_webhook_secret
    ):
        raise InvalidWebhookSignatureError()

    parsed = GitHubDriftPayload.model_validate(json.loads(raw_body))
    service = DriftImpactService(
        baselines=container.drift_baselines,
        systems=container.drift_systems,
        reporter=container.github_reporter,
        alerts=container.drift_alerts,
        clock=container.clock,
    )
    result = await service.analyze_pr(
        AnalyzePrDriftCommand(
            tenant_id=TenantId(parsed.tenant_id),
            system_id=SystemId(parsed.system_id),
            repo=parsed.repository,
            pr_number=parsed.pr_number,
            head_sha=parsed.head_sha,
            candidate_bom=BomSnapshot.from_cyclonedx(parsed.ai_bom),
        )
    )

    return GitHubWebhookResponse(
        has_drift=result.has_drift,
        marked_stale=result.marked_stale,
        added_count=result.added_count,
        removed_count=result.removed_count,
        changed_count=result.changed_count,
        comment_body=result.comment_body,
    )
