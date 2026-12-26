"""When the model is out of tokens, links wait in the queue instead of failing."""

import pytest
from starlette.testclient import TestClient

from kura_worker.errors import PermanentJobError, ProviderLimitError
from kura_worker.queue import JobQueue
from kura_worker.server import create_app
from kura_worker.synthesis import AgentSdkSynthesizer, SynthesisFailedError

from .test_free_synthesis import FakeApi, synthesizer
from .test_synthesis import EXTRACTION, URL, FakeQuery, result
from .test_worker import capture, job_state, make_worker


@pytest.mark.parametrize(
    ("status", "text"),
    [
        (429, "Rate limited"),
        (402, "Payment required"),
        (529, "Overloaded"),
        (None, "Claude AI usage limit reached|1767268800"),
        (400, "Your credit balance is too low to access the Anthropic API."),
    ],
)
def test_claude_limits_are_told_apart(status, text):
    failed = result(is_error=True, api_error_status=status, result=text)

    with pytest.raises(ProviderLimitError) as error:
        AgentSdkSynthesizer(query=FakeQuery(failed)).synthesize(URL, EXTRACTION)

    assert not isinstance(error.value, PermanentJobError)


def test_other_claude_errors_are_not_limits():
    failed = result(is_error=True, api_error_status=500, result="Internal error")

    with pytest.raises(SynthesisFailedError) as error:
        AgentSdkSynthesizer(query=FakeQuery(failed)).synthesize(URL, EXTRACTION)

    assert not isinstance(error.value, ProviderLimitError)


@pytest.mark.parametrize("status", [429, 402])
def test_free_provider_limits_are_told_apart(status):
    with pytest.raises(ProviderLimitError):
        synthesizer(FakeApi(status=status, body={"error": "quota"})).synthesize(
            URL, EXTRACTION
        )


def limited(job):
    raise ProviderLimitError("Claude could not answer (HTTP 429): Rate limited")


def test_a_limit_pauses_the_queue_without_spending_an_attempt(store, clock):
    first = capture(store, "one")
    second = capture(store, "two")

    assert make_worker(store, limited).run_once() is True

    job, item = job_state(store, first)
    assert (job["status"], job["attempts"]) == ("queued", 0)
    assert item["status"] == "pending"
    assert item["last_error"] is None
    assert store.queue_state() == {
        "waiting": 2,
        "paused_until": "2026-01-01T12:15:00.000000Z",
    }
    # Paused: nothing else is tried, so no tokens or time are wasted.
    assert make_worker(store, limited).run_once() is False
    assert job_state(store, second)[0]["attempts"] == 0


def test_the_queue_resumes_by_itself_after_the_pause(store, clock):
    item_id = capture(store, "one")
    make_worker(store, limited).run_once()

    clock.advance(minutes=15)
    assert make_worker(store, lambda job: None).run_once() is True

    assert job_state(store, item_id)[1]["status"] == "done"
    assert store.queue_state() == {"waiting": 0, "paused_until": None}


def test_a_limit_never_fails_a_link_even_after_many_pauses(store, clock):
    item_id = capture(store, "one")

    for _ in range(8):
        make_worker(store, limited).run_once()
        clock.advance(minutes=15)

    job, item = job_state(store, item_id)
    assert (job["status"], item["status"]) == ("queued", "pending")


def test_health_reports_the_queue(store, clock):
    capture(store, "one")
    JobQueue(store).pause("Rate limited")
    client = TestClient(
        create_app(store), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 1)
    )

    body = client.get("/api/health").json()

    assert body["queue"] == {
        "waiting": 1,
        "paused_until": "2026-01-01T12:15:00.000000Z",
    }
