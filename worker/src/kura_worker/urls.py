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
_TRACKING_PARAMS = frozenset(
    # rcm (LinkedIn), rdid and share_url (Facebook), evlk (Instagram), mibextid (Meta).
    {"si", "igsh", "igshid", "fbclid", "rcm", "rdid", "share_url", "evlk", "mibextid"}
)
_TRACKING_PREFIXES = ("utm_",)

# Registrable domains per source; subdomains (m., www., es.) match too.
_SOURCE_DOMAINS: dict[str, tuple[str, ...]] = {
    "youtube": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch"),
    "x": ("x.com", "twitter.com", "t.co"),
    "linkedin": ("linkedin.com", "lnkd.in"),
    "pinterest": ("pinterest.com", "pin.it"),
}

# Hosts that serve the main YouTube site; others (music.youtube.com) stay as they are.
_YOUTUBE_MAIN_HOSTS = frozenset(
    {"www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"}
)
_DEFAULT_PORTS = {"http": 80, "https": 443}


# Paths that name one piece of content; the captured group identifies it.
# A YouTube video id is 11 characters; embed/videoseries and embed/live_stream are not videos.
_YOUTUBE_VIDEO_PATH = re.compile(
    r"^/(?:shorts|live|embed|v)/(?!videoseries|live_stream)([\w-]{11})(?:/|$)"
)
# reels/audio/<id> is an audio page, not a post.
_INSTAGRAM_POST = re.compile(r"^/(?:[\w.]+/)?(?:p|reels?|tv)/(?!audio/)([\w-]+)/?$")
_TIKTOK_VIDEO = re.compile(r"^/@[^/]+/video/\d+")
_X_STATUS = re.compile(r"^/(?:[\w]+|i/web)/status(?:es)?/(\d+)")
# A LinkedIn post: its readable slug page, or the activity it belongs to.
_LINKEDIN_POST = re.compile(
    r"^/(?:posts/[^/]+|feed/update/urn:li:(?:activity|share|ugcPost):\d+)/?$"
)
# A Facebook video or reel; /watch?v= is handled apart.
_FACEBOOK_VIDEO = re.compile(r"^/(?:[^/]+/videos/\d+|reel/\d+)/?$")
# Share links that only reveal the post after a redirect; the worker resolves them.
_SHORT_HOSTS = (
    "vm.tiktok.com",
    "vt.tiktok.com",
    "lnkd.in",
    "t.co",
    "pin.it",
    "bit.ly",
    "tinyurl.com",
    "ow.ly",
    "buff.ly",
    "cutt.ly",
    "shorturl.at",
    "rebrand.ly",
)
# Share pages of the apps themselves (instagram.com/share/..., facebook.com/share/v/...).
_SHARE_PATH_SOURCES = frozenset({"instagram", "facebook"})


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
    if source == "youtube" and host in _YOUTUBE_MAIN_HOSTS:
        video = _youtube_video_id(host, path, kept)
        if host == "youtu.be" and not video:
            raise InvalidUrlError(value)
        host = "www.youtube.com"
        if video:
            # One video is one item, whatever the start time, playlist or share link.
            path, query, fragment = "/watch", urlencode([("v", video)]), ""
    elif source == "instagram" and (code := _match(_INSTAGRAM_POST, path)):
        host, path, query, fragment = "www.instagram.com", f"/p/{code}/", "", ""
    elif (
        source == "tiktok"
        and (match := _TIKTOK_VIDEO.match(path))
        and not _is_short(host)
    ):
        host, path, query, fragment = "www.tiktok.com", match.group(0), "", ""
    elif source == "x" and (status := _match(_X_STATUS, path)):
        host, path, query, fragment = "x.com", f"/i/status/{status}", "", ""
    elif source == "linkedin" and _LINKEDIN_POST.match(path):
        host, query, fragment = "www.linkedin.com", "", ""
        path = path if path.endswith("/") else f"{path}/"
    elif source == "facebook" and _FACEBOOK_VIDEO.match(path):
        host, query, fragment = "www.facebook.com", "", ""
        path = path if path.endswith("/") else f"{path}/"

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


def _youtube_video_id(
    host: str, path: str, params: list[tuple[str, str]]
) -> str | None:
    if host == "youtu.be":
        return path[1:].split("/")[0] or None
    if path == "/watch":
        return next((v for k, v in params if k == "v" and v), None)
    return _match(_YOUTUBE_VIDEO_PATH, path)


def _match(pattern: re.Pattern[str], path: str) -> str | None:
    found = pattern.match(path)
    return found.group(1) if found else None


def _is_short(host: str) -> bool:
    return host in _SHORT_HOSTS


def is_short_link(url: str) -> bool:
    """A share link whose content is only known after following its redirect."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if _is_short(host) or (
        host.endswith("tiktok.com") and parts.path.startswith("/t/")
    ):
        return True
    return _detect_source(host) in _SHARE_PATH_SOURCES and parts.path.startswith(
        "/share/"
    )


def names_one_item(canonical_url: str) -> bool:
    """True for a canonical URL that names one video or post, not a generic page."""
    parts = urlsplit(canonical_url)
    if parts.hostname == "www.youtube.com":
        return parts.path == "/watch" and parts.query.startswith("v=")
    if parts.hostname == "www.tiktok.com":
        return bool(_TIKTOK_VIDEO.fullmatch(parts.path))
    if parts.hostname == "www.instagram.com":
        return parts.path.startswith("/p/")
    if parts.hostname == "x.com":
        return parts.path.startswith("/i/status/")
    if parts.hostname == "www.linkedin.com":
        return bool(_LINKEDIN_POST.match(parts.path))
    if parts.hostname == "www.facebook.com":
        return bool(_FACEBOOK_VIDEO.match(parts.path))
    return False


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
