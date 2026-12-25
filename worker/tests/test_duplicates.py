"""Same content on one platform is one item (phase 7, S4)."""

from kura_worker.extract import Extraction
from kura_worker.queue import JobQueue
from kura_worker.store import Store

REEL = "https://www.instagram.com/reel/C1abc/"
POST = "https://www.instagram.com/p/C1abc/"


def insert_old_row(
    store: Store, item_id: str, url: str, canonical: str, created_at: str
):
    """A row written before phase 7, with the canonical URL of that time."""
    with store.write() as conn:
        conn.execute(
            "insert into items (id, url, canonical_url, source, captured_from,"
            " created_at, updated_at, rev) values (?, ?, ?, 'instagram', 'web', ?, ?, ?)",
            (item_id, url, canonical, created_at, created_at, store.next_rev(conn)),
        )


def forget_migration(store: Store) -> None:
    with store.write() as conn:
        conn.execute("delete from meta where key = 'canonical_version'")


def test_opening_an_old_library_merges_same_platform_duplicates(tmp_path, clock):
    path = tmp_path / "kura.db"
    store = Store(path, clock=clock)
    jobs, ideas = store.create_space("Jobs")[0], store.create_space("Ideas")[0]
    insert_old_row(store, "a" * 8, REEL, REEL, "2026-01-01T10:00:00Z")
    insert_old_row(store, "b" * 8, POST + "?igsh=x", POST, "2026-01-02T10:00:00Z")
    store.set_item_spaces("a" * 8, [jobs["id"]])
    store.set_item_spaces("b" * 8, [ideas["id"]])
    forget_migration(store)
    store.close()

    store = Store(path, clock=clock)

    items = store.list_items()
    assert [item["id"] for item in items] == ["a" * 8]  # the older one stays
    assert items[0]["canonical_url"] == POST
    assert set(items[0]["space_ids"]) == {jobs["id"], ideas["id"]}
    assert store.is_tombstoned("b" * 8)
    assert list(
        tmp_path.glob("kura.db.before-canonical-v2*")
    )  # a backup was made first
    store.close()


def test_opening_an_old_library_updates_canonical_urls_without_duplicates(
    tmp_path, clock
):
    path = tmp_path / "kura.db"
    store = Store(path, clock=clock)
    insert_old_row(store, "a" * 8, REEL, REEL, "2026-01-01T10:00:00Z")
    forget_migration(store)
    rev = store.rev
    store.close()

    store = Store(path, clock=clock)

    item = store.get_item("a" * 8)
    assert item["canonical_url"] == POST
    assert item["rev"] > rev  # phones pick the change up
    # Capturing the same post another way now finds it.
    assert store.capture("https://instagram.com/tv/C1abc/", "phone").duplicate
    store.close()


def test_the_migration_runs_once(tmp_path, clock):
    path = tmp_path / "kura.db"
    Store(path, clock=clock).close()
    store = Store(path, clock=clock)
    with store.read() as conn:
        version = conn.execute(
            "select value from meta where key = 'canonical_version'"
        ).fetchone()[0]
    assert version == "2"
    assert not list(
        tmp_path.glob("kura.db.before-canonical-v2*")
    )  # nothing to change, no backup
    store.close()


def test_a_short_link_that_resolves_to_a_saved_video_merges_into_it(store):
    queue = JobQueue(store)
    saved = store.capture("https://www.tiktok.com/@user/video/123", "web").item
    space = store.create_space("Recetas")[0]
    short = store.capture(
        "https://vm.tiktok.com/ZMshort/", "phone", space_ids=[space["id"]]
    ).item
    queue.complete(queue.claim("w").job_id, "w")  # the saved video's job
    job = queue.claim("w")
    assert job.item_id == short["id"]

    kept = queue.save_extraction(
        job.job_id,
        "w",
        Extraction(
            metadata={
                "final_url": "https://www.tiktok.com/@user/video/123?is_from_webapp=1"
            }
        ),
    )

    assert kept is False
    assert store.get_item(short["id"]) is None
    assert store.is_tombstoned(short["id"])
    assert store.get_item(saved["id"])["space_ids"] == [space["id"]]


def test_a_short_link_to_a_new_video_takes_the_video_canonical_url(store):
    queue = JobQueue(store)
    short = store.capture("https://vm.tiktok.com/ZMshort/", "phone").item
    job = queue.claim("w")

    kept = queue.save_extraction(
        job.job_id,
        "w",
        Extraction(
            metadata={"final_url": "https://www.tiktok.com/@user/video/999?lang=es"}
        ),
    )

    assert kept is True
    assert (
        store.get_item(short["id"])["canonical_url"]
        == "https://www.tiktok.com/@user/video/999"
    )
    # Sharing the full link later finds the same item.
    assert store.capture("https://www.tiktok.com/@user/video/999", "web").duplicate


def test_a_regular_link_that_redirects_keeps_its_canonical_url(store):
    queue = JobQueue(store)
    item = store.capture("https://www.instagram.com/p/C1abc/", "phone").item
    job = queue.claim("w")

    queue.save_extraction(
        job.job_id,
        "w",
        Extraction(metadata={"final_url": "https://www.instagram.com/accounts/login/"}),
    )

    assert (
        store.get_item(item["id"])["canonical_url"]
        == "https://www.instagram.com/p/C1abc/"
    )


def test_a_short_link_that_lands_on_a_generic_page_keeps_its_own_url(store):
    queue = JobQueue(store)
    first = store.capture("https://vm.tiktok.com/ZMone/", "phone").item
    second = store.capture("https://vm.tiktok.com/ZMtwo/", "phone").item
    for _ in range(2):
        job = queue.claim("w")
        assert queue.save_extraction(
            job.job_id,
            "w",
            Extraction(
                metadata={"final_url": "https://www.tiktok.com/login?redirect=1"}
            ),
        )
        queue.complete(job.job_id, "w")

    assert (
        store.get_item(first["id"])["canonical_url"] == "https://vm.tiktok.com/ZMone/"
    )
    assert (
        store.get_item(second["id"])["canonical_url"] == "https://vm.tiktok.com/ZMtwo/"
    )
