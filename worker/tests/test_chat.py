import asyncio
import json

import pytest

from kura_worker.chat import ChatAgent, build_tools, conversation_prompt
from kura_worker.library_tools import LibraryTools
from kura_worker.synthesis import ProviderFailedError

from .test_embeddings import processed
from .test_synthesis import FakeQuery, result


def call(tools, name, args):
    [found] = [t for t in tools if t.name == name]
    return asyncio.run(found.handler(args))


def test_the_tools_act_on_the_library(store):
    link = processed(store, "https://a.dev/pandas", "Pandas para principiantes")
    lib = LibraryTools(store, None)
    tools = build_tools(lib)

    created = json.loads(
        call(tools, "create_space", {"name": "Datos"})["content"][0]["text"]
    )
    found = json.loads(
        call(tools, "search_library", {"query": "pandas"})["content"][0]["text"]
    )
    call(tools, "add_to_space", {"link_ids": [found[0]["id"]], "space": "Datos"})

    assert store.get_item(link)["space_ids"] == [created["id"]]
    assert [a["type"] for a in lib.actions] == ["space_created", "links_added"]
    assert {t.name for t in tools} == {
        "search_library",
        "get_link",
        "list_spaces",
        "create_space",
        "rename_space",
        "move_space",
        "add_to_space",
        "remove_from_space",
    }


def test_a_bad_tool_call_answers_with_an_error(store):
    tools = build_tools(LibraryTools(store, None))

    answer = call(tools, "add_to_space", {"link_ids": ["nope"], "space": "Nada"})

    assert answer["is_error"] is True
    assert "list_spaces" in answer["content"][0]["text"]


def test_the_prompt_keeps_the_last_messages():
    messages = [{"role": "user", "content": f"m{n}"} for n in range(20)]
    messages.append({"role": "assistant", "content": "listo"})

    prompt = conversation_prompt(messages)

    assert "m8" not in prompt and "m9" in prompt
    assert "Assistant: listo" in prompt


def test_the_agent_uses_only_kura_tools_and_logs_tokens(store):
    query = FakeQuery(
        result(
            result="Creé el espacio.", usage={"input_tokens": 100, "output_tokens": 20}
        )
    )

    reply = ChatAgent(store, None, query=query).reply(
        [{"role": "user", "content": "hola"}]
    )

    assert reply.text == "Creé el espacio."
    assert (reply.input_tokens, reply.output_tokens) == (100, 20)
    options = query.calls[0]["options"]
    assert options.tools == []
    assert all(t.startswith("mcp__kura__") for t in options.allowed_tools)
    assert list(options.mcp_servers) == ["kura"]
    assert "Person: hola" in query.calls[0]["prompt"]
    assert store.token_log(1)[0]["kind"] == "chat"


def test_a_failed_run_raises(store):
    query = FakeQuery(result(is_error=True))

    with pytest.raises(ProviderFailedError):
        ChatAgent(store, None, query=query).reply([{"role": "user", "content": "hola"}])


class FakeChat:
    def __init__(self, fail=False):
        self.fail = fail
        self.messages = None

    def reply(self, messages, tz_offset=None):
        from kura_worker.chat import ChatReply

        self.messages = messages
        self.tz_offset = tz_offset
        if self.fail:
            raise RuntimeError("down")
        return ChatReply(
            text="Listo.",
            actions=[{"type": "space_created", "space": "Datos"}],
            provider="claude:haiku",
            input_tokens=10,
            output_tokens=2,
        )


def chat_client(store, chat, host="127.0.0.1"):
    from starlette.testclient import TestClient

    from kura_worker.server import create_app

    return TestClient(
        create_app(store, chat=chat),
        base_url="http://127.0.0.1:8765",
        client=(host, 5000),
    )


def test_the_chat_endpoint_replies_with_the_actions(store):
    chat = FakeChat()
    messages = [{"role": "user", "content": "creá un espacio Datos"}]

    response = chat_client(store, chat).post("/api/chat", json={"messages": messages})

    assert response.status_code == 200
    assert response.json() == {
        "reply": "Listo.",
        "actions": [{"type": "space_created", "space": "Datos"}],
        "provider": "claude:haiku",
        "tokens": {"input": 10, "output": 2},
        "incomplete": False,
        "sources": [],
        "chat_id": None,
    }
    assert chat.messages == messages


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"messages": []},
        {"messages": [{"role": "assistant", "content": "hola"}]},
        {"messages": [{"role": "user", "content": "  "}]},
        {"messages": [{"role": "user", "content": "x" * 2001}]},
        {"messages": [{"role": "system", "content": "hola"}]},
        {"messages": [{"role": "assistant", "content": ""}]},
        {"messages": [{"role": "user", "content": "hola"}] * 41},
    ],
)
def test_bad_conversations_are_refused(store, body):
    assert (
        chat_client(store, FakeChat()).post("/api/chat", json=body).status_code == 400
    )


