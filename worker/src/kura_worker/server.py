"""The PC's HTTP API (see the API contract in odd/tasks/phase-3-local-first.md).

Requests from the loopback address need no token; any other request needs
`Authorization: Bearer <device token>` of a paired device, except `POST /api/pair`,
which trades a one-time pairing code for that token, and `POST /api/hello` and
`POST /api/pair/hello`, where the PC proves who it is before a phone sends its token
or pairing code. Managing pairing and devices
is loopback only. The contract is in odd/tasks/phase-4-connection.md. Browsers add an `Origin` header to
cross-site requests, so a loopback request from a page that is not one of our
apps is refused: a random web page cannot drive the API through the user's
browser.
"""

import hmac
import ipaddress
import json
import os
import secrets
import socket
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from .config import DEFAULT_PORT
from .discovery import lan_addresses as find_lan_addresses
from .store import PREVIEW_COLUMNS, ItemNotFoundError, NotFailedError, Store
from .urls import InvalidUrlError

ALLOWED_ORIGINS = [
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
    "capacitor://localhost",
    "http://localhost",
    "https://localhost",
    "http://localhost:3000",
]
CAPTURE_ORIGINS = frozenset({"desktop", "android", "ios", "extension", "web"})
TOKEN_FILE = "token"
LEGACY_DEVICE_NAME = "Legacy device"
MAX_FAILED_PAIRINGS = 5
PAIRING_BLOCK = timedelta(minutes=5)
MAX_DEVICE_NAME = 100
# Pairing and hello bodies are tiny and open to the LAN, so cap what they read.
MAX_PAIR_BODY = 4096
OPEN_POSTS = frozenset({"/api/pair", "/api/pair/hello", "/api/hello"})
NONCE_LENGTHS = range(16, 129)
MAX_PREVIEW_TEXT = 500
# A cut address is a broken one, and image CDN links are long: over this, drop it.
MAX_THUMBNAIL_URL = 2048


def import_legacy_token(store: Store, data_dir: Path) -> None:
    """Keeps a phone paired with the old single token file working."""
    path = data_dir / TOKEN_FILE
    if path.exists():
        store.ensure_legacy_device(
            LEGACY_DEVICE_NAME, path.read_text(encoding="utf-8").strip()
        )


def pairing_payload(
    store: Store, name: str, port: int, addresses: list[str]
) -> dict[str, str]:
    """A new pairing code and the JSON string the QR carries."""
    code, expires_at, key = store.create_pairing_code()
    qr = {
        "kura": 1,
        "pc": store.pc_id,
        "name": name,
        "port": port,
        "addrs": addresses,
        "code": code,
        "key": key,
    }
    return {
        "code": code,
        "expires_at": expires_at,
        "qr": json.dumps(qr, separators=(",", ":"), ensure_ascii=False),
    }


def load_or_create_token(data_dir: Path) -> str:
    """The legacy token, created on first use in a file only the owner may read."""
    path = data_dir / TOKEN_FILE
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
        # A blank file (a crash right after creating it, or a truncation) must
        # never become an empty token that any "Bearer " header would match.
        path.unlink()
    data_dir.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    # Created private from the start where the OS honors modes (Windows does not;
    # there the data directory under the user's profile is already private).
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(token + "\n")
    return token


LOOPBACK_HOSTNAMES = frozenset({"127.0.0.1", "localhost", "[::1]", "::1"})


def host_name(host_header: str) -> str:
    """The hostname of a Host header, without the port; IPv6 keeps its brackets."""
    host = host_header.strip().lower()
    if host.startswith("["):
        return host[: host.find("]") + 1]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def is_loopback(host: str | None) -> bool:
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_loopback


class AuthMiddleware:
    def __init__(self, app: ASGIApp, store: Store) -> None:
        self.app = app
        self.store = store

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope["headers"]
        }
        if await self._has_token(headers.get("authorization", "")):
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        if client and is_loopback(client[0]):
            # A page whose name was rebound to 127.0.0.1 sends same-origin
            # requests with its own name in Host and no Origin header.
            if host_name(headers.get("host", "")) not in LOOPBACK_HOSTNAMES:
                response = JSONResponse({"error": "forbidden_host"}, status_code=403)
                await response(scope, receive, send)
                return
            origin = headers.get("origin")
            if origin is None or origin in ALLOWED_ORIGINS:
                await self.app(scope, receive, send)
                return
            response = JSONResponse({"error": "forbidden_origin"}, status_code=403)
        elif scope["method"] == "POST" and scope["path"] in OPEN_POSTS:
            await self.app(scope, receive, send)
            return
        else:
            response = JSONResponse({"error": "unauthorized"}, status_code=401)
        await response(scope, receive, send)

    async def _has_token(self, header: str) -> bool:
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "bearer":
            return False
        return await run_in_threadpool(self.store.verify_token, value.strip())


