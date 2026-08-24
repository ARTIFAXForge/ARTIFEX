"""Network safety helpers shared by search providers and page fetching."""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Iterable
from urllib.parse import urlsplit, urlunsplit

from artifex.websearch.models import (
    InvalidWebUrlError,
    SSRFBlockedError,
    WebFetchError,
)


DEFAULT_FAKE_IP_CIDRS = (
    "198.18.0.0/15",
    "fdfe:dcba:9876::/48",
)


def normalize_http_url(
    value: str,
    *,
    max_length: int = 2_048,
    preserve_fragment: bool = False,
) -> str:
    """Validate and canonicalize a caller-provided HTTP(S) URL.

    Fragments are client-side only and are removed by default before
    caching/fetching. Browser crawls may preserve a fragment because hash-based
    SPAs use it as their route; the hostname is still resolved separately
    immediately before each request.
    """

    if not isinstance(value, str):
        raise InvalidWebUrlError("URL must be a string")
    candidate = value.strip()
    if not candidate or len(candidate) > max_length:
        raise InvalidWebUrlError(f"URL must contain 1-{max_length} characters")
    parsed = urlsplit(candidate)
    if parsed.scheme.casefold() not in ("http", "https") or not parsed.hostname:
        raise InvalidWebUrlError("URL must be an absolute HTTP(S) URL")
    if parsed.username is not None or parsed.password is not None:
        raise InvalidWebUrlError("URL must not embed credentials")
    try:
        parsed.port
    except ValueError as error:
        raise InvalidWebUrlError("URL contains an invalid port") from error
    hostname = parsed.hostname.rstrip(".").casefold()
    if not hostname:
        raise InvalidWebUrlError("URL hostname must not be empty")
    netloc = hostname
    if ":" in hostname and not hostname.startswith("["):
        netloc = f"[{hostname}]"
    default_port = 443 if parsed.scheme.casefold() == "https" else 80
    if parsed.port is not None and parsed.port != default_port:
        netloc = f"{netloc}:{parsed.port}"
    return urlunsplit(
        (
            parsed.scheme.casefold(),
            netloc,
            parsed.path or "/",
            parsed.query,
            parsed.fragment if preserve_fragment else "",
        )
    )


def _is_blocked_address(ip: ipaddress._BaseAddress) -> bool:
    return bool(
        ip.is_loopback
        or ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def resolve_all_public_ips(
    host: str,
    *,
    allow_fake_ip_proxy: bool = False,
    fake_ip_cidrs: Iterable[str] = DEFAULT_FAKE_IP_CIDRS,
) -> tuple[ipaddress.IPv4Address | ipaddress.IPv6Address, ...]:
    """Resolve all A/AAAA records and fail closed if any address is restricted.

    Fake-IP ranges are accepted only when explicitly enabled by the caller. The
    default remains fail-closed for reserved/private results.
    """

    fake_ip_networks = parse_fake_ip_cidrs(fake_ip_cidrs)

    try:
        infos = socket.getaddrinfo(
            host,
            None,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
            flags=socket.AI_ADDRCONFIG,
        )
    except OSError as error:
        raise WebFetchError(
            f"host resolution failed: {host}",
            code="DNS_RESOLUTION_FAILED",
            retryable=True,
        ) from error

    addresses: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    seen: set[str] = set()
    for info in infos:
        raw = info[4][0]
        try:
            address = ipaddress.ip_address(raw)
        except ValueError as error:
            raise WebFetchError(
                f"host resolved to a non-address: {raw}",
                code="DNS_ADDRESS_INVALID",
            ) from error
        if _is_blocked_address(address) and not (
            allow_fake_ip_proxy and _is_fake_ip(address, fake_ip_networks)
        ):
            raise SSRFBlockedError(f"host resolves to a blocked address: {address}")
        if raw not in seen:
            seen.add(raw)
            addresses.append(address)
    if not addresses:
        raise WebFetchError(
            "host resolved to no public address",
            code="DNS_NO_ADDRESS",
            retryable=True,
        )
    return tuple(addresses)


async def validate_public_host(
    host: str,
    *,
    allow_fake_ip_proxy: bool = False,
    fake_ip_cidrs: Iterable[str] = DEFAULT_FAKE_IP_CIDRS,
) -> None:
    """Run potentially blocking DNS resolution off the event loop."""

    await asyncio.to_thread(
        resolve_all_public_ips,
        host,
        allow_fake_ip_proxy=allow_fake_ip_proxy,
        fake_ip_cidrs=tuple(fake_ip_cidrs),
    )


def parse_fake_ip_cidrs(
    cidrs: Iterable[str],
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    try:
        networks = tuple(ipaddress.ip_network(cidr, strict=False) for cidr in cidrs)
    except (TypeError, ValueError) as error:
        raise ValueError("fake-IP CIDR configuration is invalid") from error
    if not networks:
        raise ValueError("fake-IP CIDR configuration must not be empty")
    return networks


def _is_fake_ip(
    address: ipaddress._BaseAddress,
    networks: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...],
) -> bool:
    return any(
        address.version == network.version and address in network
        for network in networks
    )


__all__ = [
    "DEFAULT_FAKE_IP_CIDRS",
    "normalize_http_url",
    "parse_fake_ip_cidrs",
    "resolve_all_public_ips",
    "validate_public_host",
]
