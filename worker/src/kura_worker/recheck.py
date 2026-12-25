"""Finds saved links whose source was deleted, by code and without tokens (phase 7, S3).

A few processed links per run, each at most once a week. Only clear answers
count: a page answering 404 or 410, YouTube's oEmbed saying 404, TikTok's oEmbed
refusing the link with a 4xx. Anything else (busy sites, bot walls, no network)
changes nothing. A removed link gets `metadata.availability = "removed"`; a link
that comes back loses the flag. Only those changes take a new `rev`.
"""

import json
import logging
from datetime import timedelta
from typing import Literal
from urllib.parse import quote

from .extract.fetch import Fetcher, HttpStatusError
from .extract.youtube import oembed_url, video_id
from .store import Store, iso

log = logging.getLogger(__name__)

Verdict = Literal["removed", "available", "unknown"]


class SourceChecker:
    def __init__(
        self,
        store: Store,
        fetcher: Fetcher,
        *,
        batch: int = 5,
        every: timedelta = timedelta(days=7),
    ) -> None:
        self._store = store
        self._fetcher = fetcher
        self._batch = batch
        self._every = every

    def run_once(self) -> int:
        """Checks the links that are due; returns how many changed."""
        store = self._store
        cutoff = iso(store.clock() - self._every)
        with store.read() as conn:
            due = conn.execute(
                "select id, canonical_url, source from items where status = 'done'"
                " and coalesce(json_extract(metadata, '$.checked_at'), '') < ?"
                " order by coalesce(json_extract(metadata, '$.checked_at'), ''), created_at"
                " limit ?",
                (cutoff, self._batch),
            ).fetchall()
        changed = 0
        for row in due:
            verdict = self._probe(row["canonical_url"], row["source"])
            changed += self._record(row["id"], verdict)
        return changed

    def _probe(self, url: str, source: str) -> Verdict:
        if source == "youtube" and video_id(url):
            return self._ask(oembed_url(url), gone=(404,))
        if source == "tiktok" and "/video/" in url:
            oembed = f"https://www.tiktok.com/oembed?url={quote(url, safe='')}"
            return self._ask(oembed, gone=(400, 404))
        return self._ask(url, gone=(404, 410))

    def _ask(self, url: str, *, gone: tuple[int, ...]) -> Verdict:
        try:
            self._fetcher.get(url)
        except HttpStatusError as error:
            return "removed" if error.status in gone else "unknown"
        except Exception as error:  # noqa: BLE001 - a busy site or no network: try next week
            log.info("source check of %s inconclusive: %s", url, error)
            return "unknown"
        return "available"

    def _record(self, item_id: str, verdict: Verdict) -> int:
        store = self._store
        with store.write() as conn:
            row = conn.execute(
                "select metadata from items where id = ?", (item_id,)
            ).fetchone()
            if row is None:
                return 0
            metadata = json.loads(row["metadata"])
            metadata["checked_at"] = store.now()
            was_removed = metadata.get("availability") == "removed"
            if verdict == "removed" and not was_removed:
                metadata["availability"] = "removed"
                metadata["removed_at"] = store.now()
            elif verdict == "available" and was_removed:
                metadata.pop("availability", None)
                metadata.pop("removed_at", None)
            else:
                # Nothing a client needs to know: no new rev.
                conn.execute(
                    "update items set metadata = ? where id = ?",
                    (json.dumps(metadata), item_id),
                )
                return 0
            conn.execute(
                "update items set metadata = ?, updated_at = ?, rev = ? where id = ?",
                (json.dumps(metadata), store.now(), store.next_rev(conn), item_id),
            )
            log.info("source of %s is now %s", item_id, verdict)
            return 1
