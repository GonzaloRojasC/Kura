"""Picks the extractor for each job."""

from collections.abc import Callable
from dataclasses import replace

from ..queue import ClaimedJob
from ..urls import InvalidUrlError, is_short_link, names_one_item, normalize_url
from . import Extraction
from .fetch import Fetcher
from .social import clean_title
from .video import AudioDownloader, Transcriber, extract_video_post, transcribe_url
from .web import extract_web_page
from .youtube import Transcripts, extract_youtube, video_id

# Sources whose posts are often videos: their audio is transcribed. A post
# without a video falls back to its preview tags.
VIDEO_SOURCES = frozenset({"facebook", "instagram", "tiktok", "linkedin", "x"})


class ContentExtractor:
    """The worker's job handler: fetches the canonical URL and extracts it."""

    def __init__(
        self,
        fetcher: Fetcher,
        transcripts: Transcripts,
        downloader: AudioDownloader | None = None,
        transcriber: Transcriber | None = None,
        enabled: Callable[[], bool] = lambda: True,
    ) -> None:
        # Read per job: the owner can switch video downloads off from the desktop app.
        self._enabled = enabled
        self._fetcher = fetcher
        self._transcripts = transcripts
        self._downloader = downloader
        self._transcriber = transcriber

    def __call__(self, job: ClaimedJob) -> Extraction:
        result = self._extract(job)
        title, author = clean_title(result.title, result.author, job.source)
        if (title, author) == (result.title, result.author):
            return result
        return replace(result, title=title, author=author)

    def _extract(self, job: ClaimedJob) -> Extraction:
        landing = self._follow(job)
        if landing is not None:
            job, final_url = landing
            result = self._extract(job)
            return replace(result, metadata={**result.metadata, "final_url": final_url})
        url = job.canonical_url
        if job.source == "youtube" and video_id(url):
            result = extract_youtube(url, self._fetcher, self._transcripts)
            if result.metadata.get("captions") == "none" and self._can_transcribe():
                return self._with_transcript(url, result)
            return result
        if job.source in VIDEO_SOURCES and self._can_transcribe():
            return extract_video_post(
                url, self._fetcher, self._downloader, self._transcriber
            )
        return extract_web_page(url, self._fetcher)

    def _follow(self, job: ClaimedJob) -> tuple[ClaimedJob, str] | None:
        """A share link opens the post it leads to, with that post's source.

        None when it is not a share link or lands on no single post (a login wall).
        """
        if not is_short_link(job.canonical_url):
            return None
        final_url = self._fetcher.get(job.canonical_url).url
        try:
            resolved = normalize_url(final_url)
        except InvalidUrlError:
            return None
        if not names_one_item(resolved.canonical_url):
            return None
        post = replace(
            job, canonical_url=resolved.canonical_url, source=resolved.source
        )
        return post, final_url

    def _can_transcribe(self) -> bool:
        return bool(self._downloader and self._transcriber and self._enabled())

    def _with_transcript(self, url: str, result: Extraction) -> Extraction:
        transcript = transcribe_url(url, self._downloader, self._transcriber)
        if transcript is None or not transcript.text:
            return result
        return replace(
            result,
            content_md=transcript.text,
            language=transcript.language,
            metadata={
                **result.metadata,
                "transcript": transcript.engine,
                **(
                    {"transcribed_seconds": transcript.partial_seconds}
                    if transcript.partial_seconds
                    else {}
                ),
            },
        )
