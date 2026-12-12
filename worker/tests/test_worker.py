import threading
import time
from datetime import UTC, datetime

import pytest

from kura_worker.config import Settings
from kura_worker.extract import Extraction
from kura_worker.queue import JobQueue
from kura_worker.synthesis import Synthesis
from kura_worker.worker import PermanentJobError, Worker

from .conftest import job_row


def make_settings(database_url: str, worker_id: str, **overrides) -> Settings:
    values = {
        "database_url": database_url,
        "worker_id": worker_id,
        "poll_interval": 0.05,
        "heartbeat_interval": 0.05,
    }
    values.update(overrides)
    return Settings(**values)


def test_a_processed_job_is_completed(database_url, db, capture, worker_id):
    item_id = capture("https://example.com/worker-ok")
    seen = []
    worker = Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), seen.append
    )

    assert worker.run_once() is True

    assert [job.item_id for job in seen] == [item_id]
    assert job_row(db, item_id)["item_status"] == "done"


def test_an_unexpected_error_is_retried_later(database_url, db, capture, worker_id):
    item_id = capture("https://example.com/worker-retry")

    def handler(job):
        raise TimeoutError("page took too long")

    Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    ).run_once()

    row = job_row(db, item_id)
    assert (row["status"], row["item_status"]) == ("queued", "pending")
    assert row["item_error"] == "TimeoutError: page took too long"


def test_a_permanent_error_fails_the_item_without_retrying(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-permanent")

    def handler(job):
        raise PermanentJobError("This page has no readable content.")

    Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    ).run_once()

    row = job_row(db, item_id)
    assert (row["status"], row["item_status"]) == ("failed", "failed")
    assert row["item_error"] == "This page has no readable content."


def test_heartbeat_keeps_the_lock_of_a_long_job_fresh(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-long")
    lock_times = []

    def slow_handler(job):
        for _ in range(3):
            time.sleep(0.15)
            lock_times.append(job_row(db, item_id)["locked_at"])

    worker = Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), slow_handler
    )
    worker.start_heartbeat()
    try:
        worker.run_once()
    finally:
        worker.stop()

    assert lock_times[-1] > lock_times[0], "the lock must be renewed while the job runs"
    seen = db.execute(
        "select last_seen_at > now() - interval '5 seconds' from public.worker_heartbeats where worker_id = %s",
        (worker_id,),
    ).fetchone()
    assert seen == (True,)


def test_run_processes_jobs_until_stopped(database_url, db, capture, worker_id):
    items = [capture(f"https://example.com/worker-run-{n}") for n in range(3)]
    processed = []
    worker = Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), processed.append
    )

    thread = threading.Thread(target=worker.run)
    thread.start()
    deadline = time.monotonic() + 10
    while len(processed) < 3 and time.monotonic() < deadline:
        time.sleep(0.05)
    worker.stop()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert sorted(job.item_id for job in processed[:3]) == sorted(items)


def test_two_workers_never_process_the_same_job(database_url, db, capture, worker_id):
    items = [capture(f"https://example.com/worker-race-{n}") for n in range(6)]
    processed: list = []
    lock = threading.Lock()

    def handler(job):
        time.sleep(0.05)
        with lock:
            processed.append(job.item_id)

    def drain(name: str) -> None:
        worker = Worker(
            make_settings(database_url, f"{worker_id}-{name}"),
            JobQueue(database_url),
            handler,
        )
        while worker.run_once():
            pass

    threads = [threading.Thread(target=drain, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    ours = [item for item in processed if item in items]
    assert sorted(ours) == sorted(items)
    assert len(ours) == len(set(ours))


@pytest.mark.parametrize("missing", ["DATABASE_URL"])
def test_settings_require_a_database_url(missing):
    with pytest.raises(ValueError, match=missing):
        Settings.from_env({})


def test_settings_read_the_environment():
    settings = Settings.from_env(
        {
            "DATABASE_URL": "postgresql://example/db",
            "KURA_WORKER_ID": "desk",
            "KURA_POLL_INTERVAL": "2.5",
            "KURA_HEARTBEAT_INTERVAL": "10",
        }
    )

    assert settings == Settings(
        database_url="postgresql://example/db",
        worker_id="desk",
        poll_interval=2.5,
        heartbeat_interval=10.0,
    )


def test_settings_default_the_worker_id_to_the_computer_name(monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "my-pc")

    assert (
        Settings.from_env({"DATABASE_URL": "postgresql://example/db"}).worker_id
        == "my-pc"
    )


def test_run_survives_losing_the_lease_and_keeps_working(
    database_url, db, capture, worker_id
):
    stolen = capture("https://example.com/worker-stolen")
    nxt = capture("https://example.com/worker-after-stolen")
    processed = []

    def handler(job):
        if job.item_id == stolen:
            # Another worker took the job meanwhile (e.g. the PC slept past the lease).
            db.execute(
                "update public.jobs set locked_by = 'someone-else' where id = %s",
                (job.job_id,),
            )
        processed.append(job.item_id)

    worker = Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    )
    thread = threading.Thread(target=worker.run)
    thread.start()
    deadline = time.monotonic() + 10
    while nxt not in processed and time.monotonic() < deadline:
        time.sleep(0.05)
    alive = thread.is_alive()
    worker.stop()
    thread.join(timeout=5)

    assert alive, "the worker must keep running after losing a job"
    assert nxt in processed
    assert job_row(db, stolen)["locked_by"] == "someone-else"


def test_an_error_message_postgres_cannot_store_still_fails_the_job(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-nul")

    def handler(job):
        raise RuntimeError("bad\x00byte")

    Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    ).run_once()

    row = job_row(db, item_id)
    assert (row["status"], row["item_error"]) == ("queued", "RuntimeError: badbyte")


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "soon"])
@pytest.mark.parametrize(
    "name", ["KURA_POLL_INTERVAL", "KURA_HEARTBEAT_INTERVAL", "KURA_JOB_TIMEOUT"]
)
def test_settings_reject_intervals_that_are_not_positive_numbers(name, value):
    with pytest.raises(ValueError, match=name):
        Settings.from_env({"DATABASE_URL": "postgresql://example/db", name: value})


