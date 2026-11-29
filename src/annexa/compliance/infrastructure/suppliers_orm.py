import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.orm import Mapped, mapped_column

from annexa.compliance.application.suppliers import QuestionnaireRepository, SupplierRepository
from annexa.compliance.domain.suppliers import Questionnaire, SupplierRecord
from annexa.shared.domain.exceptions import ConflictError
from annexa.shared.domain.ids import SystemId, TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped


class SupplierRecordModel(Base):
    __tablename__ = "supplier_records"

    system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_systems.id", ondelete="CASCADE"), primary_key=True
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    supplier_name: Mapped[str] = mapped_column(String(200))
    product: Mapped[str] = mapped_column(String(200))
    website: Mapped[str | None] = mapped_column(String(500), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    contract_owner: Mapped[str] = mapped_column(String(200))
    catalog_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column()
    version: Mapped[int] = mapped_column(Integer)


class SupplierQuestionnaireModel(Base):
    __tablename__ = "supplier_questionnaires"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_systems.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    tier: Mapped[str | None] = mapped_column(String(40), nullable=True)
    recipient_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column()
    expires_at: Mapped[datetime] = mapped_column()
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)
    answered_at: Mapped[datetime | None] = mapped_column(nullable=True)
    respondent: Mapped[str] = mapped_column(Text)
    answers: Mapped[dict[str, Any]] = mapped_column(JSONB)


def _record(row: SupplierRecordModel) -> SupplierRecord:
    return SupplierRecord(
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        supplier_name=row.supplier_name,
        product=row.product,
        website=row.website,
        contact_email=row.contact_email,
        contract_owner=row.contract_owner,
        catalog_key=row.catalog_key,
        version=row.version,
        updated_by=UserId(row.updated_by) if row.updated_by else None,
        updated_at=row.updated_at,
    )


def _questionnaire(row: SupplierQuestionnaireModel) -> Questionnaire:
    return Questionnaire(
        id=str(row.id),
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        token_hash=row.token_hash,
        tier=row.tier,
        recipient_email=row.recipient_email,
        created_by=UserId(row.created_by) if row.created_by else None,
        created_at=row.created_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        answered_at=row.answered_at,
        respondent=row.respondent,
        answers={str(k): str(v) for k, v in row.answers.items()},
    )


class SqlAlchemySupplierRepository(TenantScoped, SupplierRepository):
    async def get(self, system_id: SystemId) -> SupplierRecord | None:
        result = await self._session.execute(
            self._scope(
                select(SupplierRecordModel).where(SupplierRecordModel.system_id == system_id),
                SupplierRecordModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _record(row) if row is not None else None

    async def list_all(self) -> list[SupplierRecord]:
        result = await self._session.execute(
            self._scope(select(SupplierRecordModel), SupplierRecordModel.tenant_id)
        )
        return [_record(row) for row in result.scalars()]

    async def save(self, record: SupplierRecord) -> None:
        values = {
            "tenant_id": record.tenant_id,
            "supplier_name": record.supplier_name,
            "product": record.product,
            "website": record.website,
            "contact_email": record.contact_email,
            "contract_owner": record.contract_owner,
            "catalog_key": record.catalog_key,
            "updated_by": record.updated_by,
            "updated_at": record.updated_at,
            "version": record.version,
        }
        statement = (
            insert(SupplierRecordModel)
            .values(system_id=record.system_id, **values)
            .on_conflict_do_update(
                index_elements=[SupplierRecordModel.system_id],
                set_=values,
                where=SupplierRecordModel.version == record.version - 1,
            )
        )
        result = await self._session.execute(statement.returning(SupplierRecordModel.version))
        if result.scalar_one_or_none() is None:
            raise ConflictError("Someone else changed the supplier details. Reload and try again.")


class SqlAlchemyQuestionnaireRepository(TenantScoped, QuestionnaireRepository):
    async def add(self, questionnaire: Questionnaire) -> None:
        self._session.add(
            SupplierQuestionnaireModel(
                id=uuid.UUID(questionnaire.id),
                tenant_id=questionnaire.tenant_id,
                system_id=questionnaire.system_id,
                token_hash=questionnaire.token_hash,
                tier=str(questionnaire.tier) if questionnaire.tier else None,
                recipient_email=questionnaire.recipient_email,
                created_by=questionnaire.created_by,
                created_at=questionnaire.created_at,
                expires_at=questionnaire.expires_at,
                revoked_at=questionnaire.revoked_at,
                answered_at=questionnaire.answered_at,
                respondent=questionnaire.respondent,
                answers=dict(questionnaire.answers),
            )
        )
        await self._session.flush()

    async def save(self, questionnaire: Questionnaire) -> None:
        row = await self._session.get(SupplierQuestionnaireModel, uuid.UUID(questionnaire.id))
        if row is None or (self._tenant is not None and row.tenant_id != self._tenant):
            raise ConflictError("The questionnaire no longer exists.")
        row.revoked_at = questionnaire.revoked_at
        row.answered_at = questionnaire.answered_at
        row.respondent = questionnaire.respondent
        row.answers = dict(questionnaire.answers)
        await self._session.flush()

    async def latest_for(self, system_id: SystemId) -> Questionnaire | None:
        result = await self._session.execute(
            self._scope(
                select(SupplierQuestionnaireModel)
                .where(SupplierQuestionnaireModel.system_id == system_id)
                .order_by(SupplierQuestionnaireModel.created_at.desc())
                .limit(1),
                SupplierQuestionnaireModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _questionnaire(row) if row is not None else None

    async def latest_by_system(self) -> dict[SystemId, Questionnaire]:
        result = await self._session.execute(
            self._scope(
                select(SupplierQuestionnaireModel)
                .distinct(SupplierQuestionnaireModel.system_id)
                .order_by(
                    SupplierQuestionnaireModel.system_id,
                    SupplierQuestionnaireModel.created_at.desc(),
                ),
                SupplierQuestionnaireModel.tenant_id,
            )
        )
        return {SystemId(row.system_id): _questionnaire(row) for row in result.scalars()}

    async def get_by_token_hash(self, token_hash: str) -> Questionnaire | None:
        result = await self._session.execute(
            self._scope(
                select(SupplierQuestionnaireModel).where(
                    SupplierQuestionnaireModel.token_hash == token_hash
                ),
                SupplierQuestionnaireModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _questionnaire(row) if row is not None else None
