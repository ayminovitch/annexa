import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from annexa.evidence.application.service import EvidenceRepository, EvidenceStats
from annexa.evidence.domain.ledger import EvidenceEntry, EvidenceFields
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId
from annexa.shared.infrastructure.database import Base, TenantScoped


class EvidenceEntryModel(Base):
    __tablename__ = "evidence_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_evidence_tenant_idempotency"),
        UniqueConstraint("system_id", "sequence_no", name="uq_evidence_system_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    system_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_systems.id", ondelete="CASCADE"))
    sequence_no: Mapped[int] = mapped_column(BigInteger)
    idempotency_key: Mapped[str] = mapped_column(String(255))
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100))
    model_version: Mapped[str] = mapped_column(String(100))
    latency_ms: Mapped[int] = mapped_column(Integer)
    tokens_used: Mapped[int] = mapped_column(Integer)
    decision_outcome: Mapped[str] = mapped_column(String(100))
    human_override: Mapped[bool] = mapped_column(Boolean)
    recorded_at: Mapped[datetime] = mapped_column()
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    payload_hash: Mapped[str] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64))
    entry_hash: Mapped[str] = mapped_column(String(64))


def _to_domain(row: EvidenceEntryModel) -> EvidenceEntry:
    return EvidenceEntry(
        id=EvidenceId(row.id),
        fields=EvidenceFields(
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
        ),
        entry_hash=row.entry_hash,
        request_fingerprint=row.request_fingerprint,
        payload=row.payload,
    )


class SqlAlchemyEvidenceRepository(TenantScoped, EvidenceRepository):
    async def lock_system_chain(self, tenant_id: TenantId, system_id: SystemId) -> None:
        await self._session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"evidence:{tenant_id}:{system_id}"},
        )

    async def find_by_idempotency_key(self, idempotency_key: str) -> EvidenceEntry | None:
        result = await self._session.execute(
            self._scope(
                select(EvidenceEntryModel).where(
                    EvidenceEntryModel.idempotency_key == idempotency_key
                ),
                EvidenceEntryModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def get_head(self, system_id: SystemId) -> EvidenceEntry | None:
        result = await self._session.execute(
            self._scope(
                select(EvidenceEntryModel)
                .where(EvidenceEntryModel.system_id == system_id)
                .order_by(EvidenceEntryModel.sequence_no.desc())
                .limit(1),
                EvidenceEntryModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def iterate(
        self, system_id: SystemId, batch_size: int = 1000
    ) -> AsyncIterator[EvidenceEntry]:
        after = 0
        while True:
            page = await self.list_page(system_id, after_sequence=after, limit=batch_size)
            for entry in page:
                yield entry
            if len(page) < batch_size:
                return
            after = page[-1].sequence_no

    async def list_page(
        self, system_id: SystemId, *, after_sequence: int, limit: int
    ) -> list[EvidenceEntry]:
        result = await self._session.execute(
            self._scope(
                select(EvidenceEntryModel)
                .where(
                    EvidenceEntryModel.system_id == system_id,
                    EvidenceEntryModel.sequence_no > after_sequence,
                )
                .order_by(EvidenceEntryModel.sequence_no.asc())
                .limit(limit),
                EvidenceEntryModel.tenant_id,
            )
        )
        return [_to_domain(r) for r in result.scalars()]

    async def append(self, entry: EvidenceEntry) -> bool:
        f = entry.fields
        row = EvidenceEntryModel(
            id=entry.id,
            tenant_id=f.tenant_id,
            system_id=f.system_id,
            sequence_no=f.sequence_no,
            idempotency_key=f.idempotency_key,
            request_fingerprint=entry.request_fingerprint,
            model=f.model,
            model_version=f.model_version,
            latency_ms=f.latency_ms,
            tokens_used=f.tokens_used,
            decision_outcome=f.decision_outcome,
            human_override=f.human_override,
            recorded_at=f.recorded_at,
            payload=dict(entry.payload),
            payload_hash=f.payload_hash,
            prev_hash=f.prev_hash,
            entry_hash=entry.entry_hash,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError as exc:
            if "uq_evidence_tenant_idempotency" in str(exc.orig):
                return False
            raise
        return True

    async def stats(self, system_id: SystemId) -> EvidenceStats:
        result = await self._session.execute(
            select(
                func.count(),
                func.count().filter(EvidenceEntryModel.human_override.is_(True)),
                func.min(EvidenceEntryModel.recorded_at),
                func.max(EvidenceEntryModel.recorded_at),
            ).where(
                EvidenceEntryModel.system_id == system_id,
                EvidenceEntryModel.tenant_id == self._tenant,
            )
        )
        count, overrides, first, last = result.one()
        return EvidenceStats(
            count=int(count),
            human_overrides=int(overrides),
            first_recorded_at=first,
            last_recorded_at=last,
        )
