"""The job handler: extract the link, keep its thumbnail, then have a model describe it."""

import dataclasses
import logging
import re
from collections.abc import Callable
from typing import Protocol

from .extract import Extraction
from .extract.fetch import Fetcher
from .queue import ClaimedJob
from .synthesis import Synthesizer
from .tags import TagNormalizer
from .thumbs import ThumbnailStore

log = logging.getLogger(__name__)

IMAGE_ACCEPT = "image/avif,image/webp,image/*;q=0.8"
# Social posts need a signed-in browser; a screenshot would show a login wall.
NO_SCREENSHOT = {
    "youtube",
    "tiktok",
    "instagram",
    "facebook",
    "x",
    "linkedin",
    "pinterest",
    "threads",
}
_YOUTUBE_FRAME = re.compile(
    r"^(https://i\.ytimg\.com/vi/[\w-]+/)(?:hq|mq|sd)default\.jpg"
)
# YouTube answers a missing large frame with a 120x90 placeholder.
MIN_LARGE_WIDTH = 200


class Camera(Protocol):
    def capture(self, url: str) -> bytes | None: ...


class Pipeline:
    def __init__(
        self,
        extract: Callable[[ClaimedJob], Extraction],
        synthesizer: Synthesizer,
        *,
        thumbs: ThumbnailStore | None = None,
        fetcher: Fetcher | None = None,
        tags: TagNormalizer | None = None,
        camera: Camera | None = None,
    ) -> None:
        self._camera = camera
        self._extract = extract
        self._tags = tags
        self._synthesizer = synthesizer
        self._thumbs = thumbs
        self._fetcher = fetcher

    def __call__(self, job: ClaimedJob) -> Extraction:
        extraction = self._extract(job)
        if self._tags is None:
            synthesis = self._synthesizer.synthesize(job.canonical_url, extraction)
        else:
            synthesis = self._synthesizer.synthesize(
                job.canonical_url, extraction, vocabulary=self._tags.vocabulary()
            )
            try:
                tags = self._tags.normalize(list(synthesis.tags))
            except Exception as error:  # noqa: BLE001 - keep the model's tags
                log.warning(
                    "Could not tidy the tags of %s: %s", job.canonical_url, error
                )
            else:
                synthesis = synthesis.model_copy(update={"tags": tags})
        metadata = dict(extraction.metadata)
        if synthesis.provider:
            metadata["synthesized_by"] = synthesis.provider
        version = self.keep_thumbnail(
            job, extraction.thumbnail_url or job.thumbnail_url
        )
        if version is None and (version := self.screenshot(job)):
            metadata["thumb_shot"] = True
        if version:
            metadata["thumb"] = version
            if ratio := self._thumbs.ratio(job.item_id):
                metadata["thumb_ratio"] = ratio
        return dataclasses.replace(extraction, synthesis=synthesis, metadata=metadata)

    def keep_thumbnail(self, job: ClaimedJob, url: str | None) -> str | None:
        """Downloads and saves the thumbnail; any failure only means no local copy."""
        if not (url and self._thumbs and self._fetcher):
            return None
        if frame := _YOUTUBE_FRAME.match(url):
            large = frame.group(1) + "maxresdefault.jpg"
            if version := self._fetch_and_save(job, large, min_width=MIN_LARGE_WIDTH):
                return version
        return self._fetch_and_save(job, url)

    def _fetch_and_save(
        self, job: ClaimedJob, url: str, *, min_width: int = 0
    ) -> str | None:
        try:
            page = self._fetcher.get(url, accept=IMAGE_ACCEPT)
            if not page.content_type.startswith("image/"):
                return None
            if min_width and _width(page.body) < min_width:
                return None
            return self._thumbs.save(job.item_id, page.body)
        except Exception as error:  # noqa: BLE001 - the link itself was processed fine
            log.info("could not keep the thumbnail of %s: %s", job.item_id, error)
            return None

    def screenshot(self, job: ClaimedJob) -> str | None:
        """A page with no image of its own gets a picture of its first screen."""
        if not (self._camera and self._thumbs) or job.source in NO_SCREENSHOT:
            return None
        try:
            data = self._camera.capture(job.canonical_url)
            return self._thumbs.save(job.item_id, data) if data else None
        except Exception as error:  # noqa: BLE001 - no picture is not a failure
            log.info("could not take a screenshot of %s: %s", job.item_id, error)
            return None


def _width(data: bytes) -> int:
    import io

    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            return image.width
    except OSError:
        return 0
