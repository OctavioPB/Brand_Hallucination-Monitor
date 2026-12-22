"""Download a public web page without letting the URL reach internal systems.

URLs come from customers and from AI citations, so they are untrusted. Every hop is
resolved once, every resolved address must be public, and the connection goes to that
exact address, which closes the gap between checking a name and connecting to it.
"""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

MAX_BYTES = 2_000_000
MAX_REDIRECTS = 4
MAX_SECONDS = 20.0
_TYPES = ("text/html", "text/plain", "application/xhtml+xml")
_PORTS = {"http": 80, "https": 443}
_USER_AGENT = "Mozilla/5.0 (compatible; BrandSafetyAudit/1.0)"


class FetchError(ValueError):
    """The page cannot or must not be fetched. The message is safe to show."""


@dataclass(frozen=True)
class Page:
    url: str
    status: int
    text: str


def _public_address(host: str, port: int) -> str:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise FetchError("Host name could not be resolved") from exc
    addresses = [str(info[4][0]) for info in infos]
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if isinstance(ip, ipaddress.IPv6Address):
            # IPv4 embedded in IPv6 (mapped, 6to4, NAT64) must not bypass the check.
            embedded = ip.ipv4_mapped or ip.sixtofour
            if ip in ipaddress.ip_network("64:ff9b::/96"):
                embedded = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
            ip = embedded or ip
        if not ip.is_global or ip.is_multicast:
            raise FetchError("URL points to a non-public address")
    if not addresses:
        raise FetchError("Host name could not be resolved")
    return addresses[0]


def fetch_page(url: str, transport: httpx.BaseTransport | None = None) -> Page:
    """Fetch a page.

    Raises:
        FetchError: blocked address, bad URL, wrong content type, too large or unreachable.
    """
    deadline = time.monotonic() + MAX_SECONDS
    # trust_env=False: a proxy would resolve the name again and bypass the check.
    with httpx.Client(
        timeout=httpx.Timeout(10.0), follow_redirects=False, trust_env=False, transport=transport
    ) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                parts = urlsplit(url)
                port = parts.port
            except ValueError as exc:
                raise FetchError("Invalid URL") from exc
            if parts.scheme not in _PORTS or not parts.hostname:
                raise FetchError("Only http and https URLs are supported")
            if parts.username or parts.password:
                raise FetchError("URLs with credentials are not supported")
            if port not in (None, _PORTS[parts.scheme]):
                raise FetchError("Only the standard web ports are supported")

            address = _public_address(parts.hostname, _PORTS[parts.scheme])
            pinned = httpx.URL(url).copy_with(host=address, fragment=None)
            try:
                with client.stream(
                    "GET",
                    pinned,
                    headers={"Host": parts.hostname, "User-Agent": _USER_AGENT},
                    extensions={"sni_hostname": parts.hostname},
                ) as response:
                    if response.is_redirect:
                        url = urljoin(url, response.headers["location"])
                        continue
                    content_type = response.headers.get("content-type", "").split(";")[0].strip()
                    if content_type.lower() not in _TYPES:
                        raise FetchError(f"Unsupported content type: {content_type or 'unknown'}")
                    body = bytearray()
                    for chunk in response.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise FetchError("Page is too large")
                        if time.monotonic() > deadline:
                            raise FetchError("Page took too long to download")
                    encoding = response.charset_encoding or "utf-8"
                    try:
                        text = body.decode(encoding, errors="replace")
                    except LookupError:
                        text = body.decode("utf-8", errors="replace")
                    return Page(url, response.status_code, text)
            except httpx.HTTPError as exc:
                raise FetchError("Page could not be downloaded") from exc
    raise FetchError("Too many redirects")
