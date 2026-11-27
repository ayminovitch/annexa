import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId

GENESIS_HASH = "0" * 64


def canonical_json(data: Mapping[str, Any]) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"))


def compute_payload_hash(payload: Mapping[str, Any]) -> str:
    encoded = canonical_json(payload).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_entry_hash(
    *,
    tenant_id: TenantId,
    system_id: SystemId,
    sequence_no: int,
    idempotency_key: str,
    model: str,
    model_version: str,
    latency_ms: int,
    tokens_used: int,
    decision_outcome: str,
    human_override: bool,
    recorded_at: datetime,
    payload_hash: str,
    prev_hash: str,
) -> str:
    preimage = canonical_json(
        {
            "tenant_id": str(tenant_id),
            "system_id": str(system_id),
            "sequence_no": sequence_no,
            "idempotency_key": idempotency_key,
            "model": model,
            "model_version": model_version,
            "latency_ms": latency_ms,
            "tokens_used": tokens_used,
            "decision_outcome": decision_outcome,
            "human_override": human_override,
            "recorded_at": recorded_at.astimezone(UTC).isoformat(),
            "payload_hash": payload_hash,
            "prev_hash": prev_hash,
        }
    )
    return hashlib.sha256(preimage.encode("utf-8")).hexdigest()


def compute_merkle_root(hashes: Sequence[str]) -> str:
    if not hashes:
        return GENESIS_HASH
    level = list(hashes)
    while len(level) > 1:
        if len(level) % 2 == 1:
            level.append(level[-1])
        next_level: list[str] = []

        for idx in range(0, len(level), 2):
            pair = f"{level[idx]}:{level[idx + 1]}".encode()
            next_level.append(hashlib.sha256(pair).hexdigest())
        level = next_level

    return level[0]


@dataclass(frozen=True, kw_only=True)
class EvidenceEntry:
    id: EvidenceId
    tenant_id: TenantId
    system_id: SystemId
    sequence_no: int
    idempotency_key: str
    model: str
    model_version: str
    latency_ms: int
    tokens_used: int
    decision_outcome: str
    human_override: bool
    recorded_at: datetime
    payload_hash: str
    prev_hash: str
    entry_hash: str


@dataclass(frozen=True, kw_only=True)
class VerificationResult:
    valid: bool
    entry_count: int
    merkle_root: str
    broken_at_sequence: int | None = None
    reason: str | None = None


def verify_chain(entries: Sequence[EvidenceEntry]) -> VerificationResult:
    if not entries:
        return VerificationResult(valid=True, entry_count=0, merkle_root=GENESIS_HASH)

    expected_prev = GENESIS_HASH
    for expected_seq, entry in enumerate(entries, start=1):
        if entry.sequence_no != expected_seq:
            return VerificationResult(
                valid=False,
                entry_count=len(entries),
                merkle_root=GENESIS_HASH,
                broken_at_sequence=expected_seq,
                reason=(f"Expected sequence {expected_seq}, got {entry.sequence_no}."),
            )

        if entry.prev_hash != expected_prev:
            return VerificationResult(
                valid=False,
                entry_count=len(entries),
                merkle_root=GENESIS_HASH,
                broken_at_sequence=entry.sequence_no,
                reason="Previous hash link mismatch.",
            )

        recomputed = compute_entry_hash(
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
        )
        if recomputed != entry.entry_hash:
            return VerificationResult(
                valid=False,
                entry_count=len(entries),
                merkle_root=GENESIS_HASH,
                broken_at_sequence=entry.sequence_no,
                reason="Entry hash does not match computed digest.",
            )

        expected_prev = entry.entry_hash

    root = compute_merkle_root([e.entry_hash for e in entries])
    return VerificationResult(valid=True, entry_count=len(entries), merkle_root=root)
