import base64
import datetime
import hashlib
import hmac
import secrets
import struct
import uuid
from dataclasses import dataclass
from urllib.parse import quote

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


TOTP_PERIOD = 30
TOTP_DIGITS = 6


def new_totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _totp_at(secret: str, step: int) -> str:
    padded = secret + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**TOTP_DIGITS
    return str(code).zfill(TOTP_DIGITS)


def totp_code(secret: str, at: datetime.datetime) -> str:
    return _totp_at(secret, int(at.timestamp()) // TOTP_PERIOD)


def verify_totp(
    secret: str, code: str, at: datetime.datetime, *, last_step: int | None, window: int = 1
) -> int | None:
    cleaned = code.replace(" ", "")
    if not cleaned.isdigit() or len(cleaned) != TOTP_DIGITS:
        return None
    current = int(at.timestamp()) // TOTP_PERIOD
    for step in range(current - window, current + window + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(_totp_at(secret, step), cleaned):
            return step
    return None


def totp_uri(secret: str, account: str, issuer: str = "Annexa") -> str:
    label = quote(f"{issuer}:{account}")
    return (
        f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}"
        f"&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_PERIOD}"
    )


def new_recovery_codes(count: int = 10) -> list[str]:
    return [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(count)]


def new_opaque_token() -> str:
    return secrets.token_urlsafe(48)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_purpose_token(
    *,
    subject: str,
    tenant_id: str,
    purpose: str,
    clock: Clock,
    settings: TokenSettings,
    minutes: int,
    extra: dict[str, str] | None = None,
) -> str:
    now = clock.now()
    payload = {
        "sub": subject,
        "tid": tenant_id,
        "iss": settings.issuer,
        "aud": f"{settings.audience}:{purpose}",
        "iat": int(now.timestamp()),
        "exp": int((now + datetime.timedelta(minutes=minutes)).timestamp()),
        **(extra or {}),
    }
    return jwt.encode(payload, settings.secret, algorithm=settings.algorithm)


def decode_purpose_token(
    token: str, purpose: str, settings: TokenSettings
) -> dict[str, str] | None:
    try:
        payload: dict[str, str] = jwt.decode(
            token,
            settings.secret,
            algorithms=[settings.algorithm],
            audience=f"{settings.audience}:{purpose}",
            issuer=settings.issuer,
            options={"require": ["exp", "sub", "tid"]},
        )
        return payload
    except jwt.PyJWTError:
        return None
