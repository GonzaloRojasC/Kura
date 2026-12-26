import pytest
from starlette.testclient import TestClient

from kura_worker.queue import JobQueue
from kura_worker.server import ALLOWED_ORIGINS, create_app

TOKEN = "device-token"
ARTICLE = "https://example.com/post"
UUID_A = "11111111-1111-4111-8111-111111111111"
UUID_B = "22222222-2222-4222-8222-222222222222"
ITEM_KEYS = {
    "id", "url", "canonical_url", "source", "status", "last_error", "captured_from",
    "title", "author", "published_at", "thumbnail_url", "summary", "key_points", "tags",
    "content_type", "language", "metadata", "created_at", "updated_at", "processed_at",
    "rev", "space_ids",
}  # fmt: skip


@pytest.fixture
def app(store):
    store.ensure_device("Phone", TOKEN)
    return create_app(store)


@pytest.fixture
def client(app):
    return TestClient(
        app, base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
    )


@pytest.fixture
def remote(app):
    return TestClient(app, client=("100.64.0.7", 50000))


def bearer(token=TOKEN):
    return {"Authorization": f"Bearer {token}"}


# -- auth -------------------------------------------------------------------


@pytest.mark.parametrize("host", ["127.0.0.1:8765", "localhost:8765", "[::1]:8765"])
def test_loopback_names_in_the_host_header_are_accepted(client, host):
    assert client.get("/api/items", headers={"Host": host}).status_code == 200


def test_a_rebound_hostname_cannot_read_the_loopback_api(client):
    # DNS rebinding: a page on evil.example resolves its own name to 127.0.0.1
    # and sends same-origin requests, which carry no Origin header.
    response = client.get("/api/items", headers={"Host": "evil.example:8765"})
    assert response.status_code == 403
    assert response.json() == {"error": "forbidden_host"}


def test_an_empty_token_never_authorizes_a_remote_request(store):
    store.ensure_device("Blank", "")
    remote = TestClient(create_app(store), client=("100.64.0.7", 50000))
    assert (
        remote.get("/api/items", headers={"Authorization": "Bearer "}).status_code
        == 401
    )


def test_loopback_needs_no_token(client):
    assert client.get("/api/health").status_code == 200


def test_ipv6_and_mapped_loopback_need_no_token(app):
    for host in ("::1", "::ffff:127.0.0.1"):
        assert (
            TestClient(app, base_url="http://localhost:8765", client=(host, 1))
            .get("/api/health")
            .status_code
            == 200
        )


def test_a_remote_request_without_a_token_is_unauthorized(remote):
    response = remote.get("/api/items")

    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}


@pytest.mark.parametrize(
    "headers",
    [bearer("wrong"), {"Authorization": TOKEN}, {"Authorization": "Basic abc"}],
)
def test_a_remote_request_with_a_wrong_token_is_unauthorized(remote, headers):
    assert remote.get("/api/items", headers=headers).status_code == 401


def test_a_remote_request_with_the_token_works(remote):
    response = remote.get("/api/items", headers=bearer())

    assert response.status_code == 200
    assert response.json() == {"items": []}


def test_a_web_page_from_another_origin_cannot_use_the_loopback_api(client):
    response = client.post(
        "/api/items", json={"url": ARTICLE}, headers={"Origin": "https://evil.example"}
    )

    assert response.status_code == 403
    assert response.json() == {"error": "forbidden_origin"}
    assert client.get("/api/items").json() == {"items": []}


def test_the_app_origins_may_use_the_loopback_api(client):
    for origin in ALLOWED_ORIGINS:
        response = client.get("/api/health", headers={"Origin": origin})
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == origin


# -- CORS -------------------------------------------------------------------


def test_the_cors_allow_list_is_the_documented_one():
    assert set(ALLOWED_ORIGINS) == {
        "tauri://localhost",
        "http://tauri.localhost",
        "https://tauri.localhost",
        "capacitor://localhost",
        "http://localhost",
        "https://localhost",
        "http://localhost:3000",
    }


