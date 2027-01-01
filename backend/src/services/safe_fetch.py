"""
Fetch a web page from a user-supplied URL without reaching internal addresses.

Every hop: http/https only, every resolved address must be public, and the
connection goes to the checked address itself, so a second DNS answer cannot
change the target. TLS is still verified against the host name in the URL.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket

import httpx

MAX_REDIRECTS = 3
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 10         # seconds per network operation
TOTAL_TIMEOUT = 20   # seconds for the whole fetch, redirects included

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


class UnsafeURL(ValueError):
    """The URL, or something it led to, may not be fetched."""


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        # IPv6 forms that carry an IPv4 address are judged by that address.
        embedded = ip.ipv4_mapped or ip.sixtofour
        if embedded is None and ip in _NAT64:
            embedded = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if ip.teredo:
            return False
        if embedded is not None:
            ip = embedded
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


async def _checked_address(host: str, port: int) -> str:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, port, type=socket.SOCK_STREAM
        )
    except (OSError, UnicodeError):
        raise UnsafeURL("host does not resolve")
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(_is_public(a) for a in addresses):
        raise UnsafeURL("address is not public")
    return addresses[0]


def _transport() -> httpx.AsyncBaseTransport:
    return httpx.AsyncHTTPTransport()


async def _fetch(url: str) -> tuple[str, str]:
    for _ in range(MAX_REDIRECTS + 1):
        try:
            target = httpx.URL(url)
        except httpx.InvalidURL:
            raise UnsafeURL("invalid URL")
        host = target.raw_host.decode("ascii")
        if target.scheme not in ("http", "https") or not host or target.userinfo:
            raise UnsafeURL("only plain http and https URLs are allowed")
        address = await _checked_address(host, target.port or (443 if target.scheme == "https" else 80))

        # One client per hop: a pooled connection must not be reused for another host.
        async with httpx.AsyncClient(
            transport=_transport(), timeout=TIMEOUT, trust_env=False, follow_redirects=False
        ) as client:
            request = client.build_request(
                "GET",
                target.copy_with(host=address),
                headers={
                    "Host": target.netloc.decode("ascii"),
                    "User-Agent": "NEXUS-Bot/1.0",
                    "Accept-Encoding": "identity",
                },
                extensions={"sni_hostname": host},
            )
            response = await client.send(request, stream=True)
            try:
                if response.status_code in (301, 302, 303, 307, 308):
                    location = response.headers.get("location")
                    if not location:
                        raise UnsafeURL("redirect without a location")
                    url = str(target.join(location))
                    continue
                response.raise_for_status()
                # Compressed answers are refused: they could expand past the limit.
                if response.headers.get("content-encoding", "identity") != "identity":
                    raise UnsafeURL("compressed response")
                body = bytearray()
                async for chunk in response.aiter_raw():
                    body += chunk
                    if len(body) > MAX_BYTES:
                        raise UnsafeURL("response too large")
                try:
                    text = body.decode(response.charset_encoding or "utf-8", errors="replace")
                except LookupError:
                    text = body.decode("utf-8", errors="replace")
                return url, text
            finally:
                await response.aclose()
    raise UnsafeURL("too many redirects")


async def fetch_public_page(url: str) -> tuple[str, str]:
    """Return (final URL, body text). Raises on anything unsafe, slow or too large."""
    return await asyncio.wait_for(_fetch(url), TOTAL_TIMEOUT)
