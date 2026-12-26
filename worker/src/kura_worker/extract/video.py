"""Video posts (Reels, TikTok, LinkedIn, X...): what is said in them.

The audio is downloaded with yt-dlp into a throwaway folder, transcribed on
this computer, and deleted right after, whatever happens.
"""

import logging
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Protocol

from ..errors import PermanentJobError
from . import Extraction
from .fetch import Fetcher
from .web import MAX_CONTENT_CHARS, extract_web_page

log = logging.getLogger(__name__)

# Longer videos keep their details but are not downloaded.
MAX_SECONDS = 4 * 3600
# Only the start of longer audio is transcribed: it says what the video is about
# at a fraction of the time.
TRANSCRIBE_SECONDS = 10 * 60


@dataclass(frozen=True)
class VideoInfo:
    audio: Path
    title: str | None = None
    author: str | None = None
    description: str | None = None
    thumbnail: str | None = None
    duration: float | None = None


@dataclass(frozen=True)
class Transcript:
    text: str
    language: str | None
    # Which transcriber wrote it: "groq" or "local".
    engine: str
    # Set when only the first seconds of a longer audio were transcribed.
    partial_seconds: float | None = None


class TooLongError(Exception):
    """The video is longer than MAX_SECONDS; carries its details without audio."""

    def __init__(self, details: dict[str, Any], seconds: float) -> None:
        super().__init__(f"video is {seconds:.0f} s long")
        self.details = details
        self.seconds = seconds


class NotAVideoError(Exception):
    """A live stream, an upcoming one or a list: never downloaded."""


def _audio_seconds(path: Path) -> float | None:
    import av

    with av.open(str(path)) as container:
        return container.duration / av.time_base if container.duration else None


class AudioDownloader(Protocol):
    def download(self, url: str, folder: Path) -> VideoInfo: ...


class Transcriber(Protocol):
    def transcribe(self, audio: Path) -> Transcript: ...


def extract_video_post(
    url: str,
    fetcher: Fetcher,
    downloader: AudioDownloader,
    transcriber: Transcriber,
    *,
    max_chars: int = MAX_CONTENT_CHARS,
    trim=None,
) -> Extraction:
    with tempfile.TemporaryDirectory(prefix="kura-audio-") as folder:
        try:
            info = downloader.download(url, Path(folder))
        except TooLongError as error:
            return _build(
                VideoInfo(audio=Path(), **error.details), None, "too_long", max_chars
            )
        except PermanentJobError:
            raise
        except Exception as error:  # noqa: BLE001 - any yt-dlp failure means "not a readable video"
            log.info("No video in %s (%s); reading its preview tags", url, error)
            page = extract_web_page(url, fetcher, max_chars=max_chars)
            return Extraction(
                title=page.title,
                author=page.author,
                published_at=page.published_at,
                thumbnail_url=page.thumbnail_url,
                content_md=page.content_md,
                language=page.language,
                metadata={**page.metadata, "transcript": "none"},
            )
        try:
            transcript = _transcribe(info, transcriber, Path(folder), trim)
        except Exception:
            log.exception("Could not transcribe %s", url)
            return _build(info, None, "failed", max_chars)
        return _build(info, transcript, transcript.engine, max_chars)


def transcribe_url(
    url: str, downloader: AudioDownloader, transcriber: Transcriber, *, trim=None
) -> Transcript | None:
    """What is said in a video, or None when it cannot be downloaded or read."""
    with tempfile.TemporaryDirectory(prefix="kura-audio-") as folder:
        try:
            info = downloader.download(url, Path(folder))
            return _transcribe(info, transcriber, Path(folder), trim)
        except Exception as error:  # noqa: BLE001 - the item keeps what it already has
            log.info("Could not transcribe %s (%s)", url, error)
            return None


def _transcribe(
    info: VideoInfo, transcriber: Transcriber, folder: Path, trim
) -> Transcript:
    if (info.duration or 0) <= TRANSCRIBE_SECONDS:
        return transcriber.transcribe(info.audio)
    start = (trim or trim_audio)(info.audio, folder / "start.wav", TRANSCRIBE_SECONDS)
    return replace(transcriber.transcribe(start), partial_seconds=TRANSCRIBE_SECONDS)


