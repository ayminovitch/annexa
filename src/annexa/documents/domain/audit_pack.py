import hashlib
import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from annexa.evidence.domain.ledger import (
    ChainVerifier,
    Checkpoint,
    EvidenceEntry,
    EvidenceFields,
    VerificationResult,
)
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId

PACK_FORMAT = "annexa-audit-pack/1"
MANIFEST = "manifest.json"
SIGNATURE = "manifest.sig"
PUBLIC_KEY = "public-key.pem"
CHECKSUMS = "SHA256SUMS"
ENTRIES = "evidence/entries.jsonl"
CHECKPOINTS = "evidence/checkpoints.json"
ENVELOPE = frozenset({MANIFEST, SIGNATURE, PUBLIC_KEY, CHECKSUMS})
SAFE_PATH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")


@dataclass(frozen=True, kw_only=True)
class PackFile:
    path: str
    sha256: str
    size: int


def file_record(path: str, data: bytes) -> PackFile:
    return PackFile(path=path, sha256=hashlib.sha256(data).hexdigest(), size=len(data))


def to_json(data: Any) -> bytes:
    return (
        json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False, default=str) + "\n"
    ).encode()


def build_manifest(meta: Mapping[str, Any], files: Sequence[PackFile]) -> bytes:
    return to_json(
        {
            **meta,
            "format": PACK_FORMAT,
            "files": [
                {"path": f.path, "sha256": f.sha256, "bytes": f.size}
                for f in sorted(files, key=lambda f: f.path)
            ],
        }
    )


def checksums(files: Iterable[PackFile]) -> bytes:
    return "".join(f"{f.sha256}  {f.path}\n" for f in sorted(files, key=lambda f: f.path)).encode()


def entry_line(entry: EvidenceEntry) -> dict[str, Any]:
    f = entry.fields
    return {
        "id": str(entry.id),
        "tenant_id": str(f.tenant_id),
        "system_id": str(f.system_id),
        "sequence_no": f.sequence_no,
        "idempotency_key": f.idempotency_key,
        "model": f.model,
        "model_version": f.model_version,
        "latency_ms": f.latency_ms,
        "tokens_used": f.tokens_used,
        "decision_outcome": f.decision_outcome,
        "human_override": f.human_override,
        "recorded_at": f.recorded_at.isoformat(),
        "payload_hash": f.payload_hash,
        "prev_hash": f.prev_hash,
        "entry_hash": entry.entry_hash,
        "payload": dict(entry.payload),
    }


def entry_from_line(data: Mapping[str, Any]) -> EvidenceEntry:
    return EvidenceEntry(
        id=EvidenceId(data["id"]),
        fields=EvidenceFields(
            tenant_id=TenantId(data["tenant_id"]),
            system_id=SystemId(data["system_id"]),
            sequence_no=int(data["sequence_no"]),
            idempotency_key=str(data["idempotency_key"]),
            model=str(data["model"]),
            model_version=str(data["model_version"]),
            latency_ms=int(data["latency_ms"]),
            tokens_used=int(data["tokens_used"]),
            decision_outcome=str(data["decision_outcome"]),
            human_override=bool(data["human_override"]),
            recorded_at=datetime.fromisoformat(data["recorded_at"]),
            payload_hash=str(data["payload_hash"]),
            prev_hash=str(data["prev_hash"]),
        ),
        entry_hash=str(data["entry_hash"]),
        request_fingerprint="",
        payload=data.get("payload") or {},
    )


def checkpoint_line(checkpoint: Checkpoint) -> dict[str, Any]:
    return {
        "tenant_id": str(checkpoint.tenant_id),
        "system_id": str(checkpoint.system_id),
        "sequence_no": checkpoint.sequence_no,
        "head_hash": checkpoint.head_hash,
        "merkle_root": checkpoint.merkle_root,
        "created_at": checkpoint.created_at.isoformat(),
        "key_id": checkpoint.key_id,
        "signature": checkpoint.signature,
    }


