import asyncio
from collections.abc import Awaitable, Callable

import asyncpg
import pytest
from httpx import AsyncClient

from annexa.identity.domain.entities import Role
from tests.integration.conftest import OWNER_URL, Org
from tests.integration.test_register import create_system


def evidence(system_id: str, **overrides: object) -> dict[str, object]:
    return {
        "system_id": system_id,
        "model": "gpt-4.1-mini",
        "model_version": "2026-05",
        "latency_ms": 120,
        "tokens_used": 300,
        "decision_outcome": "shortlisted",
        "payload": {"candidate_ref": "c-1", "score": 0.82},
        **overrides,
    }


async def test_ingest_replay_and_key_reuse(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    headers = {**org.owner_headers, "Idempotency-Key": "decision-0001"}
    first = await client.post("/evidence", json=evidence(system["id"]), headers=headers)
    assert first.status_code == 201
    assert first.json()["sequence_no"] == 1
    replay = await client.post("/evidence", json=evidence(system["id"]), headers=headers)
    assert replay.status_code == 200 and replay.json()["deduplicated"] is True
    reused = await client.post(
        "/evidence", json=evidence(system["id"], decision_outcome="rejected"), headers=headers
    )
    assert reused.status_code == 409 and reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"

    auditor = await make_user(org, Role.AUDITOR)
    denied = await client.post(
        "/evidence",
        json=evidence(system["id"]),
        headers={**auditor, "Idempotency-Key": "decision-0002"},
    )
    assert denied.status_code == 403
    missing = await client.post(
        "/evidence",
        json=evidence("00000000-0000-0000-0000-000000000000"),
        headers={**org.owner_headers, "Idempotency-Key": "decision-0003"},
    )
    assert missing.status_code == 404


async def test_concurrent_writes_form_a_valid_chain(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    responses = await asyncio.gather(
        *(
            client.post(
                "/evidence",
                json=evidence(system["id"], payload={"n": i}),
                headers={**org.owner_headers, "Idempotency-Key": f"parallel-{i:04d}"},
            )
            for i in range(15)
        )
    )
    assert all(r.status_code == 201 for r in responses)
    assert sorted(r.json()["sequence_no"] for r in responses) == list(range(1, 16))
    verify = await client.get(f"/systems/{system['id']}/ledger/verify", headers=org.owner_headers)
    assert verify.json()["valid"] is True and verify.json()["entry_count"] == 15
    page = await client.get(
        f"/systems/{system['id']}/evidence?after_sequence=10&limit=3", headers=org.owner_headers
    )
    assert [e["sequence_no"] for e in page.json()] == [11, 12, 13]


async def test_concurrent_replays_of_one_key_store_one_entry(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    headers = {**org.owner_headers, "Idempotency-Key": "same-key-001"}
    responses = await asyncio.gather(
        *(client.post("/evidence", json=evidence(system["id"]), headers=headers) for _ in range(6))
    )
    assert sorted(r.status_code for r in responses) == [200] * 5 + [201]


async def test_ledger_is_append_only_and_tampering_is_detected(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    for i in range(3):
        await client.post(
            "/evidence",
            json=evidence(system["id"], payload={"n": i}),
            headers={**org.owner_headers, "Idempotency-Key": f"tamper-{i:04d}"},
        )
    assert OWNER_URL is not None
    conn = await asyncpg.connect(OWNER_URL.replace("+asyncpg", ""))
    try:
        await conn.execute("SELECT set_config('app.rls_bypass', 'on', false)")
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await conn.execute("UPDATE evidence_entries SET decision_outcome = 'x'")
        await conn.execute(
            "ALTER TABLE evidence_entries DISABLE TRIGGER evidence_entries_append_only"
        )
        await conn.execute(
            "UPDATE evidence_entries SET payload = '{\"n\": 99}' WHERE sequence_no = 2"
        )
        await conn.execute(
            "ALTER TABLE evidence_entries ENABLE TRIGGER evidence_entries_append_only"
        )
    finally:
        await conn.close()
    verify = await client.get(f"/systems/{system['id']}/ledger/verify", headers=org.owner_headers)
    assert verify.json()["valid"] is False
    assert verify.json()["broken_at_sequence"] == 2


async def test_api_key_can_write_evidence(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    key = (
        await client.post(
            "/api-keys",
            json={"name": "sdk", "scopes": ["evidence:write"]},
            headers=org.owner_headers,
        )
    ).json()["key"]
    response = await client.post(
        "/evidence",
        json=evidence(system["id"]),
        headers={"Authorization": f"Bearer {key}", "Idempotency-Key": "sdk-key-0001"},
    )
    assert response.status_code == 201
