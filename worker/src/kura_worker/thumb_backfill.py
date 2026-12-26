"""One pass over links saved before thumbnails were cleaned (black bars cut,
ratio recorded) and before pages without an image got a screenshot."""

from __future__ import annotations

import json
import logging

from .pipeline import Pipeline
from .queue import ClaimedJob
from .store import Store
from .thumbs import ThumbnailStore

log = logging.getLogger(__name__)

DONE_KEY = "thumbs_v2"


class ThumbnailBackfill:
    def __init__(
        self, store: Store, thumbs: ThumbnailStore, pipeline: Pipeline
    ) -> None:
        self._store = store
        self._thumbs = thumbs
        self._pipeline = pipeline

    def run_once(self) -> int:
        """Returns how many links got a new image; does nothing after the first pass."""
        if self._store.get_meta(DONE_KEY):
            return 0
        with self._store.read() as conn:
            rows = conn.execute(
                "select id, url, canonical_url, source, thumbnail_url, metadata"
                " from items where status = 'done'"
            ).fetchall()
        changed = 0
        for row in rows:
            try:
                changed += self._one(row)
            except Exception as error:  # noqa: BLE001 - one bad link never stops the pass
                log.info("could not refresh the image of %s: %s", row["id"], error)
        self._store.set_meta(DONE_KEY, "1")
        log.info("Refreshed %d thumbnails", changed)
        return changed

    def _one(self, row) -> int:
        item_id = row["id"]
        updates: dict[str, object] = {}
        path = self._thumbs.path(item_id)
        if path.exists():
            version = self._thumbs.save(item_id, path.read_bytes())
        else:
            job = ClaimedJob(
                0,
                item_id,
                row["url"],
                row["canonical_url"] or row["url"],
                row["source"],
                0,
                None,
            )
            version = self._pipeline.keep_thumbnail(job, row["thumbnail_url"])
            if version is None and (version := self._pipeline.screenshot(job)):
                updates["thumb_shot"] = True
        if not version:
            return 0
        updates["thumb"] = version
        if ratio := self._thumbs.ratio(item_id):
            updates["thumb_ratio"] = ratio
        with self._store.write() as conn:
            current = conn.execute(
                "select metadata from items where id = ?", (item_id,)
            ).fetchone()
            if current is None:
                return 0
            metadata = json.loads(current["metadata"] or "{}")
            metadata.update(updates)
            conn.execute(
                "update items set metadata = ?, updated_at = ?, rev = ? where id = ?",
                (
                    json.dumps(metadata),
                    self._store.now(),
                    self._store.next_rev(conn),
                    item_id,
                ),
            )
        return 1
