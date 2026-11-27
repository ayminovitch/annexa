import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from annexa.entrypoints.http.deps import (
    ContainerDep,
    PrincipalDep,
    client_ip,
    enforce_rate_limit,
)
from annexa.entrypoints.http.session import OIDC_COOKIE, set_session_cookies
from annexa.identity.application.services import TokenPair
from annexa.identity.domain.entities import ApiKey, Permission, Role, User
from annexa.shared.domain.ids import ApiKeyId, TenantId, UserId

router = APIRouter()


class TokenRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=256)


class MeResponse(BaseModel):
    subject_id: str
    kind: str
    tenant_id: uuid.UUID
    role: Role | None
    permissions: list[Permission]


class UserCreate(BaseModel):
    email: str = Field(max_length=255)
    role: Role
    password: str = Field(min_length=12, max_length=256)


class UserOut(BaseModel):
    id: uuid.UUID
    email: str
    role: Role
    is_active: bool
    created_at: datetime

    @classmethod
    def of(cls, user: User) -> "UserOut":
        return cls(
            id=user.id,
            email=user.email,
            role=user.role,
            is_active=user.is_active,
            created_at=user.created_at,
        )


class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    scopes: list[Permission] = Field(min_length=1)


class ApiKeyOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    scopes: list[Permission]
    created_at: datetime
    last_used_at: datetime | None
    revoked_at: datetime | None

    @classmethod
    def of(cls, key: ApiKey) -> "ApiKeyOut":
        return cls(
            id=key.id,
            name=key.name,
            prefix=key.prefix,
            scopes=sorted(key.scopes),
            created_at=key.created_at,
            last_used_at=key.last_used_at,
            revoked_at=key.revoked_at,
        )


class ApiKeyCreated(ApiKeyOut):
    key: str


class TokenPairOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str
    expires_in: int


class LoginOut(BaseModel):
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str | None = None
    expires_in: int | None = None
    mfa_required: bool = False
    mfa_token: str | None = None


class MfaVerifyIn(BaseModel):
    mfa_token: str = Field(max_length=2000)
    code: str = Field(min_length=6, max_length=20)


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=20, max_length=200)


class ResetRequestIn(BaseModel):
    email: str = Field(max_length=255)


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=12, max_length=256)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(min_length=12, max_length=256)


class MfaSetupOut(BaseModel):
    secret: str
    otpauth_uri: str


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


class OidcConfigIn(BaseModel):
    issuer: str = Field(max_length=300)
    client_id: str = Field(min_length=1, max_length=300)
    client_secret: str = Field(min_length=1, max_length=1000)
    allowed_domains: list[str] = Field(min_length=1, max_length=20)
    default_role: Role = Role.ENGINEER
    enabled: bool = True


def _pair(tokens: TokenPair) -> TokenPairOut:
    return TokenPairOut(
        access_token=tokens.access_token,
        refresh_token=tokens.refresh_token,
        token_type=tokens.token_type,
        expires_in=tokens.expires_in,
    )


@router.post(
    "/auth/token", response_model=LoginOut, response_model_exclude_none=True, tags=["Auth"]
)
async def issue_token(body: TokenRequest, request: Request, container: ContainerDep) -> LoginOut:
    limit = container.settings.rate_limit_login_per_minute
    await enforce_rate_limit(container, f"login:ip:{client_ip(request)}", limit)
    await enforce_rate_limit(container, f"login:email:{body.email.strip().lower()}", limit)
    result = await container.auth.login(body.email, body.password)
    if result.tokens is None:
        return LoginOut(mfa_required=True, mfa_token=result.mfa_token)
    return LoginOut(**_pair(result.tokens).model_dump())


@router.post("/auth/mfa/verify", response_model=TokenPairOut, tags=["Auth"])
async def verify_mfa(body: MfaVerifyIn, request: Request, container: ContainerDep) -> TokenPairOut:
    await enforce_rate_limit(
        container, f"mfa:ip:{client_ip(request)}", container.settings.rate_limit_login_per_minute
    )
    return _pair(await container.auth.complete_mfa(body.mfa_token, body.code))


@router.post("/auth/refresh", response_model=TokenPairOut, tags=["Auth"])
async def refresh(body: RefreshIn, container: ContainerDep) -> TokenPairOut:
    return _pair(await container.auth.refresh(body.refresh_token))


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT, tags=["Auth"])
async def logout(body: RefreshIn, container: ContainerDep) -> None:
    await container.auth.logout(body.refresh_token)


@router.post("/auth/password-reset", status_code=status.HTTP_202_ACCEPTED, tags=["Auth"])
async def request_reset(body: ResetRequestIn, request: Request, container: ContainerDep) -> None:
    await enforce_rate_limit(container, f"reset:ip:{client_ip(request)}", 5)
    await container.auth.request_password_reset(body.email)


