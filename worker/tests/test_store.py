import sqlite3
import threading

import pytest

from kura_worker.store import ItemNotFoundError, NotFailedError, Store
from kura_worker.urls import InvalidUrlError

ARTICLE = "https://example.com/post"


def set_fields(store: Store, item_id: str, **fields) -> None:
    with store.write() as conn:
        rev = store.next_rev(conn)
        assignments = ", ".join(f"{name} = ?" for name in fields)
        conn.execute(
            f"update items set {assignments}, rev = ? where id = ?",
            (*fields.values(), rev, item_id),
        )
        store.reindex(conn, item_id)


def test_the_database_is_a_wal_file_with_the_kura_tables(tmp_path):
    path = tmp_path / "data" / "kura.db"

    Store(path).close()

    conn = sqlite3.connect(path)
    assert conn.execute("pragma journal_mode").fetchone() == ("wal",)
    tables = {r[0] for r in conn.execute("select name from sqlite_master")}
    assert {
        "items",
        "jobs",
        "worker_status",
        "tombstones",
        "meta",
        "items_fts",
    } <= tables


def test_capture_saves_a_pending_item_and_queues_a_job(store):
    result = store.capture("  " + ARTICLE + "?utm_source=x ", "web")

    assert result.duplicate is False
    item = result.item
    assert item["url"] == ARTICLE + "?utm_source=x"
    assert item["canonical_url"] == ARTICLE
    assert (item["source"], item["status"], item["captured_from"]) == (
        "article",
        "pending",
        "web",
    )
    assert (item["key_points"], item["tags"], item["metadata"]) == ([], [], {})
    assert item["created_at"] == "2026-01-01T12:00:00.000000Z"
    assert item["rev"] == 1
    assert "content_md" not in item
    with store.read() as conn:
        job = conn.execute("select item_id, status from jobs").fetchone()
    assert (job["item_id"], job["status"]) == (item["id"], "queued")


def test_capturing_the_same_canonical_url_returns_the_existing_item(store):
    first = store.capture(ARTICLE, "web")

    second = store.capture(ARTICLE + "?fbclid=abc", "android")

    assert second.duplicate is True
    assert second.item == first.item
    assert store.rev == 1
    with store.read() as conn:
        assert conn.execute("select count(*) from jobs").fetchone()[0] == 1


def test_a_client_chosen_id_makes_a_replayed_capture_a_duplicate(store):
    first = store.capture(
        ARTICLE, "android", item_id="11111111-1111-4111-8111-111111111111"
    )

    again = store.capture(
        "https://other.example.com/x", "android", item_id=first.item["id"]
    )

    assert first.item["id"] == "11111111-1111-4111-8111-111111111111"
    assert again.duplicate is True
    assert again.item["canonical_url"] == ARTICLE


def test_capture_rejects_an_invalid_url_without_writing(store):
    with pytest.raises(InvalidUrlError):
        store.capture("ftp://example.com/x", "web")

    assert store.rev == 0
    assert store.list_items() == []


def test_every_item_change_takes_the_next_rev(store):
    a = store.capture("https://example.com/a", "web").item
    b = store.capture("https://example.com/b", "web").item
    assert (a["rev"], b["rev"], store.rev) == (1, 2, 2)

    set_fields(store, a["id"], title="A")

    assert store.get_item(a["id"])["rev"] == 3
    assert store.get_item(b["id"])["rev"] == 2
    assert store.rev == 3


def test_a_failed_write_rolls_back_the_rev_and_the_rows(store):
    with pytest.raises(RuntimeError), store.write() as conn:
        store.next_rev(conn)
        conn.execute("delete from meta where key = 'nothing'")
        raise RuntimeError("boom")

    assert store.rev == 0


def test_list_items_returns_the_newest_first_and_honors_the_limit(store, clock):
    ids = []
    for n in range(3):
        ids.append(store.capture(f"https://example.com/{n}", "web").item["id"])
        clock.advance(seconds=1)

    assert [i["id"] for i in store.list_items()] == ids[::-1]
    assert [i["id"] for i in store.list_items(limit=2)] == ids[:0:-1]


