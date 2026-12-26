"""A picture of a page's first screen, for links with no image of their own.

Uses the Microsoft Edge that ships with Windows, headless, with a throwaway
profile: no sign-ins, no extensions, nothing kept after the shot.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Callable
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
        with tempfile.TemporaryDirectory(prefix="kura-shot-") as folder:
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
