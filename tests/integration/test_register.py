import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
from httpx import AsyncClient

from annexa.entrypoints.di import Container
from annexa.identity.domain.entities import Role
from tests.integration.conftest import APP_URL, Org


async def create_system(
    client: AsyncClient, headers: dict[str, str], **body: object
) -> dict[str, Any]:
    response = await client.post(
        "/systems",
        json={"name": "Candidate Screener", "description": "Ranks job applicants by CV", **body},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


async def test_crud_and_conflicts(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers, repository="acme/hr-app")
    dup = await client.post(
        "/systems", json={"name": "candidate screener"}, headers=org.owner_headers
    )
    assert dup.status_code == 409 and dup.json()["code"] == "SYSTEM_NAME_TAKEN"

    updated = await client.patch(
        f"/systems/{system['id']}",
        json={"version": system["version"], "description": "Ranks applicants for retail roles"},
        headers=org.owner_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == system["version"] + 1
    assert updated.json()["repository"] == "acme/hr-app"

    stale = await client.patch(
        f"/systems/{system['id']}",
        json={"version": system["version"], "name": "Other"},
        headers=org.owner_headers,
    )
    assert stale.status_code == 409

    bad_repo = await client.post(
        "/systems", json={"name": "B", "repository": "../etc"}, headers=org.owner_headers
    )
    assert bad_repo.status_code == 422

    page = await client.get("/systems?limit=1", headers=org.owner_headers)
    assert page.json()["total"] == 1


async def test_assessment_review_flow(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    engineer = await make_user(org, Role.ENGINEER)
    officer = await make_user(org, Role.COMPLIANCE_OFFICER)
    system = await create_system(client, engineer)

    requested = await client.post(f"/systems/{system['id']}/assessments", headers=engineer)
    assert requested.status_code == 201
    assessment = requested.json()
    assert assessment["status"] == "pending_review"
    assert assessment["proposal"]["risk_tier"] == "high_risk"
    assert (await client.get(f"/systems/{system['id']}", headers=engineer)).json()[
        "state"
    ] == "in_review"
    again = await client.post(f"/systems/{system['id']}/assessments", headers=engineer)
    assert again.status_code == 409

    url = f"/systems/{system['id']}/assessments/{assessment['id']}/decision"
    denied = await client.post(url, json={"approve": True, "note": "ok"}, headers=engineer)
    assert denied.status_code == 403

    decided = await client.post(
        url,
        json={"approve": True, "note": "We deploy a vendor model", "provider_role": "deployer"},
        headers=officer,
    )
    assert decided.status_code == 200
    assert decided.json()["overridden"] is True
    approved = (await client.get(f"/systems/{system['id']}", headers=officer)).json()
    assert approved["state"] == "approved"
    assert approved["provider_role"] == "deployer"

    obligations = (await client.get(f"/systems/{system['id']}/obligations", headers=officer)).json()
    ids = {o["id"] for o in obligations["obligations"]}
    assert {"OBL-HR-DEPLOYER", "OBL-HR-FRIA"} <= ids
    assert "OBL-HR-QMS" not in ids

    document = await client.get(f"/systems/{system['id']}/documents/annex_iv", headers=officer)
    assert document.status_code == 200
    assert document.headers["content-type"].startswith("text/markdown")
    assert "We deploy a vendor model" in document.text
    assert int(document.headers["x-annexa-gaps"]) > 0
    word = await client.get(
        f"/systems/{system['id']}/documents/fria", params={"format": "docx"}, headers=officer
    )
    assert word.status_code == 200
    assert word.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert word.content.startswith(b"PK")
    assert "attachment" in word.headers["content-disposition"]
    assert ".docx" in word.headers["content-disposition"]
    pdf = await client.get(
        f"/systems/{system['id']}/documents/annex_iv", params={"format": "pdf"}, headers=officer
    )
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF-")
    bad_format = await client.get(
        f"/systems/{system['id']}/documents/annex_iv", params={"format": "odt"}, headers=officer
    )
    assert bad_format.status_code == 422
    registration = await client.get(
        f"/systems/{system['id']}/registration", params={"format": "docx"}, headers=officer
    )
    assert registration.content.startswith(b"PK")
    unknown = await client.get(f"/systems/{system['id']}/documents/nope", headers=officer)
    assert unknown.status_code == 422


async def test_rejection_returns_system_to_draft(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    assessment = (
        await client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
    ).json()
    rejected = await client.post(
        f"/systems/{system['id']}/assessments/{assessment['id']}/decision",
        json={"approve": False, "note": "Description is too vague"},
        headers=org.owner_headers,
    )
    assert rejected.json()["status"] == "rejected"
    assert (await client.get(f"/systems/{system['id']}", headers=org.owner_headers)).json()[
        "state"
    ] == "draft"


async def test_tenants_cannot_see_each_other(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    acme, globex = await make_org("Acme"), await make_org("Globex")
    system = await create_system(client, acme.owner_headers)
    assert (
        await client.get(f"/systems/{system['id']}", headers=globex.owner_headers)
    ).status_code == 404
    assert (await client.get("/systems", headers=globex.owner_headers)).json()["total"] == 0
    hijack = await client.patch(
        f"/systems/{system['id']}", json={"version": 1, "name": "x"}, headers=globex.owner_headers
    )
    assert hijack.status_code == 404


async def test_row_level_security_blocks_unscoped_sql(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    acme = await make_org("Acme")
    globex = await make_org("Globex")
    await create_system(client, acme.owner_headers)
    assert APP_URL is not None
    conn = await asyncpg.connect(APP_URL.replace("+asyncpg", ""))
    try:
        assert await conn.fetchval("SELECT count(*) FROM ai_systems") == 0
        async with conn.transaction():
            await conn.execute(
                "SELECT set_config('app.current_tenant', $1, true)", globex.tenant_id
            )
            assert await conn.fetchval("SELECT count(*) FROM ai_systems") == 0
        async with conn.transaction():
            await conn.execute("SELECT set_config('app.current_tenant', $1, true)", acme.tenant_id)
            assert await conn.fetchval("SELECT count(*) FROM ai_systems") == 1
            insert_for_other_tenant = conn.execute(
                "INSERT INTO ai_systems (id, tenant_id, name, description, owner_id, state, "
                "provider_role, risk_tier, version, created_at, updated_at) "
                "SELECT $1, $2, 'x', '', owner_id, state, provider_role, risk_tier, 1, "
                "now(), now() "
                "FROM ai_systems LIMIT 1",
                uuid.uuid4(),
                uuid.UUID(globex.tenant_id),
            )
            try:
                await insert_for_other_tenant
                raised = False
            except asyncpg.InsufficientPrivilegeError:
                raised = True
            assert raised
    finally:
        await conn.close()


async def test_concurrent_assessment_requests_only_one_wins(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    system = await create_system(client, org.owner_headers)
    results = await asyncio.gather(
        *(
            client.post(f"/systems/{system['id']}/assessments", headers=org.owner_headers)
            for _ in range(5)
        )
    )
    assert sorted(r.status_code for r in results).count(201) == 1


async def test_four_eyes_rule_blocks_self_approval(
    client: AsyncClient,
    container: Container,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    container.register._four_eyes = True
    org = await make_org("Acme")
    officer = await make_user(org, Role.COMPLIANCE_OFFICER)
    system = await create_system(client, officer)
    assessment = (await client.post(f"/systems/{system['id']}/assessments", headers=officer)).json()
    url = f"/systems/{system['id']}/assessments/{assessment['id']}/decision"
    own = await client.post(url, json={"approve": True, "note": "mine"}, headers=officer)
    assert own.status_code == 403
    other = await client.post(url, json={"approve": True, "note": "ok"}, headers=org.owner_headers)
    assert other.status_code == 200
