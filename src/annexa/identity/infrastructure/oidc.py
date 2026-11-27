import time
from typing import Any

import anyio
import httpx
import jwt

from annexa.identity.application.oidc import OidcClient, ProviderMetadata

DISCOVERY_TTL_SECONDS = 3600


class HttpOidcClient(OidcClient):
    def __init__(
        self, timeout_seconds: float = 10.0, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._timeout = timeout_seconds
        self._transport = transport
        self._discovery: dict[str, tuple[float, ProviderMetadata]] = {}
        self._jwks: dict[str, tuple[float, dict[str, Any]]] = {}

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def discover(self, issuer: str) -> ProviderMetadata:
        cached = self._discovery.get(issuer)
        if cached and cached[0] > time.monotonic():
            return cached[1]
        async with self._client() as client:
            response = await client.get(f"{issuer}/.well-known/openid-configuration")
            response.raise_for_status()
            data = response.json()
        if data.get("issuer", "").rstrip("/") != issuer:
            raise ValueError("Discovery document issuer does not match")
        metadata = ProviderMetadata(
            authorization_endpoint=data["authorization_endpoint"],
            token_endpoint=data["token_endpoint"],
            jwks_uri=data["jwks_uri"],
        )
        self._discovery[issuer] = (time.monotonic() + DISCOVERY_TTL_SECONDS, metadata)
        return metadata

    async def exchange_code(
        self,
        *,
        token_endpoint: str,
        code: str,
        redirect_uri: str,
        client_id: str,
        client_secret: str,
        code_verifier: str,
    ) -> str:
        async with self._client() as client:
            response = await client.post(
                token_endpoint,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code_verifier": code_verifier,
                },
            )
            response.raise_for_status()
            token = response.json().get("id_token")
        if not isinstance(token, str):
            raise ValueError("Token response had no id_token")
        return token

    async def _keys(self, jwks_uri: str, *, refresh: bool = False) -> dict[str, Any]:
        cached = self._jwks.get(jwks_uri)
        if cached and cached[0] > time.monotonic() and not refresh:
            return cached[1]
        async with self._client() as client:
            response = await client.get(jwks_uri)
            response.raise_for_status()
            keys: dict[str, Any] = response.json()
        self._jwks[jwks_uri] = (time.monotonic() + DISCOVERY_TTL_SECONDS, keys)
        return keys

    async def verify_id_token(
        self, *, id_token: str, jwks_uri: str, issuer: str, client_id: str
    ) -> dict[str, Any]:
        kid = jwt.get_unverified_header(id_token).get("kid")
        for refresh in (False, True):
            keyset = jwt.PyJWKSet.from_dict(await self._keys(jwks_uri, refresh=refresh))
            match = next((k for k in keyset.keys if k.key_id == kid), None)
            if match is not None:
                break
        else:
            raise ValueError("Signing key not found")
        claims: dict[str, Any] = await anyio.to_thread.run_sync(
            lambda: jwt.decode(
                id_token,
                match.key,
                algorithms=["RS256", "ES256", "PS256"],
                audience=client_id,
                issuer=issuer,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
                leeway=30,
            )
        )
        return claims
