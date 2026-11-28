import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from annexa.compliance.domain.incidents import Incident, IncidentSeverity, IncidentStatus
from annexa.entrypoints.http.deps import ContainerDep, PrincipalDep, enforce_rate_limit
from annexa.entrypoints.http.downloads import RegistrationFormat, registration_docx_response
from annexa.shared.domain.ids import IncidentId, SystemId

router = APIRouter(tags=["Compliance"])


class IncidentIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10_000)
    severity: IncidentSeverity
    occurred_at: datetime
    aware_at: datetime


class IncidentReportIn(BaseModel):
    authority: str = Field(min_length=1, max_length=200)
    reference: str = Field(default="", max_length=200)


class IncidentCloseIn(BaseModel):
    resolution: str = Field(min_length=1, max_length=4000)


class IncidentOut(BaseModel):
    id: uuid.UUID
    system_id: uuid.UUID
    title: str
    description: str
    severity: IncidentSeverity
    status: IncidentStatus
    occurred_at: datetime
    aware_at: datetime
    report_due_at: datetime
    overdue: bool
    authority: str | None
    authority_reference: str | None
    reported_at: datetime | None
    closed_at: datetime | None
    resolution: str | None

    @classmethod
    def of(cls, i: Incident, now: datetime) -> "IncidentOut":
        return cls(
            id=i.id,
            system_id=i.system_id,
            title=i.title,
            description=i.description,
            severity=i.severity,
            status=i.status,
            occurred_at=i.occurred_at,
            aware_at=i.aware_at,
            report_due_at=i.report_due_at,
            overdue=i.is_overdue(now),
            authority=i.authority,
            authority_reference=i.authority_reference,
            reported_at=i.reported_at,
            closed_at=i.closed_at,
            resolution=i.resolution,
        )


class ImpactOut(BaseModel):
    system_id: str
    system_name: str
    decided_under: str
    current_version: str
    obligation_count: int


class AuditOut(BaseModel):
    id: str
    occurred_at: datetime
    actor: str
    action: str
    target_type: str
    target_id: str
    details: dict[str, Any]
    ip: str | None
    request_id: str | None


class DeleteTenantIn(BaseModel):
    confirm_name: str = Field(min_length=1, max_length=255)


@router.post(
    "/systems/{system_id}/incidents",
    response_model=IncidentOut,
    status_code=status.HTTP_201_CREATED,
)
async def open_incident(
    system_id: uuid.UUID, body: IncidentIn, principal: PrincipalDep, container: ContainerDep
) -> IncidentOut:
    incident = await container.compliance.open_incident(
        principal,
        SystemId(system_id),
        title=body.title,
        description=body.description,
        severity=body.severity,
        occurred_at=body.occurred_at,
        aware_at=body.aware_at,
    )
    return IncidentOut.of(incident, container.clock.now())


@router.get("/incidents", response_model=list[IncidentOut])
async def list_incidents(
    principal: PrincipalDep,
    container: ContainerDep,
    status_filter: Annotated[IncidentStatus | None, Query(alias="status")] = None,
) -> list[IncidentOut]:
    now = container.clock.now()
    items = await container.compliance.list_incidents(principal, status=status_filter)
    return [IncidentOut.of(i, now) for i in items]


@router.post("/incidents/{incident_id}/report", response_model=IncidentOut)
async def report_incident(
    incident_id: uuid.UUID, body: IncidentReportIn, principal: PrincipalDep, container: ContainerDep
) -> IncidentOut:
    incident = await container.compliance.report_incident(
        principal, IncidentId(incident_id), authority=body.authority, reference=body.reference
    )
    return IncidentOut.of(incident, container.clock.now())


@router.post("/incidents/{incident_id}/close", response_model=IncidentOut)
async def close_incident(
    incident_id: uuid.UUID, body: IncidentCloseIn, principal: PrincipalDep, container: ContainerDep
) -> IncidentOut:
    incident = await container.compliance.close_incident(
        principal, IncidentId(incident_id), resolution=body.resolution
    )
    return IncidentOut.of(incident, container.clock.now())


@router.get(
    "/systems/{system_id}/registration",
    response_model=None,
    description="Annex VIII registration data as JSON, or as a Word document with format=docx.",
)
async def registration_export(
    system_id: uuid.UUID,
    principal: PrincipalDep,
    container: ContainerDep,
    fmt: Annotated[RegistrationFormat, Query(alias="format")] = RegistrationFormat.JSON,
) -> dict[str, Any] | Response:
    export = await container.compliance.registration_export(principal, SystemId(system_id))
    if fmt == RegistrationFormat.DOCX:
        return await registration_docx_response(export, export["record"]["trade_name"])
    return export


@router.get("/compliance/rulepack-impact", response_model=list[ImpactOut])
async def rulepack_impact(principal: PrincipalDep, container: ContainerDep) -> list[ImpactOut]:
    return [ImpactOut(**i.__dict__) for i in await container.compliance.rulepack_impact(principal)]


@router.get("/audit-events", response_model=list[AuditOut])
async def audit_events(
    principal: PrincipalDep,
    container: ContainerDep,
    before: datetime | None = None,
    action: Annotated[str | None, Query(max_length=100)] = None,
    target_id: Annotated[str | None, Query(max_length=100)] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AuditOut]:
    records = await container.compliance.audit_log(
        principal, before=before, limit=limit, action_prefix=action, target_id=target_id
    )
    return [
        AuditOut(
            id=r.id,
            occurred_at=r.occurred_at,
            actor=f"{r.actor.kind}:{r.actor.id}",
            action=r.action,
            target_type=r.target_type,
            target_id=r.target_id,
            details=r.details,
            ip=r.ip,
            request_id=r.request_id,
        )
        for r in records
    ]


@router.get("/tenant/export", response_class=StreamingResponse)
async def export_tenant(principal: PrincipalDep, container: ContainerDep) -> StreamingResponse:
    await enforce_rate_limit(container, f"export:{principal.tenant_id}", 3, 3600)
    stream = await container.compliance.export_tenant(principal)
    return StreamingResponse(
        stream,
        media_type="application/x-ndjson",
        headers={
            "Content-Disposition": f'attachment; filename="annexa-{principal.tenant_id}.ndjson"'
        },
    )


@router.delete("/tenant", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tenant(
    body: DeleteTenantIn, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.compliance.delete_tenant(principal, body.confirm_name)