def is_text(value: object) -> bool:
    """A string that can be stored: JSON allows lone surrogates, UTF-8 does not."""
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def local_address(scope: Scope) -> str | None:
    """`host:port` of the socket that accepted this connection, IPv4 as IPv4.

    Signed into the hello proof, so an impostor relaying it from another address
    is found out. Never taken from the Host header, which the caller chooses.
    """
    host, port = scope.get("server") or (None, None)
    if not host or port is None:
        return None
    return f"{host.removeprefix('::ffff:')}:{port}"


def is_nonce(value: object) -> bool:
    return is_text(value) and len(value) in NONCE_LENGTHS


def sign_address(key: bytes, nonce: str, pc_id: str, address: str) -> str:
    """The proof of both hellos: this PC, for this nonce, at this address."""
    return hmac.new(key, f"{nonce}:{pc_id}:{address}".encode(), "sha256").hexdigest()


class PairingLimiter:
    """Blocks an address for a while after too many wrong pairing codes.

    An attempt counts as soon as it starts, so parallel guesses cannot slip past;
    a right code forgets the address.
    """

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        # address -> (attempts, when they are forgotten)
        self._attempts: dict[str, tuple[int, datetime]] = {}

    def allow(self, address: str) -> bool:
        now = self._clock()
        self._attempts = {a: v for a, v in self._attempts.items() if v[1] > now}
        count, until = self._attempts.get(address, (0, now + PAIRING_BLOCK))
        if count >= MAX_FAILED_PAIRINGS:
            return False
        if count + 1 == MAX_FAILED_PAIRINGS:
            until = now + PAIRING_BLOCK
        self._attempts[address] = (count + 1, until)
        return True

    def forget(self, address: str) -> None:
        self._attempts.pop(address, None)


