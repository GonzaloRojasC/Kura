"""Meaning-based search on the PC (phase 8, S1)."""

import re

import numpy as np
import pytest

from kura_worker.embeddings import VectorIndex, item_text
from kura_worker.extract import Extraction
from kura_worker.queue import JobQueue
from kura_worker.server import create_app
from kura_worker.synthesis import Synthesis

# Words that mean the same thing share a dimension, like a real multilingual model.
CONCEPTS = {
    "aprendizaje": 0,
    "automático": 0,
    "machine": 0,
    "learning": 0,
    "ml": 0,
    "cocina": 1,
    "receta": 1,
    "arroz": 1,
    "cooking": 1,
    "python": 2,
    "pandas": 2,
    "empleo": 3,
    "trabajo": 3,
    "job": 3,
}


class FakeEmbedder:
    def __init__(self, *, loaded: bool = True, fail: bool = False) -> None:
        self.loaded = loaded
        self.fail = fail
        self.calls: list[list[str]] = []

    def load(self) -> None:
        if self.fail:
            raise OSError("no network to download the model")
        self.loaded = True

    def embed(self, texts: list[str]) -> np.ndarray:
        self.load()
        self.calls.append(list(texts))
        rows = []
        for text in texts:
            vector = np.full(8, 0.01, dtype=np.float32)
            for word in re.findall(r"\w+", text.lower()):
                if word in CONCEPTS:
                    vector[CONCEPTS[word]] += 1
            rows.append(vector)
        return np.array(rows)


def processed(store, url, title, summary="", tags=(), status="done"):
    item_id = store.capture(url, "web").item["id"]
    queue = JobQueue(store)
    job = queue.claim("w")
    queue.save_extraction(
        job.job_id,
        "w",
        Extraction(
            title=title,
            synthesis=Synthesis(
                summary=summary or title, tags=list(tags), content_type="other"
            ),
        ),
    )
    if status == "done":
        queue.complete(job.job_id, "w")
    return item_id


@pytest.fixture
def library(store):
    return {
        "ml": processed(
            store,
            "https://a.dev/1",
            "Aprendizaje automático desde cero",
            tags=["aprendizaje-automático"],
        ),
        "rice": processed(
            store, "https://a.dev/2", "Receta de arroz con pollo", tags=["cocina"]
        ),
        "py": processed(
            store, "https://a.dev/3", "Pandas para principiantes", tags=["python"]
        ),
    }


def test_refresh_embeds_each_processed_item_once(store, library):
    embedder = FakeEmbedder()
    index = VectorIndex(store, embedder)

    assert index.refresh() == 3
    assert index.refresh() == 0
    assert sum(len(batch) for batch in embedder.calls) == 3


def test_items_still_being_processed_wait(store):
    processed(store, "https://a.dev/wip", "Receta en proceso", status="processing")

    assert VectorIndex(store, FakeEmbedder()).refresh() == 0


def test_an_item_whose_text_changed_is_embedded_again(store, library):
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()
    with store.write() as conn:
        conn.execute(
            "update items set summary = 'Ahora habla de empleo' where id = ?",
            (library["rice"],),
        )

    assert index.refresh() == 1


def test_a_deleted_item_loses_its_vector(store, library):
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()

    store.delete_item(library["rice"])
    index.refresh()

    assert index.count() == 2


def test_the_text_leads_with_title_and_tags_as_words():
    text = item_text(
        {
            "title": "Pandas",
            "tags": ["series-temporales"],
            "summary": "Resumen.",
            "key_points": ["Uno."],
        }
    )

    assert text.startswith("Pandas\nseries temporales\nResumen.")
    assert "Uno." in text


def test_a_search_finds_links_by_meaning_without_shared_words(store, library):
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()

    found = [item["id"] for item in index.search("machine learning", limit=10)]

    assert found == [library["ml"]]


def test_word_matches_and_meaning_matches_are_merged(store, library):
    other = processed(
        store, "https://a.dev/4", "Machine learning en la cocina", tags=["cooking"]
    )
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()

    found = [item["id"] for item in index.search("machine learning", limit=10)]

    assert set(found) == {library["ml"], other}
    assert found[0] == other  # it matches both by words and by meaning


def test_meaning_matches_respect_the_space(store, library):
    space = store.create_space("Cocina")[0]["id"]
    store.set_item_spaces(library["rice"], [space])
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()

    assert index.search("machine learning", limit=10, space=space) == []
    assert [i["id"] for i in index.search("cooking", limit=10, space=space)] == [
        library["rice"]
    ]
    assert [i["id"] for i in index.search("cooking", limit=10, space="inbox")] == []


def test_without_the_model_search_falls_back_to_words(store, library):
    index = VectorIndex(store, FakeEmbedder(loaded=False, fail=True))

    assert index.search("machine learning", limit=10) == []
    assert [i["id"] for i in index.search("arroz", limit=10)] == [library["rice"]]


def test_a_model_that_cannot_load_does_not_break_refresh(store, library, caplog):
    assert VectorIndex(store, FakeEmbedder(loaded=False, fail=True)).refresh() == 0
    assert "could not" in caplog.text.lower()


def test_the_library_api_searches_by_meaning(store, library):
    from starlette.testclient import TestClient

    index = VectorIndex(store, FakeEmbedder())
    index.refresh()
    client = TestClient(
        create_app(store, vectors=index),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 5000),
    )

    response = client.get("/api/items", params={"q": "machine learning"})

    assert [i["id"] for i in response.json()["items"]] == [library["ml"]]


def test_listing_without_a_query_ignores_the_index(store, library):
    from starlette.testclient import TestClient

    embedder = FakeEmbedder()
    client = TestClient(
        create_app(store, vectors=VectorIndex(store, embedder)),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 5000),
    )

    assert len(client.get("/api/items").json()["items"]) == 3
    assert embedder.calls == []


def test_a_zero_or_negative_limit_is_clamped_like_word_search(store, library):
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()

    assert len(index.search("arroz", limit=0)) == len(store.list_items("arroz", 0))
    assert len(index.search("arroz", limit=-3)) == len(store.list_items("arroz", -3))


def test_a_link_deleted_before_the_next_refresh_does_not_take_a_slot(store, library):
    extra = processed(
        store, "https://a.dev/5", "Recetas de cocina rápidas", tags=["cocina"]
    )
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()
    top = index.search("cooking", limit=1)[0]["id"]

    store.delete_item(top)

    assert [i["id"] for i in index.search("cooking", limit=1)] == [
        ({library["rice"], extra} - {top}).pop()
    ]


def test_warming_loads_the_model_and_survives_a_failure(store, caplog):
    embedder = FakeEmbedder(loaded=False)
    VectorIndex(store, embedder).warm()
    assert embedder.loaded

    VectorIndex(store, FakeEmbedder(loaded=False, fail=True)).warm()
    assert "could not load" in caplog.text


from kura_worker import embeddings as _embeddings_module

REAL_REFRESHER = _embeddings_module.VectorRefresher


def test_one_refresher_round_warms_the_model_then_runs_the_chores(store, library):
    embedder = FakeEmbedder(loaded=False)
    index = VectorIndex(store, embedder)
    ran = []
    refresher = REAL_REFRESHER(
        index, every=60, after=[lambda: ran.append(index.count())]
    )

    refresher.start()
    for _ in range(200):
        if ran:
            break
        __import__("time").sleep(0.01)
    refresher.close()

    assert embedder.loaded
    assert ran and ran[0] == 3  # the chores see every link embedded
