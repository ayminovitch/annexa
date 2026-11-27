import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from annexa.config.settings import Settings
from annexa.identity.application.security import (
    TokenSettings,
    api_key_matches,
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_secret,
    parse_api_key,
    verify_secret,
)
from annexa.identity.domain.entities import Permission, Role
from annexa.shared.domain.ids import TenantId, UserId
from tests.fakes import FakeClock

TOKENS = TokenSettings(
    secret="s" * 40, algorithm="HS256", issuer="annexa", audience="annexa-api", expires_minutes=15
)


def test_token_round_trip_carries_tenant_and_role_permissions() -> None:
    tenant, user = TenantId(uuid.uuid4()), UserId(uuid.uuid4())
    issued = create_access_token(
        user_id=user,
        tenant_id=tenant,
        role=Role.ENGINEER,
        clock=FakeClock(datetime.now(UTC)),
        settings=TOKENS,
    )
    principal = decode_access_token(issued.access_token, TOKENS)
    assert principal is not None
    assert principal.tenant_id == tenant and principal.user_id == user
    assert principal.can(Permission.EVIDENCE_WRITE)
    assert not principal.can(Permission.SYSTEMS_APPROVE)


def test_token_with_wrong_audience_or_secret_is_rejected() -> None:
    issued = create_access_token(
        user_id=UserId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        role=Role.OWNER,
        clock=FakeClock(datetime.now(UTC)),
        settings=TOKENS,
    )
    other_audience = TokenSettings(**{**TOKENS.__dict__, "audience": "other"})
    other_secret = TokenSettings(**{**TOKENS.__dict__, "secret": "x" * 40})
    assert decode_access_token(issued.access_token, other_audience) is None
    assert decode_access_token(issued.access_token, other_secret) is None
    assert decode_access_token("garbage", TOKENS) is None


def test_expired_token_is_rejected() -> None:
    clock = FakeClock()
    issued = create_access_token(
        user_id=UserId(uuid.uuid4()),
        tenant_id=TenantId(uuid.uuid4()),
        role=Role.OWNER,
        clock=clock,
        settings=TokenSettings(**{**TOKENS.__dict__, "expires_minutes": 1}),
    )
    clock.advance(days=-1)
    assert decode_access_token(issued.access_token, TOKENS) is None


def test_password_hashing() -> None:
    hashed = hash_secret("correct horse battery")
    assert verify_secret(hashed, "correct horse battery")
    assert not verify_secret(hashed, "wrong")
    assert not verify_secret("not-a-hash", "x")


def test_api_key_format_and_matching() -> None:
    generated = generate_api_key()
    parsed = parse_api_key(generated.plaintext)
    assert parsed is not None
    prefix, secret = parsed
    assert prefix == generated.prefix
    assert api_key_matches(secret, generated.secret_hash)
    assert not api_key_matches(secret + "x", generated.secret_hash)
    assert parse_api_key("ank_only") is None
    assert parse_api_key("Bearer abc") is None


def test_production_requires_real_secrets() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret="short")
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            jwt_secret="x" * 40,
            secret_encryption_key="ZGV2LW9ubHktZW5jcnlwdGlvbi1rZXktMzJieXRlcyE=",
        )
    settings = Settings(
        environment="production",
        jwt_secret="x" * 40,
        secret_encryption_key="ZGV2LW9ubHktZW5jcnlwdGlvbi1rZXktMzJieXRlcyE=",
        ledger_signing_key="cHJvZHVjdGlvbi1sZWRnZXItc2lnbmluZy1rZXktMzI",
    )
    assert settings.is_production and not settings.demo_dashboard


def test_screening_mode_auto_follows_provider() -> None:
    assert not Settings(llm_provider="none").uses_llm_screening
    assert Settings(llm_provider="gemini", gemini_api_key="k").uses_llm_screening
    assert not Settings(llm_provider="gemini", screening_mode="keyword").uses_llm_screening
