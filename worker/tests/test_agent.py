"""The layered-search agent (phase 8, S3)."""

import pytest
from starlette.testclient import TestClient

from kura_worker.agent import AgentReply, LibraryAgent
from kura_worker.embeddings import VectorIndex
from kura_worker.server import create_app
from kura_worker.synthesis import ProviderFailedError

from .test_embeddings import FakeEmbedder, processed


class FakeModel:
    def __init__(self, *replies, name="free", fail=False):
        self.replies = list(replies)
        self.prompts: list[str] = []
        self.name = name
        self.fail = fail

    def answer(self, system, prompt):
        self.prompts.append(prompt)
        if self.fail:
            raise ProviderFailedError("down")
        reply = self.replies.pop(0)
        return reply.model_copy(
            update={"provider": self.name, "input_tokens": 100, "output_tokens": 20}
        )


@pytest.fixture
def library(store):
    ids = {
        "ml": processed(
            store,
            "https://a.dev/ml",
            "Aprendizaje automático desde cero",
            summary="Curso de machine learning con Python.",
            tags=["aprendizaje-automático", "python"],
        ),
        "rice": processed(
            store,
            "https://a.dev/rice",
            "Receta de arroz",
            summary="Cómo cocinar arroz.",
            tags=["cocina"],
        ),
    }
    with store.write() as conn:
        conn.execute(
            "update items set content_md = ? where id = ?",
            ("El curso usa scikit-learn y pandas en 12 clases.", ids["ml"]),
        )
    return ids


def agent(store, *models):
    index = VectorIndex(store, FakeEmbedder())
    index.refresh()
    return LibraryAgent(store, index, list(models))


def test_with_nothing_relevant_no_model_is_asked(store, library):
    model = FakeModel()

    answer = agent(store, model).ask("¿qué guardé sobre empleo?")

    assert model.prompts == []
    assert answer.sources == []
    assert answer.input_tokens == 0
    assert "No encontré" in answer.text


def test_the_first_layer_sends_summaries_not_full_text(store, library):
    model = FakeModel(AgentReply(answer="Tenés un curso de ML [1].", cited=[1]))

    answer = agent(store, model).ask("machine learning")

    [prompt] = model.prompts
    assert "Curso de machine learning con Python." in prompt
    assert "scikit-learn" not in prompt
    assert answer.text == "Tenés un curso de ML [1]."
    assert [s["id"] for s in answer.sources] == [library["ml"]]
    assert answer.sources[0]["url"] == "https://a.dev/ml"


def test_full_text_is_sent_only_when_the_model_asks_for_it(store, library):
    model = FakeModel(
        AgentReply(answer="", need_full_text=[1]),
        AgentReply(answer="Usa scikit-learn y pandas [1].", cited=[1]),
    )

    answer = agent(store, model).ask("machine learning")

    assert len(model.prompts) == 2
    assert "scikit-learn" in model.prompts[1]
    assert answer.text == "Usa scikit-learn y pandas [1]."
    assert (answer.input_tokens, answer.output_tokens) == (200, 40)
    assert answer.full_text == [library["ml"]]
    assert store.token_usage()["agent"] == {
        "calls": 2,
        "input_tokens": 200,
        "output_tokens": 40,
    }


def test_unknown_numbers_are_ignored(store, library):
    model = FakeModel(AgentReply(answer="Algo [7].", cited=[7, 1], need_full_text=[]))

    answer = agent(store, model).ask("machine learning")

    assert [s["id"] for s in answer.sources] == [library["ml"]]


def test_a_request_for_full_text_of_unknown_links_answers_with_what_it_has(
    store, library
):
    model = FakeModel(
        AgentReply(answer="Con los resúmenes alcanza.", need_full_text=[9])
    )

    answer = agent(store, model).ask("machine learning")

    assert len(model.prompts) == 1
    assert answer.text == "Con los resúmenes alcanza."


def test_tags_and_space_narrow_the_search(store, library):
    space = store.create_space("Cocina")[0]["id"]
    store.set_item_spaces(library["rice"], [space])
    model = FakeModel(
        AgentReply(answer="Arroz [1].", cited=[1]),
        AgentReply(answer="Arroz [1].", cited=[1]),
    )
    lib = agent(store, model)

    assert lib.ask("cocina", space=space).sources[0]["id"] == library["rice"]
    assert lib.ask("machine learning", tags=["cocina"]).sources == []


def test_page_text_is_fenced_as_data(store, library):
    model = FakeModel(AgentReply(answer="Ok.", cited=[]))

    agent(store, model).ask("machine learning")

    prompt = model.prompts[0]
    assert (
        prompt.index("<library>")
        < prompt.index("Curso de machine")
        < prompt.index("</library>")
    )


def test_a_failing_model_falls_back_to_the_next(store, library):
    second = FakeModel(AgentReply(answer="Respuesta [1].", cited=[1]), name="claude")

    answer = agent(store, FakeModel(fail=True), second).ask("machine learning")

    assert answer.provider == "claude"


def client(store, lib):
    return TestClient(
        create_app(store, agent=lib),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 5000),
    )


def test_the_desktop_asks_through_the_api(store, library):
    lib = agent(store, FakeModel(AgentReply(answer="Tenés un curso [1].", cited=[1])))

    response = client(store, lib).post(
        "/api/ask", json={"question": "machine learning"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == "Tenés un curso [1]."
    assert body["sources"][0]["id"] == library["ml"]
    assert body["tokens"] == {"input": 100, "output": 20}


def test_an_empty_or_huge_question_is_refused(store, library):
    api = client(store, agent(store, FakeModel()))

    assert api.post("/api/ask", json={"question": "  "}).status_code == 400
    assert api.post("/api/ask", json={"question": "x" * 501}).status_code == 400
    assert (
        api.post("/api/ask", json={"question": "ok", "tags": "cocina"}).status_code
        == 400
    )


def test_when_every_model_fails_the_api_says_so(store, library):
    api = client(store, agent(store, FakeModel(fail=True)))

    response = api.post("/api/ask", json={"question": "machine learning"})

    assert response.status_code == 502
    assert response.json() == {"error": "agent_unavailable"}


def test_other_devices_cannot_ask(store, library):
    remote = TestClient(
        create_app(store, agent=agent(store, FakeModel())),
        client=("192.168.1.35", 5000),
    )

    assert remote.post("/api/ask", json={"question": "hola"}).status_code in (401, 403)
