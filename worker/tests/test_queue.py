from kura_worker.queue import ClaimedJob, JobQueue

from .conftest import job_row


def test_claim_returns_the_job_with_what_the_worker_needs(
    database_url, capture, owner_id, worker_id
):
    item_id = capture("https://example.com/queue-claim")
    queue = JobQueue(database_url)

    job = queue.claim(worker_id)

    assert isinstance(job, ClaimedJob)
    assert job.item_id == item_id
    assert job.owner_id == owner_id
    assert job.canonical_url == "https://example.com/queue-claim"
    assert job.source == "article"
    assert job.attempts == 1


def test_complete_marks_job_and_item_done(database_url, db, capture, worker_id):
    item_id = capture("https://example.com/queue-complete")
    queue = JobQueue(database_url)
    job = queue.claim(worker_id)

    queue.complete(job.job_id, worker_id)

    row = job_row(db, item_id)
    assert (row["status"], row["item_status"]) == ("done", "done")


def test_fail_reports_whether_the_job_will_be_retried(
    database_url, db, capture, worker_id
):
    retried = capture("https://example.com/queue-retry")
    permanent = capture("https://example.com/queue-permanent")
    queue = JobQueue(database_url)

    first = queue.claim(worker_id)
    second = queue.claim(worker_id)
    jobs = {first.item_id: first, second.item_id: second}

    assert (
        queue.fail(jobs[retried].job_id, worker_id, "timeout", retryable=True)
        == "queued"
    )
    assert (
        queue.fail(jobs[permanent].job_id, worker_id, "unsupported", retryable=False)
        == "failed"
    )
    assert job_row(db, retried)["item_error"] == "timeout"
    assert job_row(db, permanent)["item_status"] == "failed"


def test_heartbeat_records_the_worker(database_url, db, worker_id):
    JobQueue(database_url).heartbeat(worker_id, "9.9.9", None)

    row = db.execute(
        "select version, current_job_id from public.worker_heartbeats where worker_id = %s",
        (worker_id,),
    ).fetchone()
    assert row == ("9.9.9", None)
