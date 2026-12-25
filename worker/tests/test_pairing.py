"""Pairing, devices, link previews and full-text sync, through the HTTP API."""

import json

import pytest
from starlette.testclient import TestClient

from kura_worker.extract import Extraction
from kura_worker.queue import JobQueue
from kura_worker.server import create_app
from kura_worker.store import Store

ARTICLE = "https://example.com/post"
UUID_A = "11111111-1111-4111-8111-111111111111"
PHONE = ("192.168.1.20", 50000)
LOOPBACK_ONLY = [
    ("GET", "/api/pairing/info"),
    ("POST", "/api/pairing"),
    ("GET", "/api/devices"),
    ("DELETE", "/api/devices/some-id"),
]
PREVIEW = {
    "title": "Shared title",
    "author": "Someone",
    "thumbnail_url": "https://img.example/t.jpg",
}


@pytest.fixture
def app(store):
    return create_app(
        store, port=9000, computer_name="DESK", lan_addresses=lambda: ["192.168.1.5"]
    )


@pytest.fixture
def pc(app):
    return TestClient(
        app, base_url="http://127.0.0.1:9000", client=("127.0.0.1", 50000)
    )


@pytest.fixture
def phone(app):
    return TestClient(app, client=PHONE)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def new_code(pc):
    return pc.post("/api/pairing").json()["code"]


def pair(pc, phone, name="Pixel"):
    body = {"code": new_code(pc), "device_name": name}
    return phone.post("/api/pair", json=body).json()


# -- pairing ----------------------------------------------------------------


def test_pairing_info_describes_the_pc_with_a_stable_id(pc, store, tmp_path):
    body = pc.get("/api/pairing/info").json()

    assert body == {
        "pc_id": store.pc_id,
        "name": "DESK",
        "port": 9000,
        "addresses": ["192.168.1.5"],
    }
    assert len(body["pc_id"]) >= 32
    again = Store(tmp_path / "kura.db")
    assert again.pc_id == body["pc_id"]
    again.close()


def test_creating_a_pairing_code_returns_the_qr_payload(pc, store):
    response = pc.post("/api/pairing")

    assert response.status_code == 201
    body = response.json()
    assert body["expires_at"] == "2026-01-01T12:05:00.000000Z"
    assert json.loads(body["qr"]) == {
        "kura": 1,
        "pc": store.pc_id,
        "name": "DESK",
        "port": 9000,
        "addrs": ["192.168.1.5"],
        "code": body["code"],
    }


def test_pairing_gives_a_device_its_own_token_and_stores_only_the_hash(
    pc, phone, store
):
    response = phone.post(
        "/api/pair", json={"code": new_code(pc), "device_name": "Pixel"}
    )

    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"device_id", "token", "pc_id", "name"}
    assert (body["pc_id"], body["name"]) == (store.pc_id, "DESK")
    assert phone.get("/api/items", headers=bearer(body["token"])).status_code == 200
    with store.read() as conn:
        stored = dict(conn.execute("select * from devices").fetchone())
    assert stored["name"] == "Pixel"
    assert body["token"] not in stored.values()
    assert len(stored["token_hash"]) == 64


def test_a_code_works_only_once(pc, phone):
    code = new_code(pc)
    first = phone.post("/api/pair", json={"code": code, "device_name": "a"})

    second = phone.post("/api/pair", json={"code": code, "device_name": "b"})

    assert first.status_code == 201
    assert (second.status_code, second.json()) == (400, {"error": "invalid_code"})
    assert len(pc.get("/api/devices").json()["devices"]) == 1


@pytest.mark.parametrize("seconds, status", [(299, 201), (300, 400)])
def test_a_code_expires_after_five_minutes(pc, phone, clock, seconds, status):
    code = new_code(pc)
    clock.advance(seconds=seconds)

    response = phone.post("/api/pair", json={"code": code, "device_name": "a"})

    assert response.status_code == status


def test_a_new_code_invalidates_the_previous_one(pc, phone):
    old = new_code(pc)
    new = new_code(pc)

    assert phone.post("/api/pair", json={"code": old}).status_code == 400
    assert phone.post("/api/pair", json={"code": new}).status_code == 201


@pytest.mark.parametrize("body", [{}, {"code": 5}, {"code": "nope"}])
def test_a_bad_code_is_refused(phone, body):
    response = phone.post("/api/pair", json=body)

    assert (response.status_code, response.json()) == (400, {"error": "invalid_code"})


