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


def barred(width=480, height=360, picture=(480, 270), fmt="JPEG") -> bytes:
    """A 4:3 frame with black bars above and below a picture (YouTube's hqdefault)."""
    canvas = Image.new("RGB", (width, height), (0, 0, 0))
    canvas.paste(
        Image.new("RGB", picture, (200, 60, 30)),
        ((width - picture[0]) // 2, (height - picture[1]) // 2),
    )
    buffer = io.BytesIO()
    canvas.save(buffer, fmt)
    return buffer.getvalue()


def test_black_bars_around_the_picture_are_cut(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")

    thumbs.save("item-1", barred())
    thumbs.save("item-2", barred(360, 480, picture=(200, 480)))

    assert Image.open(thumbs.path("item-1")).size == (480, 270)
    assert Image.open(thumbs.path("item-2")).size == (200, 480)


def test_a_dark_picture_is_not_cut_away(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    buffer = io.BytesIO()
    Image.new("RGB", (400, 300), (0, 0, 0)).save(buffer, "PNG")

    thumbs.save("item-1", buffer.getvalue())

    assert Image.open(thumbs.path("item-1")).size == (400, 300)


def test_the_ratio_of_the_kept_image_is_known(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    thumbs.save("item-1", barred())

    assert thumbs.ratio("item-1") == 1.778
    assert thumbs.ratio("missing") is None


def test_the_pipeline_records_the_image_ratio(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    fetcher = ImageFetcher({IMAGE_URL: ("image/jpeg", image_bytes(300, 600))})
    pipeline = Pipeline(
        lambda job: Extraction(thumbnail_url=IMAGE_URL),
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=fetcher,
    )

    assert pipeline(claimed()).metadata["thumb_ratio"] == 0.5


def test_youtube_uses_the_large_frame_when_there_is_one(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    hq = "https://i.ytimg.com/vi/abc/hqdefault.jpg"
    big = "https://i.ytimg.com/vi/abc/maxresdefault.jpg"
    fetcher = ImageFetcher(
        {big: ("image/jpeg", image_bytes(1280, 720)), hq: ("image/jpeg", barred())}
    )
    pipeline = Pipeline(
        lambda job: Extraction(thumbnail_url=hq),
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=fetcher,
    )

    pipeline(claimed())

    assert fetcher.seen[0][0] == big
    assert Image.open(thumbs.path("item-1")).size == (640, 360)


def test_youtube_falls_back_when_the_large_frame_is_missing(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    hq = "https://i.ytimg.com/vi/abc/hqdefault.jpg"
    big = "https://i.ytimg.com/vi/abc/maxresdefault.jpg"
    # YouTube answers a missing frame with a tiny gray placeholder.
    fetcher = ImageFetcher(
        {big: ("image/jpeg", image_bytes(120, 90)), hq: ("image/jpeg", barred())}
    )
    pipeline = Pipeline(
        lambda job: Extraction(thumbnail_url=hq),
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=fetcher,
    )

    pipeline(claimed())

    assert Image.open(thumbs.path("item-1")).size == (480, 270)


class FakeCamera:
    def __init__(self, data=None):
        self.data = data
        self.shots = []

    def capture(self, url):
        self.shots.append(url)
        return self.data


def test_a_page_without_an_image_gets_a_screenshot(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    camera = FakeCamera(image_bytes(1280, 800, "PNG"))
    pipeline = Pipeline(
        lambda job: Extraction(),
        NoSynthesis(),
        thumbs=thumbs,
        fetcher=ImageFetcher({}),
        camera=camera,
    )

    result = pipeline(claimed())

    assert camera.shots == ["https://example.com/a"]
    assert result.metadata["thumb"] == thumbs.version("item-1")
    assert result.metadata["thumb_shot"] is True


def test_social_posts_are_never_screenshotted(tmp_path):
    camera = FakeCamera(image_bytes())
    pipeline = Pipeline(
        lambda job: Extraction(),
        NoSynthesis(),
        thumbs=ThumbnailStore(tmp_path),
        fetcher=ImageFetcher({}),
        camera=camera,
    )
    job = ClaimedJob(
        1,
        "item-1",
        "https://www.facebook.com/p/1",
        "https://www.facebook.com/p/1",
        "facebook",
        1,
        None,
    )

    assert "thumb" not in pipeline(job).metadata
    assert camera.shots == []


def test_a_failed_screenshot_only_means_no_image(tmp_path):
    pipeline = Pipeline(
        lambda job: Extraction(),
        NoSynthesis(),
        thumbs=ThumbnailStore(tmp_path),
        fetcher=ImageFetcher({}),
        camera=FakeCamera(None),
    )

    assert "thumb" not in pipeline(claimed()).metadata


def test_a_dark_area_on_one_side_only_is_kept(tmp_path):
    thumbs = ThumbnailStore(tmp_path / "thumbs")
    canvas = Image.new("RGB", (400, 400), (0, 0, 0))
    canvas.paste(
        Image.new("RGB", (400, 200), (200, 60, 30)), (0, 200)
    )  # black upper half
    buffer = io.BytesIO()
    canvas.save(buffer, "PNG")

    thumbs.save("item-1", buffer.getvalue())

    assert Image.open(thumbs.path("item-1")).size == (400, 400)