def test_search_finds_words_in_title_summary_tags_and_text_ignoring_accents(store):
    a = store.capture("https://example.com/a", "web").item["id"]
    b = store.capture("https://example.com/b", "web").item["id"]
    c = store.capture("https://example.com/c", "web").item["id"]
    d = store.capture("https://example.com/d", "web").item["id"]
    set_fields(store, a, title="Información útil")
    set_fields(store, b, summary="Resumen de la canción", tags='["música"]')
    set_fields(store, c, content_md="el cuerpo habla de arroz")
    set_fields(store, d, title="Otra cosa")

    assert [i["id"] for i in store.list_items("informacion")] == [a]
    assert [i["id"] for i in store.list_items("CANCION")] == [b]
    assert [i["id"] for i in store.list_items("musica")] == [b]
    assert [i["id"] for i in store.list_items("arroz")] == [c]
    assert [i["id"] for i in store.list_items("inform")] == [a]  # prefix
    assert store.list_items("nada") == []


def test_search_ranks_title_matches_above_body_matches(store):
    body = store.capture("https://example.com/body", "web").item["id"]
    title = store.capture("https://example.com/title", "web").item["id"]
    set_fields(store, body, content_md="dbt " * 3)
    set_fields(store, title, title="dbt")

    assert [i["id"] for i in store.list_items("dbt")] == [title, body]


def test_search_ignores_fts_syntax_in_the_query(store):
    store.capture("https://example.com/a", "web")

    assert store.list_items('"') == []
    assert store.list_items("a AND OR NEAR(") == []
    assert store.list_items("   ") != []  # a blank query lists everything


def test_deleting_an_item_removes_it_leaves_a_tombstone_and_bumps_the_rev(store):
    item = store.capture(ARTICLE, "web").item
    set_fields(store, item["id"], title="Findable")

    assert store.delete_item(item["id"]) is True

    assert store.get_item(item["id"]) is None
    assert store.list_items("findable") == []
    assert store.is_tombstoned(item["id"])
    rev, items, deleted = store.changes_since(0)
    assert (rev, items, deleted) == (3, [], [{"id": item["id"], "rev": 3}])
    with store.read() as conn:
        assert conn.execute("select count(*) from jobs").fetchone()[0] == 0
    assert store.delete_item(item["id"]) is False


def test_capturing_again_after_a_delete_clears_the_tombstone(store):
    first = store.capture(ARTICLE, "web").item
    store.delete_item(first["id"])

    again = store.capture(ARTICLE, "web", item_id=first["id"])

    assert again.duplicate is False
    assert not store.is_tombstoned(first["id"])


def test_changes_since_returns_only_newer_items_and_deletions(store):
    a = store.capture("https://example.com/a", "web").item
    b = store.capture("https://example.com/b", "web").item
    store.delete_item(a["id"])

    rev, items, deleted = store.changes_since(2)
    assert rev == 3
    assert items == []
    assert deleted == [{"id": a["id"], "rev": 3}]

    rev, items, deleted = store.changes_since(1)
    assert [i["id"] for i in items] == [b["id"]]

    assert store.changes_since(3) == (3, [], [])


def test_retry_requeues_a_failed_item_with_fresh_attempts(store, clock):
    item = store.capture(ARTICLE, "web").item
    with store.write() as conn:
        conn.execute(
            "update items set status = 'failed', last_error = 'x' where id = ?",
            (item["id"],),
        )
        conn.execute(
            "update jobs set status = 'failed', attempts = 5, last_error = 'x'"
        )
    clock.advance(minutes=1)

    retried = store.retry_item(item["id"])

    assert (retried["status"], retried["last_error"]) == ("pending", None)
    assert retried["rev"] == 2
    assert retried["updated_at"] == "2026-01-01T12:01:00.000000Z"
    with store.read() as conn:
        job = conn.execute("select status, attempts, last_error from jobs").fetchone()
    assert tuple(job) == ("queued", 0, None)