def test_five_failures_block_that_address_for_five_minutes(app, pc, phone, clock):
    for _ in range(5):
        assert phone.post("/api/pair", json={"code": "x"}).status_code == 400
    code = new_code(pc)

    blocked = phone.post("/api/pair", json={"code": code})

    assert (blocked.status_code, blocked.json()) == (
        429,
        {"error": "too_many_attempts"},
    )
    assert pc.get("/api/devices").json() == {"devices": []}
    other = TestClient(app, client=("192.168.1.99", 1))
    assert other.post("/api/pair", json={"code": "x"}).status_code == 400
    clock.advance(minutes=5)
    assert phone.post("/api/pair", json={"code": new_code(pc)}).status_code == 201


def test_a_rebound_or_foreign_page_still_cannot_drive_the_loopback_pairing(pc, store):
    rebound = pc.post("/api/pairing", headers={"Host": "evil.example"})
    foreign = pc.post("/api/pairing", headers={"Origin": "https://evil.example"})

    assert rebound.json() == {"error": "forbidden_host"}
    assert foreign.json() == {"error": "forbidden_origin"}


def test_pair_is_the_only_route_open_to_a_remote_address_without_a_token(phone):
    assert phone.get("/api/pair").status_code == 401
    for method, path in [*LOOPBACK_ONLY, ("GET", "/api/sync")]:
        assert phone.request(method, path).status_code == 401


# -- devices ----------------------------------------------------------------


@pytest.mark.parametrize("method, path", LOOPBACK_ONLY)
def test_device_management_is_loopback_only_even_with_a_valid_token(
    pc, phone, method, path
):
    token = pair(pc, phone)["token"]

    response = phone.request(method, path, headers=bearer(token))

    assert (response.status_code, response.json()) == (403, {"error": "loopback_only"})
    assert len(pc.get("/api/devices").json()["devices"]) == 1


def test_listing_devices_shows_when_each_was_paired_and_last_seen(pc, phone, clock):
    paired = pair(pc, phone)
    assert pc.get("/api/devices").json() == {
        "devices": [
            {
                "id": paired["device_id"],
                "name": "Pixel",
                "created_at": "2026-01-01T12:00:00.000000Z",
                "last_seen_at": None,
            }
        ]
    }
    clock.advance(seconds=10)
    phone.get("/api/items", headers=bearer(paired["token"]))

    device = pc.get("/api/devices").json()["devices"][0]
    assert device["last_seen_at"] == "2026-01-01T12:00:10.000000Z"


def test_unpairing_one_device_stops_its_token_at_once_and_keeps_the_others(pc, phone):
    first = pair(pc, phone, "Pixel")
    second = pair(pc, phone, "Tablet")

    response = pc.delete(f"/api/devices/{first['device_id']}")

    assert response.status_code == 204
    assert phone.get("/api/items", headers=bearer(first["token"])).status_code == 401
    assert phone.get("/api/items", headers=bearer(second["token"])).status_code == 200
    names = [d["name"] for d in pc.get("/api/devices").json()["devices"]]
    assert names == ["Tablet"]
    again = pc.delete(f"/api/devices/{first['device_id']}")
    assert (again.status_code, again.json()) == (404, {"error": "not_found"})


def test_an_unpaired_legacy_token_is_not_imported_again(store):
    store.ensure_device("Legacy device", "old-token")
    store.revoke_device(store.list_devices()[0]["id"])

    store.ensure_device("Legacy device", "old-token")

    assert store.list_devices() == []
    assert store.verify_token("old-token") is False


def test_an_existing_library_gains_the_new_tables(tmp_path):
    store = Store(tmp_path / "old.db")
    with store.write() as conn:
        conn.execute("drop table devices")
        conn.execute("drop table pairing_codes")
        conn.execute("delete from meta where key = 'pc_id'")
    store.capture(ARTICLE, "web")
    store.close()

    upgraded = Store(tmp_path / "old.db")

    assert upgraded.list_devices() == []
    assert upgraded.pc_id
    assert len(upgraded.list_items()) == 1
    upgraded.close()


# -- full text --------------------------------------------------------------


def test_sync_includes_the_full_text_only_when_asked(pc, store):
    item = pc.post("/api/items", json={"url": ARTICLE}).json()["item"]
    with store.write() as conn:
        conn.execute("update items set content_md = 'Full text'")

    with_content = pc.get("/api/sync?since=0&content=1").json()["items"]
    without = pc.get("/api/sync?since=0&content=0").json()["items"]

    assert with_content == [{**item, "content_md": "Full text"}]
    assert without == [item]


