import datetime
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from annexa.identity.domain.entities import Principal, PrincipalKind, Role
from annexa.identity.domain.policies import permissions_for
from annexa.shared.domain.ids import TenantId, UserId
from annexa.shared.domain.time import Clock

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash("annexa-timing-equaliser")

API_KEY_PREFIX = "ank"
MIN_PASSWORD_LENGTH = 12


def hash_secret(secret: str) -> str:
    return _hasher.hash(secret)


def verify_secret(hash_str: str, secret: str) -> bool:
    try:
        return _hasher.verify(hash_str, secret)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def burn_password_check(secret: str) -> None:
    verify_secret(_DUMMY_HASH, secret)


def needs_rehash(hash_str: str) -> bool:
    return _hasher.check_needs_rehash(hash_str)


@dataclass(frozen=True, kw_only=True)
class TokenSettings:
    secret: str
    algorithm: str
    issuer: str
    audience: str
    expires_minutes: int


@dataclass(frozen=True, kw_only=True)
class IssuedToken:
    access_token: str
    expires_in: int
    token_type: str = "Bearer"


def create_access_token(
    *,
    user_id: UserId,
    tenant_id: TenantId,
    role: Role,
    clock: Clock,
    settings: TokenSettings,
) -> IssuedToken:
    now = clock.now()
    expires = now + datetime.timedelta(minutes=settings.expires_minutes)
    payload = {
        "sub": str(user_id),
        "tid": str(tenant_id),
        "role": role.value,
        "iss": settings.issuer,
        "aud": settings.audience,
        "iat": int(now.timestamp()),
        "nbf": int(now.timestamp()),
        "exp": int(expires.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.secret, algorithm=settings.algorithm)
    return IssuedToken(access_token=token, expires_in=settings.expires_minutes * 60)


def decode_access_token(token: str, settings: TokenSettings) -> Principal | None:
    try:
        payload = jwt.decode(
            token,
            settings.secret,
            algorithms=[settings.algorithm],
            audience=settings.audience,
            issuer=settings.issuer,
            options={"require": ["exp", "iat", "sub", "tid", "role", "iss", "aud"]},
            leeway=10,
        )
        user_id = UserId(uuid.UUID(payload["sub"]))
        role = Role(payload["role"])
        return Principal(
            kind=PrincipalKind.USER,
            subject_id=str(user_id),
            tenant_id=TenantId(uuid.UUID(payload["tid"])),
            permissions=permissions_for(role),
            role=role,
            user_id=user_id,
        )
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


@dataclass(frozen=True, kw_only=True)
class GeneratedApiKey:
    plaintext: str
    prefix: str
    secret_hash: str


def generate_api_key() -> GeneratedApiKey:
    prefix = secrets.token_hex(6)
    secret = secrets.token_urlsafe(32)
    plaintext = f"{API_KEY_PREFIX}_{prefix}_{secret}"
    return GeneratedApiKey(
        plaintext=plaintext, prefix=prefix, secret_hash=hash_api_key_secret(secret)
    )


def hash_api_key_secret(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def parse_api_key(raw: str) -> tuple[str, str] | None:
    parts = raw.split("_", 2)
    if len(parts) != 3 or parts[0] != API_KEY_PREFIX or not parts[1] or not parts[2]:
        return None
    return parts[1], parts[2]


def api_key_matches(secret: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_api_key_secret(secret), stored_hash)
