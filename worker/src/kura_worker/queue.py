"""Adapter over the job queue functions in Postgres (see the job_queue migration)."""

import threading
import uuid
from dataclasses import dataclass
from typing import Literal

import psycopg
from psycopg.types.json import Jsonb

from .extract import Extraction


class LeaseLostError(Exception):
    """The job was taken over (its lease expired), so its results are dropped."""


@dataclass(frozen=True)
class ClaimedJob:
    job_id: int
    item_id: uuid.UUID
    owner_id: uuid.UUID
    url: str
    canonical_url: str
    source: str
    attempts: int


class JobQueue:
    """Talks to the queue over one connection, shared safely between threads.

    A broken connection is dropped, so the next call opens a new one.
    """

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url
        self._conn: psycopg.Connection | None = None
        self._lock = threading.Lock()

    def claim(self, worker_id: str) -> ClaimedJob | None:
        row = self._fetchone(
            "select job_id, item_id, owner_id, url, canonical_url, source, attempts"
            " from public.claim_job(%s)",
            (worker_id,),
        )
        return ClaimedJob(*row) if row else None

    def complete(self, job_id: int, worker_id: str) -> None:
        self._fetchone("select public.complete_job(%s, %s)", (job_id, worker_id))

    def fail(
        self, job_id: int, worker_id: str, error: str, *, retryable: bool
    ) -> Literal["queued", "failed"]:
        row = self._fetchone(
            "select public.fail_job(%s, %s, %s, %s)",
            (job_id, worker_id, error, retryable),
        )
        assert row is not None
        return row[0]

    def save_extraction(
        self, job_id: int, worker_id: str, extraction: Extraction
    ) -> None:
        """Writes the extraction onto the job's item, only while the job is ours.

        Running it again overwrites the same columns, so a retried job is safe.
        """
        e = extraction
        s = e.synthesis
        synthesis_columns = ""
        synthesis_params: tuple = ()
        if s is not None:
            synthesis_columns = (
                ", summary = %s, key_points = %s, tags = %s, content_type = %s"
            )
            synthesis_params = (
                _clean(s.summary),
                Jsonb(_clean(s.key_points)),
                _clean(s.tags),
                s.content_type,
            )
        language = e.language or (s.language if s is not None else None)
        row = self._fetchone(
            f"""update public.items as i
                  set title = %s, author = %s, published_at = %s, thumbnail_url = %s,
                      content_md = %s, language = %s,
                      metadata = i.metadata || %s, updated_at = now()
                      {synthesis_columns}
                 from public.jobs as j
                where j.id = %s and j.item_id = i.id
                  and j.status = 'running' and j.locked_by = %s
            returning i.id""",
            (
                _clean(e.title),
                _clean(e.author),
                e.published_at,
                _clean(e.thumbnail_url),
                _clean(e.content_md),
                _clean(language),
                Jsonb(_clean(e.metadata)),
                *synthesis_params,
                job_id,
                worker_id,
            ),
        )
        if row is None:
            raise LeaseLostError(
                f"job {job_id} is not running under worker {worker_id}"
            )

    def heartbeat(self, worker_id: str, version: str, job_id: int | None) -> None:
        self._fetchone(
            "select public.worker_heartbeat(%s, %s, %s)", (worker_id, version, job_id)
        )

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _fetchone(self, query: str, params: tuple) -> tuple | None:
        with self._lock:
            if self._conn is None or self._conn.closed:
                self._conn = psycopg.connect(
                    self._database_url, autocommit=True, connect_timeout=10
                )
            try:
                return self._conn.execute(query, params).fetchone()
            except psycopg.OperationalError:
                self._conn.close()
                self._conn = None
                raise


def _clean(value):
    """Postgres text and jsonb cannot hold NUL characters; drop them."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value
