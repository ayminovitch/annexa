import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from annexa.evidence.application.service import (
    EvidenceLedgerService,
    IngestEvidenceCommand,
)
from annexa.evidence.domain.ledger import (
    GENESIS_HASH,
    EvidenceEntry,
    compute_merkle_root,
    verify_chain,
)
from annexa.shared.domain.ids import SystemId, TenantId


class FakeClock:
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        current = self._now
        self._now = self._now + timedelta(seconds=1)
        return current


class InMemoryEvidenceRepository:
    def __init__(self) -> None:
        self.entries: list[EvidenceEntry] = []

    async def find_by_idempotency_key(
        self, tenant_id: TenantId, idempotency_key: str
    ) -> EvidenceEntry | None:
        for entry in self.entries:
            if (
                entry.tenant_id == tenant_id
                and entry.idempotency_key == idempotency_key
            ):
                return entry
        return None

    async def get_latest_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> EvidenceEntry | None:
        matching = [
            e
            for e in self.entries
            if e.tenant_id == tenant_id and e.system_id == system_id
        ]
        return matching[-1] if matching else None

    async def list_for_system(
        self, tenant_id: TenantId, system_id: SystemId
    ) -> list[EvidenceEntry]:
        return [
            e
            for e in self.entries
            if e.tenant_id == tenant_id and e.system_id == system_id
        ]

    async def append(self, entry: EvidenceEntry) -> None:
        self.entries.append(entry)


def _command(
    tenant_id: TenantId, system_id: SystemId, key: str, outcome: str = "approved"
) -> IngestEvidenceCommand:
    return IngestEvidenceCommand(
        tenant_id=tenant_id,
        system_id=system_id,
        idempotency_key=key,
        model="gemini-2.5-flash",
        model_version="2026-01",
        latency_ms=142,
        tokens_used=310,
        decision_outcome=outcome,
        human_override=False,
        payload={"prompt_redacted": "Hi [EMAIL]", "score": 0.91},
    )


@pytest.mark.asyncio
async def test_ingest_builds_valid_hash_chain_and_merkle_root() -> None:
    repo = InMemoryEvidenceRepository()
    clock = FakeClock(datetime(2026, 11, 18, 12, 0, 0, tzinfo=UTC))
    service = EvidenceLedgerService(repo=repo, clock=clock)
    tenant_id = TenantId(uuid.uuid4())
    system_id = SystemId(uuid.uuid4())

    r1 = await service.ingest(_command(tenant_id, system_id, "key-1"))
    r2 = await service.ingest(_command(tenant_id, system_id, "key-2"))
    r3 = await service.ingest(_command(tenant_id, system_id, "key-3"))

    assert r1.entry.sequence_no == 1
    assert r1.entry.prev_hash == GENESIS_HASH
    assert r2.entry.sequence_no == 2
    assert r2.entry.prev_hash == r1.entry.entry_hash
    assert r3.entry.sequence_no == 3
    assert r3.entry.prev_hash == r2.entry.entry_hash

    verification = await service.verify_system_ledger(tenant_id, system_id)
    assert verification.valid is True
    assert verification.entry_count == 3
    assert verification.merkle_root == compute_merkle_root(
        [r1.entry.entry_hash, r2.entry.entry_hash, r3.entry.entry_hash]
    )


@pytest.mark.asyncio
async def test_ingest_is_idempotent_on_duplicate_key() -> None:
    repo = InMemoryEvidenceRepository()
    clock = FakeClock(datetime(2026, 11, 18, 12, 0, 0, tzinfo=UTC))
    service = EvidenceLedgerService(repo=repo, clock=clock)
    tenant_id = TenantId(uuid.uuid4())
    system_id = SystemId(uuid.uuid4())

    first = await service.ingest(_command(tenant_id, system_id, "retry-key-1"))
    second = await service.ingest(_command(tenant_id, system_id, "retry-key-1"))

    assert first.deduplicated is False
    assert second.deduplicated is True
    assert second.entry == first.entry
    assert len(repo.entries) == 1


@pytest.mark.asyncio
async def test_verify_detects_tampered_entry_and_deleted_gap() -> None:
    repo = InMemoryEvidenceRepository()
    clock = FakeClock(datetime(2026, 11, 18, 12, 0, 0, tzinfo=UTC))
    service = EvidenceLedgerService(repo=repo, clock=clock)
    tenant_id = TenantId(uuid.uuid4())
    system_id = SystemId(uuid.uuid4())

    await service.ingest(_command(tenant_id, system_id, "k1"))
    await service.ingest(_command(tenant_id, system_id, "k2", outcome="rejected"))
    await service.ingest(_command(tenant_id, system_id, "k3"))

    tampered = list(repo.entries)
    tampered[1] = replace(tampered[1], decision_outcome="approved")
    tamper_result = verify_chain(tampered)

    assert tamper_result.valid is False
    assert tamper_result.broken_at_sequence == 2
    assert tamper_result.reason == "Entry hash does not match computed digest."

    deleted_middle = [repo.entries[0], repo.entries[2]]
    gap_result = verify_chain(deleted_middle)

    assert gap_result.valid is False
    assert gap_result.broken_at_sequence == 2
