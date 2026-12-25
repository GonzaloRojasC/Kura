"""Meaning-based search on the PC: one local vector per link, no tokens spent.

A small multilingual model turns each processed link (title, tags, summary,
key points) into a vector kept in SQLite. A search embeds the query the same
way and merges the closest links with the word matches of FTS5, so
"machine learning" also finds "Aprendizaje automático". With a library of a
few thousand links a full scan in NumPy takes milliseconds, so no vector
index is needed.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from .store import INBOX, MAX_LIMIT, Store, _in_space

log = logging.getLogger(__name__)

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# Below this cosine a link shares no meaning with the query worth showing.
MIN_SCORE = 0.30
# Reciprocal rank fusion constant: how much a top rank outweighs a lower one.
RRF_K = 60
CANDIDATES = 50


class Embedder(Protocol):
    loaded: bool

    def load(self) -> None: ...

    def embed(self, texts: list[str]) -> np.ndarray: ...


class FastEmbedder:
    """The real model through fastembed (ONNX on the CPU), loaded on first use."""

    def __init__(self, cache_dir: Path) -> None:
        self._cache_dir = cache_dir
        self._model: Any = None
        self._lock = threading.Lock()
        self.loaded = False

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            # Keep every download cache in the Kura data folder.
            os.environ.setdefault("HF_HOME", str(self._cache_dir / "hf"))
            from fastembed import TextEmbedding

            self._cache_dir.mkdir(parents=True, exist_ok=True)
            log.info("Loading the search model (downloaded once, about 240 MB)")
            self._model = TextEmbedding(MODEL, cache_dir=str(self._cache_dir))
            self.loaded = True

    def embed(self, texts: list[str]) -> np.ndarray:
        self.load()
        return np.array(list(self._model.embed(texts)), dtype=np.float32)


def item_text(item: dict[str, Any]) -> str:
    """What a link is about, most telling first (the model reads ~128 tokens)."""
    tags = ", ".join(tag.replace("-", " ") for tag in item.get("tags") or [])
    parts = [item.get("title") or "", tags, item.get("summary") or ""]
    parts += list(item.get("key_points") or [])
    return "\n".join(part for part in parts if part)


class VectorIndex:
    def __init__(
        self, store: Store, embedder: Embedder, *, min_score: float = MIN_SCORE
    ) -> None:
        self._store = store
        self._embedder = embedder
        self._min_score = min_score
        self._lock = threading.Lock()
        self._loading: threading.Thread | None = None
        self._ids: list[str] = []
        self._matrix: np.ndarray | None = None

    def warm(self) -> None:
        """Loads the model now, so the first search after a restart finds by meaning."""
        if not self._embedder.loaded:
            try:
                self._embedder.load()
            except Exception as error:  # noqa: BLE001 - retried next round
                log.warning("Meaning search could not load its model: %s", error)

    def count(self) -> int:
        with self._store.read() as conn:
            return conn.execute("select count(*) from item_vectors").fetchone()[0]

    def refresh(self, batch: int = 32) -> int:
        """Embeds up to `batch` links that are new or changed and drops vectors
        of links that are gone. Returns how many it embedded."""
        with self._store.read() as conn:
            rows = conn.execute(
                "select id, title, summary, tags, key_points from items"
                " where status = 'done'"
            ).fetchall()
            known = dict(conn.execute("select item_id, digest from item_vectors"))
        texts: dict[str, tuple[str, str]] = {}
        for row in rows:
            text = item_text(
                {
                    "title": row["title"],
                    "summary": row["summary"],
                    "tags": json.loads(row["tags"] or "[]"),
                    "key_points": json.loads(row["key_points"] or "[]"),
                }
            )
            digest = hashlib.sha256(text.encode()).hexdigest()[:16]
            texts[row["id"]] = (text, digest)
        gone = [item_id for item_id in known if item_id not in texts]
        todo = [i for i, (_, d) in texts.items() if known.get(i) != d][:batch]
        vectors = None
        if todo:
            try:
                vectors = _normalized(self._embedder.embed([texts[i][0] for i in todo]))
            except Exception as error:  # noqa: BLE001 - search keeps working on words
                log.warning("Meaning search could not embed links: %s", error)
                todo = []
        if not todo and not gone:
            return 0
        with self._store.write() as conn:
            conn.executemany(
                "delete from item_vectors where item_id = ?", [(i,) for i in gone]
            )
            for item_id, vector in zip(todo, vectors if vectors is not None else []):
                conn.execute(
                    "insert or replace into item_vectors (item_id, digest, vector)"
                    " values (?, ?, ?)",
                    (item_id, texts[item_id][1], vector.tobytes()),
                )
        with self._lock:
            self._matrix = None
        return len(todo)

    def nearest(
        self, query: str, k: int = CANDIDATES, space: str | None = None
    ) -> list[tuple[str, float]]:
        """Links closest in meaning to `query`, best first; empty while the
        model is not loaded yet (loading starts in the background)."""
        if not self._embedder.loaded:
            self._load_in_background()
            return []
        ids, matrix = self._vectors()
        if matrix is None or not ids:
            return []
        try:
            [q] = _normalized(self._embedder.embed([query]))
        except Exception as error:  # noqa: BLE001
            log.warning("Meaning search could not embed the query: %s", error)
            return []
        scores = matrix @ q
        order = [int(i) for i in np.argsort(-scores) if scores[i] >= self._min_score]
        hits = [(ids[i], float(scores[i])) for i in order]
        if space is not None and hits:
            allowed = self._in_space([item_id for item_id, _ in hits], space)
            hits = [hit for hit in hits if hit[0] in allowed]
        return hits[:k]

    def search(
        self, q: str, limit: int = 100, space: str | None = None
    ) -> list[dict[str, Any]]:
        """Word matches and meaning matches merged by reciprocal rank fusion."""
        limit = min(max(limit, 1), MAX_LIMIT)
        words = self._store.list_items(q, max(limit, CANDIDATES), space)
        meaning = self.nearest(q, CANDIDATES, space)
        scores: dict[str, float] = {}
        items: dict[str, dict[str, Any]] = {}
        for rank, item in enumerate(words):
            scores[item["id"]] = scores.get(item["id"], 0.0) + 1 / (RRF_K + rank)
            items[item["id"]] = item
        for rank, (item_id, _) in enumerate(meaning):
            scores[item_id] = scores.get(item_id, 0.0) + 1 / (RRF_K + rank)
        found = []
        for item_id in sorted(scores, key=lambda i: -scores[i]):
            # A link deleted since the last refresh still has a vector: skip it.
            item = items.get(item_id) or self._store.get_item(item_id)
            if item is not None:
                found.append(item)
                if len(found) == limit:
                    break
        return found

    def _vectors(self) -> tuple[list[str], np.ndarray | None]:
        with self._lock:
            if self._matrix is None:
                with self._store.read() as conn:
                    rows = conn.execute(
                        "select item_id, vector from item_vectors"
                    ).fetchall()
                self._ids = [row[0] for row in rows]
                self._matrix = (
                    np.vstack([np.frombuffer(row[1], dtype=np.float32) for row in rows])
                    if rows
                    else None
                )
            return self._ids, self._matrix

    def _in_space(self, ids: list[str], space: str) -> set[str]:
        where, params = _in_space("items", space if space != INBOX else INBOX)
        marks = ",".join("?" * len(ids))
        with self._store.read() as conn:
            rows = conn.execute(
                f"select id from items where id in ({marks}) and {where}",
                (*ids, *params),
            ).fetchall()
        return {row[0] for row in rows}

    def _load_in_background(self) -> None:
        with self._lock:
            if self._loading is not None and self._loading.is_alive():
                return

            def load() -> None:
                try:
                    self._embedder.load()
                except Exception as error:  # noqa: BLE001
                    log.warning("Meaning search could not load its model: %s", error)

            self._loading = threading.Thread(
                target=load, name="kura-model", daemon=True
            )
            self._loading.start()


class VectorRefresher:
    """Keeps the vectors current from a background thread."""

    def __init__(
        self,
        index: VectorIndex,
        every: float = 30.0,
        after: list[Callable[[], object]] | None = None,
    ) -> None:
        self._index = index
        self._after = after or []
        self._every = every
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name="kura-vectors", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._index.warm()
                while self._index.refresh() and not self._stop.is_set():
                    pass
                for chore in self._after:
                    chore()
            except Exception:  # try again next round
                log.exception("Meaning search could not refresh its vectors")
            self._stop.wait(self._every)


def _normalized(vectors: np.ndarray) -> np.ndarray:
    vectors = np.asarray(vectors, dtype=np.float32)
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors / np.where(norms == 0, 1, norms)
