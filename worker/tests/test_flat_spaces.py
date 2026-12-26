"""Spaces are one level: libraries from the subspaces trial open flat."""

import sqlite3

from kura_worker.library_tools import LibraryTools
from kura_worker.store import Store


def test_a_library_with_nested_spaces_opens_with_every_space_at_the_top(
    tmp_path, clock
):
    path = tmp_path / "kura.db"
    store = Store(path, clock=clock)
    cocina, _ = store.create_space("Cocina")
    postres, _ = store.create_space("Postres")
    store.close()
    conn = sqlite3.connect(path)
    conn.execute("alter table spaces add column parent_id text")
    conn.execute(
        "update spaces set parent_id = ? where id = ?", (cocina["id"], postres["id"])
    )
    conn.commit()
    conn.close()

    store = Store(path, clock=clock)

    spaces = store.list_spaces()["spaces"]
    assert {s["name"] for s in spaces} == {"Cocina", "Postres"}
    assert all("parent_id" not in s for s in spaces)
    store.delete_space(cocina["id"])
    assert [s["name"] for s in store.list_spaces()["spaces"]] == ["Postres"]
    store.close()


def test_the_chat_creates_spaces_at_the_top(store):
    lib = LibraryTools(store, None)

    made = lib.create_space("Cocina")

    assert made == {"id": made["id"], "name": "Cocina"}
    assert lib.list_spaces()["spaces"] == [
        {"id": made["id"], "name": "Cocina", "links": 0}
    ]
