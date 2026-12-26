"""Picks the extractor for each job."""

from ..queue import ClaimedJob
from . import Extraction
from .fetch import Fetcher
from .video import AudioDownloader, Transcriber, extract_video_post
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
    ) -> None:
        self._fetcher = fetcher
        self._transcripts = transcripts
        self._downloader = downloader
        self._transcriber = transcriber

    def __call__(self, job: ClaimedJob) -> Extraction:
        url = job.canonical_url
        if job.source == "youtube" and video_id(url):
            return extract_youtube(url, self._fetcher, self._transcripts)
        if job.source in VIDEO_SOURCES and self._downloader and self._transcriber:
            return extract_video_post(
                url, self._fetcher, self._downloader, self._transcriber
            )
        return extract_web_page(url, self._fetcher)