def test_chat_failures_and_missing_agent(store):
    ok = {"messages": [{"role": "user", "content": "hola"}]}

    assert (
        chat_client(store, FakeChat(fail=True)).post("/api/chat", json=ok).status_code
        == 502
    )
    assert chat_client(store, None).post("/api/chat", json=ok).status_code == 503


def test_other_devices_cannot_chat(store):
    ok = {"messages": [{"role": "user", "content": "hola"}]}

    assert chat_client(store, FakeChat(), "192.168.1.35").post(
        "/api/chat", json=ok
    ).status_code in (401, 403)


def test_long_or_empty_assistant_turns_do_not_break_the_conversation(store):
    chat = FakeChat()
    messages = [
        {"role": "user", "content": "listá todo"},
        {"role": "assistant", "content": "x" * 9000},
        {"role": "assistant", "content": ""},
        {"role": "user", "content": "gracias"},
    ]

    response = chat_client(store, chat).post("/api/chat", json={"messages": messages})

    assert response.status_code == 200
    assert [m["role"] for m in chat.messages] == ["user", "assistant", "user"]
    assert len(chat.messages[1]["content"]) <= 4000


def test_a_failed_run_after_changes_still_reports_them(store):
    from kura_worker.library_tools import LibraryTools

    class Changed(ChatAgent):
        def _library(self):
            lib = LibraryTools(store, None)
            lib.create_space("Datos")  # a tool call that ran before the failure
            return lib

    query = FakeQuery(
        result(is_error=True, usage={"input_tokens": 50, "output_tokens": 5})
    )

    reply = Changed(store, None, query=query).reply(
        [{"role": "user", "content": "creá Datos"}]
    )

    assert reply.incomplete is True
    assert reply.actions == [{"type": "space_created", "space": "Datos"}]
    assert store.token_log(1)[0]["kind"] == "chat"


def test_the_reply_lists_the_links_it_used_as_sources(store):
    used = processed(store, "https://a.dev/pandas", "Pandas para principiantes")
    other = processed(store, "https://b.dev/numpy", "NumPy en 10 minutos")

    class Seen(ChatAgent):
        def _library(self):
            lib = LibraryTools(store, None)
            lib.search("pandas")  # what the model looked at
            lib.get_link(other)
            return lib

    text = f"Tenés Pandas para principiantes.\nSOURCES: {used}, not-a-real-id, {used}"
    query = FakeQuery(result(result=text))

    reply = Seen(store, None, query=query).reply(
        [{"role": "user", "content": "¿qué tengo de pandas?"}]
    )

    assert reply.text == "Tenés Pandas para principiantes."
    assert reply.sources == [
        {
            "id": used,
            "title": "Pandas para principiantes",
            "url": "https://a.dev/pandas",
            "source": "article",
        }
    ]


def test_a_reply_without_a_sources_line_has_none(store):
    query = FakeQuery(result(result="Hola."))

    reply = ChatAgent(store, None, query=query).reply(
        [{"role": "user", "content": "hola"}]
    )

    assert reply.text == "Hola."
    assert reply.sources == []


def test_without_a_sources_line_the_titles_it_names_are_the_sources(store):
    first = processed(store, "https://a.dev/pandas", "Pandas para principiantes")
    second = processed(store, "https://b.dev/numpy", "NumPy en 10 minutos")
    processed(store, "https://c.dev/polars", "Polars a fondo")

    class Seen(ChatAgent):
        def _library(self):
            lib = LibraryTools(store, None)
            lib.search("")  # saw all three
            return lib

    text = '1. "NumPy en 10 minutos"\n2. "pandas para principiantes" (en Datos)'
    query = FakeQuery(result(result=text))

    reply = Seen(store, None, query=query).reply(
        [{"role": "user", "content": "¿qué guardé?"}]
    )

    assert [s["id"] for s in reply.sources] == [second, first]


@pytest.mark.parametrize(
    "text",
    [
        "Resources: Linux, Git",
        "Revisá estas fuentes: my sources: the blog",
        "sources: x",
    ],
)
def test_only_an_uppercase_sources_line_of_its_own_is_cut(text):
    from kura_worker.chat import split_sources

    assert split_sources(text) == (text, [])
    assert split_sources("Listo.\nSOURCES: a, b") == ("Listo.", ["a", "b"])


def test_the_model_sees_when_links_were_saved_and_what_day_it_is(store):
    link = processed(store, "https://a.dev/pandas", "Pandas para principiantes")
    lib = LibraryTools(store, None)

    found = lib.search("")
    read = lib.get_link(link)

    saved = store.get_item(link)["created_at"]
    assert found[0]["saved_at"] == saved
    assert read["saved_at"] == saved
    prompt = conversation_prompt(
        [{"role": "user", "content": "hola"}], today="2026-12-26"
    )
    assert "Today is 2026-12-26." in prompt
