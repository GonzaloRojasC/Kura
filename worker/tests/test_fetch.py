"""SafeFetcher against a real HTTP server on 127.0.0.1 (no internet needed)."""

import ipaddress
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import httpx
import pytest

from kura_worker.errors import PermanentJobError
from kura_worker.extract.fetch import (
    BlockedAddressError,
    HttpStatusError,
    SafeFetcher,
    TransientHttpError,
    is_public_address,
)

PAGE = b"<html><head><title>Hi</title></head><body><p>Hello</p></body></html>"


class Handler(BaseHTTPRequestHandler):
    hits: ClassVar[list[str]] = []

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        Handler.hits.append(self.path)
        if self.path == "/ok":
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/big":
            self._send(200, b"x" * 50_000, "text/html")
        elif self.path == "/slow":
            time.sleep(2)
            self._send(200, PAGE, "text/html")
        elif self.path == "/to-ok":
            self._redirect("/ok")
        elif self.path == "/to-private":
            self._redirect("http://10.255.255.1/secret")
        elif self.path == "/gone":
            self._send(404, b"not here", "text/plain")
        elif self.path == "/busy":
            self._send(503, b"busy", "text/plain")
        else:
            self._send(500, b"?", "text/plain")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture(scope="module")
def server() -> Iterator[str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


@pytest.fixture
def loopback_fetcher() -> SafeFetcher:
    # Only for these tests: the server lives on loopback, which the real fetcher refuses.
    return SafeFetcher(is_allowed=lambda ip: ip.is_loopback, max_bytes=10_000)


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.1",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fc00::1",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
        "::127.0.0.1",
        "64:ff9b::7f00:1",
        "64:ff9b::a00:1",
    ],
)
def test_private_local_and_special_addresses_are_not_public(address):
    assert is_public_address(ipaddress.ip_address(address)) is False


@pytest.mark.parametrize("address", ["8.8.8.8", "1.1.1.1", "2606:4700:4700::1111"])
def test_internet_addresses_are_public(address):
    assert is_public_address(ipaddress.ip_address(address)) is True


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_the_default_fetcher_never_connects_to_local_addresses(server, host):
    Handler.hits.clear()
    url = server.replace("127.0.0.1", host) + "/ok"

    with pytest.raises(BlockedAddressError) as error:
        SafeFetcher().get(url)

    assert isinstance(error.value, PermanentJobError)
    assert "private or local" in str(error.value)
    assert Handler.hits == []


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://example.com/a", "http://0177.0.0.1/"]
)
def test_only_http_and_https_links_are_fetched(url):
    with pytest.raises(PermanentJobError):
        SafeFetcher().get(url)


def test_a_page_is_returned_with_its_final_url_and_type(server, loopback_fetcher):
    page = loopback_fetcher.get(server + "/to-ok")

    assert page.url == server + "/ok"
    assert page.content_type == "text/html"
    assert page.body == PAGE


def test_a_redirect_to_a_private_address_is_refused(server, loopback_fetcher):
    with pytest.raises(BlockedAddressError):
        loopback_fetcher.get(server + "/to-private")


def test_a_body_over_the_size_limit_is_refused(server, loopback_fetcher):
    with pytest.raises(PermanentJobError, match="larger than"):
        loopback_fetcher.get(server + "/big")


def test_a_slow_server_times_out_and_can_be_retried(server):
    fetcher = SafeFetcher(is_allowed=lambda ip: ip.is_loopback, timeout=0.5)

    with pytest.raises(httpx.TimeoutException):
        fetcher.get(server + "/slow")


def test_a_missing_page_fails_for_good_with_its_status(server, loopback_fetcher):
    with pytest.raises(HttpStatusError) as error:
        loopback_fetcher.get(server + "/gone")

    assert error.value.status == 404
    assert isinstance(error.value, PermanentJobError)
    assert "404" in str(error.value)


def test_a_busy_server_is_retried_later(server, loopback_fetcher):
    with pytest.raises(TransientHttpError) as error:
        loopback_fetcher.get(server + "/busy")

    assert not isinstance(error.value, PermanentJobError)
    assert "503" in str(error.value)
