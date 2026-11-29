import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    delete,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from annexa.evidence.application.service import (
    EvidenceObservation,
    EvidenceRepository,
    EvidenceStats,
)
from annexa.evidence.domain.ledger import Checkpoint, EvidenceEntry, EvidenceFields
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId
from annexa.shared.infrastructure.database import Base, TenantScoped


class EvidenceEntryModel(Base):
    __tablename__ = "evidence_entries"
    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_evidence_tenant_idempotency"),
        UniqueConstraint("system_id", "sequence_no", name="uq_evidence_system_seq"),
        Index("ix_evidence_system_recorded", "system_id", "recorded_at"),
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


class LedgerCheckpointModel(Base):
    __tablename__ = "ledger_checkpoints"
    __table_args__ = (
        UniqueConstraint("system_id", "sequence_no", name="uq_ledger_checkpoint_system_seq"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    system_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ai_systems.id", ondelete="CASCADE"))
    sequence_no: Mapped[int] = mapped_column(BigInteger)
    head_hash: Mapped[str] = mapped_column(String(64))
    merkle_root: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column()
    key_id: Mapped[str] = mapped_column(String(32))
    signature: Mapped[str] = mapped_column(String(128))


def _checkpoint(row: LedgerCheckpointModel) -> Checkpoint:
    return Checkpoint(
        tenant_id=TenantId(row.tenant_id),
        system_id=SystemId(row.system_id),
        sequence_no=row.sequence_no,
        head_hash=row.head_hash,
        merkle_root=row.merkle_root,
        created_at=row.created_at,
        key_id=row.key_id,
        signature=row.signature,
    )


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

    async def first_retained(self, system_id: SystemId) -> EvidenceEntry | None:
        result = await self._session.execute(
            self._scope(
                select(EvidenceEntryModel)
                .where(EvidenceEntryModel.system_id == system_id)
                .order_by(EvidenceEntryModel.sequence_no.asc())
                .limit(1),
                EvidenceEntryModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def entry_at(self, system_id: SystemId, sequence_no: int) -> EvidenceEntry | None:
        result = await self._session.execute(
            self._scope(
                select(EvidenceEntryModel).where(
                    EvidenceEntryModel.system_id == system_id,
                    EvidenceEntryModel.sequence_no == sequence_no,
                ),
                EvidenceEntryModel.tenant_id,
            )
        )
        row = result.scalar_one_or_none()
        return _to_domain(row) if row is not None else None

    async def add_checkpoint(self, checkpoint: Checkpoint) -> None:
        self._session.add(
            LedgerCheckpointModel(
                id=uuid.uuid4(),
                tenant_id=checkpoint.tenant_id,
                system_id=checkpoint.system_id,
                sequence_no=checkpoint.sequence_no,
                head_hash=checkpoint.head_hash,
                merkle_root=checkpoint.merkle_root,
                created_at=checkpoint.created_at,
                key_id=checkpoint.key_id,
                signature=checkpoint.signature,
            )
        )
        await self._session.flush()

    async def list_checkpoints(self, system_id: SystemId) -> list[Checkpoint]:
        result = await self._session.execute(
            self._scope(
                select(LedgerCheckpointModel)
                .where(LedgerCheckpointModel.system_id == system_id)
                .order_by(LedgerCheckpointModel.sequence_no),
                LedgerCheckpointModel.tenant_id,
            )
        )
        return [_checkpoint(r) for r in result.scalars()]

    async def heads_needing_checkpoint(self) -> list[tuple[TenantId, SystemId, int]]:
        e, c = EvidenceEntryModel, LedgerCheckpointModel
        heads = (
            select(e.tenant_id, e.system_id, func.max(e.sequence_no).label("head"))
            .group_by(e.tenant_id, e.system_id)
            .subquery()
        )
        last = (
            select(c.system_id, func.max(c.sequence_no).label("checkpointed"))
            .group_by(c.system_id)
            .subquery()
        )
        result = await self._session.execute(
            select(heads.c.tenant_id, heads.c.system_id, heads.c.head)
            .outerjoin(last, last.c.system_id == heads.c.system_id)
            .where(func.coalesce(last.c.checkpointed, 0) < heads.c.head)
        )
        return [(TenantId(t), SystemId(sid), int(h)) for t, sid, h in result.all()]

    async def systems_with_checkpoints(self) -> list[tuple[TenantId, SystemId]]:
        result = await self._session.execute(
            select(LedgerCheckpointModel.tenant_id, LedgerCheckpointModel.system_id).distinct()
        )
        return [(TenantId(t), SystemId(sid)) for t, sid in result.all()]

    async def last_recorded(self, system_ids: list[SystemId]) -> dict[SystemId, datetime]:
        result = await self._session.execute(
            self._scope(
                select(EvidenceEntryModel.system_id, func.max(EvidenceEntryModel.recorded_at))
                .where(EvidenceEntryModel.system_id.in_(system_ids))
                .group_by(EvidenceEntryModel.system_id),
                EvidenceEntryModel.tenant_id,
            )
        )
        return {SystemId(sid): at for sid, at in result.all()}

    async def observations(
        self, system_id: SystemId, since: datetime, limit: int
    ) -> list[EvidenceObservation]:
        result = await self._session.execute(
            self._scope(
                select(
                    EvidenceEntryModel.recorded_at,
                    EvidenceEntryModel.decision_outcome,
                    EvidenceEntryModel.human_override,
                    EvidenceEntryModel.latency_ms,
                    EvidenceEntryModel.payload["group"].astext,
                )
                .where(
                    EvidenceEntryModel.system_id == system_id,
                    EvidenceEntryModel.recorded_at > since,
                )
                .order_by(EvidenceEntryModel.recorded_at.desc())
                .limit(limit),
                EvidenceEntryModel.tenant_id,
            )
        )
        return [
            EvidenceObservation(
                recorded_at=at,
                decision_outcome=outcome,
                human_override=override,
                latency_ms=latency,
                group=group or None,
            )
            for at, outcome, override, latency, group in result.all()
        ]

    async def purge_through(self, system_id: SystemId, sequence_no: int) -> int:
        await self._session.execute(
            text("SELECT set_config('app.allow_evidence_purge', 'on', true)")
        )
        result = await self._session.execute(
            delete(EvidenceEntryModel)
            .where(
                EvidenceEntryModel.system_id == system_id,
                EvidenceEntryModel.sequence_no <= sequence_no,
            )
            .returning(EvidenceEntryModel.id)
        )
        removed = len(result.all())
        await self._session.execute(
            text("SELECT set_config('app.allow_evidence_purge', 'off', true)")
        )
        return removed
