"""Fixtures for tests that run against the local Supabase Postgres.

Start the stack first with `npx supabase start`. Each test creates its own user
and deletes it afterwards, which cascades to its items and jobs.
"""

import os
import uuid
from collections.abc import Callable, Iterator

import psycopg
import pytest

LOCAL_DATABASE_URL = "postgresql://postgres:postgres@127.0.0.1:54322/postgres"

# Test jobs outrank any job already in the local database, so claims pick them.
TEST_PRIORITY = 1000


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ.get("DATABASE_URL", LOCAL_DATABASE_URL)
    try:
        psycopg.connect(url, connect_timeout=3).close()
    except psycopg.OperationalError as error:
        pytest.fail(
            f"Local Postgres is not reachable ({error}). Run `npx supabase start`."
        )
    return url


@pytest.fixture
def db(database_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(database_url, autocommit=True) as conn:
        yield conn


@pytest.fixture
def owner_id(db: psycopg.Connection) -> Iterator[uuid.UUID]:
    user_id = uuid.uuid4()
    db.execute(
        "insert into auth.users (id, email, aud, role) values (%s, %s, 'authenticated', 'authenticated')",
        (user_id, f"worker-{user_id}@kura.test"),
    )
    yield user_id
    db.execute("delete from auth.users where id = %s", (user_id,))


@pytest.fixture
def capture(db: psycopg.Connection, owner_id: uuid.UUID) -> Callable[[str], uuid.UUID]:
    """Saves a link the way /api/capture does and returns the item id."""

    def _capture(url: str) -> uuid.UUID:
        row = db.execute(
            "select item_id from public.capture_item(%s, %s, %s, 'article', 'web')",
            (owner_id, url, url),
        ).fetchone()
        assert row is not None
        db.execute(
            "update public.jobs set priority = %s where item_id = %s",
            (TEST_PRIORITY, row[0]),
        )
        return row[0]

    return _capture


@pytest.fixture
def worker_id(db: psycopg.Connection) -> Iterator[str]:
    worker = f"test-{uuid.uuid4().hex[:8]}"
    yield worker
    db.execute(
        "delete from public.worker_heartbeats where worker_id like %s", (worker + "%",)
    )


def job_row(db: psycopg.Connection, item_id: uuid.UUID) -> dict:
    row = db.execute(
        """select j.status, j.attempts, j.locked_by, j.locked_at, j.last_error,
                  i.status as item_status, i.last_error as item_error
             from public.jobs j join public.items i on i.id = j.item_id
            where j.item_id = %s""",
        (item_id,),
    ).fetchone()
    assert row is not None
    keys = [
        "status",
        "attempts",
        "locked_by",
        "locked_at",
        "last_error",
        "item_status",
        "item_error",
    ]
    return dict(zip(keys, row, strict=True))
