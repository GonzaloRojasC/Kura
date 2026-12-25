"""One Spanish tag vocabulary, kept tidy with local embeddings (no tokens).

The model is asked for Spanish tags and shown the tags already in use. What it
still invents is compared with that vocabulary: a near-identical tag becomes
the existing one (and is remembered as an alias), a doubtful one is kept and
offered to the user as a merge suggestion.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

import numpy as np

from .store import Store

if TYPE_CHECKING:
    from .embeddings import Embedder

log = logging.getLogger(__name__)

# From real tags: true synonyms across languages score 0.85-0.88, and so does a
# tag with its narrower form ("tutorial" / "tutorial-para-principiantes"), so
# only near-identical tags merge on their own.
MERGE = 0.93
SUGGEST = 0.80
# Two one-word tags the model does not know (names such as "engram", "anova",
# "skool") still score 0.82-0.86 with each other, so such pairs need more.
SUGGEST_ONE_WORD = 0.90
VOCABULARY_SIZE = 150
UNIFIED_KEY = "tags_unified"
# Tags come from model answers about untrusted pages; only plain slugs are
# shown to the model again, so a tag can never carry an instruction.
SLUG = re.compile(r"^[^\W_]+(?:-[^\W_]+)*$")


class TagNormalizer:
    def __init__(self, store: Store, embedder: Embedder) -> None:
        self._store = store
        self._embedder = embedder
        self._vectors: dict[str, np.ndarray] = {}

    def vocabulary(self) -> list[str]:
        """The most used tags, to show the model."""
        tags = [tag for tag, _ in self._store.tag_counts() if _is_slug(tag)]
        return tags[:VOCABULARY_SIZE]

    def normalize(self, tags: list[str]) -> list[str]:
        aliases = self._store.tag_aliases()
        known = {tag for tag, _ in self._store.tag_counts()}
        result: list[str] = []
        for tag in tags:
            tag = aliases.get(tag, tag)
            if tag in known or not known:
                result.append(tag)
                continue
            result.append(self._place(tag, sorted(known)))
        return list(dict.fromkeys(result))

    def unify_once(self) -> bool:
        """Merges near-duplicates already in the library, most used tag wins.
        Runs once per library; False when it already ran or cannot run yet."""
        if self._store.get_meta(UNIFIED_KEY):
            return False
        counts = self._store.tag_counts()
        try:
            vectors = self._embed([tag for tag, _ in counts])
        except Exception as error:  # noqa: BLE001 - try again on the next round
            log.warning("Could not tidy the tags yet: %s", error)
            return False
        kept: list[str] = []
        merged = 0
        for tag, _ in counts:
            best, score = _closest(vectors[tag], kept, vectors)
            if best is not None and score >= MERGE:
                self._store.rename_tag(tag, best)
                merged += 1
                continue
            if best is not None and score >= _suggest_bar(tag, best):
                self._store.suggest_tag(tag, best, score)
            kept.append(tag)
        self._store.set_meta(UNIFIED_KEY, "1")
        log.info("Tidied the tags: %d merged, %d kept", merged, len(kept))
        return True

    def _place(self, tag: str, known: list[str]) -> str:
        if not self._embedder.loaded:
            # A job never waits for the model download; the tag stays as it is.
            return tag
        try:
            vectors = self._embed([tag, *known])
        except Exception as error:  # noqa: BLE001 - the tag is kept as it is
            log.warning("Could not compare the tag %r: %s", tag, error)
            return tag
        best, score = _closest(vectors[tag], known, vectors)
        if best is None or score < _suggest_bar(tag, best):
            return tag
        if score >= MERGE:
            self._store.add_tag_alias(tag, best)
            return best
        self._store.suggest_tag(tag, best, score)
        return tag

    def _embed(self, tags: list[str]) -> dict[str, np.ndarray]:
        missing = [tag for tag in dict.fromkeys(tags) if tag not in self._vectors]
        if missing:
            rows = np.asarray(
                self._embedder.embed([tag.replace("-", " ") for tag in missing]),
                dtype=np.float32,
            )
            norms = np.linalg.norm(rows, axis=1, keepdims=True)
            rows = rows / np.where(norms == 0, 1, norms)
            self._vectors.update(zip(missing, rows))
        return {tag: self._vectors[tag] for tag in tags}


def _is_slug(tag: str) -> bool:
    # Real topic tags are one to four words; a sentence is not a tag.
    return len(tag) <= 40 and tag.count("-") <= 3 and SLUG.match(tag) is not None


def _suggest_bar(a: str, b: str) -> float:
    return SUGGEST_ONE_WORD if "-" not in a and "-" not in b else SUGGEST


def _closest(
    vector: np.ndarray, candidates: list[str], vectors: dict[str, np.ndarray]
) -> tuple[str | None, float]:
    best, score = None, -1.0
    for candidate in candidates:
        value = float(vector @ vectors[candidate])
        if value > score:
            best, score = candidate, value
    return best, score
