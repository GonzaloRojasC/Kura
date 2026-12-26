"""Spaces inside spaces (odd/tasks/spaces-folders-chat-bar.md, S1)."""

import sqlite3

import pytest
from starlette.testclient import TestClient

from kura_worker.server import create_app
from kura_worker.store import Store

from .test_spaces import (
    SPACE_A,
    SPACE_B,
    UNKNOWN,
    make_item,
    make_space,
    push,
    spaces_of,
    sync,
)


@pytest.fixture
def pc(store):
    return TestClient(
        create_app(store), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
    )


SPACE_C = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"


def by_id(pc):
    return {s["id"]: s for s in spaces_of(pc)["spaces"]}


def test_a_space_can_be_created_inside_another(pc):
    parent = make_space(pc, "Cocina", SPACE_A)
    response = pc.post(
        "/api/spaces", json={"name": "Postres", "id": SPACE_B, "parent_id": SPACE_A}
    )

    assert response.status_code == 201
    assert response.json()["space"]["parent_id"] == SPACE_A
    assert parent["parent_id"] is None
    assert by_id(pc)[SPACE_B]["parent_id"] == SPACE_A


def test_an_unknown_parent_makes_a_top_level_space(pc):
    response = pc.post("/api/spaces", json={"name": "Sola", "parent_id": UNKNOWN})

    assert response.json()["space"]["parent_id"] is None


def test_a_bad_parent_id_is_refused(pc):
    assert (
        pc.post("/api/spaces", json={"name": "X", "parent_id": "nope"}).status_code
        == 400
    )


def test_a_space_can_be_moved_and_back_to_the_top(pc):
    make_space(pc, "Cocina", SPACE_A)
    make_space(pc, "Postres", SPACE_B)

    moved = pc.patch(f"/api/spaces/{SPACE_B}", json={"parent_id": SPACE_A})
    assert moved.status_code == 200
    assert moved.json()["space"]["parent_id"] == SPACE_A

    top = pc.patch(f"/api/spaces/{SPACE_B}", json={"parent_id": None})
    assert top.json()["space"]["parent_id"] is None
    # A rename alone keeps the parent.
    pc.patch(f"/api/spaces/{SPACE_B}", json={"parent_id": SPACE_A})
    renamed = pc.patch(f"/api/spaces/{SPACE_B}", json={"name": "Dulces"})
    assert renamed.json()["space"] == renamed.json()["space"] | {
        "name": "Dulces",
        "parent_id": SPACE_A,
    }


def test_a_space_cannot_go_inside_itself_or_its_children(pc):
    make_space(pc, "A", SPACE_A)
    pc.post("/api/spaces", json={"name": "B", "id": SPACE_B, "parent_id": SPACE_A})
    pc.post("/api/spaces", json={"name": "C", "id": SPACE_C, "parent_id": SPACE_B})

    assert (
        pc.patch(f"/api/spaces/{SPACE_A}", json={"parent_id": SPACE_A}).status_code
        == 409
    )
    assert (
        pc.patch(f"/api/spaces/{SPACE_A}", json={"parent_id": SPACE_C}).status_code
        == 409
    )
    assert by_id(pc)[SPACE_A]["parent_id"] is None


def test_moving_into_a_missing_space_is_refused(pc):
    make_space(pc, "A", SPACE_A)

    assert (
        pc.patch(f"/api/spaces/{SPACE_A}", json={"parent_id": UNKNOWN}).status_code
        == 404
    )


def test_deleting_a_space_moves_its_children_up_and_keeps_links(pc):
    make_space(pc, "A", SPACE_A)
    pc.post("/api/spaces", json={"name": "B", "id": SPACE_B, "parent_id": SPACE_A})
    pc.post("/api/spaces", json={"name": "C", "id": SPACE_C, "parent_id": SPACE_B})
    item = make_item(pc)
    pc.put(f"/api/items/{item['id']}/spaces", json={"space_ids": [SPACE_C]})
    before = sync(pc)["rev"]

    assert pc.delete(f"/api/spaces/{SPACE_B}").status_code == 204

    assert by_id(pc)[SPACE_C]["parent_id"] == SPACE_A
    assert pc.get(f"/api/items/{item['id']}").json()["item"]["space_ids"] == [SPACE_C]
    # The moved child reaches the phone with the next pull.
    assert [s["id"] for s in sync(pc, before)["spaces"]] == [SPACE_C]


def test_the_phone_creates_and_moves_subspaces_in_one_push(pc):
    result = push(
        pc,
        space_creates=[
            {"id": SPACE_A, "name": "A"},
            {"id": SPACE_B, "name": "B", "parent_id": SPACE_A},
            {"id": SPACE_C, "name": "C"},
        ],
        space_moves=[
            {"id": SPACE_C, "parent_id": SPACE_B},
            {"id": SPACE_A, "parent_id": SPACE_C},  # a cycle: refused
            {"id": UNKNOWN, "parent_id": None},
        ],
    )

    spaces = by_id(pc)
    assert spaces[SPACE_B]["parent_id"] == SPACE_A
    assert spaces[SPACE_C]["parent_id"] == SPACE_B
    assert spaces[SPACE_A]["parent_id"] is None
    assert [r["ok"] for r in result["results"]["space_moves"]] == [True, False, False]
    assert [r.get("error") for r in result["results"]["space_moves"]][1:] == [
        "cycle",
        "not_found",
    ]


def test_an_older_library_gets_the_parent_column(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute(
        "create table spaces (id text primary key, name text not null,"
        " created_at text not null, updated_at text not null, rev integer not null)"
    )
    conn.execute("insert into spaces values ('s1', 'Vieja', 'x', 'x', 1)")
    conn.commit()
    conn.close()

    store = Store(path)

    assert store.list_spaces()["spaces"][0]["parent_id"] is None
    store.close()
