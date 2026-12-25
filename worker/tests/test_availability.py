"""Links whose source is private or gone stay saved and say so (phase 7, S2 and S3)."""

from datetime import timedelta
from pathlib import Path

from kura_worker.config import Settings
from kura_worker.errors import PermanentJobError, SourceUnavailableError
from kura_worker.extract import Extraction
from kura_worker.extract.fetch import FetchedPage, HttpStatusError, TransientHttpError
from kura_worker.queue import JobQueue
from kura_worker.recheck import SourceChecker
from kura_worker.worker import Worker


def make_worker(store, handler, **overrides) -> Worker:
    settings = Settings(
        data_dir=Path("unused"),
        worker_id="w",
        poll_interval=0.05,
        heartbeat_interval=0.05,
    )
    return Worker(settings, JobQueue(store), handler, **overrides)


def metadata(store, item_id):
    return store.get_item(item_id)["metadata"]


def raising(error):
    def handler(job):
        raise error

    return handler


# -- S2: unreachable when it is captured ---------------------------------------


def test_a_page_that_is_gone_stays_saved_as_unavailable(store):
    item = store.capture("https://example.com/gone", "phone").item

    make_worker(
        store, raising(HttpStatusError(404, "The page was not found (HTTP 404)."))
    ).run_once()

    saved = store.get_item(item["id"])
    assert saved["status"] == "failed"  # Retry still works
    assert saved["metadata"]["availability"] == "unavailable"


def test_a_private_page_stays_saved_as_unavailable(store):
    item = store.capture("https://example.com/private", "phone").item

    make_worker(
        store, raising(HttpStatusError(403, "The site refused access."))
    ).run_once()

    assert metadata(store, item["id"])["availability"] == "unavailable"


def test_a_private_or_removed_youtube_video_is_unavailable(store):
    item = store.capture("https://www.youtube.com/watch?v=aaaaaaaaaaa", "phone").item

    make_worker(
        store, raising(SourceUnavailableError("This YouTube video is private."))
    ).run_once()

    assert metadata(store, item["id"])["availability"] == "unavailable"


def test_other_permanent_errors_are_not_called_unavailable(store):
    item = store.capture("https://example.com/pdf", "phone").item

    make_worker(
        store, raising(PermanentJobError("Kura can only read web pages for now."))
    ).run_once()

    assert "availability" not in metadata(store, item["id"])


def test_a_retry_that_reaches_the_page_clears_the_flag(store):
    item = store.capture("https://example.com/back", "phone").item
    make_worker(store, raising(HttpStatusError(404, "gone"))).run_once()
    store.retry_item(item["id"])

    make_worker(store, lambda job: Extraction(title="Back")).run_once()

    saved = store.get_item(item["id"])
    assert saved["status"] == "done"
    assert "availability" not in saved["metadata"]


# -- S3: removed after it was saved -------------------------------------------


class FakeFetcher:
    """Answers by URL: an int is an HTTP error status, anything else a page."""

    def __init__(self, answers):
        self.answers = answers
        self.seen = []

    def get(self, url, accept="text/html"):
        self.seen.append(url)
        answer = self.answers.get(url, 200)
        if answer == "network":
            raise OSError("no route")
        if answer in (429, 503):
            raise TransientHttpError(answer)
        if isinstance(answer, int) and answer >= 400:
            raise HttpStatusError(answer, f"HTTP {answer}")
        return FetchedPage(url=url, content_type="text/html", body=b"<html></html>")


def done_item(store, url):
    item = store.capture(url, "phone").item
    queue = JobQueue(store)
    job = queue.claim("w")
    queue.complete(job.job_id, "w")
    return item["id"]


