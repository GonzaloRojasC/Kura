"""HTTP fetching that cannot be pointed at the owner's own network.

Links come from the share sheet, so anyone who gets a link saved could try to
make the worker request http://192.168.1.1/ or a cloud metadata address. The
check runs where the connection is opened: every host name is resolved, every
address must be public, and the socket connects to the address that was
checked. Redirects go through the same check, and DNS cannot change the answer
between the check and the connection.
"""

import ipaddress
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpcore
import httpx

from .. import __version__
from ..errors import PermanentJobError

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

USER_AGENT = f"Mozilla/5.0 (compatible; kura-worker/{__version__})"


class BlockedAddressError(PermanentJobError):
    """The link points at a private, local or non-web address."""


class HttpStatusError(PermanentJobError):
    """The site answered with an error that retrying will not fix."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class TransientHttpError(Exception):
    """The site is busy or failing; try again later."""

    def __init__(self, status: int) -> None:
        super().__init__(f"The site answered HTTP {status}.")
        self.status = status


@dataclass(frozen=True)
class FetchedPage:
    url: str
    content_type: str
    body: bytes


class Fetcher(Protocol):
    def get(self, url: str, accept: str = ...) -> FetchedPage: ...


# IPv6 ranges that carry an IPv4 address; on NAT64 networks they reach it.
_EMBEDS_IPV4 = (
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64
    ipaddress.ip_network("::/96"),  # IPv4-compatible (deprecated)
)


def is_public_address(ip: IPAddress) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        elif any(ip in network for network in _EMBEDS_IPV4):
            ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    return ip.is_global and not ip.is_multicast


class _GuardedBackend(httpcore.SyncBackend):
    def __init__(self, is_allowed: Callable[[IPAddress], bool]) -> None:
        self._is_allowed = is_allowed

    def connect_tcp(
        self, host, port, timeout=None, local_address=None, socket_options=None
    ):
        address = self._checked_address(host, port)
        return super().connect_tcp(
            address, port, timeout, local_address, socket_options
        )

    def _checked_address(self, host: str, port: int) -> str:
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as error:
            raise PermanentJobError(f"The site {host} could not be found.") from error
        addresses = [ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos]
        # Every address must pass, or a host could mix a public and a private one.
        if not addresses or not all(self._is_allowed(ip) for ip in addresses):
            raise BlockedAddressError(
                "Kura does not open links to private or local network addresses."
            )
        return str(addresses[0])


class SafeFetcher:
    def __init__(
        self,
        *,
        is_allowed: Callable[[IPAddress], bool] = is_public_address,
        timeout: float = 15.0,
        total_timeout: float = 60.0,
        max_bytes: int = 5_000_000,
        max_redirects: int = 5,
    ) -> None:
        self._total_timeout = total_timeout
        self._max_bytes = max_bytes
        transport = httpx.HTTPTransport(retries=0)
        # httpx has no public hook for the connection step; swap the pool's
        # network backend. test_fetch.py fails if this ever stops taking effect.
        transport._pool._network_backend = _GuardedBackend(is_allowed)
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(timeout),
            follow_redirects=True,
            max_redirects=max_redirects,
            trust_env=False,  # a proxy would connect for us and skip the check
            headers={"User-Agent": USER_AGENT, "Accept-Language": "es,en;q=0.8"},
        )

    def get(self, url: str, accept: str = "text/html,*/*;q=0.8") -> FetchedPage:
        try:
            scheme = httpx.URL(url).scheme
        except httpx.InvalidURL as error:
            raise PermanentJobError("This link is not a valid web address.") from error
        if scheme not in ("http", "https"):
            raise BlockedAddressError("Kura only opens http and https links.")
        deadline = time.monotonic() + self._total_timeout
        try:
            with self._client.stream(
                "GET", url, headers={"Accept": accept}
            ) as response:
                _raise_for_status(response.status_code)
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > self._max_bytes:
                        raise PermanentJobError(
                            f"The page is larger than {self._max_bytes // 1_000_000 or 1} MB."
                        )
                    if time.monotonic() > deadline:
                        raise TimeoutError("The site sent the page too slowly.")
                content_type = response.headers.get("content-type", "")
                return FetchedPage(
                    url=str(response.url),
                    content_type=content_type.split(";")[0].strip().lower(),
                    body=bytes(body),
                )
        except httpx.TooManyRedirects as error:
            raise PermanentJobError("The link redirects too many times.") from error
        except httpx.InvalidURL as error:
            raise PermanentJobError("This link is not a valid web address.") from error

    def close(self) -> None:
        self._client.close()


def _raise_for_status(status: int) -> None:
    if status < 400:
        return
    if status == 429 or status >= 500:
        raise TransientHttpError(status)
    if status in (404, 410):
        raise HttpStatusError(status, f"The page was not found (HTTP {status}).")
    if status in (401, 403, 451):
        raise HttpStatusError(
            status, f"The site refused access to the page (HTTP {status})."
        )
    raise HttpStatusError(status, f"The site could not serve the page (HTTP {status}).")
