"""Picks the extractor for each job."""

from ..queue import ClaimedJob
from . import Extraction
from .fetch import Fetcher
from .web import extract_web_page
from .youtube import Transcripts, extract_youtube, video_id


class ContentExtractor:
    """The worker's job handler: fetches the canonical URL and extracts it."""

    def __init__(self, fetcher: Fetcher, transcripts: Transcripts) -> None:
        self._fetcher = fetcher
        self._transcripts = transcripts

    def __call__(self, job: ClaimedJob) -> Extraction:
        url = job.canonical_url
        if job.source == "youtube" and video_id(url):
            return extract_youtube(url, self._fetcher, self._transcripts)
        # TikTok, Instagram, X and the rest: their preview tags until phase 2.
        return extract_web_page(url, self._fetcher)
