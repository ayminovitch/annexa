import io
import json
import shutil
import subprocess
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
import typer
from httpx import AsyncClient

from annexa.documents.infrastructure.audit_pack import read_pack, verify_pack
from annexa.entrypoints.cli import verify_pack_command
from annexa.entrypoints.di import Container
from annexa.identity.domain.entities import Role
from tests.integration.conftest import Org
from tests.integration.test_console import HTML, sign_in
from tests.integration.test_evidence import evidence
from tests.integration.test_register import create_system


def rewrite(data: bytes, path: str, content: bytes) -> bytes:
    source = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as target:
        for info in source.infolist():
            body = source.read(info)
            if info.filename.endswith(f"/{path}"):
                body = content
            target.writestr(info.filename, body)
    return out.getvalue()


async def pack_for(client: AsyncClient, org: Org, entries: int = 3) -> str:
    system = await create_system(client, org.owner_headers, name="Candidate Screener")
    for i in range(entries):
        response = await client.post(
            "/evidence",
            json=evidence(system["id"], payload={"n": i, "note": "ünïcode"}),
            headers={**org.owner_headers, "Idempotency-Key": f"pack-entry-{i:04d}"},
        )
        assert response.status_code == 201, response.text
    return str(system["id"])


async def test_audit_pack_is_signed_complete_and_verifiable(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    tmp_path: Path,
) -> None:
    org = await make_org("Acme")
    system_id = await pack_for(client, org)
    assert await container.evidence.create_checkpoints() == 1

    response = await client.get(f"/systems/{system_id}/audit-pack", headers=org.owner_headers)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    assert "annexa-audit-pack-candidate-screener-" in response.headers["content-disposition"]
    data = response.content

    files = read_pack(data)
    for name in (
        "README.md",
        "manifest.json",
        "manifest.sig",
        "public-key.pem",
        "SHA256SUMS",
        "system.json",
        "assessments.json",
        "obligations.json",
        "registration.json",
        "transparency.json",
        "monitoring.json",
        "incidents.json",
        "audit-log.json",
        "evidence/entries.jsonl",
        "evidence/checkpoints.json",
        "evidence/verification.json",
        "documents/annex_iv.pdf",
        "documents/annex_iv.md",
    ):
        assert name in files, name
    assert "supplier.json" not in files
    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == "annexa-audit-pack/1"
    assert manifest["system"]["name"] == "Candidate Screener"
    assert manifest["organisation"]["name"] == "Acme"
    assert manifest["evidence"]["entries"] == 3
    assert manifest["key_id"] == container.signer.key_id
    assert response.headers["x-annexa-manifest-sha256"]
    assert len(files["evidence/entries.jsonl"].splitlines()) == 3
    assert "ünïcode" in files["evidence/entries.jsonl"].decode()
    assert files["documents/annex_iv.pdf"].startswith(b"%PDF")

    report = verify_pack(data, container.signer.public_keys)
    assert report.valid, report.problems
    assert report.trusted_key is True
    assert report.evidence_entries == 3 and report.checkpoints_verified == 1

    checked = await client.post(
        "/audit-packs/verify",
        files={"file": ("pack.zip", data, "application/zip")},
        headers=org.owner_headers,
    )
    assert checked.status_code == 200
    body = checked.json()
    assert body["valid"] and body["signed_by_this_server"] and body["evidence_entries"] == 3

    log = await client.get(
        "/audit-events", params={"action": "audit_pack"}, headers=org.owner_headers
    )
    assert (
        log.json()[0]["details"]["manifest_sha256"] == response.headers["x-annexa-manifest-sha256"]
    )

    if shutil.which("openssl") and shutil.which("sha256sum"):
        zipfile.ZipFile(io.BytesIO(data)).extractall(tmp_path)
        (root,) = list(tmp_path.iterdir())
        sums = subprocess.run(
            ["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=root, capture_output=True
        )
        assert sums.returncode == 0, sums.stdout + sums.stderr
        signature = subprocess.run(
            [
                "openssl",
                "pkeyutl",
                "-verify",
                "-pubin",
                "-inkey",
                "public-key.pem",
                "-rawin",
                "-in",
                "manifest.json",
                "-sigfile",
                "manifest.sig",
            ],
            cwd=root,
            capture_output=True,
        )
        assert signature.returncode == 0, signature.stdout + signature.stderr


async def test_tampering_is_detected(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system_id = await pack_for(client, org)
    data = (await client.get(f"/systems/{system_id}/audit-pack", headers=org.owner_headers)).content
    trusted = container.signer.public_keys

    changed = rewrite(data, "system.json", b'{"name": "Something else"}')
    report = verify_pack(changed, trusted)
    assert not report.valid
    assert any("system.json has been changed" in p for p in report.problems)

    files = read_pack(data)
    lines = files["evidence/entries.jsonl"].decode().splitlines()
    first = json.loads(lines[0])
    first["decision_outcome"] = "rejected"
    forged_entries = (json.dumps(first) + "\n" + "\n".join(lines[1:]) + "\n").encode()
    forged = rewrite(data, "evidence/entries.jsonl", forged_entries)
    assert not verify_pack(forged, trusted).valid

    manifest = json.loads(files["manifest.json"])
    manifest["system"]["name"] = "Renamed"
    resigned = rewrite(data, "manifest.json", json.dumps(manifest).encode())
    report = verify_pack(resigned, trusted)
    assert not report.signature_ok and not report.valid

    assert verify_pack(data, {"other": "key"}).trusted_key is False
    assert not verify_pack(b"not a zip").valid

    uploaded = await client.post(
        "/audit-packs/verify",
        files={"file": ("pack.zip", changed, "application/zip")},
        headers=org.owner_headers,
    )
    assert uploaded.status_code == 200 and uploaded.json()["valid"] is False


async def test_audit_pack_permissions_and_isolation(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    acme = await make_org("Acme")
    other = await make_org("Globex")
    system_id = await pack_for(client, acme, entries=1)

    assert (
        await client.get(f"/systems/{system_id}/audit-pack", headers=other.owner_headers)
    ).status_code == 404

    auditor = await make_user(acme, Role.AUDITOR)
    as_auditor = await client.get(f"/systems/{system_id}/audit-pack", headers=auditor)
    assert as_auditor.status_code == 200
    assert "audit-log.json" in read_pack(as_auditor.content)

    engineer = await make_user(acme, Role.ENGINEER)
    as_engineer = await client.get(f"/systems/{system_id}/audit-pack", headers=engineer)
    assert as_engineer.status_code == 200
    files = read_pack(as_engineer.content)
    assert "audit-log.json" not in files
    assert "audit log" in json.loads(files["manifest.json"])["omitted"][0]
    assert "Left out" in files["README.md"].decode()

    unauthenticated = await client.get(f"/systems/{system_id}/audit-pack")
    assert unauthenticated.status_code == 401


@pytest.mark.parametrize("name", ["../escape.json", "/abs.json"])
def test_unsafe_zip_paths_are_refused(name: str) -> None:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(name, b"{}")
    report = verify_pack(out.getvalue())
    assert not report.valid and "unsafe path" in report.problems[0]


async def test_console_downloads_and_checks_a_pack(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system_id = await pack_for(client, org, entries=2)
    token = await sign_in(client, "owner@acme.test")

    page = (await client.get(f"/console/systems/{system_id}", headers=HTML)).text
    assert "Download audit pack" in page and "/console/audit-packs/check" in page

    download = await client.get(f"/console/systems/{system_id}/audit-pack")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"

    form = await client.get("/console/audit-packs/check", headers=HTML)
    assert form.status_code == 200 and "Check pack" in form.text

    checked = await client.post(
        "/console/audit-packs/verify",
        data={"csrf": token},
        files={"file": ("acme.zip", download.content, "application/zip")},
    )
    assert checked.status_code == 200, checked.text
    assert "Intact and signed by this server." in checked.text
    assert "2 entries, chain unbroken" in checked.text

    broken = await client.post(
        "/console/audit-packs/verify",
        data={"csrf": token},
        files={"file": ("broken.zip", rewrite(download.content, "system.json", b"{}"), "x")},
    )
    assert "This pack failed verification." in broken.text
    assert "system.json has been changed" in broken.text


async def test_command_line_verification(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    org = await make_org("Acme")
    system_id = await pack_for(client, org, entries=1)
    data = (await client.get(f"/systems/{system_id}/audit-pack", headers=org.owner_headers)).content
    pack = tmp_path / "pack.zip"
    pack.write_bytes(data)

    verify_pack_command(pack, server=None, public_key=[container.signer.public_key])
    out = capsys.readouterr().out
    assert "Trusted key:   yes" in out and "The pack is intact and signed." in out

    verify_pack_command(pack, server=None, public_key=None)
    assert "/.well-known/annexa-ledger-key" in capsys.readouterr().out

    pack.write_bytes(rewrite(data, "incidents.json", b"[]"))
    with pytest.raises(typer.Exit) as stopped:
        verify_pack_command(pack, server=None, public_key=None)
    assert stopped.value.exit_code == 1
    assert "incidents.json has been changed" in capsys.readouterr().out
