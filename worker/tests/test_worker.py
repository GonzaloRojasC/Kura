import threading
import time
from pathlib import Path

import pytest

from kura_worker.config import Settings, default_data_dir
from kura_worker.extract import Extraction
from kura_worker.queue import JobQueue
from kura_worker.store import utc_now
from kura_worker.synthesis import Synthesis
from kura_worker.worker import PermanentJobError, Worker

ENV = {"KURA_DATA_DIR": "/data/kura"}


def make_settings(**overrides) -> Settings:
    values = {
        "data_dir": Path("unused"),
        "worker_id": "test-worker",
        "poll_interval": 0.05,
        "heartbeat_interval": 0.05,
    }
    values.update(overrides)
    return Settings(**values)


def make_worker(store, handler, **overrides) -> Worker:
    return Worker(make_settings(**overrides), JobQueue(store), handler)


def capture(store, name: str) -> str:
    return store.capture(f"https://example.com/{name}", "web").item["id"]


def job_state(store, item_id):
    with store.read() as conn:
        job = conn.execute(
            "select * from jobs where item_id = ?", (item_id,)
        ).fetchone()
    return job, store.get_item(item_id)


def test_a_processed_job_is_completed(store):
    item_id = capture(store, "ok")
    seen = []

    assert make_worker(store, seen.append).run_once() is True

    assert [job.item_id for job in seen] == [item_id]
    assert job_state(store, item_id)[1]["status"] == "done"


def test_run_once_reports_an_empty_queue(store):
    assert make_worker(store, lambda job: None).run_once() is False


def test_an_unexpected_error_is_retried_later(store):
    item_id = capture(store, "retry")

    def handler(job):
        raise TimeoutError("page took too long")

    make_worker(store, handler).run_once()

    job, item = job_state(store, item_id)
    assert (job["status"], item["status"]) == ("queued", "pending")
    assert item["last_error"] == "TimeoutError: page took too long"


def test_a_permanent_error_fails_the_item_without_retrying(store):
    item_id = capture(store, "permanent")

    def handler(job):
        raise PermanentJobError("This page has no readable content.")

    make_worker(store, handler).run_once()

    job, item = job_state(store, item_id)
    assert (job["status"], item["status"]) == ("failed", "failed")
    assert item["last_error"] == "This page has no readable content."


def test_heartbeat_keeps_the_lock_of_a_long_job_fresh_and_reports_the_worker(
    store, clock
):
    # The heartbeat thread beats on its own, so the clock must really tick.
    store.clock = utc_now
    item_id = capture(store, "long")
    lock_times = []

    def slow_handler(job):
        for _ in range(3):
            time.sleep(0.15)
            lock_times.append(job_state(store, item_id)[0]["locked_at"])

    worker = make_worker(store, slow_handler)
    worker.start_heartbeat()
    try:
        worker.run_once()
    finally:
        worker.stop()

    assert lock_times[-1] > lock_times[0], "the lock must be renewed while the job runs"
    assert store.worker_status()["id"] == "test-worker"


def test_run_processes_jobs_until_stopped(store):
    items = [capture(store, f"run-{n}") for n in range(3)]
    processed = []
    worker = make_worker(store, processed.append)

    thread = threading.Thread(target=worker.run)
    thread.start()
    deadline = time.monotonic() + 10
    while len(processed) < 3 and time.monotonic() < deadline:
        time.sleep(0.05)
    worker.stop()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert sorted(job.item_id for job in processed) == sorted(items)


