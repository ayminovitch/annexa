import json
from datetime import UTC, datetime, timedelta

from annexa.documents.domain.audit_pack import (
    CHECKPOINTS,
    ENTRIES,
    PackFile,
    PackReport,
    build_manifest,
    check_evidence,
    check_files,
    checkpoint_line,
    entry_line,
)
from annexa.evidence.domain.ledger import (
    GENESIS_HASH,
    Checkpoint,
    EvidenceEntry,
    EvidenceFields,
    compute_entry_hash,
    compute_payload_hash,
)
from annexa.shared.domain.ids import EvidenceId, SystemId, TenantId, generate_uuid

TENANT = TenantId(generate_uuid())
SYSTEM = SystemId(generate_uuid())
START = datetime(2026, 11, 1, tzinfo=UTC)


def chain(count: int) -> list[EvidenceEntry]:
    entries: list[EvidenceEntry] = []
    prev = GENESIS_HASH
    for n in range(1, count + 1):
        payload = {"n": n}
        fields = EvidenceFields(
            tenant_id=TENANT,
            system_id=SYSTEM,
            sequence_no=n,
            idempotency_key=f"key-{n:04d}",
            model="m",
            model_version="1",
            latency_ms=10,
            tokens_used=20,
            decision_outcome="ok",
            human_override=False,
            recorded_at=START + timedelta(minutes=n),
            payload_hash=compute_payload_hash(payload),
            prev_hash=prev,
        )
        entry = EvidenceEntry(
            id=EvidenceId(generate_uuid()),
            fields=fields,
            entry_hash=compute_entry_hash(fields),
            request_fingerprint="",
            payload=payload,
        )
        entries.append(entry)
        prev = entry.entry_hash
    return entries


def files(entries: list[EvidenceEntry], checkpoints: list[Checkpoint]) -> dict[str, bytes]:
    return {
        ENTRIES: "".join(json.dumps(entry_line(e)) + "\n" for e in entries).encode(),
        CHECKPOINTS: json.dumps([checkpoint_line(c) for c in checkpoints]).encode(),
    }


def checkpoint_at(entry: EvidenceEntry) -> Checkpoint:
    return Checkpoint(
        tenant_id=TENANT,
        system_id=SYSTEM,
        sequence_no=entry.sequence_no,
        head_hash=entry.entry_hash,
        merkle_root="r",
        created_at=START,
        key_id="k1",
        signature="good",
    )


def accept(message: bytes, signature: str, key_id: str) -> bool:
    return signature == "good" and key_id == "k1"


def test_entries_round_trip_and_verify() -> None:
    entries = chain(4)
    report = PackReport()
    check_evidence(files(entries, [checkpoint_at(entries[-1])]), accept, report)
    assert report.evidence_ok and report.evidence_entries == 4
    assert report.checkpoints_verified == 1 and not report.problems


def test_purged_entries_need_a_signed_checkpoint() -> None:
    entries = chain(5)
    kept = entries[2:]
    anchored = PackReport()
    check_evidence(files(kept, [checkpoint_at(entries[1])]), accept, anchored)
    assert anchored.evidence_ok and anchored.evidence_entries == 3

    unanchored = PackReport()
    check_evidence(files(kept, []), accept, unanchored)
    assert unanchored.evidence_ok is False
    assert "No signed checkpoint vouches" in unanchored.problems[0]


def test_bad_checkpoint_signature_and_mismatch() -> None:
    entries = chain(3)
    forged = checkpoint_at(entries[1])
    report = PackReport()
    check_evidence(
        files(entries, [Checkpoint(**{**forged.__dict__, "signature": "bad"})]), accept, report
    )
    assert report.evidence_ok is False and "bad signature" in report.problems[0]

    moved = PackReport()
    check_evidence(
        files(entries, [Checkpoint(**{**forged.__dict__, "head_hash": "f" * 64})]), accept, moved
    )
    assert "doesn't match its signed checkpoint" in moved.problems[0]


def test_unreadable_evidence_is_reported() -> None:
    report = PackReport()
    check_evidence({ENTRIES: b'{"id": 1}\n'}, accept, report)
    assert report.evidence_ok is False


def test_manifest_lists_files_in_order_and_flags_extras() -> None:
    manifest = json.loads(
        build_manifest(
            {"generated_at": "now"},
            [
                PackFile(path="b.json", sha256="x", size=1),
                PackFile(path="a.json", sha256="y", size=1),
            ],
        )
    )
    assert [f["path"] for f in manifest["files"]] == ["a.json", "b.json"]
    report = PackReport()
    check_files(
        {"files": [{"path": "../x", "sha256": "0"}]},
        {"extra.txt": b"", "manifest.json": b""},
        report,
    )
    assert not report.files_ok
    assert any("invalid path" in p for p in report.problems)
    assert any("extra.txt is not listed" in p for p in report.problems)
