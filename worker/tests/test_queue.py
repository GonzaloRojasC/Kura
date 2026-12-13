from datetime import UTC, datetime

import pytest

from kura_worker.extract import Extraction
from kura_worker.queue import ClaimedJob, JobQueue, LeaseLostError
from kura_worker.synthesis import Synthesis

WORKER = "pc"


@pytest.fixture
def queue(store) -> JobQueue:
    return JobQueue(store)


def capture(store, name: str) -> str:
    return store.capture(f"https://example.com/{name}", "web").item["id"]


def job_row(store, item_id):
    with store.read() as conn:
        job = conn.execute(
            "select * from jobs where item_id = ?", (item_id,)
        ).fetchone()
    item = store.get_item(item_id)
    return job, item


def test_claim_returns_the_job_with_what_the_worker_needs(store, queue):
    item_id = capture(store, "claim")

    job = queue.claim(WORKER)

    assert isinstance(job, ClaimedJob)
    assert job.item_id == item_id
    assert job.url == "https://example.com/claim"
    assert job.canonical_url == "https://example.com/claim"
    assert (job.source, job.attempts) == ("article", 1)
    row, item = job_row(store, item_id)
    assert (row["status"], row["locked_by"], row["attempts"]) == ("running", WORKER, 1)
    assert item["status"] == "processing"
    assert item["rev"] == 2  # the status change is a sync-visible change


def test_claim_returns_none_when_nothing_is_ready(queue):
    assert queue.claim(WORKER) is None


def test_claim_takes_the_oldest_ready_job_first_then_by_priority(store, queue, clock):
    first = capture(store, "first")
    clock.advance(seconds=1)
    second = capture(store, "second")
    clock.advance(seconds=1)
    urgent = capture(store, "urgent")
    with store.write() as conn:
        conn.execute("update jobs set priority = 5 where item_id = ?", (urgent,))

    order = [queue.claim(WORKER).item_id for _ in range(3)]

    assert order == [urgent, first, second]
    assert queue.claim(WORKER) is None


def test_a_running_job_is_not_claimed_again_until_its_lease_expires(
    store, queue, clock
):
    item_id = capture(store, "lease")
    queue.claim("a")

    clock.advance(minutes=14)
    assert queue.claim("b") is None

    clock.advance(minutes=2)
    job = queue.claim("b")
    assert job is not None and job.item_id == item_id
    assert job.attempts == 2
    assert job_row(store, item_id)[0]["locked_by"] == "b"


def test_a_job_abandoned_with_no_attempts_left_fails_for_good(store, queue, clock):
    item_id = capture(store, "abandoned")
    with store.write() as conn:
        conn.execute("update jobs set max_attempts = 1")
    queue.claim("a")
    clock.advance(minutes=16)

    assert queue.claim("b") is None

    row, item = job_row(store, item_id)
    assert row["status"] == "failed"
    assert (item["status"], item["last_error"]) == (
        "failed",
        "The worker stopped while processing this item.",
    )


def test_complete_marks_job_and_item_done(store, queue, clock):
    item_id = capture(store, "complete")
    job = queue.claim(WORKER)
    clock.advance(seconds=5)

    queue.complete(job.job_id, WORKER)

    row, item = job_row(store, item_id)
    assert (row["status"], row["locked_by"]) == ("done", None)
    assert (item["status"], item["last_error"]) == ("done", None)
    assert item["processed_at"] == "2026-01-01T12:00:05.000000Z"
    assert item["rev"] == 3
    assert queue.claim(WORKER) is None


def test_complete_by_someone_who_does_not_hold_the_job_is_refused(store, queue):
    capture(store, "refused")
    job = queue.claim(WORKER)

    with pytest.raises(LeaseLostError):
        queue.complete(job.job_id, "other")


