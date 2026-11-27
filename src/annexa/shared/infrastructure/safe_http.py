import ipaddress
import socket
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import anyio
import httpx


class UnsafeDestinationError(ValueError):
    pass


@dataclass(frozen=True)
class ResolvedDestination:
    url: str
    host: str
    pinned_url: str


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return ip.is_global and not ip.is_multicast


async def resolve_public_destination(url: str) -> ResolvedDestination:
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise UnsafeDestinationError("Only https:// destinations are allowed.")
    if parts.username or parts.password:
        raise UnsafeDestinationError("Credentials in URLs are not allowed.")
    host = parts.hostname.rstrip(".").lower()
    port = parts.port or 443
    try:
        infos = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise UnsafeDestinationError(f"Cannot resolve host '{host}'.") from exc
    addresses = sorted({str(info[4][0]) for info in infos})
    if not addresses:
        raise UnsafeDestinationError(f"Cannot resolve host '{host}'.")
    blocked = [a for a in addresses if not _is_public(a)]
    if blocked:
        raise UnsafeDestinationError(f"Host '{host}' resolves to a non-public address.")
    chosen = addresses[0]
    netloc_host = f"[{chosen}]" if ":" in chosen else chosen
    pinned = urlunsplit(("https", f"{netloc_host}:{port}", parts.path or "/", parts.query, ""))
    return ResolvedDestination(url=url, host=host, pinned_url=pinned)


async def post_json_safely(
    client: httpx.AsyncClient,
    url: str,
    body: dict[str, Any],
    *,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    destination = await resolve_public_destination(url)
    request_headers = {"Host": destination.host, **(headers or {})}
    return await client.post(
        destination.pinned_url,
        json=body,
        headers=request_headers,
        extensions={"sni_hostname": destination.host},
    )
