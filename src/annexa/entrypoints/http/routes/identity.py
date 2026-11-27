import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel, Field

from annexa.entrypoints.http.deps import (
    ContainerDep,
    PrincipalDep,
    client_ip,
    enforce_rate_limit,
)
from annexa.identity.domain.entities import ApiKey, Permission, Role, User
from annexa.shared.domain.ids import ApiKeyId, UserId

router = APIRouter()


class TokenRequest(BaseModel):
    email: str = Field(max_length=255)
    password: str = Field(max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_in: int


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


@router.post("/auth/token", response_model=TokenResponse, tags=["Auth"])
async def issue_token(
    body: TokenRequest, request: Request, container: ContainerDep
) -> TokenResponse:
    limit = container.settings.rate_limit_login_per_minute
    await enforce_rate_limit(container, f"login:ip:{client_ip(request)}", limit)
    await enforce_rate_limit(container, f"login:email:{body.email.strip().lower()}", limit)
    token = await container.auth.login(body.email, body.password)
    return TokenResponse(
        access_token=token.access_token,
        token_type=token.token_type,
        expires_in=token.expires_in,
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
