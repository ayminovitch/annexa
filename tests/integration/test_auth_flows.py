import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from httpx import AsyncClient
from sqlalchemy import select

from annexa.entrypoints.di import Container
from annexa.identity.application.oidc import ProviderMetadata
from annexa.identity.application.security import totp_code
from annexa.notifications.infrastructure.orm import OutboxMessageModel
from tests.integration.conftest import PASSWORD, Org


async def login(client: AsyncClient, email: str, password: str = PASSWORD) -> dict[str, Any]:
    response = await client.post("/auth/token", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    data: dict[str, Any] = response.json()
    return data


async def test_refresh_rotation_and_reuse_detection(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    first = await login(client, "owner@acme.test")
    rotated = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert rotated.status_code == 200
    second = rotated.json()
    assert second["refresh_token"] != first["refresh_token"]

    reuse = await client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})
    assert reuse.status_code == 401
    family_revoked = await client.post(
        "/auth/refresh", json={"refresh_token": second["refresh_token"]}
    )
    assert family_revoked.status_code == 401


async def test_logout_revokes_refresh_token(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    tokens = await login(client, "owner@acme.test")
    assert (
        await client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    ).status_code == 204
    after = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert after.status_code == 401


async def test_password_reset_flow(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    await make_org("Acme")
    tokens = await login(client, "owner@acme.test")
    unknown = await client.post("/auth/password-reset", json={"email": "nobody@acme.test"})
    assert unknown.status_code == 202
    assert (
        await client.post("/auth/password-reset", json={"email": "owner@acme.test"})
    ).status_code == 202
    async with container.uow(bypass=True) as uow:
        message = (
            await uow.session.execute(
                select(OutboxMessageModel).where(
                    OutboxMessageModel.event_type == "auth.password_reset"
                )
            )
        ).scalar_one()
    assert message.recipient == "owner@acme.test"
    token = parse_qs(urlsplit(message.payload["url"]).query)["token"][0]

    confirm = await client.post(
        "/auth/password-reset/confirm", json={"token": token, "new_password": "brand-new-password"}
    )
    assert confirm.status_code == 204
    again = await client.post(
        "/auth/password-reset/confirm", json={"token": token, "new_password": "another-password!"}
    )
    assert again.status_code == 401
    old = await client.post("/auth/token", json={"email": "owner@acme.test", "password": PASSWORD})
    assert old.status_code == 401
    await login(client, "owner@acme.test", "brand-new-password")
    stale = await client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert stale.status_code == 401


async def test_mfa_enrolment_and_login(
    client: AsyncClient, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    setup = (await client.post("/auth/mfa/setup", headers=org.owner_headers)).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    wrong = await client.post(
        "/auth/mfa/enable", json={"code": "000000"}, headers=org.owner_headers
    )
    assert wrong.status_code == 422
    enabled = await client.post(
        "/auth/mfa/enable",
        json={"code": totp_code(setup["secret"], datetime.now(UTC))},
        headers=org.owner_headers,
    )
    assert enabled.status_code == 200
    codes = enabled.json()["recovery_codes"]
    assert len(codes) == 10

    challenge = await login(client, "owner@acme.test")
    assert challenge["mfa_required"] is True and "access_token" not in challenge
    bad = await client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge["mfa_token"], "code": "123456"}
    )
    assert bad.status_code == 401
    ok = await client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge["mfa_token"], "code": codes[0]}
    )
    assert ok.status_code == 200 and ok.json()["access_token"]
    reused = await client.post(
        "/auth/mfa/verify", json={"mfa_token": challenge["mfa_token"], "code": codes[0]}
    )
    assert reused.status_code == 401


class FakeIdp:
    def __init__(self, email: str, nonce_override: str | None = None) -> None:
        self.email = email
        self.nonce_override = nonce_override
        self.nonce: str | None = None
        self.verifier: str | None = None

    async def discover(self, issuer: str) -> ProviderMetadata:
        return ProviderMetadata(
            authorization_endpoint=f"{issuer}/authorize",
            token_endpoint=f"{issuer}/token",
            jwks_uri=f"{issuer}/jwks",
        )

    async def exchange_code(self, **kwargs: str) -> str:
        self.verifier = kwargs["code_verifier"]
        return "id-token"

    async def verify_id_token(self, **_: str) -> dict[str, Any]:
        return {
            "email": self.email,
            "email_verified": True,
            "nonce": self.nonce_override or self.nonce,
        }


async def test_oidc_login_provisions_user(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    configured = await client.put(
        "/integrations/oidc",
        json={
            "issuer": "https://idp.acme.test",
            "client_id": "annexa",
            "client_secret": "s3cret",
            "allowed_domains": ["acme.test"],
            "default_role": "auditor",
        },
        headers=org.owner_headers,
    )
    assert configured.status_code == 204
    idp = FakeIdp("new.person@acme.test")
    container.oidc._client = idp

    start = await client.get(f"/auth/oidc/{org.tenant_id}/login")
    assert start.status_code == 302
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    idp.nonce = query["nonce"][0]
    client.cookies.set("annexa_oidc", start.cookies["annexa_oidc"], path="/auth/oidc")

    callback = await client.get(
        "/auth/oidc/callback", params={"state": query["state"][0], "code": "abc"}
    )
    assert callback.status_code == 303 and callback.headers["location"] == "/console"
    assert "annexa_session" in callback.cookies
    users = (await client.get("/users", headers=org.owner_headers)).json()
    provisioned = next(u for u in users if u["email"] == "new.person@acme.test")
    assert provisioned["role"] == "auditor"

    forged = await client.get("/auth/oidc/callback", params={"state": "other", "code": "abc"})
    assert forged.status_code == 401


async def test_oidc_rejects_foreign_domain(
    client: AsyncClient, container: Container, make_org: Callable[[str], Awaitable[Org]]
) -> None:
    org = await make_org("Acme")
    await client.put(
        "/integrations/oidc",
        json={
            "issuer": "https://idp.acme.test",
            "client_id": "annexa",
            "client_secret": "s",
            "allowed_domains": ["acme.test"],
        },
        headers=org.owner_headers,
    )
    idp = FakeIdp("intruder@evil.test")
    container.oidc._client = idp
    start = await client.get(f"/auth/oidc/{org.tenant_id}/login")
    query = parse_qs(urlsplit(start.headers["location"]).query)
    idp.nonce = query["nonce"][0]
    client.cookies.set("annexa_oidc", start.cookies["annexa_oidc"], path="/auth/oidc")
    response = await client.get(
        "/auth/oidc/callback", params={"state": query["state"][0], "code": "abc"}
    )
    assert response.status_code == 401


async def test_unconfigured_oidc_is_404(client: AsyncClient) -> None:
    assert (await client.get(f"/auth/oidc/{uuid.uuid4()}/login")).status_code == 404