def test_a_retryable_failure_backs_off_30_seconds_doubling_up_to_an_hour(
    store, queue, clock
):
    item_id = capture(store, "backoff")
    waits = []
    for _ in range(5):
        clock.advance(hours=2)
        job = queue.claim(WORKER)
        before = clock()
        status = queue.fail(job.job_id, WORKER, "boom", retryable=True)
        row, item = job_row(store, item_id)
        waits.append(
            (
                status,
                (datetime.fromisoformat(row["available_at"]) - before).total_seconds(),
                item["status"],
                item["last_error"],
            )
        )

    assert [w[0] for w in waits] == ["queued"] * 4 + ["failed"]
    assert [w[1] for w in waits[:4]] == [30, 60, 120, 240]
    assert all(w[2:] == (w[2], "boom") for w in waits)
    assert [w[2] for w in waits] == ["pending"] * 4 + ["failed"]
    assert job_row(store, item_id)[0]["status"] == "failed"


def test_the_backoff_is_capped_at_one_hour(store, queue, clock):
    item_id = capture(store, "cap")
    with store.write() as conn:
        conn.execute("update jobs set attempts = 9, max_attempts = 20")
    clock.advance(hours=2)
    job = queue.claim(WORKER)  # attempt 10: 30 * 2**9 s would be over four hours
    before = clock()

    queue.fail(job.job_id, WORKER, "boom", retryable=True)

    row, _ = job_row(store, item_id)
    assert (
        datetime.fromisoformat(row["available_at"]) - before
    ).total_seconds() == 3600


def test_a_failed_job_is_not_ready_until_its_backoff_has_passed(store, queue, clock):
    capture(store, "wait")
    job = queue.claim(WORKER)
    queue.fail(job.job_id, WORKER, "boom", retryable=True)

    clock.advance(seconds=29)
    assert queue.claim(WORKER) is None
    clock.advance(seconds=2)
    assert queue.claim(WORKER).attempts == 2


def test_a_permanent_failure_fails_at_once(store, queue):
    item_id = capture(store, "permanent")
    job = queue.claim(WORKER)

    status = queue.fail(job.job_id, WORKER, "No readable content.", retryable=False)

    assert status == "failed"
    row, item = job_row(store, item_id)
    assert (row["status"], row["last_error"]) == ("failed", "No readable content.")
    assert (item["status"], item["last_error"]) == ("failed", "No readable content.")


def test_fail_with_an_empty_message_records_unknown_error(store, queue):
    item_id = capture(store, "empty")
    job = queue.claim(WORKER)

    queue.fail(job.job_id, WORKER, "", retryable=False)

    assert job_row(store, item_id)[1]["last_error"] == "Unknown error"


def test_fail_by_someone_who_does_not_hold_the_job_is_refused(store, queue):
    capture(store, "fail-refused")
    job = queue.claim(WORKER)

    with pytest.raises(LeaseLostError):
        queue.fail(job.job_id, "other", "x", retryable=True)


def test_heartbeat_records_the_worker_and_renews_the_lease(store, queue, clock):
    item_id = capture(store, "heartbeat")
    job = queue.claim(WORKER)
    clock.advance(minutes=10)

    queue.heartbeat(WORKER, "9.9", job.job_id)

    assert job_row(store, item_id)[0]["locked_at"] == "2026-01-01T12:10:00.000000Z"
    assert store.worker_status() == {
        "id": WORKER,
        "last_seen_at": "2026-01-01T12:10:00.000000Z",
        "current_item_id": item_id,
    }
    clock.advance(minutes=10)  # 20 minutes after the claim, 10 after the renewal
    assert queue.claim("b") is None


def test_heartbeat_without_a_job_reports_an_idle_worker(store, queue):
    queue.heartbeat(WORKER, "9.9", None)
    queue.heartbeat(WORKER, "9.9", None)

    assert store.worker_status()["current_item_id"] is None
    with store.read() as conn:
        assert conn.execute("select count(*) from worker_status").fetchone()[0] == 1


def test_heartbeat_does_not_bump_the_sync_rev(store, queue):
    capture(store, "quiet")
    job = queue.claim(WORKER)
    rev = store.rev

    queue.heartbeat(WORKER, "9.9", job.job_id)

    assert store.rev == rev


