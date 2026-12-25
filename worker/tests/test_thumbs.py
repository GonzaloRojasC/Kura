"""Thumbnails are kept on the PC, compressed, because social CDN links expire (phase 7, S1)."""

import io

from PIL import Image
from starlette.testclient import TestClient

from kura_worker.extract import Extraction
from kura_worker.extract.fetch import FetchedPage, HttpStatusError
from kura_worker.pipeline import Pipeline
from kura_worker.queue import ClaimedJob
from kura_worker.server import create_app
from kura_worker.synthesis import Synthesis
from kura_worker.thumbs import ThumbnailStore

IMAGE_URL = "https://cdn.example.com/cover.jpg"


def image_bytes(width=1280, height=720, fmt="JPEG") -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (255, 85, 0)).save(buffer, fmt)
    return buffer.getvalue()


class ImageFetcher:
    def __init__(self, answers):
        self.answers = answers
        self.seen = []

    def get(self, url, accept="text/html"):
        self.seen.append((url, accept))
        answer = self.answers[url]
        if isinstance(answer, int):
            raise HttpStatusError(answer, f"HTTP {answer}")
        content_type, body = answer
        return FetchedPage(url=url, content_type=content_type, body=body)


class NoSynthesis:
    def synthesize(self, url, extraction):
        return Synthesis(
            summary="A summary.", key_points=[], tags=[], content_type="other"
        )


def claimed(item_id="item-1", preview=None) -> ClaimedJob:
    return ClaimedJob(
        1,
        item_id,
        "https://example.com/a",
        "https://example.com/a",
        "article",
        1,
        preview,
    )


def test_a_saved_thumbnail_is_a_small_webp(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")

    version = thumbs.save("item-1", image_bytes())

    saved = Image.open(thumbs.path("item-1"))
    assert saved.format == "WEBP"
    assert saved.width == 640 and saved.height == 360
    assert version and len(version) == 12


def test_a_small_image_is_not_enlarged(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")

    thumbs.save("item-1", image_bytes(300, 400, "PNG"))

    assert Image.open(thumbs.path("item-1")).size == (300, 400)


def test_the_pipeline_keeps_the_extracted_thumbnail(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    fetcher = ImageFetcher({IMAGE_URL: ("image/jpeg", image_bytes())})
    pipeline = Pipeline(
        lambda job: Extraction(thumbnail_url=IMAGE_URL),
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=fetcher,
    )

    result = pipeline(claimed())

    assert result.metadata["thumb"] == thumbs.version("item-1")
    assert thumbs.path("item-1").exists()
    assert fetcher.seen[0][1].startswith("image/")


def test_the_pipeline_falls_back_to_the_preview_the_phone_sent(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    fetcher = ImageFetcher({IMAGE_URL: ("image/jpeg", image_bytes())})
    pipeline = Pipeline(
        lambda job: Extraction(), NoSynthesis(), thumbs=thumbs, fetcher=fetcher
    )

    result = pipeline(claimed(preview=IMAGE_URL))

    assert "thumb" in result.metadata


def test_a_thumbnail_that_cannot_be_kept_never_fails_the_job(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    for answer in (404, ("text/html", b"<html>"), ("image/jpeg", b"not an image")):
        fetcher = ImageFetcher({IMAGE_URL: answer})
        pipeline = Pipeline(
            lambda job: Extraction(thumbnail_url=IMAGE_URL),
            NoSynthesis(),
            thumbs=thumbs,
            fetcher=fetcher,
        )

        result = pipeline(claimed())

        assert "thumb" not in result.metadata
    assert not thumbs.path("item-1").exists()


def test_prune_drops_thumbnails_of_deleted_items(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    kept = store.capture("https://example.com/kept", "web").item["id"]
    thumbs.save(kept, image_bytes())
    thumbs.save("gone-item", image_bytes())

    thumbs.prune(store)

    assert thumbs.path(kept).exists()
    assert not thumbs.path("gone-item").exists()


def test_the_api_serves_a_saved_thumbnail(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    item_id = store.capture("https://example.com/a", "web").item["id"]
    thumbs.save(item_id, image_bytes())
    client = TestClient(
        create_app(store, thumbs=thumbs),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
    )

    response = client.get(f"/api/thumbs/{item_id}")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/webp"
    assert "max-age" in response.headers["cache-control"]
    assert client.get("/api/thumbs/missing").status_code == 404


def test_a_device_on_the_network_needs_its_token_for_thumbnails(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    item_id = store.capture("https://example.com/a", "web").item["id"]
    thumbs.save(item_id, image_bytes())
    remote = TestClient(
        create_app(store, thumbs=thumbs), client=("192.168.1.35", 50000)
    )

    assert remote.get(f"/api/thumbs/{item_id}").status_code == 401


def test_thumbnail_ids_cannot_escape_the_folder(store, tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    client = TestClient(
        create_app(store, thumbs=thumbs),
        base_url="http://127.0.0.1:8765",
        client=("127.0.0.1", 50000),
    )

    assert client.get("/api/thumbs/..%2Fkura.db").status_code == 404


def test_only_common_web_image_formats_are_decoded(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")

    try:
        thumbs.save("item-1", image_bytes(fmt="TIFF"))
    except OSError:
        pass
    else:
        raise AssertionError("a TIFF file should be refused")
    assert not thumbs.path("item-1").exists()
