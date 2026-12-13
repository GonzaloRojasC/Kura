"""Turns a shared link into its canonical form so the same content is saved
once, no matter which app or device shared it.

Port of `web/src/lib/capture/normalize-url.ts`; keep both in step.
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# Longer URLs are almost always junk; browsers and proxies cap around this size too.
MAX_URL_LENGTH = 2048

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f]")

# Parameters added by share sheets and ad trackers; they never change the content.
_TRACKING_PARAMS = frozenset({"si", "igsh", "igshid", "fbclid"})
_TRACKING_PREFIXES = ("utm_",)

# Registrable domains per source; subdomains (m., www., es.) match too.
_SOURCE_DOMAINS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch"),
    "x": ("x.com", "twitter.com"),
    "linkedin": ("linkedin.com",),
    "pinterest": ("pinterest.com", "pin.it"),
}

# Hosts that serve the main YouTube site; others (music.youtube.com) stay as they are.
_YOUTUBE_MAIN_HOSTS = frozenset({"youtube.com", "m.youtube.com", "youtu.be"})
_DEFAULT_PORTS = {"http": 80, "https": 443}


class InvalidUrlError(ValueError):
    def __init__(self, value: str) -> None:
        super().__init__(f"Not a valid http(s) URL: {value!r}")


@dataclass(frozen=True)
class NormalizedUrl:
    canonical_url: str
    source: str


def normalize_url(value: str) -> NormalizedUrl:
    scheme, host, port, path, query, fragment = _parse_http_url(value)

    pairs = parse_qsl(query, keep_blank_values=True)
    kept = [(k, v) for k, v in pairs if not _is_tracking(k)]
    if len(kept) != len(pairs):
        query = urlencode(kept)

    source = _detect_source(host)
    if source == "youtube":
        if host == "youtu.be":
            video_id = path[1:].split("/")[0]
            if not video_id:
                raise InvalidUrlError(value)
            path = "/watch"
            query = urlencode([("v", video_id), *kept])
        if host in _YOUTUBE_MAIN_HOSTS:
            host = "www.youtube.com"

    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return NormalizedUrl(urlunsplit((scheme, netloc, path, query, fragment)), source)


def _parse_http_url(value: str) -> tuple[str, str, int | None, str, str, str]:
    text = value.strip()
    if len(text) > MAX_URL_LENGTH or _CONTROL_CHARACTERS.search(text):
        raise InvalidUrlError(value)
    try:
        text.encode("utf-8")  # a lone surrogate cannot be encoded
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
        user, password = parts.username, parts.password
    except ValueError:
        raise InvalidUrlError(value) from None
    if parts.scheme not in _DEFAULT_PORTS or not host or " " in parts.netloc:
        raise InvalidUrlError(value)
    # Shared links never carry credentials; refuse to store them.
    if user or password:
        raise InvalidUrlError(value)
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise InvalidUrlError(value) from None
    if port == _DEFAULT_PORTS[parts.scheme]:
        port = None
    return (
        parts.scheme,
        host.lower(),
        port,
        parts.path or "/",
        parts.query,
        parts.fragment,
    )


def _is_tracking(key: str) -> bool:
    return key in _TRACKING_PARAMS or key.startswith(_TRACKING_PREFIXES)


def _detect_source(host: str) -> str:
    for source, domains in _SOURCE_DOMAINS.items():
        if any(host == d or host.endswith(f".{d}") for d in domains):
            return source
    # Pinterest also serves country domains such as pinterest.es or pinterest.com.mx.
    if re.search(r"(^|\.)pinterest\.[a-z.]+$", host):
        return "pinterest"
    return "article"
