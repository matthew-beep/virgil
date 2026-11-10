"""The guard on fetch_page: no requests into the homelab. See
docs/specs/agents/"Web Search Agent.md" §5.3.

Every URL the model picks, and every redirect, comes through check(): http(s)
only, the host resolved, refused if any address it resolves to isn't public.
The request then goes to the checked address (Target.pinned_url), so a second
DNS answer can't swap in a private one.
"""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit


class BlockedURL(Exception):
    """A URL fetch_page won't request, worded for the model."""


@dataclass(frozen=True)
class Target:
    url: str
    host: str  # for TLS: SNI and the certificate check
    netloc: str  # for the Host header
    address: str  # the checked IP, the one actually connected to

    def pinned_url(self) -> str:
        parts = urlsplit(self.url)
        host = f"[{self.address}]" if ":" in self.address else self.address
        return urlunsplit(parts._replace(netloc=f"{host}:{parts.port}" if parts.port else host))


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped  # ::ffff:127.0.0.1 is loopback
    # is_global is False for loopback, private, link-local, reserved, and
    # 100.64.0.0/10 (Tailscale, where central sits).
    return ip.is_global and not ip.is_multicast


async def check(url: str) -> Target:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedURL(f"Only http and https pages can be read, not '{parts.scheme or url}'")
    if not parts.hostname:
        raise BlockedURL("That URL has no host")
    if parts.username or parts.password:
        raise BlockedURL("URLs with credentials in them aren't fetched")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        addresses = await _resolve(parts.hostname, port)
    except socket.gaierror:
        raise BlockedURL(f"{parts.hostname} doesn't resolve") from None
    if not addresses or not all(is_public(a) for a in addresses):
        raise BlockedURL(f"{parts.hostname} is a private or local address: only public pages can be read")
    return Target(url=url, host=parts.hostname, netloc=parts.netloc, address=addresses[0])


async def _resolve(host: str, port: int) -> list[str]:
    # Its own function so the tests can answer for DNS.
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]
