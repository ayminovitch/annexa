import uuid
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    String,
    Text,
    delete,
    func,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.identity.application.ports import (
    ApiKeyRepository,
    AuthTokenRepository,
    OidcConfigRepository,
    TenantRepository,
    UserRepository,
)
from annexa.identity.domain.entities import (
    ApiKey,
    AuthToken,
    AuthTokenKind,
    MfaState,
    OidcConfig,
    Permission,
    Role,
    Tenant,
    User,
)
from annexa.shared.application.secrets import SecretCipher
from annexa.shared.domain.ids import ApiKeyId, TenantId, UserId
from annexa.shared.infrastructure.database import Base, TenantScoped, values_enum


class TenantModel(Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    webhook_secret_encrypted: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class UserModel(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[Role] = mapped_column(values_enum(Role, "user_role"))
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    mfa_secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, server_default="false")
    mfa_last_step: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    recovery_code_hashes: Mapped[list[str]] = mapped_column(ARRAY(String(64)), server_default="{}")
    erased_at: Mapped[datetime | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class AuthTokenModel(Base):
    __tablename__ = "auth_tokens"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[AuthTokenKind] = mapped_column(values_enum(AuthTokenKind, "auth_token_kind"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    expires_at: Mapped[datetime] = mapped_column()
    created_at: Mapped[datetime] = mapped_column()
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)


class OidcConfigModel(Base):
    __tablename__ = "oidc_configs"

    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True
    )
    issuer: Mapped[str] = mapped_column(String(300))
    client_id: Mapped[str] = mapped_column(String(300))
    client_secret_encrypted: Mapped[str] = mapped_column(Text)
    allowed_domains: Mapped[list[str]] = mapped_column(ARRAY(String(255)))
    default_role: Mapped[Role] = mapped_column(values_enum(Role, "user_role"))
    enabled: Mapped[bool] = mapped_column(Boolean)


class ApiKeyModel(Base):
    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tenants.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    prefix: Mapped[str] = mapped_column(String(32), unique=True)
    secret_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list[str]] = mapped_column(ARRAY(String(64)))
    created_by: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column()
    last_used_at: Mapped[datetime | None] = mapped_column(nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(nullable=True)


def _user(row: UserModel) -> User:
    return User(
        id=UserId(row.id),
        tenant_id=TenantId(row.tenant_id),
        email=row.email,
        role=row.role,
        is_active=row.is_active,
        mfa_enabled=row.mfa_enabled,
        created_at=row.created_at,
    )


def _api_key(row: ApiKeyModel) -> ApiKey:
    return ApiKey(
        id=ApiKeyId(row.id),
        tenant_id=TenantId(row.tenant_id),
        name=row.name,
        prefix=row.prefix,
        secret_hash=row.secret_hash,
        scopes=frozenset(Permission(s) for s in row.scopes),
        created_by=UserId(row.created_by),
        created_at=row.created_at,
        last_used_at=row.last_used_at,
        revoked_at=row.revoked_at,
    )


class SqlAlchemyTenantRepository(TenantRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, tenant: Tenant, webhook_secret_encrypted: str) -> None:
        self._session.add(
            TenantModel(
                id=tenant.id,
                name=tenant.name,
                webhook_secret_encrypted=webhook_secret_encrypted,
                created_at=tenant.created_at,
                updated_at=tenant.created_at,
            )
        )
        await self._session.flush()

    async def get(self, tenant_id: TenantId) -> Tenant | None:
        row = await self._session.get(TenantModel, tenant_id)
        if row is None:
            return None
        return Tenant(id=TenantId(row.id), name=row.name, created_at=row.created_at)

    async def get_webhook_secret(self, tenant_id: TenantId) -> str | None:
        result = await self._session.execute(
            select(TenantModel.webhook_secret_encrypted).where(TenantModel.id == tenant_id)
        )
        return result.scalar_one_or_none()

    async def set_webhook_secret(self, tenant_id: TenantId, encrypted_secret: str) -> None:
        await self._session.execute(
            update(TenantModel)
            .where(TenantModel.id == tenant_id)
            .values(webhook_secret_encrypted=encrypted_secret)
        )

    async def delete(self, tenant_id: TenantId) -> None:
        await self._session.execute(
            text("SELECT set_config('app.allow_evidence_purge', 'on', true)")
        )
        await self._session.execute(delete(TenantModel).where(TenantModel.id == tenant_id))


class SqlAlchemyUserRepository(TenantScoped, UserRepository):
    async def add(self, user: User, password_hash: str) -> None:
        self._session.add(
            UserModel(
                id=user.id,
                tenant_id=user.tenant_id,
                email=user.email,
                password_hash=password_hash,
                role=user.role,
                is_active=user.is_active,
                created_at=user.created_at,
                updated_at=user.created_at,
            )
        )
        await self._session.flush()

    async def get(self, user_id: UserId) -> User | None:
        result = await self._session.execute(
            self._scope(select(UserModel).where(UserModel.id == user_id), UserModel.tenant_id)
        )
        row = result.scalar_one_or_none()
        return _user(row) if row is not None else None

    async def get_credentials(self, email: str) -> tuple[User, str] | None:
        result = await self._session.execute(select(UserModel).where(UserModel.email == email))
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return _user(row), row.password_hash

    async def update_password_hash(self, user_id: UserId, password_hash: str) -> None:
        await self._session.execute(
            update(UserModel).where(UserModel.id == user_id).values(password_hash=password_hash)
        )

    async def list_all(self, limit: int, offset: int) -> list[User]:
        result = await self._session.execute(
            self._scope(select(UserModel).order_by(UserModel.created_at), UserModel.tenant_id)
            .limit(limit)
            .offset(offset)
        )
        return [_user(r) for r in result.scalars()]

    async def email_exists(self, email: str) -> bool:
        result = await self._session.execute(
            select(UserModel.id).where(UserModel.email == email).limit(1)
        )
        return result.first() is not None

    async def set_active(self, user_id: UserId, active: bool) -> None:
        await self._session.execute(
            self._scope(
                update(UserModel).where(UserModel.id == user_id), UserModel.tenant_id
            ).values(is_active=active)
        )

    async def get_by_email(self, email: str) -> User | None:
        result = await self._session.execute(
            self._scope(select(UserModel).where(UserModel.email == email), UserModel.tenant_id)
        )
        row = result.scalar_one_or_none()
        return _user(row) if row is not None else None

    async def _row(self, user_id: UserId) -> UserModel:
        result = await self._session.execute(
            self._scope(select(UserModel).where(UserModel.id == user_id), UserModel.tenant_id)
        )
        row: UserModel = result.scalar_one()
        return row

    async def get_mfa(self, user_id: UserId) -> MfaState:
        row = await self._row(user_id)
        return MfaState(
            secret_encrypted=row.mfa_secret_encrypted,
            enabled=row.mfa_enabled,
            last_step=row.mfa_last_step,
            recovery_code_hashes=tuple(row.recovery_code_hashes or ()),
        )

    async def set_mfa(
        self,
        user_id: UserId,
        *,
        secret_encrypted: str | None,
        enabled: bool,
        recovery_code_hashes: list[str],
    ) -> None:
        row = await self._row(user_id)
        row.mfa_secret_encrypted = secret_encrypted
        row.mfa_enabled = enabled
        row.recovery_code_hashes = recovery_code_hashes
        row.mfa_last_step = None
        await self._session.flush()

    async def set_mfa_step(self, user_id: UserId, step: int) -> None:
        row = await self._row(user_id)
        row.mfa_last_step = step
        await self._session.flush()

    async def set_recovery_hashes(self, user_id: UserId, hashes: list[str]) -> None:
        row = await self._row(user_id)
        row.recovery_code_hashes = hashes
        await self._session.flush()

    async def erase(self, user_id: UserId, at: datetime) -> None:
        row = await self._row(user_id)
        row.email = f"erased-{row.id}@erased.invalid"
        row.password_hash = "!"
        row.is_active = False
        row.mfa_secret_encrypted = None
        row.mfa_enabled = False
        row.recovery_code_hashes = []
        row.erased_at = at
        await self._session.flush()


class SqlAlchemyAuthTokenRepository(TenantScoped, AuthTokenRepository):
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
    ) -> str:
        token_id = uuid.uuid4()
        self._session.add(
            AuthTokenModel(
                id=token_id,
                tenant_id=tenant_id,
                user_id=user_id,
                kind=kind,
                token_hash=token_hash,
                family_id=uuid.UUID(family_id),
                expires_at=expires_at,
                created_at=created_at,
            )
        )
        await self._session.flush()
        return str(token_id)

    async def get_by_hash(self, kind: AuthTokenKind, token_hash: str) -> AuthToken | None:
        result = await self._session.execute(
            select(AuthTokenModel)
            .where(AuthTokenModel.kind == kind, AuthTokenModel.token_hash == token_hash)
            .with_for_update()
        )
        row = result.scalar_one_or_none()
        if row is None:
            return None
        return AuthToken(
            id=str(row.id),
            tenant_id=TenantId(row.tenant_id),
            user_id=UserId(row.user_id),
            kind=row.kind,
            family_id=str(row.family_id),
            expires_at=row.expires_at,
            revoked_at=row.revoked_at,
        )

    async def revoke(self, token_id: str, at: datetime) -> bool:
        result = await self._session.execute(
            update(AuthTokenModel)
            .where(AuthTokenModel.id == uuid.UUID(token_id), AuthTokenModel.revoked_at.is_(None))
            .values(revoked_at=at)
            .returning(AuthTokenModel.id)
        )
        return result.first() is not None

    async def revoke_family(self, family_id: str, at: datetime) -> None:
        await self._session.execute(
            update(AuthTokenModel)
            .where(
                AuthTokenModel.family_id == uuid.UUID(family_id),
                AuthTokenModel.revoked_at.is_(None),
            )
            .values(revoked_at=at)
        )

    async def revoke_user(self, user_id: UserId, at: datetime) -> None:
        await self._session.execute(
            update(AuthTokenModel)
            .where(AuthTokenModel.user_id == user_id, AuthTokenModel.revoked_at.is_(None))
            .values(revoked_at=at)
        )


class SqlAlchemyOidcConfigRepository(OidcConfigRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, tenant_id: TenantId) -> OidcConfig | None:
        row = await self._session.get(OidcConfigModel, tenant_id)
        if row is None:
            return None
        return OidcConfig(
            tenant_id=TenantId(row.tenant_id),
            issuer=row.issuer,
            client_id=row.client_id,
            client_secret_encrypted=row.client_secret_encrypted,
            allowed_domains=tuple(row.allowed_domains),
            default_role=row.default_role,
            enabled=row.enabled,
        )

    async def put(self, config: OidcConfig) -> None:
        await self._session.merge(
            OidcConfigModel(
                tenant_id=config.tenant_id,
                issuer=config.issuer,
                client_id=config.client_id,
                client_secret_encrypted=config.client_secret_encrypted,
                allowed_domains=list(config.allowed_domains),
                default_role=config.default_role,
                enabled=config.enabled,
            )
        )
        await self._session.flush()


class SqlAlchemyApiKeyRepository(TenantScoped, ApiKeyRepository):
    async def add(self, key: ApiKey) -> None:
        self._session.add(
            ApiKeyModel(
                id=key.id,
                tenant_id=key.tenant_id,
                name=key.name,
                prefix=key.prefix,
                secret_hash=key.secret_hash,
                scopes=sorted(s.value for s in key.scopes),
                created_by=key.created_by,
                created_at=key.created_at,
            )
        )
        await self._session.flush()

    async def get_by_prefix(self, prefix: str) -> ApiKey | None:
        result = await self._session.execute(
            select(ApiKeyModel).where(ApiKeyModel.prefix == prefix)
        )
        row = result.scalar_one_or_none()
        return _api_key(row) if row is not None else None

    async def list_all(self) -> list[ApiKey]:
        result = await self._session.execute(
            self._scope(
                select(ApiKeyModel).order_by(ApiKeyModel.created_at.desc()),
                ApiKeyModel.tenant_id,
            )
        )
        return [_api_key(r) for r in result.scalars()]

    async def revoke(self, key_id: ApiKeyId, at: datetime) -> bool:
        result = await self._session.execute(
            self._scope(
                update(ApiKeyModel).where(
                    ApiKeyModel.id == key_id, ApiKeyModel.revoked_at.is_(None)
                ),
                ApiKeyModel.tenant_id,
            )
            .values(revoked_at=at)
            .returning(ApiKeyModel.id)
        )
        return result.first() is not None

    async def touch(self, key_id: ApiKeyId, at: datetime) -> None:
        await self._session.execute(
            update(ApiKeyModel).where(ApiKeyModel.id == key_id).values(last_used_at=at)
        )


class FernetSecretCipher(SecretCipher):
    def __init__(self, key: str) -> None:
        self._fernet = Fernet(key.encode("ascii"))

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, token: str) -> str:
        try:
            return self._fernet.decrypt(token.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Stored secret cannot be decrypted with this key") from exc
