import dataclasses
import hashlib
import uuid
from datetime import UTC, datetime

import pytest

from annexa.evidence.domain.ledger import (
    GENESIS_HASH,
    EvidenceEntry,
    EvidenceFields,
    compute_entry_hash,
    compute_merkle_root,
    compute_payload_hash,
    verify_chain,
)
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId

TENANT = TenantId(uuid.uuid4())
SYSTEM = SystemId(uuid.uuid4())


def build_chain(n: int) -> list[EvidenceEntry]:
    entries: list[EvidenceEntry] = []
    prev = GENESIS_HASH
    for i in range(1, n + 1):
        payload = {"decision": f"d{i}", "score": i / 10}
        fields = EvidenceFields(
            tenant_id=TENANT,
            system_id=SYSTEM,
            sequence_no=i,
            idempotency_key=f"key-{i}",
            model="m",
            model_version="1",
            latency_ms=10,
            tokens_used=5,
            decision_outcome="approved",
            human_override=False,
            recorded_at=datetime(2026, 1, 1, 0, 0, i, tzinfo=UTC),
            payload_hash=compute_payload_hash(payload),
            prev_hash=prev,
        )
        entry_hash = compute_entry_hash(fields)
        entries.append(
            EvidenceEntry(
                id=EvidenceId(uuid.uuid4()),
                fields=fields,
                entry_hash=entry_hash,
                request_fingerprint="f",
                payload=payload,
            )
        )
        prev = entry_hash
    return entries


def test_valid_chain_verifies_and_has_root() -> None:
    result = verify_chain(build_chain(5))
    assert result.valid
    assert result.entry_count == 5
    assert result.merkle_root != GENESIS_HASH


def test_empty_chain() -> None:
    result = verify_chain([])
    assert result.valid and result.entry_count == 0 and result.merkle_root == GENESIS_HASH


def test_tampered_field_is_detected() -> None:
    chain = build_chain(3)
    tampered = dataclasses.replace(
        chain[1], fields=dataclasses.replace(chain[1].fields, decision_outcome="rejected")
    )
    result = verify_chain([chain[0], tampered, chain[2]])
    assert not result.valid
    assert result.broken_at_sequence == 2


def test_tampered_payload_is_detected() -> None:
    chain = build_chain(2)
    tampered = dataclasses.replace(chain[0], payload={"decision": "other"})
    result = verify_chain([tampered, chain[1]])
    assert not result.valid and result.reason == "Stored payload does not match its hash."


def test_gap_is_detected() -> None:
    chain = build_chain(3)
    result = verify_chain([chain[0], chain[2]])
    assert not result.valid and result.broken_at_sequence == 2


def test_merkle_root_uses_domain_separation() -> None:
    leaf = hashlib.sha256(b"a").hexdigest()
    assert compute_merkle_root([leaf]) != leaf
    odd = compute_merkle_root([leaf, leaf, leaf])
    duplicated = compute_merkle_root([leaf, leaf, leaf, leaf])
    assert odd != duplicated


def test_payload_hash_rejects_nan() -> None:
    with pytest.raises(ValueError):
        compute_payload_hash({"x": float("nan")})
