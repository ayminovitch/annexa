from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from annexa.evidence.domain.ledger import (
    GENESIS_HASH,
    ChainVerifier,
    Checkpoint,
    EvidenceEntry,
    EvidenceFields,
    VerificationResult,
    canonical_json,
    checkpoint_message,
    compute_entry_hash,
    compute_payload_hash,
)
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import SystemState
from annexa.shared.application.signing import Signer
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.exceptions import (
    ConflictError,
    InvalidInputError,
    NotFoundError,
)
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId, generate_uuid
from annexa.shared.domain.time import Clock

MAX_PAYLOAD_BYTES = 64 * 1024


@dataclass(frozen=True, kw_only=True)
class EvidenceStats:
    count: int
    human_overrides: int
    first_recorded_at: datetime | None
    last_recorded_at: datetime | None


@dataclass(frozen=True, kw_only=True)
class EvidenceObservation:
    recorded_at: datetime
    decision_outcome: str
    human_override: bool
    latency_ms: int
    group: str | None


class EvidenceRepository(Protocol):
    async def lock_system_chain(self, tenant_id: TenantId, system_id: SystemId) -> None: ...

    async def find_by_idempotency_key(self, idempotency_key: str) -> EvidenceEntry | None: ...

    async def get_head(self, system_id: SystemId) -> EvidenceEntry | None: ...

    def iterate(
        self, system_id: SystemId, batch_size: int = 1000
    ) -> AsyncIterator[EvidenceEntry]: ...

    async def list_page(
        self, system_id: SystemId, *, after_sequence: int, limit: int
    ) -> list[EvidenceEntry]: ...

    async def append(self, entry: EvidenceEntry) -> bool: ...

    async def stats(self, system_id: SystemId) -> EvidenceStats: ...

    async def first_retained(self, system_id: SystemId) -> EvidenceEntry | None: ...

    async def add_checkpoint(self, checkpoint: Checkpoint) -> None: ...

    async def list_checkpoints(self, system_id: SystemId) -> list[Checkpoint]: ...

    async def heads_needing_checkpoint(self) -> list[tuple[TenantId, SystemId, int]]: ...

    async def purge_through(self, system_id: SystemId, sequence_no: int) -> int: ...

    async def entry_at(self, system_id: SystemId, sequence_no: int) -> EvidenceEntry | None: ...

    async def systems_with_checkpoints(self) -> list[tuple[TenantId, SystemId]]: ...

    async def last_recorded(self, system_ids: list[SystemId]) -> dict[SystemId, datetime]: ...

    async def observations(
        self, system_id: SystemId, since: datetime, limit: int
    ) -> list[EvidenceObservation]: ...


class EvidenceUnitOfWork(UnitOfWork, Protocol):
    @property
    def evidence(self) -> EvidenceRepository: ...

    @property
    def systems(self) -> SystemRepository: ...


@dataclass(frozen=True, kw_only=True)
class IngestEvidenceCommand:
    system_id: SystemId
    idempotency_key: str
    model: str
    model_version: str
    latency_ms: int
    tokens_used: int
    decision_outcome: str
    human_override: bool
    payload: Mapping[str, Any]


@dataclass(frozen=True, kw_only=True)
class LedgerReport:
    chain: VerificationResult
    first_sequence: int
    checkpoints_verified: int
    checkpoint_failures: list[str]

    @property
    def valid(self) -> bool:
        return self.chain.valid and not self.checkpoint_failures


@dataclass(frozen=True, kw_only=True)
class IngestEvidenceResult:
    entry: EvidenceEntry
    deduplicated: bool


class IdempotencyKeyReusedError(ConflictError):
    code = "IDEMPOTENCY_KEY_REUSED"
    title = "Idempotency key reused with a different request"

    def __init__(self) -> None:
        super().__init__("This Idempotency-Key was already used for a different request body.")


def request_fingerprint(cmd: IngestEvidenceCommand) -> str:
    return compute_payload_hash(
        {
            "system_id": str(cmd.system_id),
            "model": cmd.model,
            "model_version": cmd.model_version,
            "latency_ms": cmd.latency_ms,
            "tokens_used": cmd.tokens_used,
            "decision_outcome": cmd.decision_outcome,
            "human_override": cmd.human_override,
            "payload": dict(cmd.payload),
        }
    )


