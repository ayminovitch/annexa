from datetime import datetime
from typing import Protocol

from annexa.identity.domain.entities import (
    ApiKey,
    AuthToken,
    AuthTokenKind,
    MfaState,
    OidcConfig,
    Tenant,
    User,
)
from annexa.shared.application.audit import AuditTrail
from annexa.shared.application.uow import UnitOfWork
from annexa.shared.domain.ids import ApiKeyId, TenantId, UserId


class TenantRepository(Protocol):
    async def add(self, tenant: Tenant, webhook_secret_encrypted: str) -> None: ...

    async def get(self, tenant_id: TenantId) -> Tenant | None: ...

    async def get_webhook_secret(self, tenant_id: TenantId) -> str | None: ...

    async def set_webhook_secret(self, tenant_id: TenantId, encrypted_secret: str) -> None: ...

    async def delete(self, tenant_id: TenantId) -> None: ...


class UserRepository(Protocol):
    async def add(self, user: User, password_hash: str) -> None: ...

    async def get(self, user_id: UserId) -> User | None: ...

    async def get_credentials(self, email: str) -> tuple[User, str] | None: ...

    async def update_password_hash(self, user_id: UserId, password_hash: str) -> None: ...

    async def list_all(self, limit: int, offset: int) -> list[User]: ...

    async def email_exists(self, email: str) -> bool: ...

    async def set_active(self, user_id: UserId, active: bool) -> None: ...

    async def get_by_email(self, email: str) -> User | None: ...

    async def get_mfa(self, user_id: UserId) -> MfaState: ...

    async def set_mfa(
        self,
        user_id: UserId,
        *,
        secret_encrypted: str | None,
        enabled: bool,
        recovery_code_hashes: list[str],
    ) -> None: ...

    async def set_mfa_step(self, user_id: UserId, step: int) -> None: ...

    async def set_recovery_hashes(self, user_id: UserId, hashes: list[str]) -> None: ...

    async def erase(self, user_id: UserId, at: datetime) -> None: ...


class AuthTokenRepository(Protocol):
    async def add(
        self,
        *,
        token_hash: str,
        tenant_id: TenantId,
        user_id: UserId,
        kind: AuthTokenKind,
        family_id: str,
        expires_at: datetime,
        created_at: datetime,
    ) -> str: ...

    async def get_by_hash(self, kind: AuthTokenKind, token_hash: str) -> AuthToken | None: ...

    async def revoke(self, token_id: str, at: datetime) -> bool: ...

    async def revoke_family(self, family_id: str, at: datetime) -> None: ...

    async def revoke_user(self, user_id: UserId, at: datetime) -> None: ...


class OidcConfigRepository(Protocol):
    async def get(self, tenant_id: TenantId) -> OidcConfig | None: ...

    async def put(self, config: OidcConfig) -> None: ...


class ApiKeyRepository(Protocol):
    async def add(self, key: ApiKey) -> None: ...

    async def get_by_prefix(self, prefix: str) -> ApiKey | None: ...

    async def list_all(self) -> list[ApiKey]: ...

    async def revoke(self, key_id: ApiKeyId, at: datetime) -> bool: ...

    async def touch(self, key_id: ApiKeyId, at: datetime) -> None: ...


class MessageQueue(Protocol):
    async def enqueue_direct(
        self,
        *,
        tenant_id: TenantId,
        event_type: str,
        recipient: str,
        payload: dict[str, str],
    ) -> None: ...


class SecretCipher(Protocol):
    def encrypt(self, plaintext: str) -> str: ...

    def decrypt(self, token: str) -> str: ...


class IdentityUnitOfWork(UnitOfWork, Protocol):
    @property
    def tenants(self) -> TenantRepository: ...

    @property
    def users(self) -> UserRepository: ...

    @property
    def api_keys(self) -> ApiKeyRepository: ...

    @property
    def auth_tokens(self) -> AuthTokenRepository: ...

    @property
    def oidc_configs(self) -> OidcConfigRepository: ...

    @property
    def audit(self) -> AuditTrail: ...

    @property
    def outbox(self) -> MessageQueue: ...
