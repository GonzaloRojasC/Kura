"""Screenshots of pages without an image (Edge headless, throwaway profile)."""

from pathlib import Path

from kura_worker.screenshot import EdgeCamera


class FakeEdge:
    def __init__(self, write=b"\x89PNG fake", fail=None):
        self.write = write
        self.fail = fail
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append(command)
        if self.fail:
            raise self.fail
        if self.write:
            shot = next(
                arg for arg in command if arg.startswith("--screenshot=")
            ).split("=", 1)[1]
            Path(shot).write_bytes(self.write)


def test_the_shot_is_taken_headless_with_a_throwaway_profile():
    edge = FakeEdge()
    camera = EdgeCamera(Path("msedge.exe"), run=edge, is_public=lambda url: True)

    assert camera.capture("https://example.com/a") == b"\x89PNG fake"
    [command] = edge.commands
    assert "--headless=new" in command and "--disable-extensions" in command
    profile = next(arg for arg in command if arg.startswith("--user-data-dir="))
    assert not Path(profile.split("=", 1)[1]).exists()  # nothing is kept
    assert command[-1] == "https://example.com/a"


def test_private_or_odd_addresses_are_never_opened():
    edge = FakeEdge()
    camera = EdgeCamera(Path("msedge.exe"), run=edge)

    assert camera.capture("http://127.0.0.1:8765/api/items") is None
    assert camera.capture("http://192.168.1.1/") is None
    assert camera.capture("file:///C:/Windows/win.ini") is None
    assert edge.commands == []


def test_no_edge_or_a_failure_means_no_picture():
    assert (
        EdgeCamera(None, run=FakeEdge(), is_public=lambda url: True).capture(
            "https://example.com"
        )
        is None
    )
    assert not EdgeCamera(None).available
    camera = EdgeCamera(
        Path("msedge.exe"),
        run=FakeEdge(fail=TimeoutError()),
        is_public=lambda url: True,
    )
    assert camera.capture("https://example.com") is None
    assert (
        EdgeCamera(
            Path("msedge.exe"), run=FakeEdge(write=None), is_public=lambda url: True
        ).capture("https://example.com")
        is None
    )


import socket
import threading

from kura_worker.screenshot import GuardProxy


def _echo_server():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        conn.sendall(b"hello")
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    return server


def _ask(port, request: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
        conn.sendall(request)
        data = b""
        while chunk := conn.recv(4096):
            data += chunk
        return data


def test_the_proxy_refuses_private_addresses_for_tunnels_and_plain_requests():
    with GuardProxy() as proxy:
        assert b" 403 " in _ask(
            proxy.port, b"CONNECT 127.0.0.1:443 HTTP/1.1\r\nHost: 127.0.0.1:443\r\n\r\n"
        )
        assert b" 403 " in _ask(
            proxy.port, b"GET http://192.168.1.1/ HTTP/1.1\r\nHost: 192.168.1.1\r\n\r\n"
        )
        assert b" 403 " in _ask(proxy.port, b"CONNECT localhost:8765 HTTP/1.1\r\n\r\n")


def test_the_proxy_tunnels_to_allowed_addresses():
    target = _echo_server()
    port = target.getsockname()[1]
    with GuardProxy(is_allowed=lambda ip: True) as proxy:
        reply = _ask(proxy.port, f"CONNECT 127.0.0.1:{port} HTTP/1.1\r\n\r\n".encode())
    assert reply.startswith(b"HTTP/1.1 200") and reply.endswith(b"hello")


def test_edge_sends_every_request_through_the_guard():
    edge = FakeEdge()
    camera = EdgeCamera(Path("msedge.exe"), run=edge, is_public=lambda url: True)

    camera.capture("https://example.com/a")

    [command] = edge.commands
    proxy = next(arg for arg in command if arg.startswith("--proxy-server="))
    assert proxy.startswith("--proxy-server=http://127.0.0.1:")
    # Chrome skips the proxy for loopback unless told otherwise.
    assert "--proxy-bypass-list=<-loopback>" in command
