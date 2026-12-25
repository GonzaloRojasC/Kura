"""Spaces and the Inbox through the HTTP API (odd/tasks/phase-5-organization.md)."""

import json
import sqlite3

import pytest
from starlette.testclient import TestClient

from kura_worker.server import create_app
from kura_worker.store import Store

ARTICLE = "https://example.com/post"
OTHER = "https://example.com/other"
UUID_A = "11111111-1111-4111-8111-111111111111"
UUID_B = "22222222-2222-4222-8222-222222222222"
SPACE_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
SPACE_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
UNKNOWN = "cccccccc-cccc-4ccc-8ccc-cccccccccccc"


@pytest.fixture
def pc(store):
    return TestClient(
        create_app(store),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
    )


def make_space(pc, name="Recipes", space_id=None):
    body = {"name": name} | ({"id": space_id} if space_id else {})
    return pc.post("/api/spaces", json=body).json()["space"]


def make_item(pc, url=ARTICLE, **extra):
    return pc.post("/api/items", json={"url": url} | extra).json()["item"]


def get_item(pc, item_id):
    return pc.get(f"/api/items/{item_id}").json()["item"]


def spaces_of(pc):
    return pc.get("/api/spaces").json()


def listed(pc, **params):
    return [i["url"] for i in pc.get("/api/items", params=params).json()["items"]]


def sync(pc, since=0):
    return pc.get("/api/sync", params={"since": since}).json()


def push(pc, **body):
    response = pc.post("/api/sync", json=body)
    assert response.status_code == 200
    return response.json()


def capture(url=ARTICLE, item_id=UUID_A, **extra):
    return {"id": item_id, "url": url, "captured_from": "android"} | extra


def member(op="add", item_id=UUID_A, space_id=SPACE_A):
    return {"item_id": item_id, "space_id": space_id, "op": op}


# -- spaces -----------------------------------------------------------------


def test_creating_a_space_trims_the_name_and_takes_a_rev(pc, store):
    response = pc.post("/api/spaces", json={"name": "  Recipes  "})

    assert response.status_code == 201
    space = response.json()["space"]
    assert space["name"] == "Recipes"
    assert space["rev"] == store.rev == 1
    assert space["created_at"] == space["updated_at"] == "2026-01-01T12:00:00.000000Z"
    assert spaces_of(pc) == {
        "spaces": [space | {"item_count": 0}],
        "inbox_count": 0,
        "all_count": 0,
    }


def test_creating_the_same_id_again_returns_the_existing_space(pc, store):
    first = make_space(pc, "Recipes", SPACE_A)

    again = pc.post("/api/spaces", json={"id": SPACE_A.upper(), "name": "Other"})

    assert again.status_code == 200
    assert again.json()["space"] == first
    assert store.rev == 1


def test_names_need_not_be_unique_and_are_ordered_ignoring_case(pc):
    for name in ("beta", "Alpha", "beta"):
        make_space(pc, name)

    assert [s["name"] for s in spaces_of(pc)["spaces"]] == ["Alpha", "beta", "beta"]


@pytest.mark.parametrize(
    "body",
    [
        b"{}",
        b"nonsense",
        b'{"name": "   "}',
        b'{"name": 5}',
        b'{"name": "\\ud800"}',
        b'{"name": "' + b"x" * 61 + b'"}',
    ],
)
def test_a_bad_name_is_refused(pc, store, body):
    response = pc.post("/api/spaces", content=body)

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_name"}
    assert store.rev == 0


def test_a_name_of_sixty_characters_is_accepted(pc):
    assert make_space(pc, " " + "x" * 60 + " ")["name"] == "x" * 60


@pytest.mark.parametrize("space_id", ["nope", 5, ""])
def test_a_bad_space_id_is_refused(pc, store, space_id):
    response = pc.post("/api/spaces", json={"id": space_id, "name": "A"})

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_id"}
    assert store.rev == 0


def test_renaming_a_space_takes_a_rev_only_when_the_name_changes(pc, store, clock):
    make_space(pc, "Recipes", SPACE_A)
    clock.advance(minutes=1)

    renamed = pc.patch(f"/api/spaces/{SPACE_A}", json={"name": " Food "})

    assert renamed.status_code == 200
    space = renamed.json()["space"]
    assert (space["name"], space["rev"]) == ("Food", 2)
    assert space["updated_at"] == "2026-01-01T12:01:00.000000Z"
    assert pc.patch(f"/api/spaces/{SPACE_A}", json={"name": "Food"}).status_code == 200
    assert store.rev == 2