@pytest.mark.parametrize("origin", ALLOWED_ORIGINS)
def test_preflight_works_for_listed_origins_without_a_token(remote, origin):
    response = remote.options(
        "/api/sync",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization, content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    allowed_methods = response.headers["access-control-allow-methods"]
    assert all(m in allowed_methods for m in ("GET", "POST", "DELETE", "OPTIONS"))
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "authorization" in allowed_headers and "content-type" in allowed_headers


def test_preflight_is_refused_for_unlisted_origins(remote):
    response = remote.options(
        "/api/sync",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert "access-control-allow-origin" not in response.headers
    assert response.status_code == 400


def test_an_unauthorized_answer_still_carries_the_cors_headers(remote):
    response = remote.get("/api/items", headers={"Origin": "capacitor://localhost"})

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == "capacitor://localhost"


# -- health -----------------------------------------------------------------


def test_health_has_no_worker_before_one_has_run(client):
    body = client.get("/api/health").json()

    assert body["worker"] is None
    assert body["version"]


def test_health_reports_the_worker_and_the_item_it_is_processing(client, store):
    item_id = client.post("/api/items", json={"url": ARTICLE}).json()["item"]["id"]
    queue = JobQueue(store)
    job = queue.claim("desk")
    queue.heartbeat("desk", "1.0", job.job_id)

    assert client.get("/api/health").json()["worker"] == {
        "id": "desk",
        "last_seen_at": "2026-01-01T12:00:00.000000Z",
        "current_item_id": item_id,
    }


# -- capture ----------------------------------------------------------------


def test_posting_a_new_url_creates_the_item(client, store):
    response = client.post(
        "/api/items",
        json={"url": ARTICLE + "?utm_source=x", "captured_from": "desktop"},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["duplicate"] is False
    assert set(body["item"]) == ITEM_KEYS
    assert body["item"]["canonical_url"] == ARTICLE
    assert (body["item"]["status"], body["item"]["captured_from"]) == (
        "pending",
        "desktop",
    )
    assert store.get_item(body["item"]["id"]) == body["item"]
    with store.read() as conn:
        assert (
            conn.execute(
                "select count(*) from jobs where status = 'queued'"
            ).fetchone()[0]
            == 1
        )


def test_posting_a_duplicate_returns_200_and_the_existing_item(client):
    first = client.post("/api/items", json={"url": ARTICLE}).json()["item"]

    response = client.post(
        "/api/items", json={"url": ARTICLE + "?fbclid=1", "captured_from": "android"}
    )

    assert response.status_code == 200
    assert response.json() == {"item": first, "duplicate": True}


@pytest.mark.parametrize("origin", ["desktop", "android", "web", "ios", "extension"])
def test_every_known_client_may_capture(client, origin):
    response = client.post("/api/items", json={"url": ARTICLE, "captured_from": origin})

    assert response.status_code == 201
    assert response.json()["item"]["captured_from"] == origin


def test_captured_from_defaults_to_web_and_rejects_unknown_values(client):
    assert (
        client.post("/api/items", json={"url": ARTICLE}).json()["item"]["captured_from"]
        == "web"
    )

    response = client.post(
        "/api/items", json={"url": "https://example.com/b", "captured_from": "fax"}
    )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_captured_from"}


def test_the_client_may_choose_the_item_id(client):
    response = client.post("/api/items", json={"url": ARTICLE, "id": UUID_A})

    assert response.status_code == 201
    assert response.json()["item"]["id"] == UUID_A
    assert (
        client.post("/api/items", json={"url": ARTICLE, "id": UUID_A}).status_code
        == 200
    )


def test_a_bad_client_id_is_refused(client):
    response = client.post("/api/items", json={"url": ARTICLE, "id": "not-a-uuid"})

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_id"}


@pytest.mark.parametrize(
    "body",
    [{"url": "ftp://example.com/x"}, {"url": "not a url"}, {"url": 5}, {}, {"url": ""}],
)
def test_an_invalid_url_is_a_400(client, body):
    response = client.post("/api/items", json=body)

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_url"}
    assert client.get("/api/items").json() == {"items": []}


def test_a_body_that_is_not_json_is_an_invalid_url(client):
    response = client.post(
        "/api/items", content=b"nope", headers={"Content-Type": "text/plain"}
    )

    assert response.status_code == 400
    assert response.json() == {"error": "invalid_url"}


# -- read -------------------------------------------------------------------


def test_listing_returns_items_newest_first_and_honors_the_limit(client, clock):
    for name in ("a", "b", "c"):
        client.post("/api/items", json={"url": f"https://example.com/{name}"})
        clock.advance(seconds=1)

    items = client.get("/api/items").json()["items"]
    assert [i["canonical_url"][-1] for i in items] == ["c", "b", "a"]
    assert all(set(i) == ITEM_KEYS for i in items)
    assert len(client.get("/api/items?limit=2").json()["items"]) == 2


def test_listing_searches_when_q_is_set(client, store):
    client.post("/api/items", json={"url": "https://example.com/a"})
    other = client.post("/api/items", json={"url": "https://example.com/b"}).json()[
        "item"
    ]
    with store.write() as conn:
        conn.execute(
            "update items set title = 'Información' where id = ?", (other["id"],)
        )
        store.reindex(conn, other["id"])

    items = client.get("/api/items", params={"q": "informacion"}).json()["items"]

    assert [i["id"] for i in items] == [other["id"]]


def test_a_bad_limit_is_a_400(client):
    assert client.get("/api/items?limit=abc").status_code == 400


def test_getting_one_item_includes_its_full_text(client, store):
    item = client.post("/api/items", json={"url": ARTICLE}).json()["item"]
    with store.write() as conn:
        conn.execute(
            "update items set content_md = 'Full text' where id = ?", (item["id"],)
        )

    response = client.get(f"/api/items/{item['id']}")

    assert response.status_code == 200
    assert response.json() == {"item": item, "content_md": "Full text"}


def test_getting_an_unknown_item_is_a_404(client):
    response = client.get("/api/items/missing")

    assert response.status_code == 404
    assert response.json() == {"error": "not_found"}


# -- retry, delete ----------------------------------------------------------


def test_retrying_a_failed_item_requeues_it(client, store):
    item = client.post("/api/items", json={"url": ARTICLE}).json()["item"]
    queue = JobQueue(store)
    job = queue.claim("pc")
    queue.fail(job.job_id, "pc", "boom", retryable=False)

    response = client.post(f"/api/items/{item['id']}/retry")

    assert response.status_code == 200
    body = response.json()["item"]
    assert (body["status"], body["last_error"]) == ("pending", None)
    assert body["rev"] > item["rev"]
    assert queue.claim("pc") is not None


def test_retrying_an_item_that_has_not_failed_is_a_409(client):
    item = client.post("/api/items", json={"url": ARTICLE}).json()["item"]

    response = client.post(f"/api/items/{item['id']}/retry")

    assert response.status_code == 409
    assert response.json() == {"error": "not_failed"}


def test_retrying_an_unknown_item_is_a_404(client):
    response = client.post("/api/items/missing/retry")

    assert response.status_code == 404
    assert response.json() == {"error": "not_found"}


def test_deleting_an_item_is_a_204_and_it_shows_up_as_a_tombstone_in_sync(client):
    item = client.post("/api/items", json={"url": ARTICLE}).json()["item"]

    response = client.delete(f"/api/items/{item['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/api/items/{item['id']}").status_code == 404
    assert client.get("/api/sync?since=0").json() == {
        "rev": 2,
        "items": [],
        "deleted": [{"id": item["id"], "rev": 2}],
        "spaces": [],
        "deleted_spaces": [],
    }


def test_deleting_an_unknown_item_is_a_404(client):
    response = client.delete("/api/items/missing")

    assert response.status_code == 404
    assert response.json() == {"error": "not_found"}


# -- sync pull --------------------------------------------------------------


def test_sync_since_zero_returns_every_item_without_the_full_text(client, store):
    first = client.post("/api/items", json={"url": "https://example.com/a"}).json()[
        "item"
    ]
    second = client.post("/api/items", json={"url": "https://example.com/b"}).json()[
        "item"
    ]
    with store.write() as conn:
        conn.execute(
            "update items set content_md = 'text' where id = ?", (first["id"],)
        )

    body = client.get("/api/sync?since=0").json()

    assert body["rev"] == 2
    assert [i["id"] for i in body["items"]] == [first["id"], second["id"]]
    assert all(set(i) == ITEM_KEYS for i in body["items"])
    assert body["deleted"] == []


def test_sync_since_a_rev_returns_only_what_changed_after_it(client):
    first = client.post("/api/items", json={"url": "https://example.com/a"}).json()[
        "item"
    ]
    second = client.post("/api/items", json={"url": "https://example.com/b"}).json()[
        "item"
    ]

    body = client.get(f"/api/sync?since={first['rev']}").json()

    assert [i["id"] for i in body["items"]] == [second["id"]]
    assert client.get("/api/sync?since=2").json() == {
        "rev": 2,
        "items": [],
        "deleted": [],
        "spaces": [],
        "deleted_spaces": [],
    }


def test_sync_without_since_means_everything_and_a_bad_since_is_a_400(client):
    client.post("/api/items", json={"url": ARTICLE})

    assert len(client.get("/api/sync").json()["items"]) == 1
    assert client.get("/api/sync?since=abc").status_code == 400
    assert client.get("/api/sync?since=-1").status_code == 400


# -- sync push --------------------------------------------------------------


def capture_entry(item_id, url=ARTICLE, **extra):
    return {
        "id": item_id,
        "url": url,
        "captured_from": "android",
        "captured_at": "2026-01-01T08:30:00Z",
        **extra,
    }


def test_pushing_a_capture_creates_the_item_with_the_client_id_and_time(client, store):
    response = client.post("/api/sync", json={"captures": [capture_entry(UUID_A)]})

    assert response.status_code == 200
    body = response.json()
    assert body["rev"] == 1
    assert body["results"] == {
        "captures": [{"id": UUID_A, "item_id": UUID_A, "duplicate": False}],
        "retries": [],
        "deletes": [],
        "space_creates": [],
        "space_renames": [],
        "space_moves": [],
        "memberships": [],
        "space_deletes": [],
    }
    item = store.get_item(UUID_A)
    assert (item["captured_from"], item["status"]) == ("android", "pending")
    assert item["created_at"] == "2026-01-01T08:30:00.000000Z"


def test_pushing_the_same_capture_twice_is_idempotent(client, store):
    client.post("/api/sync", json={"captures": [capture_entry(UUID_A)]})

    body = client.post("/api/sync", json={"captures": [capture_entry(UUID_A)]}).json()

    assert body["results"]["captures"] == [
        {"id": UUID_A, "item_id": UUID_A, "duplicate": True}
    ]
    assert body["rev"] == 1
    assert len(store.list_items()) == 1


def test_a_capture_of_a_url_already_saved_points_at_the_existing_item(client):
    existing = client.post("/api/items", json={"url": ARTICLE}).json()["item"]

    body = client.post("/api/sync", json={"captures": [capture_entry(UUID_B)]}).json()

    assert body["results"]["captures"] == [
        {"id": UUID_B, "item_id": existing["id"], "duplicate": True}
    ]


def test_a_capture_replayed_after_the_item_was_deleted_does_not_bring_it_back(
    client, store
):
    client.post("/api/sync", json={"captures": [capture_entry(UUID_A)]})
    client.delete(f"/api/items/{UUID_A}")

    body = client.post("/api/sync", json={"captures": [capture_entry(UUID_A)]}).json()

    assert body["results"]["captures"] == [
        {"id": UUID_A, "item_id": UUID_A, "duplicate": True}
    ]
    assert store.get_item(UUID_A) is None


def test_an_invalid_capture_is_reported_without_stopping_the_batch(client, store):
    body = client.post(
        "/api/sync",
        json={
            "captures": [
                capture_entry(UUID_A, url="ftp://nope"),
                capture_entry(UUID_B, url="https://example.com/ok"),
            ]
        },
    ).json()

    assert body["results"]["captures"] == [
        {"id": UUID_A, "item_id": None, "duplicate": False, "error": "invalid_url"},
        {"id": UUID_B, "item_id": UUID_B, "duplicate": False},
    ]
    assert store.get_item(UUID_B) is not None


def test_pushing_retries_and_deletes_reports_each_result(client, store):
    failed = client.post("/api/items", json={"url": "https://example.com/f"}).json()[
        "item"
    ]
    healthy = client.post("/api/items", json={"url": "https://example.com/h"}).json()[
        "item"
    ]
    doomed = client.post("/api/items", json={"url": "https://example.com/d"}).json()[
        "item"
    ]
    queue = JobQueue(store)
    job = queue.claim("pc")
    queue.fail(job.job_id, "pc", "boom", retryable=False)

    body = client.post(
        "/api/sync",
        json={
            "retries": [failed["id"], healthy["id"], "missing"],
            "deletes": [doomed["id"], doomed["id"], "missing"],
        },
    ).json()

    assert body["results"]["retries"] == [
        {"id": failed["id"], "ok": True},
        {"id": healthy["id"], "ok": False},
        {"id": "missing", "ok": False},
    ]
    assert body["results"]["deletes"] == [
        {"id": doomed["id"], "ok": True},
        {"id": doomed["id"], "ok": True},  # already deleted: idempotent
        {"id": "missing", "ok": False},
    ]
    assert store.get_item(doomed["id"]) is None
    assert store.get_item(failed["id"])["status"] == "pending"
    assert body["rev"] == store.rev


def test_captures_are_applied_before_retries_and_deletes(client):
    body = client.post(
        "/api/sync",
        json={"captures": [capture_entry(UUID_A)], "deletes": [UUID_A]},
    ).json()

    assert body["results"]["captures"][0]["duplicate"] is False
    assert body["results"]["deletes"] == [{"id": UUID_A, "ok": True}]
    assert client.get("/api/items").json() == {"items": []}


def test_an_empty_or_malformed_push_is_handled(client):
    assert client.post("/api/sync", json={}).json()["results"] == {
        "captures": [], "retries": [], "deletes": [],
        "space_creates": [], "space_renames": [], "space_moves": [], "memberships": [], "space_deletes": [],
    }  # fmt: skip
    assert client.post("/api/sync", json={"captures": "x"}).status_code == 400
    assert client.post("/api/sync", content=b"nope").status_code == 400
