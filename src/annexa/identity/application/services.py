import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from annexa.identity.application.ports import IdentityUnitOfWork, SecretCipher
from annexa.identity.application.security import (
    MIN_PASSWORD_LENGTH,
    IssuedToken,
    TokenSettings,
    api_key_matches,
    burn_password_check,
    create_access_token,
    generate_api_key,
    hash_secret,
    needs_rehash,
    parse_api_key,
    verify_secret,
)
from annexa.identity.domain.entities import (
    ApiKey,
    Permission,
    Principal,
    PrincipalKind,
    Role,
    Tenant,
    User,
)
from annexa.identity.domain.policies import (
    API_KEY_ALLOWED_SCOPES,
    can_assign_role,
    require,
)
from annexa.shared.domain.exceptions import (
    AuthenticationError,
    ConflictError,
    InvalidInputError,
    NotFoundError,
    PermissionDeniedError,
)
from annexa.shared.domain.ids import ApiKeyId, TenantId, UserId, generate_uuid
from annexa.shared.domain.time import Clock

API_KEY_TOUCH_INTERVAL = timedelta(minutes=5)


def normalise_email(email: str) -> str:
    cleaned = email.strip().lower()
    if "@" not in cleaned or len(cleaned) > 255 or cleaned.startswith("@"):
        raise InvalidInputError("A valid e-mail address is required.")
    return cleaned


