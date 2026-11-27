import uuid
from datetime import datetime

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import (
    Boolean,
    ForeignKey,
    String,
    Text,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from annexa.identity.application.ports import (
    ApiKeyRepository,
    SecretCipher,
    TenantRepository,
    UserRepository,
)
from annexa.identity.domain.entities import ApiKey, Permission, Role, Tenant, User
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
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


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
