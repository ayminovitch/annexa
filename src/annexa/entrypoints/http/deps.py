from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from annexa.entrypoints.di import Container
from annexa.identity.application.security import API_KEY_PREFIX, decode_access_token
from annexa.identity.domain.entities import Principal
from annexa.shared.domain.exceptions import AuthenticationError, RateLimitedError

bearer_scheme = HTTPBearer(auto_error=False, description="JWT access token or API key")


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


ContainerDep = Annotated[Container, Depends(get_container)]


async def get_principal(
    request: Request,
    container: ContainerDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> Principal:
    raw = credentials.credentials if credentials else request.headers.get("x-api-key")
    if not raw:
        raise AuthenticationError("Missing bearer token or API key.")
    if raw.startswith(f"{API_KEY_PREFIX}_"):
        principal = await container.auth.authenticate_api_key(raw)
    else:
        decoded = decode_access_token(raw, container.token_settings)
        if decoded is None:
            raise AuthenticationError("Invalid or expired access token.")
        principal = decoded
    request.state.principal = principal
    return principal


PrincipalDep = Annotated[Principal, Depends(get_principal)]


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def enforce_rate_limit(
    container: Container, key: str, limit: int, window_seconds: int = 60
) -> None:
    if not await container.rate_limiter.hit(key, limit, window_seconds):
        raise RateLimitedError("Too many requests. Try again in a minute.")