def test_renaming_checks_the_name_and_the_space(pc, store):
    make_space(pc, "Recipes", SPACE_A)

    bad = pc.patch(f"/api/spaces/{SPACE_A}", json={"name": ""})
    missing = pc.patch(f"/api/spaces/{UNKNOWN}", json={"name": "Food"})

    assert (bad.status_code, bad.json()) == (400, {"error": "invalid_name"})
    assert (missing.status_code, missing.json()) == (404, {"error": "not_found"})
    assert store.rev == 1


def test_deleting_a_space_keeps_the_items_and_leaves_a_tombstone(pc, store):
    make_space(pc, "Recipes", SPACE_A)
    make_space(pc, "Other", SPACE_B)
    both = make_item(pc, space_ids=[SPACE_A, SPACE_B])
    only = make_item(pc, OTHER, space_ids=[SPACE_A])
    before = store.rev

    response = pc.delete(f"/api/spaces/{SPACE_A}")

    assert response.status_code == 204
    assert get_item(pc, both["id"])["space_ids"] == [SPACE_B]
    assert get_item(pc, only["id"])["space_ids"] == []
    assert get_item(pc, both["id"])["rev"] > before
    assert get_item(pc, only["id"])["rev"] > before
    assert listed(pc, space="inbox") == [OTHER]
    delta = sync(pc, before)
    assert delta["deleted_spaces"] == [SPACE_A]
    assert delta["spaces"] == []
    assert delta["deleted"] == []
    assert len(delta["items"]) == 2


def test_a_deleted_id_cannot_be_used_again(pc, store):
    make_space(pc, "Recipes", SPACE_A)
    pc.delete(f"/api/spaces/{SPACE_A}")
    before = store.rev

    again = pc.post("/api/spaces", json={"id": SPACE_A, "name": "Back"})
    repeat = pc.delete(f"/api/spaces/{SPACE_A}")
    rename = pc.patch(f"/api/spaces/{SPACE_A}", json={"name": "Back"})

    assert (again.status_code, again.json()) == (409, {"error": "space_deleted"})
    assert (repeat.status_code, repeat.json()) == (404, {"error": "not_found"})
    assert rename.status_code == 404
    assert store.rev == before


def test_a_browser_may_preflight_the_new_methods(pc):
    response = pc.options(
        "/api/spaces",
        headers={
            "Origin": "tauri://localhost",
            "Access-Control-Request-Method": "PATCH",
        },
    )

    assert response.status_code == 200
    allowed = response.headers["access-control-allow-methods"]
    assert "PATCH" in allowed and "PUT" in allowed


def test_another_computer_needs_a_token_for_spaces(store):
    remote = TestClient(create_app(store), client=("100.64.0.7", 50000))

    assert remote.get("/api/spaces").status_code == 401
    assert remote.post("/api/spaces", json={"name": "A"}).status_code == 401
    assert store.rev == 0


# -- memberships and filters ------------------------------------------------


def test_putting_spaces_replaces_the_set_and_drops_unknown_ids(pc, store):
    make_space(pc, "A", SPACE_A)
    make_space(pc, "B", SPACE_B)
    item = make_item(pc)
    assert item["space_ids"] == []
    url = f"/api/items/{item['id']}/spaces"

    first = pc.put(url, json={"space_ids": [SPACE_B, UNKNOWN, SPACE_B]})
    second = pc.put(url, json={"space_ids": [SPACE_B, SPACE_A]})

    assert first.status_code == 200
    assert first.json()["item"]["space_ids"] == [SPACE_B]
    assert first.json()["item"]["rev"] > item["rev"]
    assert second.json()["item"]["space_ids"] == [SPACE_B, SPACE_A]
    rev = store.rev
    assert pc.put(url, json={"space_ids": [SPACE_A, SPACE_B]}).status_code == 200
    assert store.rev == rev
    assert pc.put(url, json={"space_ids": []}).json()["item"]["space_ids"] == []
    assert store.rev == rev + 1


@pytest.mark.parametrize("space_ids", [None, "x", ["nope"], [5]])
def test_putting_bad_space_ids_is_refused(pc, store, space_ids):
    item = make_item(pc)

    response = pc.put(f"/api/items/{item['id']}/spaces", json={"space_ids": space_ids})

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_space_ids"}
    assert store.rev == item["rev"]


def test_putting_spaces_on_an_unknown_item(pc):
    response = pc.put(f"/api/items/{UUID_B}/spaces", json={"space_ids": []})

    assert (response.status_code, response.json()) == (404, {"error": "not_found"})


def test_all_inbox_and_space_filters_with_counts(pc):
    make_space(pc, "A", SPACE_A)
    make_item(pc, ARTICLE, space_ids=[SPACE_A, UNKNOWN])
    make_item(pc, OTHER)

    assert sorted(listed(pc)) == [OTHER, ARTICLE]
    assert listed(pc, space="inbox") == [OTHER]
    assert listed(pc, space=SPACE_A) == [ARTICLE]
    assert listed(pc, space=UNKNOWN) == []
    counts = spaces_of(pc)
    assert (counts["inbox_count"], counts["all_count"]) == (1, 2)
    assert [s["item_count"] for s in counts["spaces"]] == [1]


