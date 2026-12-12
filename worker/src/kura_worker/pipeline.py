"""The job handler: extract the link, then have Claude describe it."""

import dataclasses
from collections.abc import Callable
from typing import Protocol

from .extract import Extraction
from .queue import ClaimedJob
from .synthesis import Synthesis


class Synthesizer(Protocol):
    def synthesize(self, url: str, extraction: Extraction) -> Synthesis: ...


class Pipeline:
    def __init__(
        self, extract: Callable[[ClaimedJob], Extraction], synthesizer: Synthesizer
    ) -> None:
        self._extract = extract
        self._synthesizer = synthesizer

    def __call__(self, job: ClaimedJob) -> Extraction:
        extraction = self._extract(job)
        synthesis = self._synthesizer.synthesize(job.canonical_url, extraction)
        return dataclasses.replace(extraction, synthesis=synthesis)
