import uuid
from datetime import datetime
from typing import Self

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    select,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Mapped, mapped_column

from annexa.evidence.application.service import EvidenceRepository
from annexa.evidence.domain.ledger import EvidenceEntry
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId
from annexa.shared.infrastructure.database import AsyncSessionLocal, Base
from annexa.shared.infrastructure.uow import SqlAlchemyUnitOfWork


class EvidenceEntryModel(Base):
    __tablename__ = "evidence_entries"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "idempotency_key",
            name="uq_evidence_tenant_idempotency",
        ),
        UniqueConstraint(
            "tenant_id",
            "system_id",
            "sequence_no",
            name="uq_evidence_system_seq",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True
    )
    system_id: Mapped[uuid.UUID] = mapped_column(nullable=False, index=True)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    model: Mapped[str] = mapped_column(String(100), nullable=False)
    model_version: Mapped[str] = mapped_column(String(100), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, nullable=False)
    decision_outcome: Mapped[str] = mapped_column(String(100), nullable=False)
    human_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    prev_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), nullable=False)


def _to_domain(row: EvidenceEntryModel) -> EvidenceEntry:
    return EvidenceEntry(
        id=EvidenceId(row.id),
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        sequence_no=row.sequence_no,
        idempotency_key=row.idempotency_key,
        model=row.model,
        model_version=row.model_version,
        latency_ms=row.latency_ms,
        tokens_used=row.tokens_used,
        decision_outcome=row.decision_outcome,
        human_override=row.human_override,
        recorded_at=row.recorded_at,
        payload_hash=row.payload_hash,
        prev_hash=row.prev_hash,
        entry_hash=row.entry_hash,
    )


class SqlAlchemyEvidenceRepository(EvidenceRepository):
    """PostgreSQL adapter implementing the EvidenceRepository port."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_idempotency_key(
        self, tenant_id: TenantId, idempotency_key: str
    ) -> EvidenceEntry | None:
        stmt = select(EvidenceEntryModel).where(
            EvidenceEntryModel.tenant_id == tenant_id,
            EvidenceEntryModel.idempotency_key == idempotency_key,
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def get_latest_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> EvidenceEntry | None:
        stmt = (
            select(EvidenceEntryModel)
            .where(
                EvidenceEntryModel.tenant_id == tenant_id,
                EvidenceEntryModel.system_id == system_id,
            )
            .order_by(EvidenceEntryModel.sequence_no.desc())
            .limit(1)
            .with_for_update()
        )
        result = await self._session.execute(stmt)
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def list_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> list[EvidenceEntry]:
        stmt = (
            select(EvidenceEntryModel)
            .where(
                EvidenceEntryModel.tenant_id == tenant_id,
                EvidenceEntryModel.system_id == system_id,
            )
            .order_by(EvidenceEntryModel.sequence_no.asc())
        )
        result = await self._session.execute(stmt)
        return [_to_domain(row) for row in result.scalars().all()]

    async def append(self, entry: EvidenceEntry) -> None:
        row = EvidenceEntryModel(
            id=entry.id,
            tenant_id=entry.tenant_id,
            system_id=entry.system_id,
            sequence_no=entry.sequence_no,
            idempotency_key=entry.idempotency_key,
            model=entry.model,
            model_version=entry.model_version,
            latency_ms=entry.latency_ms,
            tokens_used=entry.tokens_used,
            decision_outcome=entry.decision_outcome,
            human_override=entry.human_override,
            recorded_at=entry.recorded_at,
            payload_hash=entry.payload_hash,
            prev_hash=entry.prev_hash,
            entry_hash=entry.entry_hash,
        )
        self._session.add(row)
        await self._session.flush()


class SqlAlchemyEvidenceUnitOfWork(SqlAlchemyUnitOfWork):
    """Unit of Work providing an RLS-scoped EvidenceRepository."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
    ) -> None:
        super().__init__(session_factory)
        self._evidence: EvidenceRepository | None = None

    @property
    def evidence(self) -> EvidenceRepository:
        if self._evidence is None:
            raise RuntimeError("Evidence repository accessed outside active UoW.")
        return self._evidence

    async def __aenter__(self) -> Self:
        await super().__aenter__()
        if self.session is None:
            raise RuntimeError("Database session failed to initialize.")
        self._evidence = SqlAlchemyEvidenceRepository(self.session)
        return self

    async def __aexit__(self, exc_type: object, exc_val: object, tb: object) -> None:
        self._evidence = None
        await super().__aexit__(exc_type, exc_val, tb)