def create_app(
    store: Store,
    *,
    port: int = DEFAULT_PORT,
    computer_name: str | None = None,
    lan_addresses: Callable[[], list[str]] = find_lan_addresses,
) -> Starlette:
    """Builds the API over `store`. Handlers run store calls in the threadpool."""
    name = computer_name or socket.gethostname()
    limiter = PairingLimiter(store.clock)
    # Its own count, so asking for proofs never uses up the code attempts.
    hello_limiter = PairingLimiter(store.clock)

    def error(code: str, status: int) -> JSONResponse:
        return JSONResponse({"error": code}, status_code=status)

    async def body_of(request: Request) -> dict[str, Any] | None:
        try:
            body = await request.json()
        except (ValueError, RecursionError):
            return None
        return body if isinstance(body, dict) else None

    async def small_body_of(request: Request) -> dict[str, Any] | None | bool:
        """Like `body_of`, but stops reading past MAX_PAIR_BODY bytes (False)."""
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_PAIR_BODY:
                return False
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            return None
        return body if isinstance(body, dict) else None

    def loopback_only(
        handler: Callable[[Request], Awaitable[Response]],
    ) -> Callable[[Request], Awaitable[Response]]:
        async def guarded(request: Request) -> Response:
            client = request.client
            if client is None or not is_loopback(client.host):
                return error("loopback_only", 403)
            return await handler(request)

        return guarded

    async def pairing_info(request: Request) -> Response:
        addresses = await run_in_threadpool(lan_addresses)
        return JSONResponse(
            {
                "pc_id": store.pc_id,
                "name": name,
                "port": port,
                "addresses": addresses,
            }
        )

    async def create_pairing(request: Request) -> Response:
        payload = await run_in_threadpool(
            lambda: pairing_payload(store, name, port, lan_addresses())
        )
        return JSONResponse(payload, status_code=201)

    async def pair(request: Request) -> Response:
        address = request.client.host if request.client else ""
        if not limiter.allow(address):
            return error("too_many_attempts", 429)
        body = await small_body_of(request)
        if body is False:
            return error("too_large", 413)
        body = body or {}
        code = body.get("code")
        device_name = body.get("device_name")
        if device_name is not None and not is_text(device_name):
            return error("invalid_body", 400)
        device_name = (device_name or "").strip()[:MAX_DEVICE_NAME] or "Unnamed device"
        paired = None
        if is_text(code):
            paired = await run_in_threadpool(
                store.redeem_pairing_code, code, device_name
            )
        if paired is None:
            return error("invalid_code", 400)
        limiter.forget(address)
        hello_limiter.forget(address)
        device_id, token = paired
        return JSONResponse(
            {
                "device_id": device_id,
                "token": token,
                "pc_id": store.pc_id,
                "name": name,
            },
            status_code=201,
        )

    async def pair_hello(request: Request) -> Response:
        client = request.client.host if request.client else ""
        if not hello_limiter.allow(client):
            return error("too_many_attempts", 429)
        body = await small_body_of(request)
        if body is False:
            return error("too_large", 413)
        nonce = (body or {}).get("nonce")
        address = local_address(request.scope)
        if address is None or not is_nonce(nonce):
            return error("invalid_body", 400)
        key = await run_in_threadpool(store.pairing_key)
        if key is None:
            return error("no_pairing", 404)
        pc_id = store.pc_id
        proof = sign_address(key.encode(), nonce, pc_id, address)
        return JSONResponse({"pc_id": pc_id, "proof": proof})

    async def hello(request: Request) -> Response:
        body = await small_body_of(request)
        if body is False:
            return error("too_large", 413)
        body = body or {}
        device_id, nonce = body.get("device_id"), body.get("nonce")
        address = local_address(request.scope)
        if address is None or not is_text(device_id) or not is_nonce(nonce):
            return error("invalid_body", 400)
        token_hash = await run_in_threadpool(store.device_token_hash, device_id)
        if token_hash is None:
            return error("unknown_device", 404)
        pc_id = store.pc_id
        proof = sign_address(bytes.fromhex(token_hash), nonce, pc_id, address)
        return JSONResponse({"pc_id": pc_id, "proof": proof})

    async def list_devices(request: Request) -> Response:
        devices = await run_in_threadpool(store.list_devices)
        return JSONResponse({"devices": devices})

    async def revoke_device(request: Request) -> Response:
        if not await run_in_threadpool(store.revoke_device, request.path_params["id"]):
            return error("not_found", 404)
        return Response(status_code=204)

    async def health(request: Request) -> Response:
        worker = await run_in_threadpool(store.worker_status)
        return JSONResponse({"version": __version__, "worker": worker})

    async def create_item(request: Request) -> Response:
        body = await body_of(request) or {}
        problem = _check_capture(body)
        if problem:
            return error(problem, 400)
        try:
            result = await run_in_threadpool(
                lambda: store.capture(
                    body["url"],
                    body.get("captured_from") or "web",
                    item_id=_uuid(body.get("id")),
                    preview=_preview(body),
                )
            )
        except InvalidUrlError:
            return error("invalid_url", 400)
        return JSONResponse(
            {"item": result.item, "duplicate": result.duplicate},
            status_code=200 if result.duplicate else 201,
        )

    async def list_items(request: Request) -> Response:
        try:
            limit = int(request.query_params.get("limit", "100"))
        except ValueError:
            return error("invalid_limit", 400)
        items = await run_in_threadpool(
            store.list_items, request.query_params.get("q"), limit
        )
        return JSONResponse({"items": items})

    async def get_item(request: Request) -> Response:
        item_id = request.path_params["id"]
        item = await run_in_threadpool(store.get_item, item_id)
        if item is None:
            return error("not_found", 404)
        content = await run_in_threadpool(store.get_content, item_id)
        return JSONResponse({"item": item, "content_md": content})

    async def retry_item(request: Request) -> Response:
        try:
            item = await run_in_threadpool(store.retry_item, request.path_params["id"])
        except ItemNotFoundError:
            return error("not_found", 404)
        except NotFailedError:
            return error("not_failed", 409)
        return JSONResponse({"item": item})

    async def delete_item(request: Request) -> Response:
        if not await run_in_threadpool(store.delete_item, request.path_params["id"]):
            return error("not_found", 404)
        return Response(status_code=204)

    async def pull(request: Request) -> Response:
        try:
            since = int(request.query_params.get("since", "0"))
        except ValueError:
            return error("invalid_since", 400)
        if since < 0:
            return error("invalid_since", 400)
        content = request.query_params.get("content") == "1"
        rev, items, deleted = await run_in_threadpool(
            lambda: store.changes_since(since, content=content)
        )
        return JSONResponse({"rev": rev, "items": items, "deleted": deleted})

    async def push(request: Request) -> Response:
        body = await body_of(request)
        if body is None:
            return error("invalid_body", 400)
        captures = body.get("captures", [])
        retries = body.get("retries", [])
        deletes = body.get("deletes", [])
        if (
            not isinstance(captures, list)
            or not all(isinstance(c, dict) for c in captures)
            or not all(
                isinstance(ids, list) and all(isinstance(i, str) for i in ids)
                for ids in (retries, deletes)
            )
        ):
            return error("invalid_body", 400)
        results = await run_in_threadpool(
            _apply_push, store, captures, retries, deletes
        )
        return JSONResponse({"rev": store.rev, "results": results})

    routes = [
        Route("/api/health", health),
        Route("/api/pairing/info", loopback_only(pairing_info), methods=["GET"]),
        Route("/api/pairing", loopback_only(create_pairing), methods=["POST"]),
        Route("/api/pair", pair, methods=["POST"]),
        Route("/api/pair/hello", pair_hello, methods=["POST"]),
        Route("/api/hello", hello, methods=["POST"]),
        Route("/api/devices", loopback_only(list_devices), methods=["GET"]),
        Route("/api/devices/{id}", loopback_only(revoke_device), methods=["DELETE"]),
        Route("/api/items", create_item, methods=["POST"]),
        Route("/api/items", list_items, methods=["GET"]),
        Route("/api/items/{id}", get_item, methods=["GET"]),
        Route("/api/items/{id}", delete_item, methods=["DELETE"]),
        Route("/api/items/{id}/retry", retry_item, methods=["POST"]),
        Route("/api/sync", pull, methods=["GET"]),
        Route("/api/sync", push, methods=["POST"]),
    ]
    middleware = [
        # Outermost, so preflights need no token and 401s still carry CORS headers.
        Middleware(
            CORSMiddleware,
            allow_origins=ALLOWED_ORIGINS,
            allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        ),
        Middleware(AuthMiddleware, store=store),
    ]
    return Starlette(routes=routes, middleware=middleware)