class EvidenceLedgerService:
    def __init__(
        self,
        uow_factory: Callable[[Principal], EvidenceUnitOfWork],
        clock: Clock,
        signer: Signer,
        system_uow_factory: Callable[[], EvidenceUnitOfWork] | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._signer = signer
        self._system_uow_factory = system_uow_factory

    async def system_names(self, actor: Principal) -> dict[str, SystemId]:
        require(actor, Permission.EVIDENCE_WRITE)
        async with self._uow_factory(actor) as uow:
            systems = await uow.systems.list_all(limit=10_000, offset=0)
        return {s.name.lower(): s.id for s in systems if s.state != SystemState.RETIRED}

    async def ingest(self, actor: Principal, cmd: IngestEvidenceCommand) -> IngestEvidenceResult:
        require(actor, Permission.EVIDENCE_WRITE)
        try:
            encoded = canonical_json(dict(cmd.payload)).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise InvalidInputError("Payload must be plain JSON.") from exc
        if len(encoded) > MAX_PAYLOAD_BYTES:
            raise InvalidInputError(f"Payload must be at most {MAX_PAYLOAD_BYTES // 1024} KiB.")
        fingerprint = request_fingerprint(cmd)

        for _attempt in range(2):
            async with self._uow_factory(actor) as uow:
                existing = await uow.evidence.find_by_idempotency_key(cmd.idempotency_key)
                if existing is not None:
                    return self._replay(existing, fingerprint)
                system = await uow.systems.get(cmd.system_id)
                if system is None:
                    raise NotFoundError("AI system not found.")
                if system.state == SystemState.RETIRED:
                    raise ConflictError("Retired systems do not accept new evidence.")
                await uow.evidence.lock_system_chain(actor.tenant_id, cmd.system_id)
                head = await uow.evidence.get_head(cmd.system_id)
                next_seq, prev_hash = await self._continuation(uow, cmd.system_id, head)
                fields = EvidenceFields(
                    tenant_id=actor.tenant_id,
                    system_id=cmd.system_id,
                    sequence_no=next_seq,
                    idempotency_key=cmd.idempotency_key,
                    model=cmd.model,
                    model_version=cmd.model_version,
                    latency_ms=cmd.latency_ms,
                    tokens_used=cmd.tokens_used,
                    decision_outcome=cmd.decision_outcome,
                    human_override=cmd.human_override,
                    recorded_at=self._clock.now(),
                    payload_hash=compute_payload_hash(cmd.payload),
                    prev_hash=prev_hash,
                )
                entry = EvidenceEntry(
                    id=EvidenceId(generate_uuid()),
                    fields=fields,
                    entry_hash=compute_entry_hash(fields),
                    request_fingerprint=fingerprint,
                    payload=dict(cmd.payload),
                )
                if await uow.evidence.append(entry):
                    await uow.commit()
                    return IngestEvidenceResult(entry=entry, deduplicated=False)
                await uow.rollback()
        raise ConflictError("Concurrent request with the same Idempotency-Key. Retry.")

    async def _continuation(
        self, uow: EvidenceUnitOfWork, system_id: SystemId, head: EvidenceEntry | None
    ) -> tuple[int, str]:
        if head is not None:
            return head.sequence_no + 1, head.entry_hash
        checkpoints = await uow.evidence.list_checkpoints(system_id)
        if checkpoints:
            last = checkpoints[-1]
            return last.sequence_no + 1, last.head_hash
        return 1, GENESIS_HASH

    def _replay(self, existing: EvidenceEntry, fingerprint: str) -> IngestEvidenceResult:
        if existing.request_fingerprint != fingerprint:
            raise IdempotencyKeyReusedError()
        return IngestEvidenceResult(entry=existing, deduplicated=True)

    async def verify(self, actor: Principal, system_id: SystemId) -> LedgerReport:
        require(actor, Permission.EVIDENCE_READ)
        async with self._uow_factory(actor) as uow:
            if await uow.systems.get(system_id) is None:
                raise NotFoundError("AI system not found.")
            first = await uow.evidence.first_retained(system_id)
            checkpoints = await uow.evidence.list_checkpoints(system_id)
            if first is not None:
                start_seq, start_prev = first.sequence_no, first.prev_hash
            elif checkpoints:
                start_seq, start_prev = checkpoints[-1].sequence_no + 1, checkpoints[-1].head_hash
            else:
                start_seq, start_prev = 1, GENESIS_HASH
            failures: list[str] = []
            if start_seq > 1:
                anchor = next((c for c in checkpoints if c.sequence_no == start_seq - 1), None)
                if anchor is None or anchor.head_hash != start_prev:
                    failures.append(
                        f"No signed checkpoint vouches for purged entries up to {start_seq - 1}."
                    )
            verifier = ChainVerifier(start_sequence=start_seq, start_prev_hash=start_prev)
            async for entry in uow.evidence.iterate(system_id):
                if not verifier.feed(entry):
                    break
            chain = verifier.result()
        verified = 0
        for checkpoint in checkpoints:
            if not self._signer.verify(
                checkpoint.message(), checkpoint.signature, checkpoint.key_id
            ):
                failures.append(f"Checkpoint at {checkpoint.sequence_no} has a bad signature.")
                continue
            retained = verifier.hash_at.get(checkpoint.sequence_no)
            if checkpoint.sequence_no >= start_seq and chain.valid and retained is None:
                failures.append(f"Entry {checkpoint.sequence_no} is missing.")
                continue
            if retained is not None and retained != checkpoint.head_hash:
                failures.append(
                    f"Entry {checkpoint.sequence_no} no longer matches its signed checkpoint."
                )
                continue
            verified += 1
        return LedgerReport(
            chain=chain,
            first_sequence=start_seq,
            checkpoints_verified=verified,
            checkpoint_failures=failures,
        )

    async def checkpoints(self, actor: Principal, system_id: SystemId) -> list[Checkpoint]:
        require(actor, Permission.EVIDENCE_READ)
        async with self._uow_factory(actor) as uow:
            if await uow.systems.get(system_id) is None:
                raise NotFoundError("AI system not found.")
            return await uow.evidence.list_checkpoints(system_id)

    def _system_uow(self) -> EvidenceUnitOfWork:
        if self._system_uow_factory is None:
            raise RuntimeError("System unit of work not configured")
        return self._system_uow_factory()

    async def create_checkpoints(self) -> int:
        async with self._system_uow() as uow:
            heads = await uow.evidence.heads_needing_checkpoint()
        created = 0
        for tenant_id, system_id, _head in heads:
            async with self._system_uow() as uow:
                await uow.evidence.lock_system_chain(tenant_id, system_id)
                head = await uow.evidence.get_head(system_id)
                if head is None:
                    continue
                verifier = ChainVerifier()
                first = await uow.evidence.first_retained(system_id)
                if first is not None and first.sequence_no > 1:
                    verifier = ChainVerifier(
                        start_sequence=first.sequence_no, start_prev_hash=first.prev_hash
                    )
                async for entry in uow.evidence.iterate(system_id):
                    if not verifier.feed(entry):
                        break
                result = verifier.result()
                if not result.valid:
                    continue
                now = self._clock.now()
                message = checkpoint_message(
                    tenant_id=tenant_id,
                    system_id=system_id,
                    sequence_no=head.sequence_no,
                    head_hash=head.entry_hash,
                    merkle_root=result.merkle_root,
                    created_at=now,
                    key_id=self._signer.key_id,
                )
                await uow.evidence.add_checkpoint(
                    Checkpoint(
                        tenant_id=tenant_id,
                        system_id=system_id,
                        sequence_no=head.sequence_no,
                        head_hash=head.entry_hash,
                        merkle_root=result.merkle_root,
                        created_at=now,
                        key_id=self._signer.key_id,
                        signature=self._signer.sign(message),
                    )
                )
                await uow.commit()
                created += 1
        return created

    async def purge_expired(self, retention: timedelta) -> int:
        cutoff = self._clock.now() - retention
        removed = 0
        async with self._system_uow() as uow:
            heads = await uow.evidence.heads_needing_checkpoint()
            systems = {(t, s) for t, s, _ in heads}
            for tenant_id, system_id in await uow.evidence.systems_with_checkpoints():
                systems.add((tenant_id, system_id))
        for _tenant_id, system_id in systems:
            async with self._system_uow() as uow:
                checkpoints = await uow.evidence.list_checkpoints(system_id)
                boundary = 0
                for checkpoint in checkpoints:
                    entry = await uow.evidence.entry_at(system_id, checkpoint.sequence_no)
                    if entry is not None and entry.recorded_at < cutoff:
                        boundary = max(boundary, checkpoint.sequence_no)
                if boundary:
                    removed += await uow.evidence.purge_through(system_id, boundary)
                    await uow.commit()
        return removed

    async def last_recorded(
        self, actor: Principal, system_ids: list[SystemId]
    ) -> dict[SystemId, datetime]:
        require(actor, Permission.EVIDENCE_READ)
        if not system_ids:
            return {}
        async with self._uow_factory(actor) as uow:
            return await uow.evidence.last_recorded(system_ids)

    async def list_entries(
        self, actor: Principal, system_id: SystemId, *, after_sequence: int, limit: int
    ) -> list[EvidenceEntry]:
        require(actor, Permission.EVIDENCE_READ)
        async with self._uow_factory(actor) as uow:
            if await uow.systems.get(system_id) is None:
                raise NotFoundError("AI system not found.")
            return await uow.evidence.list_page(
                system_id, after_sequence=after_sequence, limit=limit
            )
