"""LAN addresses and the mDNS announcement, with a fake zeroconf (no sockets)."""

import logging
from types import SimpleNamespace
from typing import ClassVar

from kura_worker import cli
from kura_worker.discovery import Announcer, lan_addresses

PC_ID = "0123456789abcdef0123456789abcdef"


def adapters(*ips):
    return [SimpleNamespace(ips=[SimpleNamespace(ip=ip, is_IPv4=True) for ip in ips])]


class FakeZeroconf:
    created: ClassVar[list["FakeZeroconf"]] = []

    def __init__(self, **options):
        self.options = options
        self.events = []
        FakeZeroconf.created.append(self)

    def register_service(self, info, allow_name_change=False):
        self.info = info
        self.events.append("register")

    def unregister_service(self, info):
        self.events.append("unregister")

    def close(self):
        self.events.append("close")


def announcer(addresses, factory=FakeZeroconf):
    FakeZeroconf.created = []
    return Announcer(PC_ID, "DESK", 9000, lambda: addresses, factory, interval=3600)


def test_lan_addresses_skip_loopback_link_local_tailscale_and_ipv6():
    found = lan_addresses(
        lambda: [
            *adapters("127.0.0.1", "169.254.3.4", "100.64.0.1", "100.127.255.254"),
            *adapters("192.168.1.5", "10.0.0.7", "192.168.1.5"),
            SimpleNamespace(ips=[SimpleNamespace(ip=("fe80::1", 0, 0), is_IPv4=False)]),
        ]
    )

    assert found == ["192.168.1.5", "10.0.0.7"]


def test_the_pc_is_announced_with_its_id_and_withdrawn_on_close():
    service = announcer(["192.168.1.5"])

    service.start()
    service.close()

    [zeroconf] = FakeZeroconf.created
    assert zeroconf.options["interfaces"] == ["192.168.1.5"]
    assert zeroconf.info.type == "_kura._tcp.local."
    assert zeroconf.info.port == 9000
    assert zeroconf.info.parsed_addresses() == ["192.168.1.5"]
    assert zeroconf.info.properties == {
        b"id": PC_ID.encode(),
        b"v": b"1",
        b"name": b"DESK",
    }
    assert zeroconf.events == ["register", "unregister", "close"]


def test_a_new_address_is_announced_again():
    addresses = ["192.168.1.5"]
    service = announcer(addresses)
    service.start()
    service.refresh()

    addresses[0] = "192.168.1.77"
    service.refresh()
    service.close()

    old, new = FakeZeroconf.created
    assert old.events == ["register", "unregister", "close"]
    assert new.info.parsed_addresses() == ["192.168.1.77"]


def test_a_failing_mdns_only_logs_a_warning(caplog):
    def broken(**options):
        raise OSError("no multicast")

    service = announcer(["192.168.1.5"], broken)
    with caplog.at_level(logging.WARNING):
        service.start()
    service.close()

    assert "mDNS" in caplog.text


class FakeSocket:
    def __init__(self, *args):
        self.bound = None

    def setsockopt(self, *args):
        pass

    def bind(self, address):
        self.bound = address

    def set_inheritable(self, value):
        pass


def test_the_server_listens_on_the_lan_unless_turned_off(monkeypatch):
    monkeypatch.setattr(cli.socket, "socket", FakeSocket)

    on = [s.bound for s in cli.open_sockets(9000, lan=True)]
    off = [s.bound for s in cli.open_sockets(9000, lan=False)]

    assert ("0.0.0.0", 9000) in on
    assert off == [("127.0.0.1", 9000)]