def test_retry_creates_a_job_when_the_failed_item_has_none(store):
    item = store.capture(ARTICLE, "web").item
    with store.write() as conn:
        conn.execute("update items set status = 'failed' where id = ?", (item["id"],))
        conn.execute("delete from jobs")

    store.retry_item(item["id"])

    with store.read() as conn:
        assert conn.execute("select status from jobs").fetchone()[0] == "queued"


def test_retry_refuses_unknown_and_not_failed_items(store):
    item = store.capture(ARTICLE, "web").item

    with pytest.raises(NotFailedError):
        store.retry_item(item["id"])
    with pytest.raises(ItemNotFoundError):
        store.retry_item("missing")
    assert store.rev == 1


def test_import_item_keeps_ids_dates_and_results(store):
    imported = store.import_item(
        {
            "id": "22222222-2222-4222-8222-222222222222",
            "url": "https://example.com/x?utm_source=a",
            "canonical_url": "https://example.com/x",
            "source": "article",
            "status": "done",
            "captured_from": "android",
            "title": "Título",
            "summary": "Resumen",
            "key_points": ["uno"],
            "tags": ["arroz"],
            "metadata": {"site_name": "Ex"},
            "content_md": "texto largo",
            "created_at": "2025-05-05T05:05:05+00:00",
            "processed_at": "2025-05-05T06:00:00+00:00",
        }
    )

    assert imported is True
    item = store.get_item("22222222-2222-4222-8222-222222222222")
    assert item["status"] == "done"
    assert item["title"] == "Título"
    assert (item["key_points"], item["tags"], item["metadata"]) == (
        ["uno"],
        ["arroz"],
        {"site_name": "Ex"},
    )
    assert item["created_at"] == "2025-05-05T05:05:05+00:00"
    assert store.get_content(item["id"]) == "texto largo"
    assert [i["id"] for i in store.list_items("arroz")] == [item["id"]]
    with store.read() as conn:
        assert conn.execute("select count(*) from jobs").fetchone()[0] == 0


def test_import_item_twice_adds_nothing(store):
    row = {
        "id": "33333333-3333-4333-8333-333333333333",
        "url": ARTICLE,
        "canonical_url": ARTICLE,
        "source": "article",
        "status": "done",
    }

    assert store.import_item(row) is True
    rev = store.rev
    assert store.import_item(row) is False
    assert (
        store.import_item({**row, "id": "44444444-4444-4444-8444-444444444444"})
        is False
    )

    assert len(store.list_items()) == 1
    assert store.rev == rev


def test_import_requeues_unfinished_items(store):
    for n, status in enumerate(["pending", "processing", "failed"]):
        store.import_item(
            {
                "id": f"5555555{n}-5555-4555-8555-555555555555",
                "url": f"https://example.com/{status}",
                "canonical_url": f"https://example.com/{status}",
                "source": "article",
                "status": status,
            }
        )

    with store.read() as conn:
        queued = [r[0] for r in conn.execute("select item_id from jobs order by id")]
    assert queued == [
        "55555550-5555-4555-8555-555555555555",
        "55555551-5555-4555-8555-555555555555",
    ]
    statuses = {
        i["canonical_url"].rsplit("/", 1)[1]: i["status"] for i in store.list_items()
    }
    assert statuses == {
        "pending": "pending",
        "processing": "pending",
        "failed": "failed",
    }


def test_the_store_is_safe_to_use_from_many_threads(store):
    errors = []

    def capture(n: int) -> None:
        try:
            for k in range(10):
                store.capture(f"https://example.com/{n}-{k}", "web")
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=capture, args=(n,)) for n in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert store.rev == 60
    assert len({i["rev"] for i in store.changes_since(0)[1]}) == 60
