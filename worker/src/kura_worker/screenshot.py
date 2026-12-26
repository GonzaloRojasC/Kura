"""A picture of a page's first screen, for links with no image of their own.

Uses the Microsoft Edge that ships with Windows, headless, with a throwaway
profile: no sign-ins, no extensions, nothing kept after the shot.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import select
import shutil
import socket
import subprocess
import tempfile
import threading
from collections.abc import Callable
from typing import Self
from pathlib import Path
from urllib.parse import urlsplit

from .extract.fetch import is_public_address

log = logging.getLogger(__name__)

TIMEOUT = 40
WINDOW = "1280,800"
CANDIDATES = (
    r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe",
    r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe",
    r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe",
)


def find_edge() -> Path | None:
    for candidate in CANDIDATES:
        path = Path(os.path.expandvars(candidate))
        if path.is_file():
            return path
    found = shutil.which("msedge")
    return Path(found) if found else None


def _public_host(url: str) -> bool:
    """Only public web pages: a shot of a LAN page could show private things."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    try:
        infos = socket.getaddrinfo(
            parts.hostname, parts.port or 443, type=socket.SOCK_STREAM
        )
    except OSError:
        return False
    addresses = {ipaddress.ip_address(info[4][0]) for info in infos}
    return bool(addresses) and all(is_public_address(ip) for ip in addresses)


_FIND = Path("find-edge")


class GuardProxy:
    """A small local HTTP proxy that only connects to public addresses.

    Edge sends every request through it (page, redirects, scripts, images), so a
    public page that redirects or links to a LAN or loopback address gets a 403.
    """

    def __init__(
        self, is_allowed: Callable[[ipaddress._BaseAddress], bool] = is_public_address
    ) -> None:
        self._is_allowed = is_allowed
        self._server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server.bind(("127.0.0.1", 0))
        self._server.listen(32)
        self._server.settimeout(0.5)
        self.port = self._server.getsockname()[1]
        self._closed = threading.Event()
        self._thread = threading.Thread(
            target=self._accept, name="kura-shot-proxy", daemon=True
        )

    def __enter__(self) -> Self:
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._closed.set()
        self._thread.join(timeout=2)
        self._server.close()

    def _accept(self) -> None:
        while not self._closed.is_set():
            try:
                client, _ = self._server.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _resolve(self, host: str, port: int) -> str | None:
        """The first address of `host`, if every one of its addresses is allowed."""
        try:
            infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError:
            return None
        addresses = [info[4][0] for info in infos]
        if not addresses or not all(
            self._is_allowed(ipaddress.ip_address(a)) for a in addresses
        ):
            return None
        return addresses[0]

    def _handle(self, client: socket.socket) -> None:
        client.settimeout(TIMEOUT)
        try:
            head = b""
            while b"\r\n\r\n" not in head and len(head) < 65536:
                chunk = client.recv(4096)
                if not chunk:
                    return
                head += chunk
            first = head.split(b"\r\n", 1)[0].decode("latin-1")
            method, target, _ = (first.split(" ") + ["", ""])[:3]
            if method == "CONNECT":
                host, _, port_text = target.rpartition(":")
                port = int(port_text or 443)
                rest = b""
            else:
                parts = urlsplit(target)
                if parts.scheme != "http" or not parts.hostname:
                    raise ValueError("not an http proxy request")
                host, port = parts.hostname, parts.port or 80
                path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                rest = head.replace(target.encode("latin-1"), path.encode("latin-1"), 1)
            address = self._resolve(host.strip("[]"), port)
            if address is None:
                client.sendall(
                    b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n"
                )
                return
            upstream = socket.create_connection((address, port), timeout=TIMEOUT)
            if method == "CONNECT":
                client.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            else:
                upstream.sendall(rest)
            _pipe(client, upstream)
        except (OSError, ValueError):
            pass
        finally:
            client.close()


def _pipe(a: socket.socket, b: socket.socket) -> None:
    try:
        sockets = [a, b]
        while True:
            ready, _, _ = select.select(sockets, [], [], TIMEOUT)
            if not ready:
                return
            for source in ready:
                data = source.recv(65536)
                if not data:
                    return
                (b if source is a else a).sendall(data)
    finally:
        b.close()


class EdgeCamera:
    def __init__(
        self,
        browser: Path | None = _FIND,
        *,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        is_public: Callable[[str], bool] = _public_host,
    ) -> None:
        self._browser = find_edge() if browser is _FIND else browser
        self._run = run
        self._is_public = is_public

    @property
    def available(self) -> bool:
        return self._browser is not None

    def capture(self, url: str) -> bytes | None:
        if self._browser is None or not self._is_public(url):
            return None
        with (
            tempfile.TemporaryDirectory(prefix="kura-shot-") as folder,
            GuardProxy() as proxy,
        ):
            shot = Path(folder) / "shot.png"
            command = [
                str(self._browser),
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--mute-audio",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-extensions",
                "--disable-sync",
                "--disable-background-networking",
                "--block-new-web-contents",
                f"--proxy-server=http://127.0.0.1:{proxy.port}",
                # Chrome skips the proxy for loopback unless told otherwise.
                "--proxy-bypass-list=<-loopback>",
                f"--user-data-dir={Path(folder) / 'profile'}",
                f"--window-size={WINDOW}",
                "--virtual-time-budget=8000",
                f"--screenshot={shot}",
                url,
            ]
            try:
                self._run(
                    command,
                    timeout=TIMEOUT,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired) as error:
                log.info("Edge could not take a screenshot: %s", error)
                return None
            return shot.read_bytes() if shot.is_file() and shot.stat().st_size else None