def _uuid(value: Any) -> str | None:
    return str(uuid.UUID(value)) if value else None


def _check_capture(body: dict[str, Any]) -> str | None:
    """The error code for a capture body, or None when its optional fields are fine."""
    if body.get("id") is not None:
        try:
            _uuid(body["id"])
        except (ValueError, AttributeError, TypeError):
            return "invalid_id"
    origin = body.get("captured_from")
    if origin is not None and origin not in CAPTURE_ORIGINS:
        return "invalid_captured_from"
    if not isinstance(body.get("url"), str):
        return "invalid_url"
    for field in PREVIEW_COLUMNS:
        if body.get(field) is not None and not is_text(body[field]):
            return f"invalid_{field}"
    return None


def _preview(body: dict[str, Any]) -> dict[str, str | None]:
    """The link preview a client sent, trimmed; call after `_check_capture`."""
    title, author, thumbnail = (
        (body.get(field) or "").strip() for field in PREVIEW_COLUMNS
    )
    web = thumbnail.lower().startswith(("http://", "https://"))
    return {
        "title": title[:MAX_PREVIEW_TEXT] or None,
        "author": author[:MAX_PREVIEW_TEXT] or None,
        "thumbnail_url": thumbnail
        if web and len(thumbnail) <= MAX_THUMBNAIL_URL
        else None,
    }


def _apply_push(
    store: Store, captures: list[dict], retries: list[str], deletes: list[str]
) -> dict[str, list[dict[str, Any]]]:
    """Applies captures, then retries, then deletes; each one idempotent."""
    capture_results = []
    for entry in captures:
        capture_results.append(_apply_capture(store, entry))
    retry_results = []
    for item_id in retries:
        try:
            store.retry_item(item_id)
            ok = True
        except (ItemNotFoundError, NotFailedError):
            ok = False
        retry_results.append({"id": item_id, "ok": ok})
    delete_results = []
    for item_id in deletes:
        ok = store.delete_item(item_id) or store.is_tombstoned(item_id)
        delete_results.append({"id": item_id, "ok": ok})
    return {
        "captures": capture_results,
        "retries": retry_results,
        "deletes": delete_results,
    }


def _apply_capture(store: Store, entry: dict[str, Any]) -> dict[str, Any]:
    client_id = entry.get("id")
    failure: dict[str, Any] = {"id": client_id, "item_id": None, "duplicate": False}
    problem = _check_capture({**entry, "id": client_id})
    if problem or client_id is None:
        return {**failure, "error": problem or "invalid_id"}
    item_id = _uuid(client_id)
    if store.is_tombstoned(item_id):
        # Deleted on the PC after the phone queued it: do not bring it back.
        return {"id": client_id, "item_id": item_id, "duplicate": True}
    try:
        result = store.capture(
            entry["url"],
            entry.get("captured_from") or "web",
            item_id=item_id,
            created_at=_parse_time(entry.get("captured_at")),
            preview=_preview(entry),
        )
    except InvalidUrlError:
        return {**failure, "error": "invalid_url"}
    return {
        "id": client_id,
        "item_id": result.item["id"],
        "duplicate": result.duplicate,
    }


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)
