from kura_worker.extract import Extraction
from kura_worker.pipeline import Pipeline
from kura_worker.synthesis import Synthesis

from .test_router import job

SYNTHESIS = Synthesis(
    summary="A summary.",
    key_points=[],
    tags=["tag"],
    content_type="other",
    provider="openai-compatible:free-combo",
)


class FakeSynthesizer:
    def __init__(self) -> None:
        self.seen = []

    def synthesize(self, url, extraction):
        self.seen.append((url, extraction))
        return SYNTHESIS


def test_the_pipeline_extracts_then_synthesizes_what_it_extracted():
    extraction = Extraction(title="Title", content_md="Text")
    synthesizer = FakeSynthesizer()
    pipeline = Pipeline(lambda claimed: extraction, synthesizer)

    result = pipeline(job("article", "https://example.com/a"))

    assert synthesizer.seen == [("https://example.com/a", extraction)]
    assert result.title == "Title"
    assert result.synthesis == SYNTHESIS


def test_the_item_records_which_provider_wrote_the_summary():
    extraction = Extraction(title="Title", metadata={"site_name": "Site"})
    pipeline = Pipeline(lambda claimed: extraction, FakeSynthesizer())

    result = pipeline(job("article", "https://example.com/a"))

    assert result.metadata == {
        "site_name": "Site",
        "synthesized_by": "openai-compatible:free-combo",
    }
