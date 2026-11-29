import json
import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from annexa.compliance.application.monitoring import MonitoringView
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep
from annexa.evidence.application.service import IngestEvidenceCommand
from annexa.evidence.domain.otlp import OtlpFormatError, parse_traces
from annexa.shared.domain.exceptions import DomainError, InvalidInputError
from annexa.shared.domain.ids import SystemId

router = APIRouter(tags=["Monitoring"])
OTLP_PATHS = ("/otlp/v1/traces",)
MAX_OTLP_BYTES = 8 * 1024 * 1024


class AlertOut(BaseModel):
    kind: str
    message: str
    article: str


class WeekOut(BaseModel):
    start: datetime
    count: int
    override_rate: float | None
    p95_latency_ms: int | None
    outcomes: dict[str, int]


class GroupOut(BaseModel):
    group: str
    count: int
    favourable_rate: float


class MonitoringOut(BaseModel):
    system_id: uuid.UUID
    favourable_outcomes: list[str]
    last_checked_at: datetime | None
    total_12_weeks: int
    last_7_days: int
    previous_28_days: int
    override_rate_last_7_days: float | None
    override_rate_previous_28_days: float | None
    disparity_ratio: float | None
    alerts: list[AlertOut]
    weeks: list[WeekOut]
    groups: list[GroupOut]

    @classmethod
    def of(cls, v: MonitoringView) -> "MonitoringOut":
        r = v.report
        return cls(
            system_id=v.system.id,
            favourable_outcomes=list(v.settings.favourable_outcomes),
            last_checked_at=v.settings.last_checked_at,
            total_12_weeks=r.total,
            last_7_days=r.recent,
            previous_28_days=r.baseline,
            override_rate_last_7_days=r.override_rate_recent,
            override_rate_previous_28_days=r.override_rate_baseline,
            disparity_ratio=r.disparity_ratio,
            alerts=[
                AlertOut(kind=a.kind.value, message=a.message, article=a.article) for a in r.alerts
            ],
            weeks=[
                WeekOut(
                    start=w.start,
                    count=w.count,
                    override_rate=w.override_rate,
                    p95_latency_ms=w.p95_latency_ms,
                    outcomes=w.outcomes,
                )
                for w in r.weeks
            ],
            groups=[
                GroupOut(group=g.group, count=g.count, favourable_rate=g.favourable_rate)
                for g in r.groups
            ],
        )


class FavourableIn(BaseModel):
    favourable_outcomes: list[Annotated[str, Field(max_length=100)]]


@router.get("/systems/{system_id}/monitoring", response_model=MonitoringOut)
async def get_monitoring(
    system_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> MonitoringOut:
    return MonitoringOut.of(await container.monitoring.view(principal, SystemId(system_id)))


@router.put("/systems/{system_id}/monitoring", response_model=MonitoringOut)
async def put_monitoring(
    system_id: uuid.UUID, body: FavourableIn, principal: PrincipalDep, container: ContainerDep
) -> MonitoringOut:
    view = await container.monitoring.set_favourable(
        principal, SystemId(system_id), body.favourable_outcomes
    )
    return MonitoringOut.of(view)


def _otlp_response(rejected: int, message: str) -> JSONResponse:
    if not rejected:
        return JSONResponse({})
    return JSONResponse(
        {"partialSuccess": {"rejectedSpans": str(rejected), "errorMessage": message[:1000]}}
    )


@router.post("/otlp/v1/traces", response_class=JSONResponse)
async def otlp_traces(
    request: Request, principal: PrincipalDep, container: ContainerDep
) -> JSONResponse:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/json":
        return JSONResponse(
            {"code": 3, "message": "Send OTLP over HTTP with JSON encoding (application/json)."},
            status_code=415,
        )
    try:
        parsed = parse_traces(json.loads(await request.body()))
    except (json.JSONDecodeError, UnicodeDecodeError, OtlpFormatError) as exc:
        detail = str(exc) if isinstance(exc, OtlpFormatError) else "The body is not valid JSON."
        raise InvalidInputError(detail) from exc

    names = await container.evidence.system_names(principal)
    ids = {str(i) for i in names.values()}
    by_name = {name: str(i) for name, i in names.items()}
    rejected = 0
    reasons: list[str] = []
    for span in parsed.spans:
        target = span.system_id if span.system_id in ids else None
        if target is None and span.service_name:
            target = by_name.get(span.service_name.lower())
        if target is None:
            rejected += 1
            reasons.append(
                "Set the annexa.system_id attribute, or name the service after a system in "
                "the register."
            )
            continue
        try:
            await container.evidence.ingest(
                principal,
                IngestEvidenceCommand(
                    system_id=SystemId(uuid.UUID(target)),
                    idempotency_key=span.idempotency_key,
                    model=span.model,
                    model_version=span.model_version,
                    latency_ms=span.latency_ms,
                    tokens_used=span.tokens_used,
                    decision_outcome=span.decision_outcome,
                    human_override=span.human_override,
                    payload=span.payload,
                ),
            )
        except DomainError as exc:
            rejected += 1
            reasons.append(exc.detail)
    message = reasons[0] if reasons else ""
    return _otlp_response(rejected, message)
