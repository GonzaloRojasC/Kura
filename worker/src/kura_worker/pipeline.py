"""The job handler: extract the link, then have a model describe it."""

import dataclasses
from collections.abc import Callable

from .extract import Extraction
from .queue import ClaimedJob
from .synthesis import Synthesizer


class Pipeline:
    def __init__(
        self, extract: Callable[[ClaimedJob], Extraction], synthesizer: Synthesizer
    ) -> None:
        self._extract = extract
        self._synthesizer = synthesizer

    def __call__(self, job: ClaimedJob) -> Extraction:
        extraction = self._extract(job)
        synthesis = self._synthesizer.synthesize(job.canonical_url, extraction)
        metadata = dict(extraction.metadata)
        if synthesis.provider:
            metadata["synthesized_by"] = synthesis.provider
        return dataclasses.replace(extraction, synthesis=synthesis, metadata=metadata)