def test_settings_read_the_job_time_limit():
    env = {"DATABASE_URL": "postgresql://example/db", "KURA_WORKER_ID": "pc"}

    assert Settings.from_env(env).job_timeout == 600.0
    assert Settings.from_env({**env, "KURA_JOB_TIMEOUT": "90"}).job_timeout == 90.0


def item_fields(db, item_id) -> dict:
    row = db.execute(
        """select title, author, published_at, thumbnail_url, content_md, language,
                  metadata, status
             from public.items where id = %s""",
        (item_id,),
    ).fetchone()
    names = ("title", "author", "published_at", "thumbnail_url", "content_md")
    names += ("language", "metadata", "status")
    return dict(zip(names, row, strict=True))


def test_the_extraction_returned_by_the_handler_is_saved_on_the_item(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-extraction")
    published = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)

    def handler(job):
        return Extraction(
            title="A title",
            author="Someone",
            published_at=published,
            thumbnail_url="https://example.com/thumb.jpg",
            content_md="# Heading\n\nBody\x00 text",
            language="es",
            metadata={"site_name": "Example\x00"},
        )

    Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    ).run_once()

    assert item_fields(db, item_id) == {
        "title": "A title",
        "author": "Someone",
        "published_at": published,
        "thumbnail_url": "https://example.com/thumb.jpg",
        "content_md": "# Heading\n\nBody text",
        "language": "es",
        "metadata": {"site_name": "Example"},
        "status": "done",
    }


def test_an_extraction_for_a_job_that_is_no_longer_ours_is_not_saved(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-extraction-stolen")

    def handler(job):
        db.execute(
            "update public.jobs set locked_by = 'someone-else' where id = %s",
            (job.job_id,),
        )
        return Extraction(title="Should not be saved")

    worked = Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    ).run_once()

    assert worked is True
    assert item_fields(db, item_id)["title"] is None


def test_a_job_that_runs_too_long_is_given_up_and_retried_later(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-hangs")
    release = threading.Event()

    def handler(job):
        release.wait(10)  # an extractor stuck on a network call

    worker = Worker(
        make_settings(database_url, worker_id, job_timeout=0.3),
        JobQueue(database_url),
        handler,
    )
    try:
        started = time.monotonic()
        worker.run_once()
        elapsed = time.monotonic() - started
    finally:
        release.set()

    row = job_row(db, item_id)
    assert elapsed < 5
    assert (row["status"], row["item_status"]) == ("queued", "pending")
    assert "took longer than" in row["item_error"]


def test_the_synthesis_is_saved_with_the_extraction(
    database_url, db, capture, worker_id
):
    item_id = capture("https://example.com/worker-synthesis")

    def handler(job):
        return Extraction(
            title="T",
            synthesis=Synthesis(
                summary="Short summary.",
                key_points=["One.", "Two."],
                tags=["cocina", "arroz"],
                content_type="tutorial",
                language="es",
            ),
        )

    Worker(
        make_settings(database_url, worker_id), JobQueue(database_url), handler
    ).run_once()

    row = db.execute(
        "select summary, key_points, tags, content_type, language, status"
        " from public.items where id = %s",
        (item_id,),
    ).fetchone()
    assert row == (
        "Short summary.",
        ["One.", "Two."],
        ["cocina", "arroz"],
        "tutorial",
        "es",
        "done",
    )


def test_the_free_provider_is_optional():
    settings = Settings.from_env({"DATABASE_URL": "postgresql://example/db"})

    assert settings.llm_base_url is None


def test_the_free_provider_is_read_from_the_environment():
    settings = Settings.from_env(
        {
            "DATABASE_URL": "postgresql://example/db",
            "KURA_LLM_BASE_URL": "http://127.0.0.1:20128/v1",
            "KURA_LLM_API_KEY": "sk-local-secret",
            "KURA_LLM_MODEL": "free-combo",
        }
    )

    assert settings.llm_base_url == "http://127.0.0.1:20128/v1"
    assert settings.llm_api_key == "sk-local-secret"
    assert settings.llm_model == "free-combo"
    assert settings.llm_timeout == 60.0
    assert "sk-local-secret" not in repr(settings)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"KURA_LLM_BASE_URL": "http://127.0.0.1:20128/v1"}, "KURA_LLM_MODEL"),
        ({"KURA_LLM_MODEL": "free-combo"}, "KURA_LLM_BASE_URL"),
        (
            {"KURA_LLM_BASE_URL": "127.0.0.1:20128", "KURA_LLM_MODEL": "m"},
            "KURA_LLM_BASE_URL",
        ),
    ],
)
def test_an_incomplete_free_provider_is_refused(extra, message):
    with pytest.raises(ValueError, match=message):
        Settings.from_env({"DATABASE_URL": "postgresql://example/db", **extra})
