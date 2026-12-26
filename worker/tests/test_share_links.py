"""Share links (lnkd.in, instagram.com/share, facebook.com/share) become the real post."""

import pytest

from kura_worker.extract import Extraction
from kura_worker.extract.fetch import FetchedPage
from kura_worker.extract.router import ContentExtractor
from kura_worker.queue import JobQueue
from kura_worker.urls import is_short_link, names_one_item, normalize_url

from .fakes import FakeFetcher, fixture_bytes
from .test_router import job
from .test_youtube_extractor import FakeTranscripts

LINKEDIN_SHORT = "https://lnkd.in/p/eHsmD-Vt"
LINKEDIN_POST = (
    "https://www.linkedin.com/posts/pablo_archify-share-7540176693974593536-t3fz/"
    "?utm_source=social_share_send&utm_medium=android_app&rcm=ACoAAD6&utm_campaign=x"
)
FACEBOOK_VIDEO = (
    "https://www.facebook.com/61575297481963/videos/2699262723842398/"
    "?rdid=Bg7DzuNfsKLR3ktH&share_url=https%3A%2F%2Fwww.facebook.com%2Fshare%2Fv%2F1Q"
)


@pytest.mark.parametrize(
    ("url", "source"),
    [
        (LINKEDIN_SHORT, "linkedin"),
        ("https://www.instagram.com/share/FLUKhBoAz", "instagram"),
        ("https://www.facebook.com/share/v/1QGNux91iZ/", "facebook"),
        ("https://www.facebook.com/share/r/1AbC/", "facebook"),
        ("https://t.co/AbC123", "x"),
    ],
)
def test_share_links_are_short_links_of_their_source(url, source):
    assert is_short_link(url)
    assert normalize_url(url).source == source


def test_ordinary_posts_are_not_short_links():
    assert not is_short_link("https://www.instagram.com/p/DhLjXdgOcDJ/")
    assert not is_short_link("https://www.facebook.com/shared/page")


@pytest.mark.parametrize(
    ("url", "canonical"),
    [
        (
            LINKEDIN_POST,
            "https://www.linkedin.com/posts/pablo_archify-share-7540176693974593536-t3fz/",
        ),
        (
            FACEBOOK_VIDEO,
            "https://www.facebook.com/61575297481963/videos/2699262723842398/",
        ),
        (
            "https://www.instagram.com/reel/DhLjXdgOcDJ/?evlk=aWxqdGxp",
            "https://www.instagram.com/p/DhLjXdgOcDJ/",
        ),
        (
            "https://www.linkedin.com/feed/update/urn:li:activity:7540176693974593536/",
            "https://www.linkedin.com/feed/update/urn:li:activity:7540176693974593536/",
        ),
        (
            "https://www.facebook.com/reel/2699262723842398/?mibextid=abc",
            "https://www.facebook.com/reel/2699262723842398/",
        ),
    ],
)
def test_resolved_posts_lose_share_tracking_and_name_one_item(url, canonical):
    resolved = normalize_url(url)

    assert resolved.canonical_url == canonical
    assert names_one_item(resolved.canonical_url)


def test_a_linkedin_short_link_takes_the_post_url(store):
    queue = JobQueue(store)
    short = store.capture(LINKEDIN_SHORT, "phone").item
    assert short["source"] == "linkedin"
    claimed = queue.claim("w")

    queue.save_extraction(
        claimed.job_id, "w", Extraction(metadata={"final_url": LINKEDIN_POST})
    )

    item = store.get_item(short["id"])
    assert item["canonical_url"] == (
        "https://www.linkedin.com/posts/pablo_archify-share-7540176693974593536-t3fz/"
    )
    assert item["source"] == "linkedin"


def test_a_short_link_of_a_generic_shortener_takes_the_real_source(store):
    queue = JobQueue(store)
    short = store.capture("https://bit.ly/3abc", "phone").item
    claimed = queue.claim("w")

    queue.save_extraction(
        claimed.job_id, "w", Extraction(metadata={"final_url": FACEBOOK_VIDEO})
    )

    item = store.get_item(short["id"])
    assert item["source"] == "facebook"
    assert item["canonical_url"].endswith("/videos/2699262723842398/")


def test_the_extractor_opens_the_post_a_share_link_leads_to():
    post = "https://www.instagram.com/p/DhLjXdgOcDJ/"
    landing = "https://www.instagram.com/reel/DhLjXdgOcDJ/?evlk=aWx"
    share = "https://www.instagram.com/share/FLUKhBoAz"
    page = FetchedPage(landing, "text/html", fixture_bytes("social_post.html"))
    fetcher = FakeFetcher({share: page, post: page})

    result = ContentExtractor(fetcher, FakeTranscripts())(job("instagram", share))

    assert fetcher.requested == [share, post]
    assert result.metadata["final_url"] == landing


def test_opening_the_library_fixes_saved_share_links(tmp_path, clock):
    from kura_worker.store import Store

    from .test_duplicates import forget_migration

    path = tmp_path / "kura.db"
    store = Store(path, clock=clock)
    queue = JobQueue(store)
    pending = store.capture(LINKEDIN_SHORT, "phone").item
    tiktok = store.capture("https://vm.tiktok.com/ZMshort/", "phone").item
    for _ in range(2):
        claimed = queue.claim("w")
        queue.complete(claimed.job_id, "w")
    with store.write() as conn:
        # Saved before the rules knew lnkd.in, and a TikTok link already resolved.
        conn.execute(
            "update items set source = 'article' where id = ?", (pending["id"],)
        )
        conn.execute(
            "update items set canonical_url = 'https://www.tiktok.com/@u/video/1'"
            " where id = ?",
            (tiktok["id"],),
        )
    forget_migration(store)
    store.close()

    store = Store(path, clock=clock)

    item = store.get_item(pending["id"])
    assert (item["source"], item["status"]) == ("linkedin", "pending")
    with store.read() as conn:
        job = conn.execute(
            "select status, attempts from jobs where item_id = ?", (pending["id"],)
        ).fetchone()
    assert (job["status"], job["attempts"]) == ("queued", 0)
    # A share link already resolved keeps its post URL and is not processed again.
    resolved = store.get_item(tiktok["id"])
    assert resolved["canonical_url"] == "https://www.tiktok.com/@u/video/1"
    assert resolved["status"] == "done"
    store.close()


def test_opening_the_library_leaves_finished_generic_short_links_alone(tmp_path, clock):
    from kura_worker.store import Store

    from .test_duplicates import forget_migration

    path = tmp_path / "kura.db"
    store = Store(path, clock=clock)
    queue = JobQueue(store)
    links = [
        store.capture(url, "phone").item
        for url in ("https://bit.ly/3abc", "https://pin.it/xyz")
    ]
    for _ in links:
        claimed = queue.claim("w")
        queue.complete(claimed.job_id, "w")
    forget_migration(store)
    store.close()

    store = Store(path, clock=clock)

    assert [store.get_item(link["id"])["status"] for link in links] == ["done"] * 2
    store.close()
