from collections.abc import Awaitable, Callable

from httpx import AsyncClient

from annexa.identity.domain.entities import Role
from tests.integration.conftest import PASSWORD, Org


async def test_login_and_me(client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]) -> None:
    org = await make_org("Acme")
    me = await client.get("/auth/me", headers=org.owner_headers)
    assert me.status_code == 200
    assert me.json()["tenant_id"] == org.tenant_id
    assert me.json()["role"] == "owner"


async def test_wrong_password_and_unknown_user_look_the_same(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    wrong = await client.post(
        "/auth/token", json={"email": "owner@acme.test", "password": "x" * 12}
    )
    unknown = await client.post("/auth/token", json={"email": "no@acme.test", "password": "x" * 12})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]


async def test_login_is_rate_limited(client: AsyncClient) -> None:
    statuses = [
        (
            await client.post("/auth/token", json={"email": "a@b.test", "password": "y" * 12})
        ).status_code
        for _ in range(6)
    ]
    assert statuses[-1] == 429


async def test_admin_cannot_create_owner_and_auditor_cannot_manage_users(
    client: AsyncClient,
    make_org: Callable[[str], Awaitable[Org]],
    make_user: Callable[[Org, Role], Awaitable[dict[str, str]]],
) -> None:
    org = await make_org("Acme")
    admin = await make_user(org, Role.ADMIN)
    auditor = await make_user(org, Role.AUDITOR)
    owner_attempt = await client.post(
        "/users",
        json={"email": "o2@acme.test", "role": "owner", "password": PASSWORD},
        headers=admin,
    )
    assert owner_attempt.status_code == 403
    listing = await client.get("/users", headers=auditor)
    assert listing.status_code == 403


async def test_api_key_lifecycle(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    bad = await client.post(
        "/api-keys", json={"name": "ci", "scopes": ["users:manage"]}, headers=org.owner_headers
    )
    assert bad.status_code == 422
    created = await client.post(
        "/api-keys", json={"name": "ci", "scopes": ["systems:read"]}, headers=org.owner_headers
    )
    assert created.status_code == 201
    key = created.json()["key"]
    assert key.startswith("ank_")
    assert (await client.get("/systems", headers={"X-API-Key": key})).status_code == 200
    forbidden = await client.post(
        "/systems", json={"name": "x"}, headers={"Authorization": f"Bearer {key}"}
    )
    assert forbidden.status_code == 403
    listed = await client.get("/api-keys", headers=org.owner_headers)
    assert "key" not in listed.json()[0]
    revoked = await client.delete(f"/api-keys/{created.json()['id']}", headers=org.owner_headers)
    assert revoked.status_code == 204
    assert (await client.get("/systems", headers={"X-API-Key": key})).status_code == 401
