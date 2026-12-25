"""Fixtures: a throwaway SQLite store per test and a clock the test controls."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from kura_worker.store import Store


class FakeClock:
    def __init__(self) -> None:
        self.moment = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.moment

    def advance(self, **delta: float) -> None:
        self.moment += timedelta(**delta)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def store(tmp_path, clock) -> Iterator[Store]:
    store = Store(tmp_path / "kura.db", clock=clock)
    yield store
    store.close()


class _NoRefresher:
    """Stands in for the vector refresher, which would download the real model."""

    def __init__(self, index, every=30.0, after=None):
        pass

    def start(self):
        pass

    def close(self):
        pass


@pytest.fixture(autouse=True)
def _no_model_download(monkeypatch):
    monkeypatch.setattr("kura_worker.embeddings.VectorRefresher", _NoRefresher)
