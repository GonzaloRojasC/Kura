"""Transcript cleaning before summarizing, and the token log (phase 8, S4)."""

import httpx

from kura_worker.extract import Extraction
from kura_worker.queue import JobQueue
from kura_worker.synthesis import (
    AgentSdkSynthesizer,
    OpenAICompatibleSynthesizer,
    Synthesis,
    build_prompt,
    clean_for_prompt,
)

from .test_free_synthesis import VALID, FakeApi
from .test_queue import WORKER, capture
from .test_synthesis import EXTRACTION, URL, FakeQuery, result


def test_timestamps_and_repeated_lines_are_dropped_before_summarizing():
    transcript = (
        "[00:00] hola a todos hola a todos\n\n"
        "[00:31] hoy vemos pandas\n\n"
        "[00:31] hoy vemos pandas\n\n"
        "[01:02] [Música]\n\n"
        "[1:02:03] chau"
    )

    assert (
        clean_for_prompt(transcript)
        == "hola a todos hola a todos\n\nhoy vemos pandas\n\nchau"
    )


def test_article_text_keeps_its_shape():
    article = "## Título\n\nUn párrafo.\n\n- uno\n- dos\n\nOtro párrafo con [un enlace](https://x.y)."

    assert clean_for_prompt(article) == article


def test_the_prompt_carries_the_cleaned_text():
    extraction = Extraction(
        title="Video", content_md="[00:00] uno\n\n[00:30] uno\n\n[01:00] dos"
    )

    prompt = build_prompt(URL, extraction, 40_000)

    assert "<content>\nuno\n\ndos\n</content>" in prompt
    assert "[00:" not in prompt


def test_the_free_provider_reports_its_tokens():
    api = FakeApi(
        body={
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": __import__("json").dumps(VALID),
                    }
                }
            ],
            "usage": {
                "prompt_tokens": 812,
                "completion_tokens": 140,
                "total_tokens": 952,
            },
        }
    )
    synth = OpenAICompatibleSynthesizer(
        base_url="http://127.0.0.1:20128/v1",
        api_key=None,
        model="free",
        transport=httpx.MockTransport(api),
    )

    synthesis = synth.synthesize(URL, EXTRACTION)

    assert (synthesis.input_tokens, synthesis.output_tokens) == (812, 140)


def test_a_provider_without_usage_reports_none():
    synth = OpenAICompatibleSynthesizer(
        base_url="http://127.0.0.1:20128/v1",
        api_key=None,
        model="free",
        transport=httpx.MockTransport(FakeApi()),
    )

    synthesis = synth.synthesize(URL, EXTRACTION)

    assert (synthesis.input_tokens, synthesis.output_tokens) == (None, None)


def test_claude_reports_its_tokens_including_cache():
    usage = {
        "input_tokens": 20,
        "cache_read_input_tokens": 900,
        "cache_creation_input_tokens": 100,
        "output_tokens": 210,
    }
    synth = AgentSdkSynthesizer(query=FakeQuery(result(VALID_FOR_CLAUDE, usage=usage)))

    synthesis = synth.synthesize(URL, EXTRACTION)

    assert (synthesis.input_tokens, synthesis.output_tokens) == (1020, 210)


VALID_FOR_CLAUDE = {
    "summary": "Resumen.",
    "key_points": [],
    "tags": ["enlaces"],
    "content_type": "tutorial",
    "language": "es",
}


def test_each_summary_is_logged_with_its_tokens(store):
    queue = JobQueue(store)
    item_id = capture(store, "tokens")
    job = queue.claim(WORKER)
    synthesis = Synthesis(
        summary="Corto.",
        tags=["a"],
        content_type="other",
        input_tokens=500,
        output_tokens=60,
    ).model_copy(update={"provider": "claude:haiku"})

    queue.save_extraction(
        job.job_id, WORKER, Extraction(title="T", synthesis=synthesis)
    )

    assert store.token_usage() == {
        "summary": {"calls": 1, "input_tokens": 500, "output_tokens": 60},
    }
    [row] = store.token_log()
    assert (row["kind"], row["item_id"], row["provider"]) == (
        "summary",
        item_id,
        "claude:haiku",
    )


def test_a_summary_without_token_counts_is_still_logged(store):
    queue = JobQueue(store)
    capture(store, "no-tokens")
    job = queue.claim(WORKER)

    queue.save_extraction(
        job.job_id,
        WORKER,
        Extraction(
            title="T",
            synthesis=Synthesis(summary="Corto.", tags=[], content_type="other"),
        ),
    )

    assert store.token_usage() == {
        "summary": {"calls": 1, "input_tokens": 0, "output_tokens": 0}
    }


def test_an_extraction_without_summary_logs_nothing(store):
    queue = JobQueue(store)
    capture(store, "nothing")
    job = queue.claim(WORKER)

    queue.save_extraction(job.job_id, WORKER, Extraction(title="T"))

    assert store.token_usage() == {}


def test_the_desktop_reads_the_token_totals(store, tmp_path):
    from .test_vault import client_for

    with store.write() as conn:
        store.log_tokens(
            conn,
            "summary",
            item_id=None,
            provider="claude:haiku",
            input_tokens=10,
            output_tokens=2,
        )

    response = client_for(store, tmp_path).get("/api/usage")

    assert response.status_code == 200
    assert response.json() == {
        "usage": {"summary": {"calls": 1, "input_tokens": 10, "output_tokens": 2}}
    }


def test_other_devices_cannot_read_the_token_totals(store, tmp_path):
    from .test_vault import client_for

    assert client_for(store, tmp_path, host="192.168.1.35").get(
        "/api/usage"
    ).status_code in (401, 403)


def test_repeated_caption_lines_are_dropped_from_a_real_transcript():
    from types import SimpleNamespace

    from kura_worker.extract.youtube import _paragraphs

    lines = [
        SimpleNamespace(start=s, text=t)
        for s, t in (
            (0, "hola a todos"),
            (2, "hola a todos"),
            (3, "[Música]"),
            (4, "hola a todos"),
            (5, "chau"),
        )
    ]

    assert clean_for_prompt(_paragraphs(lines)) == "hola a todos chau"


def test_article_text_with_brackets_indentation_and_repeats_is_left_alone():
    article = (
        "[Update]\n\n[09:00] Apertura\n\ndef f():\n\n    return 1\n\n- uno\n\n- uno"
    )

    assert clean_for_prompt(article) == article
