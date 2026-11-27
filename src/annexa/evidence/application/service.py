from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from annexa.evidence.domain.ledger import (
    GENESIS_HASH,
    EvidenceEntry,
    VerificationResult,
    compute_entry_hash,
    compute_payload_hash,
    verify_chain,
)
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId, generate_uuid
from annexa.shared.domain.time import Clock


class EvidenceRepository(Protocol):
    async def find_by_idempotency_key(
        self, tenant_id: TenantId, idempotency_key: str
    ) -> EvidenceEntry | None: ...

    async def get_latest_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> EvidenceEntry | None: ...

    async def list_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> list[EvidenceEntry]: ...

    async def append(self, entry: EvidenceEntry) -> None: ...


@dataclass(frozen=True, kw_only=True)
class IngestEvidenceCommand:
    tenant_id: TenantId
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


class EvidenceLedgerService:
    def __init__(self, repo: EvidenceRepository, clock: Clock) -> None:
        self._repo = repo
        self._clock = clock

    async def ingest(self, cmd: IngestEvidenceCommand) -> IngestEvidenceResult:
        existing = await self._repo.find_by_idempotency_key(
            cmd.tenant_id, cmd.idempotency_key
        )
        if existing is not None:
            return IngestEvidenceResult(entry=existing, deduplicated=True)

        latest = await self._repo.get_latest_for_system(cmd.tenant_id, cmd.system_id)
        sequence_no = 1 if latest is None else latest.sequence_no + 1
        prev_hash = GENESIS_HASH if latest is None else latest.entry_hash
        recorded_at = self._clock.now()
        payload_hash = compute_payload_hash(cmd.payload)

        entry_hash = compute_entry_hash(
            tenant_id=cmd.tenant_id,
            system_id=cmd.system_id,
            sequence_no=sequence_no,
            idempotency_key=cmd.idempotency_key,
            model=cmd.model,
            model_version=cmd.model_version,
            latency_ms=cmd.latency_ms,
            tokens_used=cmd.tokens_used,
            decision_outcome=cmd.decision_outcome,
            human_override=cmd.human_override,
            recorded_at=recorded_at,
            payload_hash=payload_hash,
            prev_hash=prev_hash,
        )

        entry = EvidenceEntry(
            id=EvidenceId(generate_uuid()),
            tenant_id=cmd.tenant_id,
            system_id=cmd.system_id,
            sequence_no=sequence_no,
            idempotency_key=cmd.idempotency_key,
            model=cmd.model,
            model_version=cmd.model_version,
            latency_ms=cmd.latency_ms,
            tokens_used=cmd.tokens_used,
            decision_outcome=cmd.decision_outcome,
            human_override=cmd.human_override,
            recorded_at=recorded_at,
            payload_hash=payload_hash,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        await self._repo.append(entry)
        return IngestEvidenceResult(entry=entry, deduplicated=False)

    async def verify_system_ledger(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> VerificationResult:
        entries = await self._repo.list_for_system(tenant_id, system_id)
        return verify_chain(entries)
