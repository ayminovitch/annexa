import hashlib
import json
from collections.abc import AsyncIterable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId

GENESIS_HASH = "0" * 64
HASH_SCHEME = "annexa-ledger-v2"
_LEAF = b"\x00"
_NODE = b"\x01"


def canonical_json(data: Mapping[str, Any]) -> str:
    return json.dumps(
        data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def compute_payload_hash(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


@dataclass(frozen=True, kw_only=True)
class EvidenceFields:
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


def compute_entry_hash(fields: EvidenceFields) -> str:
    preimage = canonical_json(
        {
            "scheme": HASH_SCHEME,
            "tenant_id": str(fields.tenant_id),
            "system_id": str(fields.system_id),
            "sequence_no": fields.sequence_no,
            "idempotency_key": fields.idempotency_key,
            "model": fields.model,
            "model_version": fields.model_version,
            "latency_ms": fields.latency_ms,
            "tokens_used": fields.tokens_used,
            "decision_outcome": fields.decision_outcome,
            "human_override": fields.human_override,
            "recorded_at": fields.recorded_at.astimezone(UTC).isoformat(timespec="microseconds"),
            "payload_hash": fields.payload_hash,
            "prev_hash": fields.prev_hash,
        }
    )
    return hashlib.sha256(preimage.encode("utf-8")).hexdigest()


def _leaf(digest: str) -> bytes:
    return hashlib.sha256(_LEAF + bytes.fromhex(digest)).digest()


def _node(left: bytes, right: bytes) -> bytes:
    return hashlib.sha256(_NODE + left + right).digest()


def compute_merkle_root(hashes: Sequence[str]) -> str:
    if not hashes:
        return GENESIS_HASH
    level = [_leaf(h) for h in hashes]
    while len(level) > 1:
        next_level: list[bytes] = []
        for idx in range(0, len(level), 2):
            if idx + 1 < len(level):
                next_level.append(_node(level[idx], level[idx + 1]))
            else:
                next_level.append(level[idx])
        level = next_level
    return level[0].hex()


@dataclass(frozen=True, kw_only=True)
class EvidenceEntry:
    id: EvidenceId
    fields: EvidenceFields
    entry_hash: str
    request_fingerprint: str
    payload: Mapping[str, Any]

    @property
    def tenant_id(self) -> TenantId:
        return self.fields.tenant_id

    @property
    def system_id(self) -> SystemId:
        return self.fields.system_id

    @property
    def sequence_no(self) -> int:
        return self.fields.sequence_no

    @property
    def prev_hash(self) -> str:
        return self.fields.prev_hash

    @property
    def recorded_at(self) -> datetime:
        return self.fields.recorded_at


@dataclass(frozen=True, kw_only=True)
class VerificationResult:
    valid: bool
    entry_count: int
    merkle_root: str
    head_hash: str
    broken_at_sequence: int | None = None
    reason: str | None = None


@dataclass(frozen=True, kw_only=True)
class Checkpoint:
    tenant_id: TenantId
    system_id: SystemId
    sequence_no: int
    head_hash: str
    merkle_root: str
    created_at: datetime
    key_id: str
    signature: str

    def message(self) -> bytes:
        return checkpoint_message(
            tenant_id=self.tenant_id,
            system_id=self.system_id,
            sequence_no=self.sequence_no,
            head_hash=self.head_hash,
            merkle_root=self.merkle_root,
            created_at=self.created_at,
            key_id=self.key_id,
        )


def checkpoint_message(
    *,
    tenant_id: TenantId,
    system_id: SystemId,
    sequence_no: int,
    head_hash: str,
    merkle_root: str,
    created_at: datetime,
    key_id: str,
) -> bytes:
    return canonical_json(
        {
            "scheme": "annexa-checkpoint-v1",
            "tenant_id": str(tenant_id),
            "system_id": str(system_id),
            "sequence_no": sequence_no,
            "head_hash": head_hash,
            "merkle_root": merkle_root,
            "created_at": created_at.astimezone(UTC).isoformat(timespec="microseconds"),
            "key_id": key_id,
        }
    ).encode("utf-8")


class ChainVerifier:
    def __init__(self, *, start_sequence: int = 1, start_prev_hash: str = GENESIS_HASH) -> None:
        self.first_sequence = start_sequence
        self._expected_seq = start_sequence
        self._expected_prev = start_prev_hash
        self.hash_at: dict[int, str] = {}
        self._hashes: list[str] = []
        self._failure: VerificationResult | None = None

    def feed(self, entry: EvidenceEntry) -> bool:
        if self._failure is not None:
            return False
        reason: str | None = None
        if entry.sequence_no != self._expected_seq:
            reason = f"Expected sequence {self._expected_seq}, got {entry.sequence_no}."
        elif entry.prev_hash != self._expected_prev:
            reason = "Previous hash link mismatch."
        elif compute_payload_hash(entry.payload) != entry.fields.payload_hash:
            reason = "Stored payload does not match its hash."
        elif compute_entry_hash(entry.fields) != entry.entry_hash:
            reason = "Entry hash does not match computed digest."
        if reason is not None:
            self._failure = VerificationResult(
                valid=False,
                entry_count=self._expected_seq - self.first_sequence,
                merkle_root=GENESIS_HASH,
                head_hash=self._expected_prev,
                broken_at_sequence=self._expected_seq,
                reason=reason,
            )
            return False
        self._hashes.append(entry.entry_hash)
        self.hash_at[entry.sequence_no] = entry.entry_hash
        self._expected_prev = entry.entry_hash
        self._expected_seq += 1
        return True

    def result(self) -> VerificationResult:
        if self._failure is not None:
            return self._failure
        return VerificationResult(
            valid=True,
            entry_count=len(self._hashes),
            merkle_root=compute_merkle_root(self._hashes),
            head_hash=self._expected_prev,
        )


def verify_chain(entries: Iterable[EvidenceEntry]) -> VerificationResult:
    verifier = ChainVerifier()
    for entry in entries:
        if not verifier.feed(entry):
            break
    return verifier.result()


async def verify_chain_async(
    entries: AsyncIterable[EvidenceEntry],
) -> VerificationResult:
    verifier = ChainVerifier()
    async for entry in entries:
        if not verifier.feed(entry):
            break
    return verifier.result()
