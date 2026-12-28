"""Find the real address of a client, trusting proxy headers only from configured proxies."""

import ipaddress
from functools import lru_cache
from typing import Optional, Union

from starlette.requests import Request

from app.config import settings

_Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]
_Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


@lru_cache(maxsize=8)
def _networks(value: str) -> tuple[_Network, ...]:
    """Parse a comma-separated list of addresses and CIDR ranges."""
    return tuple(ipaddress.ip_network(part.strip(), strict=False) for part in value.split(",") if part.strip())


def _parse(value: Optional[str]) -> Optional[_Address]:
    """Parse one address, or return None if it is not valid. IPv4 inside IPv6 becomes IPv4."""
    try:
        address = ipaddress.ip_address((value or "").strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        return address.ipv4_mapped
    return address


def _is_trusted_proxy(address: _Address) -> bool:
    return any(address in network for network in _networks(settings.TRUSTED_PROXIES))


def client_address(request: Request) -> str:
    """
    Return the address of the client that sent the request.

    Anyone can send ``X-Forwarded-For``, so headers count only if the connection comes from a proxy
    listed in ``TRUSTED_PROXIES``. The header is read from the right, because each proxy appends the
    address it saw; the first one that is not a trusted proxy is the client. If only proxies are
    listed (a tunnel in front of a proxy that resets the header), ``CF-Connecting-IP`` is used.

    Args:
        request: The incoming request.

    Returns:
        The client address, or ``unknown`` if the connection has none.
    """
    host = request.client.host if request.client else ""
    peer = _parse(host)
    if peer is None:
        return host or "unknown"
    if not _is_trusted_proxy(peer):
        return str(peer)

    for part in reversed(request.headers.get("x-forwarded-for", "").split(",")):
        address = _parse(part)
        if address is None:
            break
        if not _is_trusted_proxy(address):
            return str(address)
    tunnel_client = _parse(request.headers.get("cf-connecting-ip"))
    return str(tunnel_client or peer)


def is_local_request(request: Request) -> bool:
    """True if the request comes from this computer (loopback interface)."""
    return request.client is not None and request.client.host in _LOOPBACK_HOSTS


def rate_limit_key(request: Request) -> str:
    """Return the key for rate limits: the client address, or its /64 network for IPv6."""
    host = client_address(request)
    address = _parse(host)
    if isinstance(address, ipaddress.IPv6Address):
        # One household or server gets a whole /64, so single addresses are free to rotate.
        return str(ipaddress.ip_network((address, 64), strict=False))
    return host
