import uuid
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.orm import Mapped, mapped_column

from annexa.compliance.application.incidents import IncidentRepository
from annexa.compliance.application.transparency import (
    BOOLEAN_FIELDS,
    TEXT_FIELDS,
    TransparencyRepository,
)
from annexa.compliance.domain.incidents import Incident, IncidentSeverity, IncidentStatus
from annexa.compliance.domain.transparency import ContentType, MarkingMethod, TransparencyProfile
from annexa.shared.domain.exceptions import ConflictError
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


class TransparencyProfileModel(Base):
    __tablename__ = "transparency_profiles"

    system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_systems.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    interacts_with_people: Mapped[bool] = mapped_column(Boolean)
    interaction_obvious: Mapped[bool] = mapped_column(Boolean)
    obvious_rationale: Mapped[str] = mapped_column(Text)
    disclosed_at_first_interaction: Mapped[bool] = mapped_column(Boolean)
    disclosure_text: Mapped[str] = mapped_column(Text)
    generates_synthetic_content: Mapped[bool] = mapped_column(Boolean)
    content_types: Mapped[list[str]] = mapped_column(ARRAY(String(10)))
    assistive_editing_only: Mapped[bool] = mapped_column(Boolean)
    marking_method: Mapped[str] = mapped_column(String(20))
    marking_detail: Mapped[str] = mapped_column(Text)
    emotion_or_biometric: Mapped[bool] = mapped_column(Boolean)
    exposed_persons_informed: Mapped[bool] = mapped_column(Boolean)
    deepfakes: Mapped[bool] = mapped_column(Boolean)
    deepfakes_labelled: Mapped[bool] = mapped_column(Boolean)
    artistic_work: Mapped[bool] = mapped_column(Boolean)
    public_interest_text: Mapped[bool] = mapped_column(Boolean)
    public_interest_labelled: Mapped[bool] = mapped_column(Boolean)
    editorial_review: Mapped[bool] = mapped_column(Boolean)
    accessible_format: Mapped[bool] = mapped_column(Boolean)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column()
    version: Mapped[int] = mapped_column(Integer)


PROFILE_FIELDS = (*BOOLEAN_FIELDS, *TEXT_FIELDS)


def _profile(row: TransparencyProfileModel) -> TransparencyProfile:
    return TransparencyProfile(
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        content_types=frozenset(ContentType(c) for c in row.content_types),
        marking_method=MarkingMethod(row.marking_method),
        updated_by=UserId(row.updated_by) if row.updated_by else None,
        updated_at=row.updated_at,
        version=row.version,
        **{name: getattr(row, name) for name in PROFILE_FIELDS},
    )


class SqlAlchemyTransparencyRepository(TenantScoped, TransparencyRepository):
    async def get(self, system_id: SystemId) -> TransparencyProfile | None:
        result = await self._session.execute(
            self._scope(
                select(TransparencyProfileModel).where(
                    TransparencyProfileModel.system_id == system_id
                ),
                TransparencyProfileModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _profile(row) if row is not None else None

    async def answered_systems(self) -> set[SystemId]:
        result = await self._session.execute(
            self._scope(
                select(TransparencyProfileModel.system_id), TransparencyProfileModel.tenant_id
            )
        )
        return {SystemId(row) for row in result.scalars()}

    async def save(self, profile: TransparencyProfile) -> None:
        values = {
            "tenant_id": profile.tenant_id,
            "content_types": sorted(c.value for c in profile.content_types),
            "marking_method": profile.marking_method.value,
            "updated_by": profile.updated_by,
            "updated_at": profile.updated_at,
            "version": profile.version,
            **{name: getattr(profile, name) for name in PROFILE_FIELDS},
        }
        statement = (
            insert(TransparencyProfileModel)
            .values(system_id=profile.system_id, **values)
            .on_conflict_do_update(
                index_elements=[TransparencyProfileModel.system_id],
                set_=values,
                where=TransparencyProfileModel.version == profile.version - 1,
            )
        )
        result = await self._session.execute(statement.returning(TransparencyProfileModel.version))
        if result.scalar_one_or_none() is None:
            raise ConflictError("Someone else changed these answers. Reload and try again.")