def test_the_space_filter_works_with_search_and_limit(pc):
    make_space(pc, "A", SPACE_A)
    make_item(pc, ARTICLE, title="pasta one", space_ids=[SPACE_A])
    make_item(pc, OTHER, title="pasta two")

    assert listed(pc, space=SPACE_A, q="pasta") == [ARTICLE]
    assert listed(pc, space="inbox", q="pasta", limit=1) == [OTHER]
    assert len(listed(pc, q="pasta")) == 2
    bad = pc.get("/api/items", params={"space": "nope"})
    assert (bad.status_code, bad.json()) == (400, {"error": "invalid_space"})


def test_capturing_a_saved_link_with_a_space_adds_it(pc, store):
    make_space(pc, "A", SPACE_A)
    item = make_item(pc)

    again = pc.post("/api/items", json={"url": ARTICLE, "space_ids": [SPACE_A]})

    assert again.json()["duplicate"] is True
    assert again.json()["item"]["space_ids"] == [SPACE_A]
    assert again.json()["item"]["rev"] > item["rev"]


def test_a_capture_with_bad_space_ids_saves_nothing(pc, store):
    response = pc.post("/api/items", json={"url": ARTICLE, "space_ids": "x"})

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_space_ids"}
    assert store.rev == 0


def test_deleting_an_item_removes_its_memberships(pc, store):
    make_space(pc, "A", SPACE_A)
    item = make_item(pc, space_ids=[SPACE_A])

    assert pc.delete(f"/api/items/{item['id']}").status_code == 204

    assert spaces_of(pc)["spaces"][0]["item_count"] == 0
    with store.read() as conn:
        assert conn.execute("select count(*) from item_spaces").fetchone()[0] == 0


# -- sync -------------------------------------------------------------------


def test_sync_pull_carries_spaces_and_memberships(pc, store):
    space = make_space(pc, "A", SPACE_A)
    make_item(pc, space_ids=[SPACE_A])

    full = sync(pc)
    nothing = sync(pc, full["rev"])

    assert full["spaces"] == [{k: v for k, v in space.items() if k != "item_count"}]
    assert full["deleted_spaces"] == []
    assert full["items"][0]["space_ids"] == [SPACE_A]
    assert (nothing["spaces"], nothing["deleted_spaces"]) == ([], [])


def test_one_push_creates_a_space_and_files_captures_into_it(pc, store):
    body = {
        "space_creates": [{"id": SPACE_A, "name": " A "}],
        "space_renames": [{"id": SPACE_A, "name": "Food"}],
        "captures": [
            capture(space_ids=[SPACE_A, UNKNOWN]),
            capture(OTHER, UUID_B),
        ],
        "memberships": [member(item_id=UUID_B)],
    }

    result = push(pc, **body)

    assert result["results"]["space_creates"] == [{"id": SPACE_A, "ok": True}]
    assert result["results"]["space_renames"] == [{"id": SPACE_A, "ok": True}]
    assert result["results"]["memberships"] == [
        {"item_id": UUID_B, "space_id": SPACE_A, "ok": True}
    ]
    assert result["results"]["space_deletes"] == []
    assert get_item(pc, UUID_A)["space_ids"] == [SPACE_A]
    assert get_item(pc, UUID_B)["space_ids"] == [SPACE_A]
    assert spaces_of(pc)["spaces"][0]["name"] == "Food"
    rev = result["rev"]
    assert push(pc, **body)["rev"] == rev == store.rev


def test_replaying_a_push_with_toggles_and_deletes_changes_nothing(pc, store):
    make_space(pc, "A", SPACE_A)
    make_space(pc, "B", SPACE_B)
    make_item(pc, OTHER, id=UUID_B)
    body = {
        "space_renames": [
            {"id": SPACE_A, "name": "one"},
            {"id": SPACE_A, "name": "two"},
        ],
        "captures": [capture(space_ids=[SPACE_A])],
        "memberships": [
            member("add", UUID_B),
            member("remove", UUID_B),
            member("remove"),
        ],
        "deletes": [UUID_B],
        "space_deletes": [{"id": SPACE_B}],
    }

    first = push(pc, **body)
    second = push(pc, **body)

    assert second["rev"] == first["rev"]
    assert get_item(pc, UUID_A)["space_ids"] == []
    assert [s["name"] for s in spaces_of(pc)["spaces"]] == ["two"]
    assert first["results"]["space_deletes"] == [{"id": SPACE_B, "ok": True}]
    assert second["results"]["space_deletes"] == [{"id": SPACE_B, "ok": True}]


