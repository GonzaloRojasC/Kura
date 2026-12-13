from datetime import UTC, datetime

from kura_worker.importer import import_supabase

ROWS = [
    {
        "id": "11111111-1111-4111-8111-111111111111",
        "url": "https://example.com/a?utm_source=x",
        "canonical_url": "https://example.com/a",
        "source": "article",
        "status": "done",
        "last_error": None,
        "captured_from": "android",
        "title": "Done item",
        "author": "Someone",
        "published_at": datetime(2025, 3, 1, tzinfo=UTC),
        "thumbnail_url": None,
        "content_md": "Long text",
        "summary": "Summary",
        "key_points": ["One"],
        "tags": ["arroz"],
        "content_type": "tutorial",
        "language": "es",
        "metadata": {"synthesized_by": "claude:haiku"},
        "created_at": datetime(2025, 2, 1, 10, 0, tzinfo=UTC),
        "updated_at": datetime(2025, 2, 1, 11, 0, tzinfo=UTC),
        "processed_at": datetime(2025, 2, 1, 11, 0, tzinfo=UTC),
    },
    {
        "id": "22222222-2222-4222-8222-222222222222",
        "url": "https://example.com/b",
        "canonical_url": "https://example.com/b",
        "source": "article",
        "status": "pending",
        "captured_from": "web",
        "created_at": datetime(2025, 2, 2, tzinfo=UTC),
    },
]


def test_import_copies_items_keeping_ids_dates_and_results(store):
    result = import_supabase(store, ROWS)

    assert (result.imported, result.skipped) == (2, 0)
    item = store.get_item(ROWS[0]["id"])
    assert (item["title"], item["summary"], item["tags"], item["status"]) == (
        "Done item",
        "Summary",
        ["arroz"],
        "done",
    )
    assert item["created_at"] == "2025-02-01T10:00:00.000000Z"
    assert item["processed_at"] == "2025-02-01T11:00:00.000000Z"
    assert item["published_at"] == "2025-03-01T00:00:00.000000Z"
    assert item["metadata"] == {"synthesized_by": "claude:haiku"}
    assert store.get_content(item["id"]) == "Long text"
    assert [i["id"] for i in store.list_items("arroz")] == [item["id"]]


def test_unfinished_items_are_requeued(store):
    import_supabase(store, ROWS)

    with store.read() as conn:
        queued = [
            r[0]
            for r in conn.execute("select item_id from jobs where status = 'queued'")
        ]
    assert queued == [ROWS[1]["id"]]


def test_running_the_import_twice_does_not_duplicate(store):
    import_supabase(store, ROWS)
    rev = store.rev

    result = import_supabase(store, ROWS)

    assert (result.imported, result.skipped) == (0, 2)
    assert len(store.list_items()) == 2
    assert store.rev == rev
    with store.read() as conn:
        assert conn.execute("select count(*) from jobs").fetchone()[0] == 1
