from dataclasses import dataclass

import pytest
from youtube_transcript_api import (
    FetchedTranscriptSnippet,
    IpBlocked,
    TranscriptsDisabled,
)

from kura_worker.errors import PermanentJobError
from kura_worker.extract.fetch import FetchedPage, HttpStatusError, TransientHttpError
from kura_worker.extract.youtube import extract_youtube, oembed_url, video_id

from .fakes import FakeFetcher, fixture_bytes, html_page

WATCH = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


@dataclass
class FakeTranscript:
    language_code: str
    is_generated: bool
    snippets: list[FetchedTranscriptSnippet]

    def fetch(self):
        return self.snippets


class FakeTranscripts:
    def __init__(self, transcripts=(), error: Exception | None = None) -> None:
        self.transcripts = list(transcripts)
        self.error = error

    def list(self, video_id: str):
        if self.error:
            raise self.error
        return self.transcripts


def snippet(start: float, text: str) -> FetchedTranscriptSnippet:
    return FetchedTranscriptSnippet(text=text, start=start, duration=2.0)


SPANISH = FakeTranscript(
    "es",
    False,
    [
        snippet(0.0, "Hola a todos."),
        snippet(3.5, "Hoy hacemos arroz."),
        snippet(61.0, "Lavalo tres veces."),
        snippet(125.0, "Y no destapes la olla."),
    ],
)
ENGLISH_AUTO = FakeTranscript("en", True, [snippet(0.0, "Hello everyone.")])


def oembed_fetcher() -> FakeFetcher:
    page = FetchedPage(
        oembed_url(WATCH), "application/json", fixture_bytes("youtube_oembed.json")
    )
    return FakeFetcher({oembed_url(WATCH): page})


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        (WATCH, "dQw4w9WgXcQ"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/shorts/abcDEF12345", "abcDEF12345"),
        ("https://www.youtube.com/live/abcDEF12345", "abcDEF12345"),
        ("https://www.youtube.com/embed/abcDEF12345", "abcDEF12345"),
        ("https://www.youtube.com/@cocinafacil", None),
        ("https://www.youtube.com/playlist?list=PL123", None),
        ("https://www.youtube.com/watch?v=bad id", None),
    ],
)
def test_the_video_id_is_read_from_every_kind_of_video_link(url, expected):
    assert video_id(url) == expected


def test_a_video_gives_its_details_and_captions_with_timestamps():
    result = extract_youtube(
        WATCH, oembed_fetcher(), FakeTranscripts([ENGLISH_AUTO, SPANISH])
    )

    assert result.title == "Arroz perfecto en 10 minutos"
    assert result.author == "Cocina Fácil"
    assert result.thumbnail_url == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert result.language == "es"
    assert result.content_md == (
        "[0:00] Hola a todos. Hoy hacemos arroz.\n\n"
        "[1:01] Lavalo tres veces.\n\n"
        "[2:05] Y no destapes la olla."
    )
    assert result.metadata == {
        "video_id": "dQw4w9WgXcQ",
        "channel_url": "https://www.youtube.com/@cocinafacil",
        "captions": "manual",
    }


def test_automatic_captions_are_used_when_there_are_no_others():
    result = extract_youtube(WATCH, oembed_fetcher(), FakeTranscripts([ENGLISH_AUTO]))

    assert result.content_md == "[0:00] Hello everyone."
    assert result.language == "en"
    assert result.metadata["captions"] == "automatic"


def test_a_video_without_captions_is_still_saved_with_its_details():
    transcripts = FakeTranscripts(error=TranscriptsDisabled("dQw4w9WgXcQ"))

    result = extract_youtube(WATCH, oembed_fetcher(), transcripts)

    assert result.title == "Arroz perfecto en 10 minutos"
    assert result.content_md is None
    assert result.metadata["captions"] == "none"


def test_a_private_or_deleted_video_fails_for_good():
    with pytest.raises(PermanentJobError, match="private or no longer available"):
        extract_youtube(WATCH, FakeFetcher({}), FakeTranscripts([SPANISH]))


def test_youtube_blocking_the_captions_request_is_retried_later():
    transcripts = FakeTranscripts(error=IpBlocked("dQw4w9WgXcQ"))

    with pytest.raises(IpBlocked) as error:
        extract_youtube(WATCH, oembed_fetcher(), transcripts)

    assert not isinstance(error.value, PermanentJobError)


def test_a_video_that_cannot_be_embedded_takes_its_details_from_the_watch_page():
    # oEmbed answers 401 for public videos whose owner disabled embedding.
    fetcher = FakeFetcher({WATCH: html_page(WATCH, "youtube_watch.html")})
    fetcher.errors = {oembed_url(WATCH): HttpStatusError(401, "refused")}

    result = extract_youtube(WATCH, fetcher, FakeTranscripts([SPANISH]))

    assert result.title == "Arroz perfecto en 10 minutos"
    assert (
        result.thumbnail_url == "https://i.ytimg.com/vi/dQw4w9WgXcQ/maxresdefault.jpg"
    )
    assert result.content_md.startswith("[0:00] Hola a todos.")


def test_very_long_captions_are_cut_and_marked():
    long_video = FakeTranscript(
        "es",
        False,
        [snippet(i * 60.0, f"Minute {i}. " + "word " * 50) for i in range(500)],
    )

    result = extract_youtube(
        WATCH, oembed_fetcher(), FakeTranscripts([long_video]), max_chars=10_000
    )

    assert len(result.content_md) <= 10_000
    assert result.metadata["truncated"] is True


def test_a_private_video_whose_watch_page_has_no_details_fails_for_good():
    # Private videos also get 401 from oEmbed; their watch page is a generic shell.
    shell = FetchedPage(
        WATCH,
        "text/html",
        b"<html><head><title>YouTube</title></head><body></body></html>",
    )
    fetcher = FakeFetcher({WATCH: shell})
    fetcher.errors = {oembed_url(WATCH): HttpStatusError(401, "refused")}

    with pytest.raises(PermanentJobError, match="private or no longer available"):
        extract_youtube(WATCH, fetcher, FakeTranscripts([SPANISH]))


@pytest.mark.parametrize("status", [429, 503])
def test_youtube_being_busy_or_down_is_retried_later(status):
    fetcher = FakeFetcher({})
    fetcher.errors = {oembed_url(WATCH): TransientHttpError(status)}

    with pytest.raises(TransientHttpError) as error:
        extract_youtube(WATCH, fetcher, FakeTranscripts([SPANISH]))

    assert not isinstance(error.value, PermanentJobError)
