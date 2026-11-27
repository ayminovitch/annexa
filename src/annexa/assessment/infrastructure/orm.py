import uuid
from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, Index, String, Text, select, text
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from annexa.assessment.domain.entities import (
    Assessment,
    AssessmentStatus,
    Screening,
    ScreeningMethod,
)
from annexa.assessment.domain.ports import AssessmentRepository
from annexa.inventory.domain.value_objects import ProviderRole, RiskTier
from annexa.shared.domain.ids import AssessmentId, SystemId, TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped, values_enum


class AssessmentModel(Base):
    __tablename__ = "assessments"
    __table_args__ = (
        Index(
            "uq_assessments_one_pending_per_system",
            "system_id",
            unique=True,
            postgresql_where=text("status = 'pending_review'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_systems.id", ondelete="CASCADE"), index=True
    )
    proposed_tier: Mapped[RiskTier] = mapped_column(values_enum(RiskTier, "risk_tier"))
    proposed_role: Mapped[ProviderRole] = mapped_column(values_enum(ProviderRole, "provider_role"))
    justification: Mapped[str] = mapped_column(Text)
    references: Mapped[list[str]] = mapped_column(ARRAY(String(100)))
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    method: Mapped[ScreeningMethod] = mapped_column(
        values_enum(ScreeningMethod, "screening_method")
    )
    rulepack_version: Mapped[str] = mapped_column(String(50))
    requested_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    status: Mapped[AssessmentStatus] = mapped_column(
        values_enum(AssessmentStatus, "assessment_status")
    )
    final_tier: Mapped[RiskTier | None] = mapped_column(
        values_enum(RiskTier, "risk_tier"), nullable=True
    )
    final_role: Mapped[ProviderRole | None] = mapped_column(
        values_enum(ProviderRole, "provider_role"), nullable=True
    )
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(nullable=True)
    overridden: Mapped[bool] = mapped_column(Boolean)
    article_6_3_rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column()


def _to_domain(row: AssessmentModel) -> Assessment:
    return Assessment(
        id=AssessmentId(row.id),
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        screening=Screening(
            risk_tier=row.proposed_tier,
            provider_role=row.proposed_role,
            justification=row.justification,
            references=tuple(row.references),
            confidence=row.confidence,
            method=row.method,
        ),
        rulepack_version=row.rulepack_version,
        requested_by=UserId(row.requested_by) if row.requested_by else None,
        created_at=row.created_at,
        status=row.status,
        final_tier=row.final_tier,
        final_role=row.final_role,
        decision_note=row.decision_note,
        decided_by=UserId(row.decided_by) if row.decided_by else None,
        decided_at=row.decided_at,
        overridden=row.overridden,
        article_6_3_rationale=row.article_6_3_rationale,
    )


class SqlAlchemyAssessmentRepository(TenantScoped, AssessmentRepository):
    async def add(self, assessment: Assessment) -> None:
        s = assessment.screening
        self._session.add(
            AssessmentModel(
                id=assessment.id,
                tenant_id=assessment.tenant_id,
                system_id=assessment.system_id,
                proposed_tier=s.risk_tier,
                proposed_role=s.provider_role,
                justification=s.justification,
                references=list(s.references),
                confidence=s.confidence,
                method=s.method,
                rulepack_version=assessment.rulepack_version,
                requested_by=assessment.requested_by,
                status=assessment.status,
                overridden=assessment.overridden,
                created_at=assessment.created_at,
            )
        )
        await self._session.flush()

    async def get(self, assessment_id: AssessmentId) -> Assessment | None:
        result = await self._session.execute(
            self._scope(
                select(AssessmentModel).where(AssessmentModel.id == assessment_id),
                AssessmentModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def save(self, assessment: Assessment) -> None:
        row = await self._session.get(AssessmentModel, assessment.id)
        if row is None:
            raise LookupError("assessment vanished")
        row.status = assessment.status
        row.final_tier = assessment.final_tier
        row.final_role = assessment.final_role
        row.decision_note = assessment.decision_note
        row.decided_by = assessment.decided_by
        row.decided_at = assessment.decided_at
        row.overridden = assessment.overridden
        row.article_6_3_rationale = assessment.article_6_3_rationale
        await self._session.flush()

    async def list_for_system(self, system_id: SystemId) -> list[Assessment]:
        result = await self._session.execute(
            self._scope(
                select(AssessmentModel)
                .where(AssessmentModel.system_id == system_id)
                .order_by(AssessmentModel.created_at.desc()),
                AssessmentModel.tenant_id,
            )
        )
        return [_to_domain(r) for r in result.scalars()]

    async def pending_for_system(self, system_id: SystemId) -> Assessment | None:
        result = await self._session.execute(
            self._scope(
                select(AssessmentModel).where(
                    AssessmentModel.system_id == system_id,
                    AssessmentModel.status == AssessmentStatus.PENDING_REVIEW,
                ),
                AssessmentModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None
