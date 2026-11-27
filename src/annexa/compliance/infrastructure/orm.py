import uuid
from datetime import datetime

from sqlalchemy import ForeignKey, String, Text, select
from sqlalchemy.orm import Mapped, mapped_column

from annexa.compliance.application.services import IncidentRepository
from annexa.compliance.domain.incidents import Incident, IncidentSeverity, IncidentStatus
from annexa.shared.domain.ids import IncidentId, SystemId, TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped, values_enum


class IncidentModel(Base):
    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_systems.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    severity: Mapped[IncidentSeverity] = mapped_column(
        values_enum(IncidentSeverity, "incident_severity")
    )
    status: Mapped[IncidentStatus] = mapped_column(values_enum(IncidentStatus, "incident_status"))
    occurred_at: Mapped[datetime] = mapped_column()
    aware_at: Mapped[datetime] = mapped_column()
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column()
    authority: Mapped[str | None] = mapped_column(String(200), nullable=True)
    authority_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reported_at: Mapped[datetime | None] = mapped_column(nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)


def _incident(row: IncidentModel) -> Incident:
    return Incident(
        id=IncidentId(row.id),
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        title=row.title,
        description=row.description,
        severity=row.severity,
        occurred_at=row.occurred_at,
        aware_at=row.aware_at,
        created_by=UserId(row.created_by) if row.created_by else None,
        created_at=row.created_at,
        status=row.status,
        authority=row.authority,
        authority_reference=row.authority_reference,
        reported_at=row.reported_at,
        closed_at=row.closed_at,
        resolution=row.resolution,
    )


class SqlAlchemyIncidentRepository(TenantScoped, IncidentRepository):
    async def add(self, incident: Incident) -> None:
        self._session.add(
            IncidentModel(
                id=incident.id,
                tenant_id=incident.tenant_id,
                system_id=incident.system_id,
                title=incident.title,
                description=incident.description,
                severity=incident.severity,
                status=incident.status,
                occurred_at=incident.occurred_at,
                aware_at=incident.aware_at,
                created_by=incident.created_by,
                created_at=incident.created_at,
            )
        )
        await self._session.flush()

    async def get(self, incident_id: IncidentId) -> Incident | None:
        result = await self._session.execute(
            self._scope(
                select(IncidentModel).where(IncidentModel.id == incident_id),
                IncidentModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _incident(row) if row is not None else None

    async def save(self, incident: Incident) -> None:
        result = await self._session.execute(
            self._scope(
                select(IncidentModel).where(IncidentModel.id == incident.id),
                IncidentModel.tenant_id,
            )
        )
        row = result.scalar_one()
        row.status = incident.status
        row.authority = incident.authority
        row.authority_reference = incident.authority_reference
        row.reported_at = incident.reported_at
        row.closed_at = incident.closed_at
        row.resolution = incident.resolution
        await self._session.flush()

    async def list_all(
        self, *, status: IncidentStatus | None = None, system_id: SystemId | None = None
    ) -> list[Incident]:
        stmt = self._scope(
            select(IncidentModel).order_by(IncidentModel.aware_at.desc()), IncidentModel.tenant_id
        )
        if status is not None:
            stmt = stmt.where(IncidentModel.status == status)
        if system_id is not None:
            stmt = stmt.where(IncidentModel.system_id == system_id)
        result = await self._session.execute(stmt)
        return [_incident(r) for r in result.scalars()]
