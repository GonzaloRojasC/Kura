"""Finding this PC on the home network: its LAN addresses and its mDNS name.

The server announces `_kura._tcp.local.` so a paired phone finds it even after
the address changed. mDNS is a convenience: any failure is logged and the server
keeps serving.
"""

import ipaddress
import logging
import socket
import threading
from collections.abc import Callable

import ifaddr
from zeroconf import IPVersion, ServiceInfo, Zeroconf

log = logging.getLogger(__name__)

SERVICE_TYPE = "_kura._tcp.local."
# Carrier-grade NAT, which Tailscale uses: not the home network.
CGNAT = ipaddress.ip_network("100.64.0.0/10")
REFRESH_SECONDS = 30.0


def lan_addresses(adapters: Callable = ifaddr.get_adapters) -> list[str]:
    """This computer's IPv4 addresses that a device on the same network can reach."""
    try:
        found = [ip.ip for adapter in adapters() for ip in adapter.ips if ip.is_IPv4]
    except OSError:
        log.warning("Could not read the network adapters", exc_info=True)
        return []
    usable = []
    for text in dict.fromkeys(found):
        address = ipaddress.ip_address(text)
        if not (
            address.is_loopback
            or address.is_link_local
            or address.is_unspecified
            or address in CGNAT
        ):
            usable.append(text)
    return usable


class Announcer:
    """Keeps the mDNS announcement in step with the current LAN addresses."""

    def __init__(
        self,
        pc_id: str,
        name: str,
        port: int,
        addresses: Callable[[], list[str]],
        factory: Callable[..., Zeroconf] = Zeroconf,
        interval: float = REFRESH_SECONDS,
    ) -> None:
        self._pc_id = pc_id
        self._name = name
        self._port = port
        self._addresses = addresses
        self._factory = factory
        self._interval = interval
        self._announced: list[str] | None = None
        self._zeroconf: Zeroconf | None = None
        self._info: ServiceInfo | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self.refresh()
        self._thread = threading.Thread(
            target=self._watch, name="kura-mdns", daemon=True
        )
        self._thread.start()

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
        self._withdraw()

    def refresh(self) -> None:
        """Announces again when the addresses changed (Wi-Fi joined, new lease)."""
        try:
            addresses = list(self._addresses())
            if addresses == self._announced:
                return
            self._withdraw()
            if addresses:
                self._announce(addresses)
            else:
                log.warning("mDNS: no LAN address yet, phones cannot find this PC")
            self._announced = addresses
        except Exception:
            log.warning("mDNS announcement failed", exc_info=True)
            self._withdraw()

    def _announce(self, addresses: list[str]) -> None:
        short = self._pc_id[:12]
        self._info = ServiceInfo(
            SERVICE_TYPE,
            f"Kura-{short}.{SERVICE_TYPE}",
            port=self._port,
            properties={"id": self._pc_id, "v": "1", "name": self._name},
            server=f"kura-{short}.local.",
            addresses=[socket.inet_aton(a) for a in addresses],
        )
        self._zeroconf = self._factory(
            interfaces=addresses, ip_version=IPVersion.V4Only
        )
        self._zeroconf.register_service(self._info, allow_name_change=True)

    def _withdraw(self) -> None:
        zeroconf, self._zeroconf = self._zeroconf, None
        self._announced = None
        if zeroconf is None:
            return
        try:
            zeroconf.unregister_service(self._info)
        except Exception:
            log.warning("mDNS: could not withdraw the announcement", exc_info=True)
        finally:
            zeroconf.close()

    def _watch(self) -> None:
        while not self._stop.wait(self._interval):
            self.refresh()
