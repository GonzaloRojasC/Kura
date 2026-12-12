"""Stand-ins for the network, fed from recorded fixtures."""

from pathlib import Path

from kura_worker.extract.fetch import FetchedPage, HttpStatusError

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_bytes(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


class FakeFetcher:
    """Answers each URL with a canned page; unknown URLs are 404."""

    def __init__(self, pages: dict[str, FetchedPage]) -> None:
        self.pages = pages
        self.requested: list[str] = []
        self.errors: dict[str, Exception] = {}

    def get(self, url: str, accept: str = "") -> FetchedPage:
        self.requested.append(url)
        if url in self.errors:
            raise self.errors[url]
        if url not in self.pages:
            raise HttpStatusError(404, "The page was not found (HTTP 404).")
        return self.pages[url]


def html_page(url: str, fixture: str) -> FetchedPage:
    return FetchedPage(url=url, content_type="text/html", body=fixture_bytes(fixture))