def test_two_workers_never_process_the_same_job(store):
    items = [capture(store, f"race-{n}") for n in range(6)]
    processed: list = []
    lock = threading.Lock()

    def handler(job):
        time.sleep(0.05)
        with lock:
            processed.append(job.item_id)

    def drain(name: str) -> None:
        worker = make_worker(store, handler, worker_id=name)
        while worker.run_once():
            pass

    threads = [threading.Thread(target=drain, args=(name,)) for name in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert sorted(processed) == sorted(items)


def test_run_survives_losing_the_lease_and_keeps_working(store):
    stolen = capture(store, "stolen")
    nxt = capture(store, "after-stolen")
    processed = []

    def handler(job):
        if job.item_id == stolen:
            # Another worker took the job meanwhile (e.g. the PC slept past the lease).
            with store.write() as conn:
                conn.execute(
                    "update jobs set locked_by = 'someone-else' where id = ?",
                    (job.job_id,),
                )
        processed.append(job.item_id)

    worker = make_worker(store, handler)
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
    assert job_state(store, stolen)[0]["locked_by"] == "someone-else"


def test_an_error_message_with_a_nul_character_still_fails_the_job(store):
    item_id = capture(store, "nul")

    def handler(job):
        raise RuntimeError("bad\x00byte")

    make_worker(store, handler).run_once()

    job, item = job_state(store, item_id)
    assert (job["status"], item["last_error"]) == ("queued", "RuntimeError: badbyte")


def test_the_extraction_returned_by_the_handler_is_saved_on_the_item(store):
    item_id = capture(store, "extraction")

    def handler(job):
        return Extraction(
            title="A title",
            content_md="Body",
            synthesis=Synthesis(
                summary="Short summary.",
                key_points=["One."],
                tags=["cocina"],
                content_type="tutorial",
                language="es",
            ),
        )

    make_worker(store, handler).run_once()

    item = store.get_item(item_id)
    assert (item["title"], item["summary"], item["tags"], item["status"]) == (
        "A title",
        "Short summary.",
        ["cocina"],
        "done",
    )
    assert store.get_content(item_id) == "Body"


def test_an_extraction_for_a_job_that_is_no_longer_ours_is_not_saved(store):
    item_id = capture(store, "extraction-stolen")

    def handler(job):
        with store.write() as conn:
            conn.execute(
                "update jobs set locked_by = 'someone-else' where id = ?", (job.job_id,)
            )
        return Extraction(title="Should not be saved")

    assert make_worker(store, handler).run_once() is True

    assert store.get_item(item_id)["title"] is None


def test_a_job_that_runs_too_long_is_given_up_and_retried_later(store):
    item_id = capture(store, "hangs")
    release = threading.Event()

    def handler(job):
        release.wait(10)  # an extractor stuck on a network call

    worker = make_worker(store, handler, job_timeout=0.3)
    try:
        started = time.monotonic()
        worker.run_once()
        elapsed = time.monotonic() - started
    finally:
        release.set()

    job, item = job_state(store, item_id)
    assert elapsed < 5
    assert (job["status"], item["status"]) == ("queued", "pending")
    assert "took longer than" in item["last_error"]


def test_settings_have_sensible_defaults():
    settings = Settings.from_env({**ENV, "KURA_WORKER_ID": "desk"})

    assert settings.data_dir == Path("/data/kura")
    assert (settings.port, settings.lan) == (8765, True)
    assert settings.worker_id == "desk"
    assert (settings.poll_interval, settings.job_timeout) == (5.0, 600.0)


def test_settings_read_the_environment():
    settings = Settings.from_env(
        {
            **ENV,
            "KURA_PORT": "9000",
            "KURA_LAN": "0",
            "KURA_POLL_INTERVAL": "2.5",
            "KURA_HEARTBEAT_INTERVAL": "10",
            "KURA_JOB_TIMEOUT": "90",
        }
    )

    assert (settings.port, settings.lan) == (9000, False)
    assert (settings.poll_interval, settings.heartbeat_interval) == (2.5, 10.0)
    assert settings.job_timeout == 90.0


def test_settings_default_the_worker_id_to_the_computer_name(monkeypatch):
    monkeypatch.setattr("socket.gethostname", lambda: "my-pc")

    assert Settings.from_env(ENV).worker_id == "my-pc"


def test_the_default_data_directory_depends_on_the_platform(monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: Path("/home/me"))

    assert default_data_dir(
        {"LOCALAPPDATA": "C:/Users/me/AppData/Local"}, "win32"
    ) == Path("C:/Users/me/AppData/Local/Kura")
    assert default_data_dir({}, "linux") == Path("/home/me/.local/share/kura")
    assert default_data_dir({"KURA_DATA_DIR": "/x"}, "win32") == Path("/x")


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "soon"])
@pytest.mark.parametrize(
    "name", ["KURA_POLL_INTERVAL", "KURA_HEARTBEAT_INTERVAL", "KURA_JOB_TIMEOUT"]
)
def test_settings_reject_intervals_that_are_not_positive_numbers(name, value):
    with pytest.raises(ValueError, match=name):
        Settings.from_env({**ENV, name: value})


@pytest.mark.parametrize("value", ["0", "70000", "http", ""])
def test_settings_reject_a_bad_port(value):
    with pytest.raises(ValueError, match="KURA_PORT"):
        Settings.from_env({**ENV, "KURA_PORT": value})


def test_the_free_provider_is_optional():
    assert Settings.from_env(ENV).llm_base_url is None


def test_the_free_provider_is_read_from_the_environment():
    settings = Settings.from_env(
        {
            **ENV,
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
        Settings.from_env({**ENV, **extra})


def test_settings_read_the_groq_key_and_never_print_it():
    assert Settings.from_env(ENV).groq_api_key is None
    settings = Settings.from_env({**ENV, "KURA_GROQ_API_KEY": "gsk_secret"})

    assert settings.groq_api_key == "gsk_secret"
    assert "gsk_secret" not in repr(settings)