def trim_audio(source: Path, target: Path, seconds: float) -> Path:
    """The first `seconds` of `source` as 16 kHz mono WAV, what Whisper reads.

    Ten minutes take about 19 MB, under Groq's 25 MB limit.
    """
    import av

    with av.open(str(source)) as inp, av.open(str(target), "w", format="wav") as out:
        stream = out.add_stream("pcm_s16le", rate=16000, layout="mono")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        written, limit = 0, int(seconds * 16000)
        for frame in inp.decode(audio=0):
            for chunk in resampler.resample(frame):
                if written >= limit:
                    break
                keep = min(chunk.samples, limit - written)
                if keep < chunk.samples:
                    data = chunk.to_ndarray()[:, :keep]
                    chunk = av.AudioFrame.from_ndarray(
                        data, format="s16", layout="mono"
                    )
                    chunk.sample_rate = 16000
                written += keep
                for packet in stream.encode(chunk):
                    out.mux(packet)
            if written >= limit:
                break
        for packet in stream.encode(None):
            out.mux(packet)
    return target


def _build(
    info: VideoInfo, transcript: Transcript | None, kind: str, max_chars: int
) -> Extraction:
    text = transcript.text.strip() if transcript else ""
    if info.description and text:
        content = f"{info.description}\n\n## Transcripción\n\n{text}"
    else:
        content = info.description or text or None
    metadata: dict[str, Any] = {"transcript": kind}
    if transcript and transcript.partial_seconds:
        metadata["transcribed_seconds"] = transcript.partial_seconds
    if info.duration:
        metadata["duration"] = info.duration
    if content and len(content) > max_chars:
        content = content[:max_chars]
        metadata["truncated"] = True
    return Extraction(
        title=info.title,
        author=info.author,
        thumbnail_url=info.thumbnail,
        content_md=content,
        language=transcript.language if transcript else None,
        metadata=metadata,
    )


class YtDlpDownloader:
    """Downloads only the audio stream; no ffmpeg needed for the formats chosen."""

    def __init__(
        self, ydl_factory=None, max_seconds: float = MAX_SECONDS, measure=_audio_seconds
    ) -> None:
        if ydl_factory is None:
            import yt_dlp

            ydl_factory = yt_dlp.YoutubeDL
        self._ydl = ydl_factory
        self._max = max_seconds
        self._measure = measure

    def download(self, url: str, folder: Path) -> VideoInfo:
        options = {
            # The smallest audio stream is plenty for speech and keeps long
            # videos small (about 25 MB an hour); a small whole video otherwise.
            "format": "worstaudio[acodec!=none]/bestaudio[acodec!=none]/best[filesize<200M]/best",
            "outtmpl": str(folder / "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "max_filesize": 200 * 1024 * 1024,
            "socket_timeout": 30,
        }
        with self._ydl(options) as ydl:
            info = ydl.extract_info(url, download=False)
            # A stream on air has no end and a list is many videos: neither is a post.
            if (
                info.get("is_live")
                or info.get("live_status") in ("is_live", "is_upcoming")
                or info.get("_type") in ("playlist", "multi_video")
                or "entries" in info
            ):
                raise NotAVideoError(url)
            details = {
                "title": info.get("title") or None,
                "author": info.get("uploader") or info.get("channel") or None,
                "description": (info.get("description") or "").strip() or None,
                "thumbnail": info.get("thumbnail") or None,
                "duration": info.get("duration"),
            }
            if (details["duration"] or 0) > self._max:
                raise TooLongError(details, details["duration"])
            info = ydl.process_ie_result(info, download=True)
        files = [f for f in folder.iterdir() if f.is_file()]
        if not files:
            raise RuntimeError("yt-dlp saved no file")
        audio = max(files, key=lambda f: f.stat().st_size)
        if not details["duration"]:
            # Some sources do not say how long a video is: measure the file.
            details["duration"] = self._measure(audio)
            if (details["duration"] or 0) > self._max:
                raise TooLongError(details, details["duration"])
        return VideoInfo(audio=audio, **details)