def test_a_link_whose_page_is_gone_is_marked_removed(store, clock):
    item_id = done_item(store, "https://example.com/post")
    rev = store.get_item(item_id)["rev"]

    SourceChecker(store, FakeFetcher({"https://example.com/post": 404})).run_once()

    saved = store.get_item(item_id)
    assert saved["metadata"]["availability"] == "removed"
    assert saved["metadata"]["removed_at"]
    assert saved["rev"] > rev  # the phone gets it on the next sync


def test_a_removed_youtube_video_is_found_through_oembed(store):
    item_id = done_item(store, "https://www.youtube.com/watch?v=bbbbbbbbbbb")
    oembed = (
        "https://www.youtube.com/oembed?format=json&url="
        "https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3Dbbbbbbbbbbb"
    )

    SourceChecker(store, FakeFetcher({oembed: 404})).run_once()

    assert metadata(store, item_id)["availability"] == "removed"


def test_a_removed_tiktok_video_is_found_through_oembed(store):
    url = "https://www.tiktok.com/@user/video/123"
    item_id = done_item(store, url)
    oembed = "https://www.tiktok.com/oembed?url=https%3A%2F%2Fwww.tiktok.com%2F%40user%2Fvideo%2F123"

    SourceChecker(store, FakeFetcher({oembed: 400})).run_once()

    assert metadata(store, item_id)["availability"] == "removed"


def test_a_link_that_comes_back_loses_the_flag(store, clock):
    item_id = done_item(store, "https://example.com/post")
    SourceChecker(store, FakeFetcher({"https://example.com/post": 404})).run_once()
    clock.advance(days=8)

    SourceChecker(store, FakeFetcher({})).run_once()

    assert "availability" not in metadata(store, item_id)


def test_unclear_answers_change_nothing(store, clock):
    a = done_item(store, "https://example.com/busy")
    b = done_item(store, "https://example.com/offline")
    c = done_item(store, "https://example.com/blocked")
    answers = {
        "https://example.com/busy": 503,
        "https://example.com/offline": "network",
        "https://example.com/blocked": 403,  # a bot wall is not a deletion
    }

    SourceChecker(store, FakeFetcher(answers)).run_once()

    for item_id in (a, b, c):
        assert "availability" not in metadata(store, item_id)


def test_each_link_is_checked_at_most_once_a_week(store, clock):
    done_item(store, "https://example.com/post")
    fetcher = FakeFetcher({})
    checker = SourceChecker(store, fetcher)

    checker.run_once()
    clock.advance(days=6)
    checker.run_once()
    assert len(fetcher.seen) == 1

    clock.advance(days=2)
    checker.run_once()
    assert len(fetcher.seen) == 2


def test_a_run_checks_a_few_links_only(store):
    for n in range(8):
        done_item(store, f"https://example.com/{n}")
    fetcher = FakeFetcher({})

    SourceChecker(store, fetcher, batch=3).run_once()

    assert len(fetcher.seen) == 3


def test_a_check_does_not_touch_rev_when_nothing_changed(store):
    item_id = done_item(store, "https://example.com/post")
    rev = store.rev

    SourceChecker(store, FakeFetcher({})).run_once()

    assert store.rev == rev
    assert "availability" not in metadata(store, item_id)


def test_links_still_being_processed_are_not_checked(store):
    store.capture("https://example.com/pending", "phone")
    fetcher = FakeFetcher({})

    SourceChecker(store, fetcher).run_once()

    assert fetcher.seen == []


# -- the worker runs the check when it has nothing else to do -----------------


def test_an_idle_worker_runs_the_check_at_most_once_per_interval(store):
    calls = []
    worker = make_worker(
        store,
        lambda job: None,
        idle_task=lambda: calls.append(1),
        idle_interval=timedelta(minutes=10),
    )

    worker.run_idle_task()
    worker.run_idle_task()

    assert calls == [1]


def test_a_failing_idle_task_never_stops_the_worker(store):
    def boom():
        raise RuntimeError("down")

    worker = make_worker(store, lambda job: None, idle_task=boom)

    worker.run_idle_task()  # logged, not raised
