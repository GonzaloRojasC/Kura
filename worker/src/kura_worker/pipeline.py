"""The job handler: extract the link, keep its thumbnail, then have a model describe it."""

import dataclasses
import logging
from collections.abc import Callable

from .extract import Extraction
from .extract.fetch import Fetcher
from .queue import ClaimedJob
from .synthesis import Synthesizer
from .thumbs import ThumbnailStore

log = logging.getLogger(__name__)

IMAGE_ACCEPT = "image/avif,image/webp,image/*;q=0.8"


class Pipeline:
    def __init__(
        self,
        extract: Callable[[ClaimedJob], Extraction],
        synthesizer: Synthesizer,
        *,
        thumbs: ThumbnailStore | None = None,
        fetcher: Fetcher | None = None,
    ) -> None:
        self._extract = extract
        self._synthesizer = synthesizer
        self._thumbs = thumbs
        self._fetcher = fetcher

    def __call__(self, job: ClaimedJob) -> Extraction:
        extraction = self._extract(job)
        synthesis = self._synthesizer.synthesize(job.canonical_url, extraction)
        metadata = dict(extraction.metadata)
        if synthesis.provider:
            metadata["synthesized_by"] = synthesis.provider
        if version := self._keep_thumbnail(
            job, extraction.thumbnail_url or job.thumbnail_url
        ):
            metadata["thumb"] = version
        return dataclasses.replace(extraction, synthesis=synthesis, metadata=metadata)

    def _keep_thumbnail(self, job: ClaimedJob, url: str | None) -> str | None:
        """Downloads and saves the thumbnail; any failure only means no local copy."""
        if not (url and self._thumbs and self._fetcher):
            return None
        try:
            page = self._fetcher.get(url, accept=IMAGE_ACCEPT)
            if not page.content_type.startswith("image/"):
                return None
            return self._thumbs.save(job.item_id, page.body)
        except Exception as error:  # noqa: BLE001 - the link itself was processed fine
            log.info("could not keep the thumbnail of %s: %s", job.item_id, error)
            return None