# -- link preview -----------------------------------------------------------


def push(pc, **extra):
    entry = {"id": UUID_A, "url": ARTICLE, "captured_from": "android", **extra}
    return pc.post("/api/sync", json={"captures": [entry]}).json()


def preview_of(item):
    return {key: item[key] for key in PREVIEW}


@pytest.mark.parametrize("via", ["items", "sync"])
def test_a_capture_keeps_the_preview_and_it_is_searchable(pc, store, via):
    if via == "items":
        pc.post("/api/items", json={"url": ARTICLE, "id": UUID_A, **PREVIEW})
    else:
        push(pc, **PREVIEW)

    assert preview_of(store.get_item(UUID_A)) == PREVIEW
    assert [i["id"] for i in store.list_items("shared")] == [UUID_A]


def test_a_later_capture_fills_an_unprocessed_item_once(pc, store):
    push(pc)

    filled = push(pc, **PREVIEW)
    replayed = push(pc, **{**PREVIEW, "title": "Other"})

    assert preview_of(store.get_item(UUID_A)) == PREVIEW
    assert (filled["rev"], replayed["rev"]) == (2, 2)


def test_a_processed_item_ignores_the_preview(pc, store):
    push(pc)
    queue = JobQueue(store)
    job = queue.claim("pc")
    queue.complete(job.job_id, "pc")

    push(pc, **PREVIEW)

    assert store.get_item(UUID_A)["title"] is None


def test_the_worker_result_replaces_the_preview_where_it_has_one(pc, store):
    push(pc, **PREVIEW)
    queue = JobQueue(store)
    job = queue.claim("pc")

    queue.save_extraction(job.job_id, "pc", Extraction(title="Real title"))

    assert preview_of(store.get_item(UUID_A)) == {**PREVIEW, "title": "Real title"}


@pytest.mark.parametrize("field", ["title", "author", "thumbnail_url"])
def test_a_preview_field_of_another_type_is_refused(pc, store, field):
    error = f"invalid_{field}"

    direct = pc.post("/api/items", json={"url": ARTICLE, field: 5})
    pushed = push(pc, **{field: ["x"]})

    assert (direct.status_code, direct.json()) == (400, {"error": error})
    assert pushed["results"]["captures"][0]["error"] == error
    assert store.list_items() == []


def test_preview_text_is_capped_and_only_web_thumbnails_are_kept(pc, store):
    push(pc, title="t" * 900, author="  ", thumbnail_url="javascript:alert(1)")

    item = store.get_item(UUID_A)
    assert item["title"] == "t" * 500
    assert (item["author"], item["thumbnail_url"]) == (None, None)


def test_an_oversized_thumbnail_address_is_dropped_not_cut(pc, store):
    push(pc, thumbnail_url="https://img.example/" + "a" * 3000)

    assert store.get_item(UUID_A)["thumbnail_url"] is None


@pytest.mark.parametrize(
    "raw",
    [b'{"code":"\\ud800"}', b"[" * 4_000],
    ids=["lone-surrogate", "deep-nesting"],
)
def test_a_malformed_pair_body_is_refused_not_crashed(app, raw):
    phone = TestClient(app, client=PHONE, raise_server_exceptions=False)
    answer = phone.post("/api/pair", content=raw)
    assert answer.status_code == 400
    assert answer.json() == {"error": "invalid_code"}


def test_a_device_name_that_is_not_valid_text_is_refused(pc, app, store):
    phone = TestClient(app, client=PHONE, raise_server_exceptions=False)
    raw = (
        json.dumps({"code": new_code(pc)}).encode()[:-1]
        + b', "device_name": "\\ud800"}'
    )
    answer = phone.post("/api/pair", content=raw)
    assert answer.status_code == 400
    assert answer.json() == {"error": "invalid_body"}
    assert store.list_devices() == []


def test_an_oversized_pair_body_is_refused_before_it_is_read(app):
    phone = TestClient(app, client=PHONE, raise_server_exceptions=False)
    answer = phone.post("/api/pair", content=b"x" * 100_000)
    assert answer.status_code == 413
    assert answer.json() == {"error": "too_large"}


def test_a_wrong_token_does_not_take_the_write_lock(store):
    calls = []
    real_write = store.write

    def spy():
        calls.append(1)
        return real_write()

    store.write = spy
    assert store.verify_token("not-a-device-token") is False
    assert calls == []