def test_adding_to_a_deleted_space_is_ignored_and_the_item_stays_in_the_inbox(pc):
    make_space(pc, "A", SPACE_A)
    make_item(pc, id=UUID_A, space_ids=[SPACE_A])
    pc.delete(f"/api/spaces/{SPACE_A}")

    results = push(
        pc,
        space_creates=[{"id": SPACE_A, "name": "A"}],
        space_renames=[{"id": SPACE_A, "name": "B"}],
        captures=[capture(OTHER, UUID_B, space_ids=[SPACE_A])],
        memberships=[member(), member(item_id=UUID_B), member("remove")],
    )["results"]

    assert results["space_creates"] == [
        {"id": SPACE_A, "ok": False, "error": "space_deleted"}
    ]
    assert results["space_renames"] == [
        {"id": SPACE_A, "ok": False, "error": "space_deleted"}
    ]
    assert results["captures"][0]["item_id"] == UUID_B
    assert [m.get("error") for m in results["memberships"]] == [
        "space_deleted",
        "space_deleted",
        None,
    ]
    assert sorted(listed(pc, space="inbox")) == [OTHER, ARTICLE]
    assert spaces_of(pc)["spaces"] == []


def test_bad_push_entries_fail_one_by_one(pc, store):
    make_space(pc, "A", SPACE_A)
    make_item(pc, id=UUID_A)

    results = push(
        pc,
        space_creates=[
            {"id": "nope", "name": "x"},
            {"id": SPACE_B, "name": " "},
            {"name": "x"},
        ],
        space_renames=[{"id": UNKNOWN, "name": "x"}, {"id": SPACE_A, "name": 3}],
        memberships=[
            member(item_id=UUID_B),
            member(space_id=UNKNOWN),
            member("move"),
            member(item_id=["x"]),
        ],
        space_deletes=[{"id": UNKNOWN}, {}],
        captures=[capture(OTHER, UUID_B, space_ids=["nope"])],
    )["results"]

    def errors(key):
        return [r.get("error") for r in results[key]]

    assert errors("space_creates") == ["invalid_id", "invalid_name", "invalid_id"]
    assert errors("space_renames") == ["not_found", "invalid_name"]
    assert errors("memberships") == [
        "not_found",
        "not_found",
        "invalid_op",
        "invalid_id",
    ]
    assert errors("space_deletes") == ["not_found", "invalid_id"]
    assert errors("captures") == ["invalid_space_ids"]
    assert all(not r["ok"] for key in results for r in results[key] if "ok" in r)
    assert store.rev == 2


@pytest.mark.parametrize(
    "key", ["space_creates", "space_renames", "memberships", "space_deletes"]
)
@pytest.mark.parametrize("value", [None, "x", [1]])
def test_a_push_array_of_the_wrong_shape_is_refused(pc, key, value):
    response = pc.post("/api/sync", json={key: value})

    assert (response.status_code, response.json()) == (400, {"error": "invalid_body"})


def test_memberships_follow_a_capture_saved_under_another_id(pc):
    make_space(pc, "A", SPACE_A)
    saved = make_item(pc)

    results = push(pc, captures=[capture()], memberships=[member()])["results"]

    assert results["memberships"][0]["ok"] is True
    assert get_item(pc, saved["id"])["space_ids"] == [SPACE_A]


# -- existing libraries -----------------------------------------------------


def test_a_library_without_spaces_is_migrated(tmp_path, clock):
    path = tmp_path / "old.db"
    old = Store(path, clock=clock)
    old.capture(ARTICLE, "web", item_id=UUID_A)
    old.close()
    conn = sqlite3.connect(path)
    for table in ("item_spaces", "spaces", "space_tombstones"):
        conn.execute(f"drop table if exists {table}")
    conn.commit()
    conn.close()

    store = Store(path, clock=clock)
    pc = TestClient(
        create_app(store),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
    )

    assert get_item(pc, UUID_A)["space_ids"] == []
    assert make_space(pc, "A", SPACE_A)["rev"] == 2
    put = pc.put(f"/api/items/{UUID_A}/spaces", json={"space_ids": [SPACE_A]})
    assert put.json()["item"]["space_ids"] == [SPACE_A]
    store.close()


@pytest.mark.parametrize("key", ["retries", "deletes"])
def test_a_push_with_an_id_that_is_not_text_is_refused_not_crashed(key):
    client = TestClient(
        create_app(Store(":memory:")),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 5),
        raise_server_exceptions=False,
    )
    answer = client.post(
        "/api/sync",
        content=json.dumps({key: ["\ud800"]}),
        headers={"content-type": "application/json"},
    )
    assert answer.status_code == 400
    assert answer.json() == {"error": "invalid_body"}
