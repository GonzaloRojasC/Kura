"""Adapter over the job queue functions in Postgres (see the job_queue migration)."""

import threading
import uuid
from dataclasses import dataclass
from typing import Literal

import psycopg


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
