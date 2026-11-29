import base64
import hashlib
import io
import json
import zipfile
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from annexa.documents.domain.audit_pack import (
    CHECKSUMS,
    ENVELOPE,
    MANIFEST,
    PACK_FORMAT,
    PUBLIC_KEY,
    SAFE_PATH,
    SIGNATURE,
    PackFile,
    PackReport,
    build_manifest,
    check_evidence,
    check_files,
    checksums,
    file_record,
)
from annexa.shared.infrastructure.signing import (
    key_id_for,
    public_key_from_pem,
    public_key_pem,
    signature_bytes,
    verify_with,
)

MAX_PACK_BYTES = 200 * 1024 * 1024
MAX_PACK_FILES = 500


class PackError(ValueError):
    pass


class PackWriter:
    def __init__(self, root: str, *, stamp: datetime) -> None:
        self._root = root.strip("/")
        y, mo, d, h, mi, s = stamp.timetuple()[:6]
        self._date_time = (max(y, 1980), mo, d, h, mi, s)
        self._buffer = io.BytesIO()
        self._zip = zipfile.ZipFile(self._buffer, "w", zipfile.ZIP_DEFLATED, compresslevel=6)
        self._files: list[PackFile] = []

    def _info(self, path: str) -> zipfile.ZipInfo:
        if not SAFE_PATH.match(path) or path in ENVELOPE:
            raise PackError(f"Invalid pack path: {path}")
        info = zipfile.ZipInfo(f"{self._root}/{path}", date_time=self._date_time)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        return info

    def add(self, path: str, data: bytes) -> None:
        self._zip.writestr(self._info(path), data)
        self._files.append(file_record(path, data))

    @contextmanager
    def stream(self, path: str) -> Iterator[Callable[[bytes], None]]:
        digest = hashlib.sha256()
        size = 0
        with self._zip.open(self._info(path), "w", force_zip64=True) as handle:

            def write(chunk: bytes) -> None:
                nonlocal size
                digest.update(chunk)
                size += len(chunk)
                handle.write(chunk)

            yield write
        self._files.append(PackFile(path=path, sha256=digest.hexdigest(), size=size))

    def finish(
        self, meta: Mapping[str, Any], *, sign: Callable[[bytes], str], public_key: str
    ) -> tuple[bytes, str]:
        manifest = build_manifest({**meta, "key_id": key_id_for(public_key)}, self._files)
        for name, data in (
            (MANIFEST, manifest),
            (SIGNATURE, signature_bytes(sign(manifest))),
            (PUBLIC_KEY, public_key_pem(public_key)),
            (CHECKSUMS, checksums(self._files)),
        ):
            info = zipfile.ZipInfo(f"{self._root}/{name}", date_time=self._date_time)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            self._zip.writestr(info, data)
        self._zip.close()
        return self._buffer.getvalue(), hashlib.sha256(manifest).hexdigest()


def read_pack(data: bytes) -> dict[str, bytes]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise PackError("This is not a zip file.") from exc
    infos = [i for i in archive.infolist() if not i.is_dir()]
    if not infos:
        raise PackError("The zip file is empty.")
    if len(infos) > MAX_PACK_FILES:
        raise PackError("The zip file has too many files to be an audit pack.")
    names = [i.filename for i in infos]
    unsafe = next((n for n in names if not SAFE_PATH.match(n)), None)
    if unsafe is not None:
        raise PackError(f"The zip file contains an unsafe path: {unsafe!r}.")
    roots = {name.split("/", 1)[0] for name in names}
    prefix = f"{roots.pop()}/" if len(roots) == 1 and all("/" in n for n in names) else ""
    files: dict[str, bytes] = {}
    total = 0
    for info in infos:
        path = info.filename[len(prefix) :]
        if not SAFE_PATH.match(path):
            raise PackError(f"The zip file contains an unsafe path: {info.filename!r}.")
        with archive.open(info) as handle:
            content = handle.read(MAX_PACK_BYTES - total + 1)
        total += len(content)
        if total > MAX_PACK_BYTES:
            raise PackError("The audit pack is too large to check.")
        files[path] = content
    return files


def verify_pack(data: bytes, trusted_keys: Mapping[str, str] | None = None) -> PackReport:
    report = PackReport()
    try:
        files = read_pack(data)
    except PackError as exc:
        report.problems.append(str(exc))
        return report
    missing = [name for name in (MANIFEST, SIGNATURE, PUBLIC_KEY) if name not in files]
    if missing:
        report.problems.append(f"This isn't an Annexa audit pack: {', '.join(missing)} missing.")
        return report
    manifest_bytes = files[MANIFEST]
    try:
        manifest = json.loads(manifest_bytes)
        public_key = public_key_from_pem(files[PUBLIC_KEY])
    except ValueError as exc:
        report.problems.append(f"The manifest or public key can't be read: {exc}")
        return report
    if not isinstance(manifest, dict) or manifest.get("format") != PACK_FORMAT:
        report.problems.append(f"Unsupported pack format; expected {PACK_FORMAT}.")
        return report
    report.format_ok = True
    report.key_id = key_id_for(public_key)
    system = manifest.get("system") or {}
    report.system_name = system.get("name")
    report.organisation = (manifest.get("organisation") or {}).get("name")
    report.generated_at = manifest.get("generated_at")
    if manifest.get("key_id") != report.key_id:
        report.problems.append("The manifest names a different signing key than the pack holds.")
    signature = base64.urlsafe_b64encode(files[SIGNATURE]).decode().rstrip("=")
    report.signature_ok = verify_with(
        {report.key_id: public_key}, manifest_bytes, signature, report.key_id
    )
    if not report.signature_ok:
        report.problems.append("The manifest signature is not valid.")
        return report
    if trusted_keys is not None:
        report.trusted_key = trusted_keys.get(report.key_id) == public_key
        if not report.trusted_key:
            report.problems.append("The pack was not signed with a key this Annexa server uses.")
    check_files(manifest, files, report)
    expected_sums = checksums(
        PackFile(path=f["path"], sha256=f["sha256"], size=f["bytes"])
        for f in manifest.get("files") or []
        if isinstance(f, dict) and {"path", "sha256", "bytes"} <= f.keys()
    )
    if files.get(CHECKSUMS) != expected_sums:
        report.problems.append(f"{CHECKSUMS} doesn't match the manifest.")
    ledger_keys = {
        str(k): str(v) for k, v in (manifest.get("ledger_keys") or {}).items() if isinstance(v, str)
    }
    ledger_keys.setdefault(report.key_id, public_key)
    if trusted_keys is not None:
        ledger_keys = {k: v for k, v in ledger_keys.items() if trusted_keys.get(k) == v}
    check_evidence(
        files,
        lambda message, sig, key_id: verify_with(ledger_keys, message, sig, key_id),
        report,
    )
    return report
