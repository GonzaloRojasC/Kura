"""The job queue on top of the SQLite store.

Same rules as the Postgres functions it replaces (phase 1): oldest ready job
first by priority, a 15-minute lease renewed by the heartbeat, retries after
30 s doubling per attempt up to one hour, five attempts, and a permanent error
fails at once. Every change an item sees here bumps the store's sync rev.
"""

import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from .extract import Extraction
from .store import PREVIEW_COLUMNS, Store, clean, iso
from .urls import InvalidUrlError, is_short_link, names_one_item, normalize_url

LEASE = timedelta(minutes=15)
BACKOFF_BASE = timedelta(seconds=30)
BACKOFF_MAX = timedelta(hours=1)
ABANDONED_ERROR = "The worker stopped while processing this item."
# How long the whole queue waits after the model refuses for usage limits.
LIMIT_PAUSE = timedelta(minutes=15)
PAUSED_KEY = "queue_paused_until"


class LeaseLostError(Exception):
    """The job was taken over (its lease expired) or its item is gone."""


@dataclass(frozen=True)
class ClaimedJob:
    job_id: int
    item_id: str
    url: str
    canonical_url: str
    source: str
    attempts: int
    # The preview image the phone sent; used when the page has none.
    thumbnail_url: str | None = None


class JobQueue:
    """The queue operations the Worker uses; each one is a single transaction."""

    def __init__(self, store: Store) -> None:
        self._store = store

    def claim(self, worker_id: str) -> ClaimedJob | None:
        store = self._store
        with store.write() as conn:
            now = store.clock()
            paused = conn.execute(
                "select value from meta where key = ?", (PAUSED_KEY,)
            ).fetchone()
            if paused and paused[0] > iso(now):
                return None
            expired = iso(now - LEASE)
            # Jobs abandoned by a stopped worker with no attempts left fail for good.
            abandoned = conn.execute(
                "select id, item_id from jobs where status = 'running' and locked_at < ?"
                " and attempts >= max_attempts",
                (expired,),
            ).fetchall()
            for job in abandoned:
                conn.execute(
                    "update jobs set status = 'failed', locked_by = null, locked_at = null,"
                    " last_error = ?, updated_at = ? where id = ?",
                    (ABANDONED_ERROR, iso(now), job["id"]),
                )
                self._set_item(conn, job["item_id"], "failed", ABANDONED_ERROR)

            job = conn.execute(
                "select id, item_id from jobs"
                " where (status = 'queued' and available_at <= ?)"
                "    or (status = 'running' and locked_at < ?)"
                " order by priority desc, available_at, id limit 1",
                (iso(now), expired),
            ).fetchone()
            if job is None:
                return None
            conn.execute(
                "update jobs set status = 'running', attempts = attempts + 1,"
                " locked_by = ?, locked_at = ?, updated_at = ? where id = ?",
                (worker_id, iso(now), iso(now), job["id"]),
            )
            self._set_item(conn, job["item_id"], "processing")
            row = conn.execute(
                "select j.id, i.id as item_id, i.url, i.canonical_url, i.source, j.attempts,"
                " i.thumbnail_url"
                " from jobs j join items i on i.id = j.item_id where j.id = ?",
                (job["id"],),
            ).fetchone()
            return ClaimedJob(
                row["id"], row["item_id"], row["url"], row["canonical_url"],
                row["source"], row["attempts"], row["thumbnail_url"],
            )  # fmt: skip

    def pause(
        self, reason: str, job_id: int | None = None, worker_id: str | None = None
    ) -> str:
        """The model hit its usage limit: hold every job for a while.

        The job that met the limit goes back to the queue with its attempt
        given back, so a long limit never fails a link. Returns the resume time.
        """
        store = self._store
        with store.write() as conn:
            now = store.clock()
            until = iso(now + LIMIT_PAUSE)
            if job_id is not None and worker_id is not None:
                job = self._running_job(conn, job_id, worker_id)
                conn.execute(
                    "update jobs set status = 'queued', locked_by = null,"
                    " locked_at = null, attempts = max(attempts - 1, 0),"
                    " last_error = ?, available_at = ?, updated_at = ? where id = ?",
                    (reason, iso(now), iso(now), job_id),
                )
                self._set_item(conn, job["item_id"], "pending", None)
            conn.execute(
                "insert or replace into meta (key, value) values (?, ?)",
                (PAUSED_KEY, until),
            )
        return until

    def complete(self, job_id: int, worker_id: str) -> None:
        store = self._store
        with store.write() as conn:
            item_id = self._release(conn, job_id, worker_id, "done", None)
            self._set_item(conn, item_id, "done", None, processed=True)

    def fail(
        self,
        job_id: int,
        worker_id: str,
        error: str,
        *,
        retryable: bool,
        unavailable: bool = False,
    ) -> Literal["queued", "failed"]:
        """`unavailable`: the page is private or gone; the item says so (S2)."""
        store = self._store
        message = error or "Unknown error"
        with store.write() as conn:
            job = self._running_job(conn, job_id, worker_id)
            now = store.clock()
            if retryable and job["attempts"] < job["max_attempts"]:
                wait = min(BACKOFF_BASE * 2 ** (job["attempts"] - 1), BACKOFF_MAX)
                conn.execute(
                    "update jobs set status = 'queued', locked_by = null, locked_at = null,"
                    " last_error = ?, available_at = ?, updated_at = ? where id = ?",
                    (message, iso(now + wait), iso(now), job_id),
                )
                self._set_item(conn, job["item_id"], "pending", message)
                return "queued"
            conn.execute(
                "update jobs set status = 'failed', locked_by = null, locked_at = null,"
                " last_error = ?, updated_at = ? where id = ?",
                (message, iso(now), job_id),
            )
            if unavailable:
                conn.execute(
                    "update items set metadata = json_set(metadata, '$.availability',"
                    " 'unavailable') where id = ?",
                    (job["item_id"],),
                )
            self._set_item(conn, job["item_id"], "failed", message)
            return "failed"

    def save_extraction(
        self, job_id: int, worker_id: str, extraction: Extraction
    ) -> bool:
        """Writes the extraction onto the job's item, only while the job is ours.

        Returns False when the item turned out to be a short link to content
        already saved: it was merged into that item and its job is gone.

        Running it again overwrites the same columns, so a retried job is safe.
        A title, author or thumbnail the extraction did not find keeps the preview
        the client sent with the link.
        """
        import json

        store = self._store
        e = extraction
        s = e.synthesis
        with store.write() as conn:
            job = self._running_job(conn, job_id, worker_id)
            item = conn.execute(
                "select url, source, canonical_url, metadata from items where id = ?",
                (job["item_id"],),
            ).fetchone()
            if item is None:
                raise LeaseLostError(f"the item of job {job_id} was deleted")
            if not self._resolve_short_link(conn, job["item_id"], item, e):
                return False
            metadata = {**json.loads(item["metadata"]), **clean(e.metadata)}
            # The page answered, so it is reachable again.
            metadata.pop("availability", None)
            metadata.pop("removed_at", None)
            language = e.language or (s.language if s is not None else None)
            columns: dict[str, object] = {
                "title": clean(e.title) or None,
                "author": clean(e.author) or None,
                "published_at": iso(e.published_at) if e.published_at else None,
                "thumbnail_url": clean(e.thumbnail_url) or None,
                "content_md": clean(e.content_md),
                "language": clean(language),
                "metadata": json.dumps(metadata),
            }
            if s is not None:
                columns |= {
                    "summary": clean(s.summary),
                    "key_points": json.dumps(clean(list(s.key_points))),
                    "tags": json.dumps(clean(list(s.tags))),
                    "content_type": s.content_type,
                }
            assignments = ", ".join(
                f"{name} = coalesce(?, {name})"
                if name in PREVIEW_COLUMNS
                else f"{name} = ?"
                for name in columns
            )
            conn.execute(
                f"update items set {assignments}, updated_at = ?, rev = ? where id = ?",
                (*columns.values(), store.now(), store.next_rev(conn), job["item_id"]),
            )
            store.reindex(conn, job["item_id"])
            if s is not None:
                store.log_tokens(
                    conn,
                    "summary",
                    item_id=job["item_id"],
                    provider=s.provider,
                    input_tokens=s.input_tokens,
                    output_tokens=s.output_tokens,
                )
            return True

    def _resolve_short_link(
        self, conn: sqlite3.Connection, item_id: str, item: sqlite3.Row, e: Extraction
    ) -> bool:
        """A short share link (vm.tiktok.com, lnkd.in, bit.ly) takes the canonical URL
        and source it redirected to, or merges into the item that already has it.
        False when it was merged."""
        final_url = e.metadata.get("final_url")
        if not final_url or not is_short_link(item["url"]):
            return True
        try:
            resolved = normalize_url(str(final_url))
        except InvalidUrlError:
            return True
        if (
            resolved.canonical_url == item["canonical_url"]
            # An expired link lands on the home or login page: that is no identity.
            or not names_one_item(resolved.canonical_url)
        ):
            return True
        other = conn.execute(
            "select id from items where canonical_url = ? and id != ?",
            (resolved.canonical_url, item_id),
        ).fetchone()
        if other is not None:
            self._store.merge_into(conn, other["id"], item_id)
            return False
        conn.execute(
            "update items set canonical_url = ?, source = ? where id = ?",
            (resolved.canonical_url, resolved.source, item_id),
        )
        return True

    def heartbeat(self, worker_id: str, version: str, job_id: int | None) -> None:
        store = self._store
        with store.write() as conn:
            now = store.now()
            # The job may have been deleted with its item; the heartbeat must still land.
            row = (
                conn.execute("select id from jobs where id = ?", (job_id,)).fetchone()
                if job_id is not None
                else None
            )
            current = row["id"] if row else None
            conn.execute(
                "insert into worker_status (worker_id, version, started_at, last_seen_at,"
                " current_job_id) values (?, ?, ?, ?, ?)"
                " on conflict (worker_id) do update set version = excluded.version,"
                " last_seen_at = excluded.last_seen_at,"
                " current_job_id = excluded.current_job_id",
                (worker_id, version, now, now, current),
            )
            # Renew the lease of the job this worker is processing.
            if current is not None:
                conn.execute(
                    "update jobs set locked_at = ? where id = ? and status = 'running'"
                    " and locked_by = ?",
                    (now, current, worker_id),
                )

    def close(self) -> None:
        """Nothing to release: the store belongs to whoever created it."""

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _running_job(
        conn: sqlite3.Connection, job_id: int, worker_id: str
    ) -> sqlite3.Row:
        job = conn.execute(
            "select item_id, attempts, max_attempts from jobs"
            " where id = ? and status = 'running' and locked_by = ?",
            (job_id, worker_id),
        ).fetchone()
        if job is None:
            raise LeaseLostError(
                f"job {job_id} is not running under worker {worker_id}"
            )
        return job

    def _release(
        self,
        conn: sqlite3.Connection,
        job_id: int,
        worker_id: str,
        status: str,
        error: str | None,
    ) -> str:
        job = self._running_job(conn, job_id, worker_id)
        conn.execute(
            "update jobs set status = ?, locked_by = null, locked_at = null,"
            " last_error = ?, updated_at = ? where id = ?",
            (status, error, self._store.now(), job_id),
        )
        return job["item_id"]

    def _set_item(
        self,
        conn: sqlite3.Connection,
        item_id: str,
        status: str,
        error: str | None = None,
        *,
        processed: bool = False,
    ) -> None:
        store = self._store
        now = store.now()
        keep_error = status == "processing"
        conn.execute(
            "update items set status = ?, last_error = case when ? then last_error else ? end,"
            " processed_at = case when ? then ? else processed_at end,"
            " updated_at = ?, rev = ? where id = ?",
            (
                status,
                keep_error,
                error,
                processed,
                now,
                now,
                store.next_rev(conn),
                item_id,
            ),
        )
