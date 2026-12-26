import uuid

from kura_worker.extract.fetch import FetchedPage
from kura_worker.extract.router import ContentExtractor
from kura_worker.extract.youtube import oembed_url
from kura_worker.queue import ClaimedJob

from .fakes import FakeFetcher, fixture_bytes, html_page
from .test_youtube_extractor import SPANISH, FakeTranscripts


def job(source: str, canonical_url: str) -> ClaimedJob:
    return ClaimedJob(
        job_id=1,
        item_id=str(uuid.uuid4()),
        url=canonical_url + "?utm_source=share",
        canonical_url=canonical_url,
        source=source,
        attempts=1,
    )


def test_youtube_videos_use_the_youtube_extractor():
    watch = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    oembed = FetchedPage(
        oembed_url(watch), "application/json", fixture_bytes("youtube_oembed.json")
    )
    extract = ContentExtractor(
        FakeFetcher({oembed_url(watch): oembed}), FakeTranscripts([SPANISH])
    )

    result = extract(job("youtube", watch))

    assert result.metadata["video_id"] == "dQw4w9WgXcQ"


def test_other_youtube_pages_and_every_other_source_are_read_as_web_pages():
    channel = "https://www.youtube.com/@cocinafacil"
    article = "https://blog.example.com/enlaces"
    fetcher = FakeFetcher(
        {
            channel: html_page(channel, "social_post.html"),
            article: html_page(article, "article.html"),
        }
    )
    extract = ContentExtractor(fetcher, FakeTranscripts())

    assert extract(job("youtube", channel)).metadata["site_name"] == "Instagram"
    assert extract(job("article", article)).author == "Lucía Fernández"
    # The canonical URL is fetched, without tracking parameters.
    assert fetcher.requested == [channel, article]


def test_video_sources_are_transcribed_when_a_downloader_is_set():
    from .test_video_extractor import INFO, FakeDownloader, FakeTranscriber

    reel = "https://www.instagram.com/reel/abc/"
    article = "https://blog.example.com/enlaces"
    fetcher = FakeFetcher({article: html_page(article, "article.html")})
    downloader = FakeDownloader(INFO)
    extract = ContentExtractor(
        fetcher, FakeTranscripts(), downloader, FakeTranscriber()
    )

    assert extract(job("instagram", reel)).metadata["transcript"] == "local"
    # Articles never go through yt-dlp.
    assert extract(job("article", article)).author == "Lucía Fernández"
    assert len(downloader.folders) == 1


def test_youtube_videos_without_captions_are_transcribed():
    from .test_video_extractor import INFO, FakeDownloader, FakeTranscriber

    watch = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    oembed = FetchedPage(
        oembed_url(watch), "application/json", fixture_bytes("youtube_oembed.json")
    )
    downloader = FakeDownloader(INFO)
    extract = ContentExtractor(
        FakeFetcher({oembed_url(watch): oembed}),
        FakeTranscripts(),
        downloader,
        FakeTranscriber(),
    )

    result = extract(job("youtube", watch))

    assert result.content_md == "hola a todos"
    assert result.language == "es"
    assert result.metadata["captions"] == "none"
    assert result.metadata["transcript"] == "local"
    assert not downloader.folders[0].exists()


def test_youtube_videos_with_captions_are_not_downloaded():
    from .test_video_extractor import INFO, FakeDownloader, FakeTranscriber

    watch = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    oembed = FetchedPage(
        oembed_url(watch), "application/json", fixture_bytes("youtube_oembed.json")
    )
    downloader = FakeDownloader(INFO)
    extract = ContentExtractor(
        FakeFetcher({oembed_url(watch): oembed}),
        FakeTranscripts([SPANISH]),
        downloader,
        FakeTranscriber(),
    )

    assert extract(job("youtube", watch)).metadata["captions"] != "none"
    assert downloader.folders == []


def test_social_titles_are_cleaned_for_their_source_only():
    url = "https://www.instagram.com/p/abc123/"
    fetcher = FakeFetcher({url: html_page(url, "social_post.html")})
    extract = ContentExtractor(fetcher, FakeTranscripts([]))

    post = extract(job("instagram", url))
    same_page_as_web = extract(job("web", url))

    assert (post.title, post.author) == ("Arroz que no se pega", "Chef Ana")
    assert same_page_as_web.title.startswith("Chef Ana en Instagram")


def test_with_transcription_off_nothing_is_downloaded():
    from .test_video_extractor import INFO, FakeDownloader, FakeTranscriber

    reel = "https://www.instagram.com/reel/abc/"
    watch = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    oembed = FetchedPage(
        oembed_url(watch), "application/json", fixture_bytes("youtube_oembed.json")
    )
    fetcher = FakeFetcher(
        {reel: html_page(reel, "social_post.html"), oembed_url(watch): oembed}
    )
    downloader = FakeDownloader(INFO)
    extract = ContentExtractor(
        fetcher,
        FakeTranscripts(),
        downloader,
        FakeTranscriber(),
        enabled=lambda: False,
    )

    post = extract(job("instagram", reel))
    video = extract(job("youtube", watch))

    assert downloader.folders == []
    assert "transcript" not in post.metadata
    assert video.metadata["captions"] == "none"
    assert "transcript" not in video.metadata
