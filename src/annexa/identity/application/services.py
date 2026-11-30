import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from annexa.identity.application.ports import IdentityUnitOfWork
from annexa.identity.application.security import (
    MIN_PASSWORD_LENGTH,
    TokenSettings,
    api_key_matches,
    burn_password_check,
    create_access_token,
    create_purpose_token,
    decode_access_token,
    decode_purpose_token,
    generate_api_key,
    hash_secret,
    hash_token,
    needs_rehash,
    new_opaque_token,
    new_recovery_codes,
    new_totp_secret,
    parse_api_key,
    totp_uri,
    verify_secret,
    verify_totp,
)
from annexa.identity.domain.entities import (
    ApiKey,
    AuthTokenKind,
    OidcConfig,
    Permission,
    Principal,
    PrincipalKind,
    Role,
    Tenant,
    User,
)
from annexa.identity.domain.policies import (
    API_KEY_ALLOWED_SCOPES,
    actor_of,
    can_assign_role,
    can_be_shared_demo,
    permissions_for,
    require,
)
from annexa.shared.application.audit import AuditEvent
from annexa.shared.application.secrets import SecretCipher
from annexa.shared.domain.actor import SYSTEM_ACTOR, Actor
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


@dataclass(frozen=True, kw_only=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "Bearer"


@dataclass(frozen=True, kw_only=True)
class LoginResult:
    tokens: TokenPair | None = None
    mfa_token: str | None = None


@dataclass(frozen=True, kw_only=True)
class MfaSetup:
    secret: str
    otpauth_uri: str


INVALID_LOGIN = "Invalid e-mail or password."


class AuthService:
    def __init__(
        self,
        uow_factory: Callable[[TenantId | None], IdentityUnitOfWork],
        clock: Clock,
        token_settings: TokenSettings,
        cipher: SecretCipher,
        *,
        public_url: str,
        refresh_days: int = 30,
        demo_email: str | None = None,
    ) -> None:
        self._uow_factory = uow_factory
        self._clock = clock
        self._tokens = token_settings
        self._cipher = cipher
        self._public_url = public_url.rstrip("/")
        self._refresh_ttl = timedelta(days=refresh_days)
        self._demo_email = normalise_email(demo_email) if demo_email else None

    @property
    def demo_available(self) -> bool:
        return self._demo_email is not None

    def _refuse_demo_account(self, user: User) -> None:
        if self._demo_email is not None and user.email == self._demo_email:
            raise PermissionDeniedError("The shared demo account can't be changed.")

    async def login(self, email: str, password: str) -> LoginResult:
        try:
            normalised = normalise_email(email)
        except InvalidInputError:
            burn_password_check(password)
            raise AuthenticationError(INVALID_LOGIN) from None
        async with self._uow_factory(None) as uow:
            found = await uow.users.get_credentials(normalised)
            if found is None:
                burn_password_check(password)
                raise AuthenticationError(INVALID_LOGIN)
            user, password_hash = found
            if not verify_secret(password_hash, password) or not user.is_active:
                await uow.audit.record(
                    AuditEvent(
                        tenant_id=user.tenant_id,
                        actor=Actor(kind="user", id=str(user.id)),
                        action="auth.login_failed",
                        target_type="user",
                        target_id=str(user.id),
                    )
                )
                await uow.commit()
                raise AuthenticationError(INVALID_LOGIN)
            if needs_rehash(password_hash):
                await uow.users.update_password_hash(user.id, hash_secret(password))
                await uow.commit()
        if user.mfa_enabled:
            return LoginResult(
                mfa_token=create_purpose_token(
                    subject=str(user.id),
                    tenant_id=str(user.tenant_id),
                    purpose="mfa",
                    clock=self._clock,
                    settings=self._tokens,
                    minutes=5,
                )
            )
        return LoginResult(tokens=await self._issue(user, "auth.login"))

    async def complete_mfa(self, mfa_token: str, code: str) -> TokenPair:
        claims = decode_purpose_token(mfa_token, "mfa", self._tokens)
        if claims is None:
            raise AuthenticationError("The sign-in step expired. Start again.")
        user_id = UserId(uuid.UUID(claims["sub"]))
        tenant_id = TenantId(uuid.UUID(claims["tid"]))
        async with self._uow_factory(tenant_id) as uow:
            user = await uow.users.get(user_id)
            if user is None or not user.is_active or not user.mfa_enabled:
                raise AuthenticationError(INVALID_LOGIN)
            if not await self._check_second_factor(uow, user, code):
                await uow.commit()
                raise AuthenticationError("Invalid authentication code.")
            await uow.commit()
        return await self._issue(user, "auth.login")

    async def _check_second_factor(self, uow: IdentityUnitOfWork, user: User, code: str) -> bool:
        state = await uow.users.get_mfa(user.id)
        if state.secret_encrypted is None:
            return False
        secret = self._cipher.decrypt(state.secret_encrypted)
        step = verify_totp(secret, code, self._clock.now(), last_step=state.last_step)
        if step is not None:
            await uow.users.set_mfa_step(user.id, step)
            return True
        hashed = hash_token(code.strip().lower())
        if hashed in state.recovery_code_hashes:
            remaining = [h for h in state.recovery_code_hashes if h != hashed]
            await uow.users.set_recovery_hashes(user.id, remaining)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=user.tenant_id,
                    actor=Actor(kind="user", id=str(user.id)),
                    action="auth.recovery_code_used",
                    target_type="user",
                    target_id=str(user.id),
                    details={"remaining": len(remaining)},
                )
            )
            return True
        return False

    async def _issue(self, user: User, action: str, family_id: str | None = None) -> TokenPair:
        access = create_access_token(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role,
            clock=self._clock,
            settings=self._tokens,
        )
        refresh = new_opaque_token()
        now = self._clock.now()
        async with self._uow_factory(user.tenant_id) as uow:
            await uow.auth_tokens.add(
                token_hash=hash_token(refresh),
                tenant_id=user.tenant_id,
                user_id=user.id,
                kind=AuthTokenKind.REFRESH,
                family_id=family_id or str(uuid.uuid4()),
                expires_at=now + self._refresh_ttl,
                created_at=now,
            )
            if action in ("auth.login", "auth.demo_login"):
                await uow.audit.record(
                    AuditEvent(
                        tenant_id=user.tenant_id,
                        actor=Actor(kind="user", id=str(user.id)),
                        action=action,
                        target_type="user",
                        target_id=str(user.id),
                    )
                )
            await uow.commit()
        return TokenPair(
            access_token=access.access_token,
            refresh_token=refresh,
            expires_in=access.expires_in,
        )

    async def demo_sign_in(self) -> TokenPair:
        if self._demo_email is None:
            raise AuthenticationError("The demo is not available on this instance.")
        async with self._uow_factory(None) as uow:
            user = await uow.users.get_by_email(self._demo_email)
        if user is None or not user.is_active or not can_be_shared_demo(user.role):
            raise AuthenticationError("The demo is not available on this instance.")
        return await self._issue(user, "auth.demo_login")

    async def issue_for_user(self, user: User) -> TokenPair:
        return await self._issue(user, "auth.login")

    async def refresh(self, refresh_token: str) -> TokenPair:
        now = self._clock.now()
        async with self._uow_factory(None) as uow:
            token = await uow.auth_tokens.get_by_hash(
                AuthTokenKind.REFRESH, hash_token(refresh_token)
            )
            if token is None:
                raise AuthenticationError("Invalid refresh token.")
            if token.revoked_at is not None:
                await uow.auth_tokens.revoke_family(token.family_id, now)
                await uow.audit.record(
                    AuditEvent(
                        tenant_id=token.tenant_id,
                        actor=Actor(kind="user", id=str(token.user_id)),
                        action="auth.refresh_reuse_detected",
                        target_type="user",
                        target_id=str(token.user_id),
                    )
                )
                await uow.commit()
                raise AuthenticationError("Refresh token reuse detected. Sign in again.")
            if token.expires_at <= now:
                raise AuthenticationError("Refresh token expired. Sign in again.")
            user = await uow.users.get(token.user_id)
            if user is None or not user.is_active:
                await uow.auth_tokens.revoke_family(token.family_id, now)
                await uow.commit()
                raise AuthenticationError("Account is disabled.")
            await uow.auth_tokens.revoke(token.id, now)
            await uow.commit()
        return await self._issue(user, "auth.refresh", family_id=token.family_id)

    async def logout(self, refresh_token: str) -> None:
        async with self._uow_factory(None) as uow:
            token = await uow.auth_tokens.get_by_hash(
                AuthTokenKind.REFRESH, hash_token(refresh_token)
            )
            if token is not None:
                await uow.auth_tokens.revoke_family(token.family_id, self._clock.now())
                await uow.commit()

    async def request_password_reset(self, email: str) -> None:
        try:
            normalised = normalise_email(email)
        except InvalidInputError:
            return
        now = self._clock.now()
        async with self._uow_factory(None) as uow:
            user = await uow.users.get_by_email(normalised)
            if user is None or not user.is_active:
                return
            token = new_opaque_token()
            await uow.auth_tokens.add(
                token_hash=hash_token(token),
                tenant_id=user.tenant_id,
                user_id=user.id,
                kind=AuthTokenKind.PASSWORD_RESET,
                family_id=str(uuid.uuid4()),
                expires_at=now + timedelta(minutes=30),
                created_at=now,
            )
            await uow.outbox.enqueue_direct(
                tenant_id=user.tenant_id,
                event_type="auth.password_reset",
                recipient=user.email,
                payload={"url": f"{self._public_url}/console/reset?token={token}"},
            )
            await uow.audit.record(
                AuditEvent(
                    tenant_id=user.tenant_id,
                    actor=Actor(kind="user", id=str(user.id)),
                    action="auth.password_reset_requested",
                    target_type="user",
                    target_id=str(user.id),
                )
            )
            await uow.commit()

    async def reset_password(self, token: str, new_password: str) -> None:
        validate_password(new_password)
        now = self._clock.now()
        async with self._uow_factory(None) as uow:
            record = await uow.auth_tokens.get_by_hash(
                AuthTokenKind.PASSWORD_RESET, hash_token(token)
            )
            if record is None or record.revoked_at is not None or record.expires_at <= now:
                raise AuthenticationError("This reset link is invalid or has expired.")
            await uow.auth_tokens.revoke(record.id, now)
            await uow.users.update_password_hash(record.user_id, hash_secret(new_password))
            await uow.auth_tokens.revoke_user(record.user_id, now)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=record.tenant_id,
                    actor=Actor(kind="user", id=str(record.user_id)),
                    action="auth.password_reset",
                    target_type="user",
                    target_id=str(record.user_id),
                )
            )
            await uow.commit()

    async def change_password(self, actor: Principal, current: str, new_password: str) -> None:
        if actor.user_id is None:
            raise PermissionDeniedError("Only users have passwords.")
        validate_password(new_password)
        async with self._uow_factory(actor.tenant_id) as uow:
            user = await uow.users.get(actor.user_id)
            if user is None:
                raise NotFoundError("User not found.")
            self._refuse_demo_account(user)
            found = await uow.users.get_credentials(user.email)
            if found is None or not verify_secret(found[1], current):
                raise AuthenticationError("Current password is wrong.")
            await uow.users.update_password_hash(user.id, hash_secret(new_password))
            await uow.auth_tokens.revoke_user(user.id, self._clock.now())
            await uow.audit.record(
                AuditEvent(
                    tenant_id=user.tenant_id,
                    actor=actor_of(actor),
                    action="auth.password_changed",
                    target_type="user",
                    target_id=str(user.id),
                )
            )
            await uow.commit()

    async def mfa_enabled(self, actor: Principal) -> bool:
        if actor.user_id is None:
            return False
        async with self._uow_factory(actor.tenant_id) as uow:
            user = await uow.users.get(actor.user_id)
        return bool(user and user.mfa_enabled)

    async def start_mfa_setup(self, actor: Principal) -> MfaSetup:
        if actor.user_id is None:
            raise PermissionDeniedError("Only users can enrol in MFA.")
        secret = new_totp_secret()
        async with self._uow_factory(actor.tenant_id) as uow:
            user = await uow.users.get(actor.user_id)
            if user is None:
                raise NotFoundError("User not found.")
            self._refuse_demo_account(user)
            if user.mfa_enabled:
                raise ConflictError("MFA is already enabled. Disable it first.")
            await uow.users.set_mfa(
                user.id,
                secret_encrypted=self._cipher.encrypt(secret),
                enabled=False,
                recovery_code_hashes=[],
            )
            await uow.commit()
        return MfaSetup(secret=secret, otpauth_uri=totp_uri(secret, user.email))

    async def enable_mfa(self, actor: Principal, code: str) -> list[str]:
        if actor.user_id is None:
            raise PermissionDeniedError("Only users can enrol in MFA.")
        async with self._uow_factory(actor.tenant_id) as uow:
            state = await uow.users.get_mfa(actor.user_id)
            if state.secret_encrypted is None or state.enabled:
                raise ConflictError("Start MFA setup first.")
            secret = self._cipher.decrypt(state.secret_encrypted)
            step = verify_totp(secret, code, self._clock.now(), last_step=None)
            if step is None:
                raise InvalidInputError("That code is not valid. Check your device's clock.")
            codes = new_recovery_codes()
            await uow.users.set_mfa(
                actor.user_id,
                secret_encrypted=state.secret_encrypted,
                enabled=True,
                recovery_code_hashes=[hash_token(c) for c in codes],
            )
            await uow.users.set_mfa_step(actor.user_id, step)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="auth.mfa_enabled",
                    target_type="user",
                    target_id=str(actor.user_id),
                )
            )
            await uow.commit()
        return codes

    async def disable_mfa(self, actor: Principal, code: str) -> None:
        if actor.user_id is None:
            raise PermissionDeniedError("Only users can change MFA.")
        async with self._uow_factory(actor.tenant_id) as uow:
            user = await uow.users.get(actor.user_id)
            if user is None or not user.mfa_enabled:
                raise ConflictError("MFA is not enabled.")
            if not await self._check_second_factor(uow, user, code):
                raise AuthenticationError("Invalid authentication code.")
            await uow.users.set_mfa(
                user.id, secret_encrypted=None, enabled=False, recovery_code_hashes=[]
            )
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="auth.mfa_disabled",
                    target_type="user",
                    target_id=str(user.id),
                )
            )
            await uow.commit()

    async def authenticate_access_token(self, raw_token: str) -> Principal:
        decoded = decode_access_token(raw_token, self._tokens)
        if decoded is None or decoded.user_id is None:
            raise AuthenticationError("Invalid or expired access token.")
        async with self._uow_factory(decoded.tenant_id) as uow:
            user = await uow.users.get(decoded.user_id)
        if user is None or not user.is_active:
            raise AuthenticationError("Invalid or expired access token.")
        return Principal(
            kind=PrincipalKind.USER,
            subject_id=str(user.id),
            tenant_id=user.tenant_id,
            permissions=permissions_for(user.role),
            role=user.role,
            user_id=user.id,
        )

    async def principal_for_email(self, tenant_id: TenantId, email: str) -> Principal | None:
        async with self._uow_factory(tenant_id) as uow:
            user = await uow.users.get_by_email(email.strip().lower())
        if user is None or not user.is_active or user.tenant_id != tenant_id:
            return None
        return Principal(
            kind=PrincipalKind.USER,
            subject_id=str(user.id),
            tenant_id=user.tenant_id,
            permissions=permissions_for(user.role),
            role=user.role,
            user_id=user.id,
        )

    async def authenticate_api_key(self, raw_key: str) -> Principal:
        parsed = parse_api_key(raw_key)
        if parsed is None:
            raise AuthenticationError("Invalid API key.")
        prefix, secret = parsed
        async with self._uow_factory(None) as uow:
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
            await uow.audit.record(
                AuditEvent(
                    tenant_id=tenant.id,
                    actor=SYSTEM_ACTOR,
                    action="tenant.created",
                    target_type="tenant",
                    target_id=str(tenant.id),
                    details={"name": tenant.name, "owner": owner.email},
                )
            )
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
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="user.created",
                    target_type="user",
                    target_id=str(user.id),
                    details={"email": user.email, "role": role.value},
                )
            )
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
            await uow.auth_tokens.revoke_user(user_id, self._clock.now())
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="user.deactivated",
                    target_type="user",
                    target_id=str(user_id),
                )
            )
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
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="api_key.created",
                    target_type="api_key",
                    target_id=str(key.id),
                    details={"name": key.name, "scopes": sorted(key.scopes)},
                )
            )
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
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="api_key.revoked",
                    target_type="api_key",
                    target_id=str(key_id),
                )
            )
            await uow.commit()

    async def rotate_webhook_secret(self, actor: Principal) -> str:
        require(actor, Permission.INTEGRATIONS_MANAGE)
        secret = new_webhook_secret()
        async with self._uow_factory(actor.tenant_id) as uow:
            await uow.tenants.set_webhook_secret(actor.tenant_id, self._cipher.encrypt(secret))
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="integration.ci_secret_rotated",
                    target_type="tenant",
                    target_id=str(actor.tenant_id),
                )
            )
            await uow.commit()
        return secret

    async def erase_user(self, actor: Principal, user_id: UserId) -> None:
        require(actor, Permission.USERS_MANAGE)
        if actor.user_id == user_id:
            raise InvalidInputError("Ask another administrator to erase your account.")
        now = self._clock.now()
        async with self._uow_factory(actor.tenant_id) as uow:
            target = await uow.users.get(user_id)
            if target is None:
                raise NotFoundError("User not found.")
            if actor.role is None or not can_assign_role(actor.role, target.role):
                raise PermissionDeniedError("You cannot erase this user.")
            await uow.users.erase(user_id, now)
            await uow.auth_tokens.revoke_user(user_id, now)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="user.erased",
                    target_type="user",
                    target_id=str(user_id),
                )
            )
            await uow.commit()

    async def configure_oidc(
        self,
        actor: Principal,
        *,
        issuer: str,
        client_id: str,
        client_secret: str,
        allowed_domains: list[str],
        default_role: Role,
        enabled: bool,
    ) -> OidcConfig:
        require(actor, Permission.INTEGRATIONS_MANAGE)
        if not issuer.startswith("https://"):
            raise InvalidInputError("The issuer must be an https:// URL.")
        if default_role == Role.OWNER:
            raise InvalidInputError("Single sign-on cannot create owners.")
        domains = tuple(
            sorted({d.strip().lower().lstrip("@") for d in allowed_domains if d.strip()})
        )
        if not domains:
            raise InvalidInputError("List at least one allowed e-mail domain.")
        config = OidcConfig(
            tenant_id=actor.tenant_id,
            issuer=issuer.rstrip("/"),
            client_id=client_id.strip(),
            client_secret_encrypted=self._cipher.encrypt(client_secret),
            allowed_domains=domains,
            default_role=default_role,
            enabled=enabled,
        )
        async with self._uow_factory(actor.tenant_id) as uow:
            await uow.oidc_configs.put(config)
            await uow.audit.record(
                AuditEvent(
                    tenant_id=actor.tenant_id,
                    actor=actor_of(actor),
                    action="integration.oidc_configured",
                    target_type="tenant",
                    target_id=str(actor.tenant_id),
                    details={"issuer": config.issuer, "domains": list(domains), "enabled": enabled},
                )
            )
            await uow.commit()
        return config