@router.post("/auth/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT, tags=["Auth"])
async def confirm_reset(body: ResetConfirmIn, container: ContainerDep) -> None:
    await container.auth.reset_password(body.token, body.new_password)


@router.post("/auth/password", status_code=status.HTTP_204_NO_CONTENT, tags=["Auth"])
async def change_password(
    body: PasswordChangeIn, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.auth.change_password(principal, body.current_password, body.new_password)


@router.post("/auth/mfa/setup", response_model=MfaSetupOut, tags=["Auth"])
async def mfa_setup(principal: PrincipalDep, container: ContainerDep) -> MfaSetupOut:
    setup = await container.auth.start_mfa_setup(principal)
    return MfaSetupOut(secret=setup.secret, otpauth_uri=setup.otpauth_uri)


@router.post("/auth/mfa/enable", response_model=RecoveryCodesOut, tags=["Auth"])
async def mfa_enable(
    body: MfaCodeIn, principal: PrincipalDep, container: ContainerDep
) -> RecoveryCodesOut:
    return RecoveryCodesOut(recovery_codes=await container.auth.enable_mfa(principal, body.code))


@router.post("/auth/mfa/disable", status_code=status.HTTP_204_NO_CONTENT, tags=["Auth"])
async def mfa_disable(body: MfaCodeIn, principal: PrincipalDep, container: ContainerDep) -> None:
    await container.auth.disable_mfa(principal, body.code)


@router.get("/auth/oidc/{tenant_id}/login", tags=["Auth"])
async def oidc_login(tenant_id: uuid.UUID, container: ContainerDep) -> RedirectResponse:
    start = await container.oidc.start(TenantId(tenant_id))
    response = RedirectResponse(start.authorization_url, status_code=302)
    response.set_cookie(
        OIDC_COOKIE,
        start.state_cookie,
        max_age=600,
        httponly=True,
        secure=container.settings.is_production,
        samesite="lax",
        path="/auth/oidc",
    )
    return response


@router.get("/auth/oidc/callback", tags=["Auth"])
async def oidc_callback(
    request: Request,
    container: ContainerDep,
    state: Annotated[str, Query(max_length=200)],
    code: Annotated[str, Query(max_length=2000)],
) -> RedirectResponse:
    user = await container.oidc.finish(request.cookies.get(OIDC_COOKIE), state, code)
    tokens = await container.auth.issue_for_user(user)
    response = RedirectResponse("/console", status_code=303)
    set_session_cookies(response, tokens, secure=container.settings.is_production)
    response.delete_cookie(OIDC_COOKIE, path="/auth/oidc")
    return response


@router.put("/integrations/oidc", status_code=status.HTTP_204_NO_CONTENT, tags=["Integrations"])
async def configure_oidc(
    body: OidcConfigIn, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.identity.configure_oidc(
        principal,
        issuer=body.issuer,
        client_id=body.client_id,
        client_secret=body.client_secret,
        allowed_domains=body.allowed_domains,
        default_role=body.default_role,
        enabled=body.enabled,
    )


@router.get("/auth/me", response_model=MeResponse, tags=["Auth"])
async def me(principal: PrincipalDep) -> MeResponse:
    return MeResponse(
        subject_id=principal.subject_id,
        kind=principal.kind.value,
        tenant_id=principal.tenant_id,
        role=principal.role,
        permissions=sorted(principal.permissions),
    )


@router.post(
    "/users",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    tags=["Users"],
)
async def create_user(
    body: UserCreate, principal: PrincipalDep, container: ContainerDep
) -> UserOut:
    user = await container.identity.create_user(
        principal, email=body.email, role=body.role, password=body.password
    )
    return UserOut.of(user)


@router.get("/users", response_model=list[UserOut], tags=["Users"])
async def list_users(
    principal: PrincipalDep,
    container: ContainerDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[UserOut]:
    users = await container.identity.list_users(principal, limit, offset)
    return [UserOut.of(u) for u in users]


@router.post(
    "/users/{user_id}/deactivate",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Users"],
)
async def deactivate_user(
    user_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.identity.deactivate_user(principal, UserId(user_id))


@router.post(
    "/users/{user_id}/erase",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Users"],
    description="Erase a user's personal data (GDPR Article 17). Audit history is kept.",
)
async def erase_user(user_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep) -> None:
    await container.identity.erase_user(principal, UserId(user_id))


@router.post(
    "/api-keys",
    response_model=ApiKeyCreated,
    status_code=status.HTTP_201_CREATED,
    tags=["API keys"],
)
async def create_api_key(
    body: ApiKeyCreate, principal: PrincipalDep, container: ContainerDep
) -> ApiKeyCreated:
    created = await container.identity.create_api_key(
        principal, name=body.name, scopes=set(body.scopes)
    )
    return ApiKeyCreated(**ApiKeyOut.of(created.key).model_dump(), key=created.plaintext)


@router.get("/api-keys", response_model=list[ApiKeyOut], tags=["API keys"])
async def list_api_keys(principal: PrincipalDep, container: ContainerDep) -> list[ApiKeyOut]:
    return [ApiKeyOut.of(k) for k in await container.identity.list_api_keys(principal)]


@router.delete("/api-keys/{key_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["API keys"])
async def revoke_api_key(
    key_id: uuid.UUID, principal: PrincipalDep, container: ContainerDep
) -> None:
    await container.identity.revoke_api_key(principal, ApiKeyId(key_id))
