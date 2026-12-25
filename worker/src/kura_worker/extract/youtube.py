"""YouTube videos: details from oEmbed, text from the captions."""

import json
import re
from typing import Protocol
from urllib.parse import parse_qs, quote, urlparse

import requests
from youtube_transcript_api import (
    AgeRestricted,
    NoTranscriptFound,
    TranscriptsDisabled,
    VideoUnavailable,
    VideoUnplayable,
    YouTubeTranscriptApi,
)

from ..errors import PermanentJobError, SourceUnavailableError
from . import Extraction
from .fetch import Fetcher, HttpStatusError
from .web import MAX_CONTENT_CHARS, extract_web_page

VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
VIDEO_PATHS = ("shorts", "live", "embed")

# Caption languages to prefer, in order; any other language comes after.
PREFERRED_LANGUAGES = ("es", "en")

# Captions are grouped into one paragraph per minute, each with its start time.
PARAGRAPH_SECONDS = 60


class Transcripts(Protocol):
    """The part of YouTubeTranscriptApi the extractor uses."""

    def list(self, video_id: str): ...


def video_id(url: str) -> str | None:
    parsed = urlparse(url)
    parts = [part for part in parsed.path.split("/") if part]
    if parts == ["watch"]:
        candidate = parse_qs(parsed.query).get("v", [""])[0]
    elif len(parts) >= 2 and parts[0] in VIDEO_PATHS:
        candidate = parts[1]
    else:
        return None
    return candidate if VIDEO_ID.fullmatch(candidate) else None


def oembed_url(url: str) -> str:
    return f"https://www.youtube.com/oembed?format=json&url={quote(url, safe='')}"


def extract_youtube(
    url: str,
    fetcher: Fetcher,
    transcripts: Transcripts,
    *,
    max_chars: int = MAX_CONTENT_CHARS,
) -> Extraction:
    vid = video_id(url)
    if vid is None:
        raise ValueError(f"not a YouTube video link: {url}")
    title, author, thumbnail, channel_url = _details(url, fetcher)

    metadata: dict[str, object] = {"video_id": vid}
    if channel_url:
        metadata["channel_url"] = channel_url
    content, language, captions = _captions(vid, transcripts)
    metadata["captions"] = captions
    if content and len(content) > max_chars:
        content = content[:max_chars]
        metadata["truncated"] = True

    return Extraction(
        title=title,
        author=author,
        thumbnail_url=thumbnail,
        content_md=content,
        language=language,
        metadata=metadata,
    )


def _details(url: str, fetcher: Fetcher) -> tuple[str | None, ...]:
    """Returns (title, channel, thumbnail, channel_url)."""
    unavailable = SourceUnavailableError(
        "This YouTube video is private or no longer available."
    )
    try:
        page = fetcher.get(oembed_url(url), accept="application/json")
    except HttpStatusError as error:
        if error.status not in (401, 403):
            raise unavailable from error
        # 401 means embedding is disabled, or the video is private. Only a public
        # watch page carries a preview image of this very video.
        try:
            watch = extract_web_page(url, fetcher)
        except PermanentJobError:
            raise unavailable from error
        if f"/{video_id(url)}/" not in (watch.thumbnail_url or ""):
            raise unavailable from error
        return watch.title, None, watch.thumbnail_url, None
    details = json.loads(page.body)
    return (
        details.get("title"),
        details.get("author_name"),
        details.get("thumbnail_url"),
        details.get("author_url"),
    )


def _captions(vid: str, transcripts: Transcripts) -> tuple[str | None, str | None, str]:
    """Returns (text, language, kind); kind is manual, automatic, none or unavailable."""
    try:
        available = list(transcripts.list(vid))
    except (TranscriptsDisabled, NoTranscriptFound):
        return None, None, "none"
    except (VideoUnavailable, VideoUnplayable, AgeRestricted):
        return None, None, "unavailable"
    if not available:
        return None, None, "none"

    best = min(
        available, key=lambda t: (t.is_generated, _language_rank(t.language_code))
    )
    text = _paragraphs(best.fetch())
    return (
        text or None,
        best.language_code,
        "automatic" if best.is_generated else "manual",
    )


def _language_rank(code: str) -> int:
    base = code.split("-")[0].lower()
    return (
        PREFERRED_LANGUAGES.index(base)
        if base in PREFERRED_LANGUAGES
        else len(PREFERRED_LANGUAGES)
    )


_SOUND_CUE = re.compile(r"^\[[^\]]{1,30}\]$")


def _paragraphs(snippets) -> str:
    """Caption lines grouped into timed paragraphs. Automatic captions repeat a
    line as it scrolls and add cues such as [Música]; both are left out."""
    paragraphs: list[tuple[float, list[str]]] = []
    previous = None
    for item in snippets:
        text = " ".join(item.text.split())
        if not text or text == previous or _SOUND_CUE.match(text):
            continue
        previous = text
        if not paragraphs or item.start - paragraphs[-1][0] >= PARAGRAPH_SECONDS:
            paragraphs.append((item.start, []))
        paragraphs[-1][1].append(text)
    return "\n\n".join(
        f"[{_timestamp(start)}] {' '.join(lines)}" for start, lines in paragraphs
    )


def _timestamp(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes}:{secs:02}"


class _TimeoutSession(requests.Session):
    """youtube-transcript-api sets no timeout; never wait forever on YouTube."""

    def __init__(self, timeout: float) -> None:
        super().__init__()
        self._timeout = timeout

    def request(self, *args, **kwargs):
        kwargs.setdefault("timeout", self._timeout)
        return super().request(*args, **kwargs)


def youtube_transcripts(timeout: float = 20.0) -> Transcripts:
    # Only ever talks to youtube.com, so it does not need the address guard.
    return YouTubeTranscriptApi(http_client=_TimeoutSession(timeout))
