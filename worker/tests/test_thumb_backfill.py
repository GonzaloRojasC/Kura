"""One pass over saved links: cut black bars, record ratios, fill missing images."""

import json

from PIL import Image

from kura_worker.pipeline import Pipeline
from kura_worker.thumb_backfill import ThumbnailBackfill
from kura_worker.thumbs import ThumbnailStore

from .test_embeddings import processed
from .test_thumbs import FakeCamera, ImageFetcher, NoSynthesis, barred, image_bytes


def metadata(store, item_id):
    with store.read() as conn:
        row = conn.execute(
            "select metadata, rev from items where id = ?", (item_id,)
        ).fetchone()
    return json.loads(row["metadata"]), row["rev"]


def set_row(store, item_id, **values):
    with store.write() as conn:
        for key, value in values.items():
            conn.execute(f"update items set {key} = ? where id = ?", (value, item_id))


def test_old_images_lose_their_bars_and_new_ones_are_fetched(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    kept = processed(store, "https://a.dev/kept", "Kept")
    thumbs.path(kept).parent.mkdir(parents=True)
    Image.open(__import__("io").BytesIO(barred())).save(thumbs.path(kept), "WEBP")
    set_row(store, kept, metadata=json.dumps({"thumb": "old"}))
    remote = processed(store, "https://a.dev/remote", "Remote")
    set_row(store, remote, thumbnail_url="https://cdn.example.com/r.jpg")
    bare = processed(store, "https://a.dev/bare", "Bare")
    camera = FakeCamera(image_bytes(1280, 800, "PNG"))
    pipeline = Pipeline(
        lambda job: None,
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=ImageFetcher(
            {"https://cdn.example.com/r.jpg": ("image/jpeg", image_bytes(300, 600))}
        ),
        camera=camera,
    )
    _, rev_before = metadata(store, bare)

    assert ThumbnailBackfill(store, thumbs, pipeline).run_once() == 3

    meta, _ = metadata(store, kept)
    assert Image.open(thumbs.path(kept)).size == (480, 270)
    assert meta["thumb"] == thumbs.version(kept) and meta["thumb_ratio"] == 1.778
    assert metadata(store, remote)[0]["thumb_ratio"] == 0.5
    bare_meta, rev_after = metadata(store, bare)
    assert bare_meta["thumb_shot"] is True and rev_after > rev_before
    assert camera.shots == ["https://a.dev/bare"]


def test_the_pass_runs_once(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    processed(store, "https://a.dev/bare", "Bare")
    camera = FakeCamera(None)
    pipeline = Pipeline(
        lambda job: None,
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=ImageFetcher({}),
        camera=camera,
    )
    backfill = ThumbnailBackfill(store, thumbs, pipeline)

    backfill.run_once()
    backfill.run_once()

    assert camera.shots == ["https://a.dev/bare"]