def test_heartbeat_survives_a_job_deleted_with_its_item(store, queue):
    item_id = capture(store, "deleted")
    job = queue.claim(WORKER)
    store.delete_item(item_id)

    queue.heartbeat(WORKER, "9.9", job.job_id)

    assert store.worker_status()["current_item_id"] is None


def test_save_extraction_writes_the_results_and_bumps_the_rev(store, queue):
    item_id = capture(store, "extraction")
    job = queue.claim(WORKER)
    published = datetime(2026, 1, 2, 3, 4, tzinfo=UTC)

    queue.save_extraction(
        job.job_id,
        WORKER,
        Extraction(
            title="A title",
            author="Someone",
            published_at=published,
            thumbnail_url="https://example.com/thumb.jpg",
            content_md="# Heading\n\nBody\x00 text",
            language="es",
            metadata={"site_name": "Example\x00"},
            synthesis=Synthesis(
                summary="Short summary.",
                key_points=["One.", "Two."],
                tags=["cocina", "arroz"],
                content_type="tutorial",
                language="en",
            ),
        ),
    )

    item = store.get_item(item_id)
    assert item["title"] == "A title"
    assert item["author"] == "Someone"
    assert item["published_at"] == "2026-01-02T03:04:00.000000Z"
    assert item["thumbnail_url"] == "https://example.com/thumb.jpg"
    assert item["language"] == "es"  # the extractor's wins over the model's
    assert item["metadata"] == {"site_name": "Example"}
    assert item["summary"] == "Short summary."
    assert item["key_points"] == ["One.", "Two."]
    assert item["tags"] == ["cocina", "arroz"]
    assert item["content_type"] == "tutorial"
    assert item["rev"] == 3
    assert store.get_content(item_id) == "# Heading\n\nBody text"
    assert [i["id"] for i in store.list_items("arroz")] == [item_id]
    assert [i["id"] for i in store.list_items("heading")] == [item_id]


def test_save_extraction_merges_metadata_and_takes_the_models_language_as_fallback(
    store, queue
):
    item_id = capture(store, "merge")
    with store.write() as conn:
        conn.execute(
            "update items set metadata = '{\"keep\": 1}' where id = ?", (item_id,)
        )
    job = queue.claim(WORKER)

    queue.save_extraction(
        job.job_id,
        WORKER,
        Extraction(
            metadata={"new": 2},
            synthesis=Synthesis(
                summary="s", key_points=[], tags=[], content_type="other", language="fr"
            ),
        ),
    )

    item = store.get_item(item_id)
    assert item["metadata"] == {"keep": 1, "new": 2}
    assert item["language"] == "fr"


def test_save_extraction_without_synthesis_leaves_the_summary_alone(store, queue):
    item_id = capture(store, "no-synthesis")
    job = queue.claim(WORKER)
    queue.save_extraction(job.job_id, WORKER, Extraction(title="T"))
    queue.save_extraction(job.job_id, WORKER, Extraction(title="T2"))  # a retry is safe

    item = store.get_item(item_id)
    assert (item["title"], item["summary"]) == ("T2", None)


def test_an_extraction_for_a_job_that_is_no_longer_ours_is_not_saved(
    store, queue, clock
):
    item_id = capture(store, "stolen")
    job = queue.claim("a")
    clock.advance(minutes=16)
    queue.claim("b")

    with pytest.raises(LeaseLostError):
        queue.save_extraction(job.job_id, "a", Extraction(title="Nope"))

    assert store.get_item(item_id)["title"] is None


def test_an_extraction_for_a_deleted_item_is_dropped(store, queue):
    item_id = capture(store, "gone")
    job = queue.claim(WORKER)
    store.delete_item(item_id)

    with pytest.raises(LeaseLostError):
        queue.save_extraction(job.job_id, WORKER, Extraction(title="Nope"))
