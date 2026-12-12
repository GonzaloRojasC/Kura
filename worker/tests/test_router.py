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
        item_id=uuid.uuid4(),
        owner_id=uuid.uuid4(),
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