def validate_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise InvalidInputError(f"Passwords must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > 256:
        raise InvalidInputError("Passwords must be at most 256 characters.")


def new_webhook_secret() -> str:
    return secrets.token_urlsafe(32)


@dataclass(frozen=True, kw_only=True)
class BootstrapResult:
    tenant: Tenant
    owner: User
    webhook_secret: str


@dataclass(frozen=True, kw_only=True)
class CreatedApiKey:
    key: ApiKey
    plaintext: str


class AuthService:
    def __init__(
        self,
        uow_factory: Callable[[], IdentityUnitOfWork],
        clock: Clock,
        token_settings: TokenSettings,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._tokens = token_settings

    async def login(self, email: str, password: str) -> IssuedToken:
        try:
            normalised = normalise_email(email)
        except InvalidInputError:
            burn_password_check(password)
            raise AuthenticationError("Invalid e-mail or password.") from None
        async with self._uow_factory() as uow:
            found = await uow.users.get_credentials(normalised)
            if found is None:
                burn_password_check(password)
                raise AuthenticationError("Invalid e-mail or password.")
            user, password_hash = found
            if not verify_secret(password_hash, password) or not user.is_active:
                raise AuthenticationError("Invalid e-mail or password.")
            if needs_rehash(password_hash):
                await uow.users.update_password_hash(user.id, hash_secret(password))
                await uow.commit()
        return create_access_token(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role,
            clock=self._clock,
            settings=self._tokens,
        )

    async def authenticate_api_key(self, raw_key: str) -> Principal:
        parsed = parse_api_key(raw_key)
        if parsed is None:
            raise AuthenticationError("Invalid API key.")
        prefix, secret = parsed
        async with self._uow_factory() as uow:
            key = await uow.api_keys.get_by_prefix(prefix)
            if key is None or not key.is_active or not api_key_matches(secret, key.secret_hash):
                raise AuthenticationError("Invalid API key.")
            now = self._clock.now()
            if key.last_used_at is None or now - key.last_used_at > API_KEY_TOUCH_INTERVAL:
                await uow.api_keys.touch(key.id, now)
                await uow.commit()
        return Principal(
            kind=PrincipalKind.API_KEY,
            subject_id=str(key.id),
            tenant_id=key.tenant_id,
            permissions=key.scopes,
        )


class IdentityAdminService:
    def __init__(
        self,
        uow_factory: Callable[[TenantId | None], IdentityUnitOfWork],
        clock: Clock,
        cipher: SecretCipher,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._cipher = cipher

    async def bootstrap(
        self, *, tenant_name: str, owner_email: str, owner_password: str
    ) -> BootstrapResult:
        email = normalise_email(owner_email)
        validate_password(owner_password)
        name = tenant_name.strip()
        if not name or len(name) > 255:
            raise InvalidInputError("Tenant name must be 1 to 255 characters.")
        now = self._clock.now()
        tenant = Tenant(id=TenantId(generate_uuid()), name=name, created_at=now)
        owner = User(
            id=UserId(generate_uuid()),
            tenant_id=tenant.id,
            email=email,
            role=Role.OWNER,
            created_at=now,
        )
        webhook_secret = new_webhook_secret()
        async with self._uow_factory(None) as unscoped:
            if await unscoped.users.email_exists(email):
                raise ConflictError("A user with this e-mail already exists.")
        async with self._uow_factory(tenant.id) as uow:
            await uow.tenants.add(tenant, self._cipher.encrypt(webhook_secret))
            await uow.users.add(owner, hash_secret(owner_password))
            await uow.commit()
        return BootstrapResult(tenant=tenant, owner=owner, webhook_secret=webhook_secret)

    async def create_user(self, actor: Principal, *, email: str, role: Role, password: str) -> User:
        require(actor, Permission.USERS_MANAGE)
        if actor.role is None or not can_assign_role(actor.role, role):
            raise PermissionDeniedError(f"You cannot create users with role '{role}'.")
        normalised = normalise_email(email)
        validate_password(password)
        async with self._uow_factory(None) as unscoped:
            if await unscoped.users.email_exists(normalised):
                raise ConflictError("A user with this e-mail already exists.")
        user = User(
            id=UserId(generate_uuid()),
            tenant_id=actor.tenant_id,
            email=normalised,
            role=role,
            created_at=self._clock.now(),
        )
        async with self._uow_factory(actor.tenant_id) as uow:
            await uow.users.add(user, hash_secret(password))
            await uow.commit()
        return user

    async def list_users(self, actor: Principal, limit: int, offset: int) -> list[User]:
        require(actor, Permission.USERS_MANAGE)
        async with self._uow_factory(actor.tenant_id) as uow:
            return await uow.users.list_all(limit, offset)

    async def deactivate_user(self, actor: Principal, user_id: UserId) -> None:
        require(actor, Permission.USERS_MANAGE)
        if actor.user_id == user_id:
            raise InvalidInputError("You cannot deactivate yourself.")
        async with self._uow_factory(actor.tenant_id) as uow:
            target = await uow.users.get(user_id)
            if target is None:
                raise NotFoundError("User not found.")
            if actor.role is None or not can_assign_role(actor.role, target.role):
                raise PermissionDeniedError("You cannot deactivate this user.")
            await uow.users.set_active(user_id, False)
            await uow.commit()

    async def create_api_key(
        self, actor: Principal, *, name: str, scopes: set[Permission]
    ) -> CreatedApiKey:
        require(actor, Permission.API_KEYS_MANAGE)
        if actor.user_id is None:
            raise PermissionDeniedError("API keys can only be created by users.")
        cleaned = name.strip()
        if not cleaned or len(cleaned) > 100:
            raise InvalidInputError("API key name must be 1 to 100 characters.")
        if not scopes:
            raise InvalidInputError("Give the API key at least one scope.")
        disallowed = scopes - API_KEY_ALLOWED_SCOPES
        if disallowed:
            names = ", ".join(sorted(s.value for s in disallowed))
            raise InvalidInputError(f"Scopes not allowed for API keys: {names}.")
        generated = generate_api_key()
        key = ApiKey(
            id=ApiKeyId(generate_uuid()),
            tenant_id=actor.tenant_id,
            name=cleaned,
            prefix=generated.prefix,
            secret_hash=generated.secret_hash,
            scopes=frozenset(scopes),
            created_by=actor.user_id,
            created_at=self._clock.now(),
        )
        async with self._uow_factory(actor.tenant_id) as uow:
            await uow.api_keys.add(key)
            await uow.commit()
        return CreatedApiKey(key=key, plaintext=generated.plaintext)

    async def list_api_keys(self, actor: Principal) -> list[ApiKey]:
        require(actor, Permission.API_KEYS_MANAGE)
        async with self._uow_factory(actor.tenant_id) as uow:
            return await uow.api_keys.list_all()

    async def revoke_api_key(self, actor: Principal, key_id: ApiKeyId) -> None:
        require(actor, Permission.API_KEYS_MANAGE)
        async with self._uow_factory(actor.tenant_id) as uow:
            if not await uow.api_keys.revoke(key_id, self._clock.now()):
                raise NotFoundError("API key not found.")
            await uow.commit()

    async def rotate_webhook_secret(self, actor: Principal) -> str:
        require(actor, Permission.INTEGRATIONS_MANAGE)
        secret = new_webhook_secret()
        async with self._uow_factory(actor.tenant_id) as uow:
            await uow.tenants.set_webhook_secret(actor.tenant_id, self._cipher.encrypt(secret))
            await uow.commit()
        return secret