def checkpoint_from_line(data: Mapping[str, Any]) -> Checkpoint:
    return Checkpoint(
        tenant_id=TenantId(data["tenant_id"]),
        system_id=SystemId(data["system_id"]),
        sequence_no=int(data["sequence_no"]),
        head_hash=str(data["head_hash"]),
        merkle_root=str(data["merkle_root"]),
        created_at=datetime.fromisoformat(data["created_at"]),
        key_id=str(data["key_id"]),
        signature=str(data["signature"]),
    )


@dataclass(kw_only=True)
class PackReport:
    format_ok: bool = False
    files_checked: int = 0
    files_ok: bool = False
    signature_ok: bool = False
    key_id: str | None = None
    trusted_key: bool | None = None
    evidence_entries: int = 0
    evidence_ok: bool | None = None
    checkpoints_verified: int = 0
    system_name: str | None = None
    organisation: str | None = None
    generated_at: str | None = None
    problems: list[str] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return (
            self.format_ok
            and self.files_ok
            and self.signature_ok
            and self.evidence_ok is not False
            and self.trusted_key is not False
            and not self.problems
        )


def check_files(
    manifest: Mapping[str, Any], files: Mapping[str, bytes], report: PackReport
) -> None:
    listed: dict[str, Mapping[str, Any]] = {}
    for item in manifest.get("files") or []:
        path = str(item.get("path", ""))
        if not SAFE_PATH.match(path) or path in ENVELOPE:
            report.problems.append(f"The manifest lists an invalid path: {path!r}.")
            continue
        listed[path] = item
    for path, item in listed.items():
        data = files.get(path)
        if data is None:
            report.problems.append(f"{path} is listed in the manifest but missing.")
        elif hashlib.sha256(data).hexdigest() != item.get("sha256"):
            report.problems.append(f"{path} has been changed since the pack was signed.")
    for path in sorted(set(files) - set(listed) - ENVELOPE):
        report.problems.append(f"{path} is not listed in the manifest.")
    report.files_checked = len(listed)
    report.files_ok = not report.problems and bool(listed)


def check_evidence(
    files: Mapping[str, bytes],
    verify: Callable[[bytes, str, str], bool],
    report: PackReport,
) -> None:
    if ENTRIES not in files:
        return
    lines = [line for line in files[ENTRIES].decode("utf-8").splitlines() if line.strip()]
    checkpoints = [
        checkpoint_from_line(c) for c in json.loads(files.get(CHECKPOINTS, b"[]") or b"[]")
    ]
    try:
        entries = [entry_from_line(json.loads(line)) for line in lines]
    except (KeyError, TypeError, ValueError):
        report.evidence_ok = False
        report.problems.append("The evidence file could not be read.")
        return
    if entries:
        first = entries[0]
        verifier = ChainVerifier(start_sequence=first.sequence_no, start_prev_hash=first.prev_hash)
    else:
        verifier = ChainVerifier()
    for entry in entries:
        if not verifier.feed(entry):
            break
    chain: VerificationResult = verifier.result()
    report.evidence_entries = len(entries)
    report.evidence_ok = chain.valid
    if not chain.valid:
        report.problems.append(
            f"The evidence chain breaks at entry {chain.broken_at_sequence}: {chain.reason}"
        )
        return
    for checkpoint in checkpoints:
        if not verify(checkpoint.message(), checkpoint.signature, checkpoint.key_id):
            report.problems.append(
                f"The checkpoint at entry {checkpoint.sequence_no} has a bad signature."
            )
            continue
        held = verifier.hash_at.get(checkpoint.sequence_no)
        if held is not None and held != checkpoint.head_hash:
            report.problems.append(
                f"Entry {checkpoint.sequence_no} doesn't match its signed checkpoint."
            )
            continue
        report.checkpoints_verified += 1
    if entries and entries[0].sequence_no > 1:
        anchored = any(
            c.sequence_no == entries[0].sequence_no - 1 and c.head_hash == entries[0].prev_hash
            for c in checkpoints
        )
        if not anchored:
            report.problems.append(
                f"No signed checkpoint vouches for the entries before {entries[0].sequence_no}."
            )
    if report.problems:
        report.evidence_ok = False
