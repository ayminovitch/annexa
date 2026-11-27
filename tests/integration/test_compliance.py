import base64
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import asyncpg
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from httpx import AsyncClient

from annexa.entrypoints.di import Container
from annexa.entrypoints.worker import apply_retention
from annexa.evidence.domain.ledger import checkpoint_message
from annexa.identity.domain.entities import Role
from annexa.shared.domain.ids import SystemId, TenantId
from tests.integration.conftest import OWNER_URL, Org, _plain
from tests.integration.test_evidence import evidence
from tests.integration.test_register import create_system


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


async def write(client: AsyncClient, headers: dict[str, str], system_id: str, n: int) -> None:
    response = await client.post(
        "/evidence",
        json=evidence(system_id, payload={"n": n}),
        headers={**headers, "Idempotency-Key": f"entry-{system_id}-{n}"},
    )
    assert response.status_code == 201, response.text


async def test_signed_checkpoints_verify_and_survive_purge(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    headers = org.owner_headers
    system = await create_system(client, headers)
    for n in range(4):
        await write(client, headers, system["id"], n)

    assert await container.evidence.create_checkpoints() == 1
    assert await container.evidence.create_checkpoints() == 0
    checkpoints = (
        await client.get(f"/systems/{system['id']}/ledger/checkpoints", headers=headers)
    ).json()
    assert [c["sequence_no"] for c in checkpoints] == [4]
    key = (await client.get("/.well-known/annexa-ledger-key")).json()
    assert key["key_id"] == checkpoints[0]["key_id"]
    message = checkpoint_message(
        tenant_id=TenantId(uuid.UUID(org.tenant_id)),
        system_id=SystemId(uuid.UUID(system["id"])),
        sequence_no=4,
        head_hash=checkpoints[0]["head_hash"],
        merkle_root=checkpoints[0]["merkle_root"],
        created_at=datetime.fromisoformat(checkpoints[0]["created_at"]),
        key_id=key["key_id"],
    )
    Ed25519PublicKey.from_public_bytes(_unb64(key["public_key"])).verify(
        _unb64(checkpoints[0]["signature"]), message
    )

    verified = (await client.get(f"/systems/{system['id']}/ledger/verify", headers=headers)).json()
    assert verified["valid"] is True and verified["checkpoints_verified"] == 1

    await write(client, headers, system["id"], 99)
    assert await container.evidence.purge_expired(timedelta(0)) == 4
    after = (await client.get(f"/systems/{system['id']}/ledger/verify", headers=headers)).json()
    assert after["valid"] is True
    assert after["first_sequence"] == 5 and after["entry_count"] == 1

    await container.evidence.create_checkpoints()
    assert await container.evidence.purge_expired(timedelta(0)) == 1
    await write(client, headers, system["id"], 100)
    resumed = (await client.get(f"/systems/{system['id']}/ledger/verify", headers=headers)).json()
    assert resumed["valid"] is True and resumed["first_sequence"] == 6


async def test_forged_checkpoint_is_reported(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    for n in range(2):
        await write(client, org.owner_headers, system["id"], n)
    await container.evidence.create_checkpoints()
    conn = await asyncpg.connect(_plain(OWNER_URL or ""))
    try:
        await conn.execute("SET app.rls_bypass = 'on'")
        await conn.execute("UPDATE ledger_checkpoints SET merkle_root = repeat('0', 64)")
    finally:
        await conn.close()
    report = (
        await client.get(f"/systems/{system['id']}/ledger/verify", headers=org.owner_headers)
    ).json()
    assert report["valid"] is False and len(report["checkpoint_failures"]) == 1


async def test_retention_job_runs(container: Container) -> None:
    removed = await apply_retention(container)
    assert set(removed) == {"evidence", "audit_events"}


async def test_audit_trail_records_actions_and_is_append_only(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    engineer = await make_user(org, Role.ENGINEER)
    system = await create_system(client, org.owner_headers)
    await client.post(f"/systems/{system['id']}/retire", headers=org.owner_headers)

    denied = await client.get("/audit-events", headers=engineer)
    assert denied.status_code == 403
    events = (await client.get("/audit-events", headers=org.owner_headers)).json()
    actions = [e["action"] for e in events]
    assert {"user.created", "system.created", "system.retired"} <= set(actions)
    created = next(e for e in events if e["action"] == "system.created")
    assert created["actor"].startswith("user:") and created["request_id"]
    only = (
        await client.get(
            "/audit-events", params={"target_id": system["id"]}, headers=org.owner_headers
        )
    ).json()
    assert {e["target_id"] for e in only} == {system["id"]}

    conn = await asyncpg.connect(_plain(OWNER_URL or ""))
    try:
        await conn.execute("SET app.rls_bypass = 'on'")
        with pytest.raises(asyncpg.PostgresError):
            await conn.execute("UPDATE audit_events SET action = 'x'")
        with pytest.raises(asyncpg.PostgresError):
            await conn.execute("DELETE FROM audit_events")
    finally:
        await conn.close()


async def test_erase_user_removes_personal_data(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    engineer = await make_user(org, Role.ENGINEER)
    me = (await client.get("/auth/me", headers=engineer)).json()
    erased = await client.post(f"/users/{me['subject_id']}/erase", headers=org.owner_headers)
    assert erased.status_code == 204
    users = (await client.get("/users", headers=org.owner_headers)).json()
    target = next(u for u in users if u["id"] == me["subject_id"])
    assert target["email"].endswith(".invalid") and target["is_active"] is False
    assert (await client.get("/auth/me", headers=engineer)).status_code == 401


async def test_incident_deadlines_and_lifecycle(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    aware = datetime.now(UTC) - timedelta(days=3)
    opened = await client.post(
        f"/systems/{system['id']}/incidents",
        json={
            "title": "Outage in grid balancing",
            "severity": "critical_infrastructure",
            "occurred_at": (aware - timedelta(hours=1)).isoformat(),
            "aware_at": aware.isoformat(),
        },
        headers=org.owner_headers,
    )
    assert opened.status_code == 201, opened.text
    incident = opened.json()
    due = datetime.fromisoformat(incident["report_due_at"])
    assert due - aware == timedelta(days=2)
    assert incident["overdue"] is True and incident["status"] == "open"

    bad = await client.post(
        f"/systems/{system['id']}/incidents",
        json={
            "title": "x",
            "severity": "serious",
            "occurred_at": aware.isoformat(),
            "aware_at": (aware - timedelta(days=1)).isoformat(),
        },
        headers=org.owner_headers,
    )
    assert bad.status_code == 422

    reported = await client.post(
        f"/incidents/{incident['id']}/report",
        json={"authority": "Bundesnetzagentur", "reference": "BNA-1"},
        headers=org.owner_headers,
    )
    assert reported.json()["status"] == "reported" and reported.json()["overdue"] is False
    closed = await client.post(
        f"/incidents/{incident['id']}/close",
        json={"resolution": "Model rolled back"},
        headers=org.owner_headers,
    )
    assert closed.json()["status"] == "closed"
    listing = await client.get("/incidents", params={"status": "closed"}, headers=org.owner_headers)
    assert [i["id"] for i in listing.json()] == [incident["id"]]


async def test_article_6_3_exemption_path(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    officer = await make_user(org, Role.COMPLIANCE_OFFICER)
    system = await create_system(client, org.owner_headers)
    assessment = (
        await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    ).json()
    url = f"/systems/{system['id']}/assessments/{assessment['id']}/decision"
    rationale = "The system only formats CVs for a human recruiter and never ranks or filters."

    short = await client.post(
        url,
        json={
            "approve": True,
            "note": "6(3)",
            "risk_tier": "minimal_risk",
            "article_6_3_rationale": "too short",
        },
        headers=officer,
    )
    assert short.status_code == 422
    profiling = await client.post(
        url,
        json={
            "approve": True,
            "note": "6(3)",
            "risk_tier": "minimal_risk",
            "article_6_3_rationale": rationale,
            "profiles_natural_persons": True,
        },
        headers=officer,
    )
    assert profiling.status_code == 422
    ok = await client.post(
        url,
        json={
            "approve": True,
            "note": "6(3)",
            "risk_tier": "minimal_risk",
            "article_6_3_rationale": rationale,
        },
        headers=officer,
    )
    assert ok.status_code == 200, ok.text
    approved = (await client.get(f"/systems/{system['id']}", headers=officer)).json()
    assert approved["article_6_3_exempt"] is True and approved["risk_tier"] == "minimal_risk"
    obligations = (await client.get(f"/systems/{system['id']}/obligations", headers=officer)).json()
    assert "OBL-ART6-3-DOCUMENT" in {o["id"] for o in obligations["obligations"]}


async def test_registration_export_and_rulepack_impact(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    officer = await make_user(org, Role.COMPLIANCE_OFFICER)
    system = await create_system(client, org.owner_headers)
    assessment = (
        await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    ).json()
    await client.post(
        f"/systems/{system['id']}/assessments/{assessment['id']}/decision",
        json={"approve": True, "note": "Provider of an HR model", "provider_role": "provider"},
        headers=officer,
    )
    export = (await client.get(f"/systems/{system['id']}/registration", headers=officer)).json()
    assert export["applicable"] is True
    assert export["record"]["annex_viii_section"] == "A"
    assert "provider_address" in export["missing"]

    impact = (await client.get("/compliance/rulepack-impact", headers=officer)).json()
    assert impact == []


async def test_tenant_export_and_delete(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    other = await make_org("Other")
    officer = await make_user(org, Role.COMPLIANCE_OFFICER)
    system = await create_system(client, org.owner_headers)
    await write(client, org.owner_headers, system["id"], 1)

    assert (await client.get("/tenant/export", headers=officer)).status_code == 403
    export = await client.get("/tenant/export", headers=org.owner_headers)
    assert export.status_code == 200
    lines: list[dict[str, Any]] = [json.loads(line) for line in export.text.splitlines()]
    kinds = {line["type"] for line in lines}
    assert {"tenant", "user", "ai_system", "evidence"} <= kinds
    assert all("password_hash" not in json.dumps(line) for line in lines)

    wrong = await client.request(
        "DELETE", "/tenant", json={"confirm_name": "nope"}, headers=org.owner_headers
    )
    assert wrong.status_code == 422
    deleted = await client.request(
        "DELETE", "/tenant", json={"confirm_name": "Acme"}, headers=org.owner_headers
    )
    assert deleted.status_code == 204
    assert (await client.get("/systems", headers=org.owner_headers)).status_code == 401
    assert (await client.get("/systems", headers=other.owner_headers)).status_code == 200
