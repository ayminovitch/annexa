import base64
import hashlib
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlencode

from annexa.identity.application.ports import IdentityUnitOfWork
from annexa.identity.application.security import (
    TokenSettings,
    create_purpose_token,
    decode_purpose_token,
)
from annexa.identity.domain.entities import User
from annexa.shared.application.audit import AuditEvent
from annexa.shared.application.secrets import SecretCipher
from annexa.shared.domain.actor import Actor
from annexa.shared.domain.exceptions import AuthenticationError, NotFoundError
from annexa.shared.domain.ids import TenantId, UserId, generate_uuid
from annexa.shared.domain.time import Clock


@dataclass(frozen=True, kw_only=True)
class ProviderMetadata:
    authorization_endpoint: str
    token_endpoint: str
    jwks_uri: str


class OidcClient(Protocol):
    async def discover(self, issuer: str) -> ProviderMetadata: ...

    async def exchange_code(
        self,
        *,
        token_endpoint: str,
        code: str,
        redirect_uri: str,
        client_id: str,
        client_secret: str,
        code_verifier: str,
    ) -> str: ...

    async def verify_id_token(
        self, *, id_token: str, jwks_uri: str, issuer: str, client_id: str
    ) -> dict[str, Any]: ...


@dataclass(frozen=True, kw_only=True)
class LoginStart:
    authorization_url: str
    state_cookie: str


def _pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    return verifier, challenge.decode().rstrip("=")


class OidcService:
    def __init__(
        self,
        uow_factory: Callable[[TenantId | None], IdentityUnitOfWork],
        client: OidcClient,
        cipher: SecretCipher,
        clock: Clock,
        token_settings: TokenSettings,
        *,
        redirect_uri: str,
    ) -> None:
        self._uow_factory = uow_factory
        self._client = client
        self._cipher = cipher
        self._clock = clock
        self._tokens = token_settings
        self._redirect_uri = redirect_uri

    async def start(self, tenant_id: TenantId) -> LoginStart:
        async with self._uow_factory(tenant_id) as uow:
            config = await uow.oidc_configs.get(tenant_id)
        if config is None or not config.enabled:
            raise NotFoundError("Single sign-on is not configured for this organisation.")
        metadata = await self._client.discover(config.issuer)
        state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
        verifier, challenge = _pkce_pair()
        query = urlencode(
            {
                "response_type": "code",
                "client_id": config.client_id,
                "redirect_uri": self._redirect_uri,
                "scope": "openid email profile",
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            }
        )
        cookie = create_purpose_token(
            subject=state,
            tenant_id=str(tenant_id),
            purpose="oidc",
            clock=self._clock,
            settings=self._tokens,
            minutes=10,
            extra={"nonce": nonce, "verifier": verifier},
        )
        return LoginStart(
            authorization_url=f"{metadata.authorization_endpoint}?{query}",
            state_cookie=cookie,
        )

    async def finish(self, state_cookie: str | None, state: str, code: str) -> User:
        claims = decode_purpose_token(state_cookie or "", "oidc", self._tokens)
        if claims is None or not secrets.compare_digest(claims["sub"], state):
            raise AuthenticationError("Sign-in session expired or was tampered with.")
        tenant_id = TenantId(uuid.UUID(claims["tid"]))
        async with self._uow_factory(tenant_id) as uow:
            config = await uow.oidc_configs.get(tenant_id)
        if config is None or not config.enabled:
            raise NotFoundError("Single sign-on is not configured for this organisation.")
        metadata = await self._client.discover(config.issuer)
        id_token = await self._client.exchange_code(
            token_endpoint=metadata.token_endpoint,
            code=code,
            redirect_uri=self._redirect_uri,
            client_id=config.client_id,
            client_secret=self._cipher.decrypt(config.client_secret_encrypted),
            code_verifier=claims["verifier"],
        )
        identity = await self._client.verify_id_token(
            id_token=id_token,
            jwks_uri=metadata.jwks_uri,
            issuer=config.issuer,
            client_id=config.client_id,
        )
        if identity.get("nonce") != claims["nonce"]:
            raise AuthenticationError("Sign-in response did not match this session.")
        email = str(identity.get("email", "")).strip().lower()
        if not email or identity.get("email_verified") is False:
            raise AuthenticationError("Your identity provider did not share a verified e-mail.")
        if email.rsplit("@", 1)[-1] not in config.allowed_domains:
            raise AuthenticationError("Your e-mail domain is not allowed for this organisation.")

        async with self._uow_factory(None) as lookup:
            existing = await lookup.users.get_by_email(email)
        if existing is not None:
            if existing.tenant_id != tenant_id or not existing.is_active:
                raise AuthenticationError("This account cannot sign in here.")
            return existing
        user = User(
            id=UserId(generate_uuid()),
            tenant_id=tenant_id,
            email=email,
            role=config.default_role,
            created_at=self._clock.now(),
        )
        async with self._uow_factory(tenant_id) as uow:
            await uow.users.add(user, "!")
            await uow.audit.record(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor=Actor(kind="oidc", id=config.issuer),
                    action="user.provisioned",
                    target_type="user",
                    target_id=str(user.id),
                    details={"email": email, "role": user.role.value},
                )
            )
            await uow.commit()
        return user
