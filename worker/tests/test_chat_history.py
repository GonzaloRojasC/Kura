"""Chats kept on the PC so they can be read again."""

import pytest

from kura_worker.chat import conversation_prompt

from .test_chat import FakeChat, chat_client

CHAT = "11111111-1111-4111-8111-111111111111"


def say(client, text, chat_id=CHAT, history=()):
    messages = [*history, {"role": "user", "content": text}]
    return client.post("/api/chat", json={"messages": messages, "chat_id": chat_id})


def test_each_turn_is_saved_under_its_chat(store):
    client = chat_client(store, FakeChat())

    first = say(client, "creá un espacio Datos")
    say(
        client,
        "gracias",
        history=[
            {"role": "user", "content": "creá un espacio Datos"},
            {"role": "assistant", "content": "Listo."},
        ],
    )

    assert first.json()["chat_id"] == CHAT
    listed = client.get("/api/chats").json()["chats"]
    assert [(c["id"], c["title"], c["messages"]) for c in listed] == [
        (CHAT, "creá un espacio Datos", 4)
    ]
    chat = client.get(f"/api/chats/{CHAT}").json()
    assert chat["chat"]["title"] == "creá un espacio Datos"
    assert [(m["role"], m["content"]) for m in chat["messages"]] == [
        ("user", "creá un espacio Datos"),
        ("assistant", "Listo."),
        ("user", "gracias"),
        ("assistant", "Listo."),
    ]
    assert chat["messages"][1]["actions"] == [
        {"type": "space_created", "space": "Datos"}
    ]
    assert chat["messages"][1]["sources"] == []


def test_newest_chat_first_and_long_titles_are_cut(store):
    client = chat_client(store, FakeChat())
    other = "22222222-2222-4222-8222-222222222222"

    say(client, "uno")
    say(client, "x" * 100, chat_id=other)

    listed = client.get("/api/chats").json()["chats"]
    assert [c["id"] for c in listed] == [other, CHAT]
    assert listed[0]["title"] == "x" * 60 + "…"


def test_a_chat_can_be_deleted(store):
    client = chat_client(store, FakeChat())
    say(client, "uno")

    assert client.delete(f"/api/chats/{CHAT}").status_code == 204
    assert client.get("/api/chats").json()["chats"] == []
    assert client.get(f"/api/chats/{CHAT}").status_code == 404
    assert client.delete(f"/api/chats/{CHAT}").status_code == 404


def test_without_a_chat_id_nothing_is_saved(store):
    client = chat_client(store, FakeChat())

    response = client.post(
        "/api/chat", json={"messages": [{"role": "user", "content": "hola"}]}
    )

    assert response.json()["chat_id"] is None
    assert client.get("/api/chats").json()["chats"] == []


@pytest.mark.parametrize("chat_id", ["nope", 5])
def test_a_bad_chat_id_is_refused(store, chat_id):
    client = chat_client(store, FakeChat())

    assert say(client, "hola", chat_id=chat_id).status_code == 400


def test_a_failed_reply_saves_nothing(store):
    client = chat_client(store, FakeChat(fail=True))

    say(client, "hola")

    assert client.get("/api/chats").json()["chats"] == []


def test_other_devices_cannot_read_chats(store):
    client = chat_client(store, FakeChat(), host="100.64.0.9")

    assert client.get("/api/chats").status_code in (401, 403)
    assert client.get(f"/api/chats/{CHAT}").status_code in (401, 403)
    assert client.delete(f"/api/chats/{CHAT}").status_code in (401, 403)


def test_the_person_local_time_reaches_the_model(store):
    chat = FakeChat()
    client = chat_client(store, chat)

    client.post(
        "/api/chat",
        json={"messages": [{"role": "user", "content": "hola"}], "tz_offset": 300},
    )

    assert chat.tz_offset == 300
    prompt = conversation_prompt(
        [{"role": "user", "content": "hola"}], today="2026-12-25", tz_offset=300
    )
    assert "Today is 2026-12-25" in prompt
    assert "UTC-05:00" in prompt
