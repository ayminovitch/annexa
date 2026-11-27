from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from annexa.evidence.domain.ledger import (
    GENESIS_HASH,
    EvidenceEntry,
    EvidenceFields,
    VerificationResult,
    canonical_json,
    compute_entry_hash,
    compute_payload_hash,
    verify_chain_async,
)
from annexa.identity.domain.entities import Permission, Principal
from annexa.identity.domain.policies import require
from annexa.inventory.domain.repository import SystemRepository
from annexa.inventory.domain.value_objects import SystemState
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
        self, uow_factory: Callable[[Principal], EvidenceUnitOfWork], clock: Clock
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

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
                fields = EvidenceFields(
                    tenant_id=actor.tenant_id,
                    system_id=cmd.system_id,
                    sequence_no=1 if head is None else head.sequence_no + 1,
                    idempotency_key=cmd.idempotency_key,
                    model=cmd.model,
                    model_version=cmd.model_version,
                    latency_ms=cmd.latency_ms,
                    tokens_used=cmd.tokens_used,
                    decision_outcome=cmd.decision_outcome,
                    human_override=cmd.human_override,
                    recorded_at=self._clock.now(),
                    payload_hash=compute_payload_hash(cmd.payload),
                    prev_hash=GENESIS_HASH if head is None else head.entry_hash,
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

    def _replay(self, existing: EvidenceEntry, fingerprint: str) -> IngestEvidenceResult:
        if existing.request_fingerprint != fingerprint:
            raise IdempotencyKeyReusedError()
        return IngestEvidenceResult(entry=existing, deduplicated=True)

    async def verify(self, actor: Principal, system_id: SystemId) -> VerificationResult:
        require(actor, Permission.EVIDENCE_READ)
        async with self._uow_factory(actor) as uow:
            if await uow.systems.get(system_id) is None:
                raise NotFoundError("AI system not found.")
            return await verify_chain_async(uow.evidence.iterate(system_id))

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
