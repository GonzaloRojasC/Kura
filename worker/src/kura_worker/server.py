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
import logging
import os
import secrets
import socket
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from .config import DEFAULT_PORT
from .discovery import lan_addresses as find_lan_addresses
from .store import (
    INBOX,
    PREVIEW_COLUMNS,
    ItemNotFoundError,
    NotFailedError,
    SpaceCycleError,
    SpaceDeletedError,
    SpaceNotFoundError,
    Store,
)
from .thumbs import ThumbnailStore
from .urls import InvalidUrlError
from .vault import VaultError, export_vault, import_vault

log = logging.getLogger(__name__)

if TYPE_CHECKING:
    from .agent import LibraryAgent
    from .chat import ChatAgent
    from .embeddings import VectorIndex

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
MAX_SPACE_NAME = 60
SPACE_PUSH_KEYS = (
    "space_creates",
    "space_renames",
    "space_moves",
    "memberships",
    "space_deletes",
)
# Pairing and hello bodies are tiny and open to the LAN, so cap what they read.
MAX_PAIR_BODY = 4096
# A vault with thousands of links and thumbnails stays well below this.
MAX_VAULT_BODY = 1_000_000_000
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
    thumbs: ThumbnailStore | None = None,
    downloads_dir: Path | None = None,
    vectors: "VectorIndex | None" = None,
    agent: "LibraryAgent | None" = None,
    chat: "ChatAgent | None" = None,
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

    async def token_usage(request: Request) -> Response:
        totals = await run_in_threadpool(store.token_usage)
        return JSONResponse({"usage": totals})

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
        queue = await run_in_threadpool(store.queue_state)
        return JSONResponse({"version": __version__, "worker": worker, "queue": queue})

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
                    space_ids=_uuids(body.get("space_ids", [])),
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
        space = request.query_params.get("space")
        if space is not None and space != INBOX:
            space = _valid_uuid(space)
            if space is None:
                return error("invalid_space", 400)
        q = request.query_params.get("q")
        search = vectors.search if vectors is not None and q and q.strip() else None
        items = await run_in_threadpool(search or store.list_items, q, limit, space)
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

    def space_response(space: dict[str, Any], status: int = 200) -> JSONResponse:
        counted = next(
            s for s in store.list_spaces()["spaces"] if s["id"] == space["id"]
        )
        return JSONResponse({"space": counted}, status_code=status)

    async def list_spaces(request: Request) -> Response:
        return JSONResponse(await run_in_threadpool(store.list_spaces))

    async def create_space(request: Request) -> Response:
        body = await body_of(request) or {}
        name = _space_name(body.get("name"))
        if name is None:
            return error("invalid_name", 400)
        space_id = body.get("id")
        if space_id is not None:
            space_id = _valid_uuid(space_id)
            if space_id is None:
                return error("invalid_id", 400)
        parent_id = body.get("parent_id")
        if parent_id is not None:
            parent_id = _valid_uuid(parent_id)
            if parent_id is None:
                return error("invalid_parent", 400)

        def create() -> Response:
            with store.read():  # so it cannot be deleted before it is answered
                space, created = store.create_space(name, space_id, parent_id)
                return space_response(space, 201 if created else 200)

        try:
            return await run_in_threadpool(create)
        except SpaceDeletedError:
            return error("space_deleted", 409)

    async def rename_space(request: Request) -> Response:
        """Renames the space, moves it (`parent_id`, null for the top), or both."""
        body = await body_of(request) or {}
        moving = "parent_id" in body
        name = _space_name(body.get("name")) if "name" in body else None
        if ("name" in body and name is None) or ("name" not in body and not moving):
            return error("invalid_name", 400)
        parent_id = body.get("parent_id")
        if parent_id is not None:
            parent_id = _valid_uuid(parent_id)
            if parent_id is None:
                return error("invalid_parent", 400)
        space_id = _valid_uuid(request.path_params["id"])
        if space_id is None:
            return error("not_found", 404)

        def change() -> Response:
            with store.read():
                space = store.rename_space(space_id, name)
                if moving:
                    space = store.move_space(space_id, parent_id)
                return space_response(space)

        try:
            return await run_in_threadpool(change)
        except (SpaceNotFoundError, SpaceDeletedError):
            return error("not_found", 404)
        except SpaceCycleError:
            return error("cycle", 409)

    async def delete_space(request: Request) -> Response:
        space_id = _valid_uuid(request.path_params["id"])
        if space_id is None or not await run_in_threadpool(
            store.delete_space, space_id
        ):
            return error("not_found", 404)
        return Response(status_code=204)

    async def put_item_spaces(request: Request) -> Response:
        space_ids = _uuids((await body_of(request) or {}).get("space_ids"))
        if space_ids is None:
            return error("invalid_space_ids", 400)
        try:
            item = await run_in_threadpool(
                store.set_item_spaces, request.path_params["id"], space_ids
            )
        except ItemNotFoundError:
            return error("not_found", 404)
        return JSONResponse({"item": item})

    async def pull(request: Request) -> Response:
        try:
            since = int(request.query_params.get("since", "0"))
        except ValueError:
            return error("invalid_since", 400)
        if since < 0:
            return error("invalid_since", 400)
        content = request.query_params.get("content") == "1"

        def changes() -> dict[str, Any]:
            with store.read():  # one snapshot for items and spaces
                rev, items, deleted = store.changes_since(since, content=content)
                spaces, deleted_spaces = store.space_changes_since(since)
            return {
                "rev": rev,
                "items": items,
                "deleted": deleted,
                "spaces": spaces,
                "deleted_spaces": deleted_spaces,
            }

        return JSONResponse(await run_in_threadpool(changes))

    async def push(request: Request) -> Response:
        body = await body_of(request)
        if body is None:
            return error("invalid_body", 400)
        captures = body.get("captures", [])
        retries = body.get("retries", [])
        deletes = body.get("deletes", [])
        spaces = {key: body.get(key, []) for key in SPACE_PUSH_KEYS}
        if not all(
            isinstance(entries, list) and all(isinstance(e, dict) for e in entries)
            for entries in (captures, *spaces.values())
        ) or not all(
            isinstance(ids, list) and all(is_text(i) for i in ids)
            for ids in (retries, deletes)
        ):
            return error("invalid_body", 400)
        results = await run_in_threadpool(
            _apply_push, store, captures, retries, deletes, spaces
        )
        return JSONResponse({"rev": store.rev, "results": results})

    async def get_thumb(request: Request) -> Response:
        """The saved thumbnail; versioned by `metadata.thumb`, so it can be cached."""
        try:
            path = thumbs.path(request.path_params["id"]) if thumbs else None
        except ValueError:
            path = None
        if path is None or not path.exists():
            return JSONResponse({"error": "not_found"}, status_code=404)
        return FileResponse(
            path,
            media_type="image/webp",
            headers={"Cache-Control": "private, max-age=31536000"},
        )

    downloads = downloads_dir or Path.home() / "Downloads"

    def tag_of(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        tag = value.strip().lower()
        return tag if 0 < len(tag) <= 50 else None

    async def ask(request: Request) -> Response:
        if agent is None:
            return error("agent_unavailable", 503)
        body = await body_of(request) or {}
        question = body.get("question")
        tags = body.get("tags", [])
        space = body.get("space")
        if (
            not isinstance(question, str)
            or not question.strip()
            or len(question) > 500
            or not isinstance(tags, list)
            or not all(tag_of(t) for t in tags)
            or (space is not None and space != INBOX and _valid_uuid(space) is None)
        ):
            return error("invalid_question", 400)
        try:
            answer = await run_in_threadpool(
                lambda: agent.ask(
                    question.strip(), space=space, tags=[tag_of(t) for t in tags]
                )
            )
        except Exception:
            log.exception("The library agent could not answer")
            return error("agent_unavailable", 502)
        return JSONResponse(
            {
                "answer": answer.text,
                "sources": answer.sources,
                "full_text": answer.full_text,
                "provider": answer.provider,
                "tokens": {
                    "input": answer.input_tokens,
                    "output": answer.output_tokens,
                },
            }
        )

    def conversation_of(body: Any) -> list[dict[str, str]] | None:
        messages = body.get("messages") if isinstance(body, dict) else None
        if not isinstance(messages, list) or not 0 < len(messages) <= 40:
            return None
        clean_messages = []
        for message in messages:
            if not isinstance(message, dict):
                return None
            role, content = message.get("role"), message.get("content")
            if role not in ("user", "assistant") or not isinstance(content, str):
                return None
            content = content.strip()
            if role == "assistant":
                # Earlier replies come back as history: never refuse them.
                if content:
                    clean_messages.append({"role": role, "content": content[:4000]})
                continue
            if not content or len(content) > 2000:
                return None
            clean_messages.append({"role": role, "content": content})
        if not clean_messages or clean_messages[-1]["role"] != "user":
            return None
        return clean_messages

    async def chat_reply(request: Request) -> Response:
        if chat is None:
            return error("agent_unavailable", 503)
        body = await body_of(request)
        messages = conversation_of(body)
        if messages is None:
            return error("invalid_question", 400)
        chat_id = body.get("chat_id")
        if chat_id is not None:
            chat_id = _valid_uuid(chat_id)
            if chat_id is None:
                return error("invalid_chat", 400)
        offset = body.get("tz_offset")
        # Minutes behind UTC, as the browser's getTimezoneOffset gives them.
        if not isinstance(offset, int) or isinstance(offset, bool) or abs(offset) > 840:
            offset = None
        try:
            reply = await run_in_threadpool(chat.reply, messages, tz_offset=offset)
        except Exception:
            log.exception("The library chat could not answer")
            return error("agent_unavailable", 502)
        if chat_id is not None:
            answer = reply.text or ""
            await run_in_threadpool(
                store.save_chat_turn,
                chat_id,
                messages[-1]["content"],
                answer,
                reply.actions,
                reply.sources,
            )
        return JSONResponse(
            {
                "reply": reply.text,
                "actions": reply.actions,
                "provider": reply.provider,
                "tokens": {"input": reply.input_tokens, "output": reply.output_tokens},
                "incomplete": reply.incomplete,
                "sources": reply.sources,
                "chat_id": chat_id,
            }
        )

    async def list_chats(request: Request) -> Response:
        return JSONResponse({"chats": await run_in_threadpool(store.list_chats)})

    async def get_chat(request: Request) -> Response:
        chat_id = _valid_uuid(request.path_params["id"])
        found = chat_id and await run_in_threadpool(store.get_chat, chat_id)
        return JSONResponse(found) if found else error("not_found", 404)

    async def delete_chat(request: Request) -> Response:
        chat_id = _valid_uuid(request.path_params["id"])
        if not chat_id or not await run_in_threadpool(store.delete_chat, chat_id):
            return error("not_found", 404)
        return Response(status_code=204)

    async def get_settings(request: Request) -> Response:
        on = await run_in_threadpool(store.transcribe_videos)
        return JSONResponse({"transcribe_videos": on})

    async def put_settings(request: Request) -> Response:
        body = await body_of(request)
        on = body.get("transcribe_videos") if isinstance(body, dict) else None
        if not isinstance(on, bool):
            return error("invalid_settings", 400)
        await run_in_threadpool(store.set_transcribe_videos, on)
        return JSONResponse({"transcribe_videos": on})

    async def tag_suggestions(request: Request) -> Response:
        found = await run_in_threadpool(store.tag_suggestions)
        return JSONResponse({"suggestions": found})

    async def merge_tags(request: Request) -> Response:
        body = await body_of(request) or {}
        old, new = tag_of(body.get("from")), tag_of(body.get("to"))
        if old is None or new is None or old == new:
            return error("invalid_tags", 400)
        changed = await run_in_threadpool(store.rename_tag, old, new)
        return JSONResponse({"items": changed})

    async def dismiss_tag(request: Request) -> Response:
        body = await body_of(request) or {}
        tag, candidate = tag_of(body.get("tag")), tag_of(body.get("candidate"))
        if tag is None or candidate is None:
            return error("invalid_tags", 400)
        await run_in_threadpool(store.dismiss_tag_suggestion, tag, candidate)
        return Response(status_code=204)

    async def vault_export(request: Request) -> Response:
        path = await run_in_threadpool(export_vault, store, thumbs, downloads)
        return JSONResponse({"path": str(path)})

    async def vault_import(request: Request) -> Response:
        raw = bytearray()
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_VAULT_BODY:
                return error("too_large", 413)
        try:
            result = await run_in_threadpool(import_vault, store, thumbs, bytes(raw))
        except VaultError as failure:
            return JSONResponse(
                {"error": "invalid_vault", "message": str(failure)}, status_code=400
            )
        return JSONResponse(result)

    routes = [
        Route("/api/health", health),
        Route("/api/vault/export", loopback_only(vault_export), methods=["POST"]),
        Route("/api/vault/import", loopback_only(vault_import), methods=["POST"]),
        Route("/api/thumbs/{id}", get_thumb, methods=["GET"]),
        Route("/api/usage", loopback_only(token_usage), methods=["GET"]),
        Route("/api/tags/suggestions", loopback_only(tag_suggestions), methods=["GET"]),
        Route("/api/tags/merge", loopback_only(merge_tags), methods=["POST"]),
        Route("/api/ask", loopback_only(ask), methods=["POST"]),
        Route("/api/chat", loopback_only(chat_reply), methods=["POST"]),
        Route("/api/chats", loopback_only(list_chats), methods=["GET"]),
        Route("/api/chats/{id}", loopback_only(get_chat), methods=["GET"]),
        Route("/api/chats/{id}", loopback_only(delete_chat), methods=["DELETE"]),
        Route("/api/settings", loopback_only(get_settings), methods=["GET"]),
        Route("/api/settings", loopback_only(put_settings), methods=["PUT"]),
        Route("/api/tags/dismiss", loopback_only(dismiss_tag), methods=["POST"]),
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
        Route("/api/items/{id}/spaces", put_item_spaces, methods=["PUT"]),
        Route("/api/spaces", list_spaces, methods=["GET"]),
        Route("/api/spaces", create_space, methods=["POST"]),
        Route("/api/spaces/{id}", rename_space, methods=["PATCH"]),
        Route("/api/spaces/{id}", delete_space, methods=["DELETE"]),
        Route("/api/sync", pull, methods=["GET"]),
        Route("/api/sync", push, methods=["POST"]),
    ]
    middleware = [
        # Outermost, so preflights need no token and 401s still carry CORS headers.
        Middleware(
            CORSMiddleware,
            allow_origins=ALLOWED_ORIGINS,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
            allow_headers=["Authorization", "Content-Type"],
        ),
        Middleware(AuthMiddleware, store=store),
    ]
    return Starlette(routes=routes, middleware=middleware)


def _uuid(value: Any) -> str | None:
    return str(uuid.UUID(value)) if value else None


def _valid_uuid(value: Any) -> str | None:
    """The canonical form of a uuid string; None for anything else."""
    if not isinstance(value, str):
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def _uuids(value: Any) -> list[str] | None:
    """A list of uuids in canonical form; None if it is not one."""
    if not isinstance(value, list):
        return None
    ids = [_valid_uuid(entry) for entry in value]
    return None if None in ids else ids


def _space_name(value: Any) -> str | None:
    """The trimmed name of a space, or None when it is not a valid one."""
    if not is_text(value):
        return None
    name = value.replace("\x00", "").strip()
    return name if 1 <= len(name) <= MAX_SPACE_NAME else None


def _check_capture(body: dict[str, Any]) -> str | None:
    """The error code for a capture body, or None when its optional fields are fine."""
    if body.get("id") is not None:
        try:
            _uuid(body["id"])
        except (ValueError, AttributeError, TypeError):
            return "invalid_id"
    origin = body.get("captured_from")
    if origin is not None and (
        not isinstance(origin, str) or origin not in CAPTURE_ORIGINS
    ):
        return "invalid_captured_from"
    if not isinstance(body.get("url"), str):
        return "invalid_url"
    if "space_ids" in body and _uuids(body["space_ids"]) is None:
        return "invalid_space_ids"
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
    store: Store,
    captures: list[dict],
    retries: list[str],
    deletes: list[str],
    spaces: dict[str, list[dict]],
) -> dict[str, list[dict[str, Any]]]:
    """Applies the queue in the contract's order, so replaying it changes nothing.

    Space creates and renames, captures, memberships, retries, deletes and space
    deletes. Of several renames of a space, or changes of one membership, only the
    last is applied: replaying an earlier one would undo it and redo it.
    """
    space_create_results = [_create_space(store, e) for e in spaces["space_creates"]]
    space_rename_results = _rename_spaces(store, spaces["space_renames"])
    space_move_results = _move_spaces(store, spaces["space_moves"])

    changes = [_membership(e) for e in spaces["memberships"]]
    final = {(item_id, space_id): op for item_id, space_id, op in filter(None, changes)}
    # The phone names a capture by its own id, even if it was saved under another.
    capture_results, saved_as = [], {}
    for entry in captures:
        client_id = _valid_uuid(entry.get("id"))
        removed = {s for (i, s), op in final.items() if i == client_id and op != "add"}
        result = _apply_capture(store, entry, removed)
        capture_results.append(result)
        if result["item_id"]:
            saved_as[client_id] = result["item_id"]

    membership_results = []
    for entry, change in zip(spaces["memberships"], changes, strict=True):
        echo = {key: _echo(entry.get(key)) for key in ("item_id", "space_id")}
        if change is None:
            valid_op = entry.get("op") in ("add", "remove")
            problem = "invalid_id" if valid_op else "invalid_op"
        else:
            item_id, space_id, op = change
            target = saved_as.get(item_id, item_id)
            last = final[item_id, space_id]
            problem = store.change_membership(target, space_id, last)
            if op != last:
                problem = store.change_membership(target, space_id, op, apply=False)
        membership_results.append(_result(echo, problem))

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
    space_delete_results = []
    for entry in spaces["space_deletes"]:
        space_id = _valid_uuid(entry.get("id"))
        problem = None
        if space_id is None:
            problem = "invalid_id"
        elif not (store.delete_space(space_id) or store.is_space_tombstoned(space_id)):
            problem = "not_found"
        space_delete_results.append(_result({"id": _echo(entry.get("id"))}, problem))
    return {
        "space_creates": space_create_results,
        "space_renames": space_rename_results,
        "space_moves": space_move_results,
        "captures": capture_results,
        "memberships": membership_results,
        "retries": retry_results,
        "deletes": delete_results,
        "space_deletes": space_delete_results,
    }


def _echo(value: Any) -> str | None:
    """A client's id as it can be sent back in an answer."""
    return value if is_text(value) else None


def _result(ids: dict[str, Any], problem: str | None) -> dict[str, Any]:
    return {**ids, "ok": problem is None} | ({"error": problem} if problem else {})


def _create_space(store: Store, entry: dict[str, Any]) -> dict[str, Any]:
    space_id = _valid_uuid(entry.get("id"))
    name = _space_name(entry.get("name"))
    problem = None
    if space_id is None:
        problem = "invalid_id"
    elif name is None:
        problem = "invalid_name"
    else:
        try:
            parent = entry.get("parent_id")
            store.create_space(name, space_id, _valid_uuid(parent) if parent else None)
        except SpaceDeletedError:
            problem = "space_deleted"
    return _result({"id": _echo(entry.get("id"))}, problem)


def _rename_spaces(store: Store, entries: list[dict]) -> list[dict[str, Any]]:
    renames = [(_valid_uuid(e.get("id")), _space_name(e.get("name"))) for e in entries]
    final = {space_id: name for space_id, name in renames if space_id and name}
    results = []
    for entry, (space_id, name) in zip(entries, renames, strict=True):
        problem = None
        if space_id is None:
            problem = "invalid_id"
        elif name is None:
            problem = "invalid_name"
        else:
            try:
                store.rename_space(space_id, final[space_id])
            except SpaceNotFoundError:
                problem = "not_found"
            except SpaceDeletedError:
                problem = "space_deleted"
        results.append(_result({"id": _echo(entry.get("id"))}, problem))
    return results


def _move_spaces(store: Store, entries: list[dict]) -> list[dict[str, Any]]:
    """Of several moves of one space only the last is applied, like renames."""
    moves = []
    for entry in entries:
        parent = entry.get("parent_id")
        moves.append(
            (
                _valid_uuid(entry.get("id")),
                parent,
                parent is None or bool(_valid_uuid(parent)),
            )
        )
    final = {space_id: parent for space_id, parent, ok in moves if space_id and ok}
    results = []
    for entry, (space_id, _, valid_parent) in zip(entries, moves, strict=True):
        problem = None
        if space_id is None:
            problem = "invalid_id"
        elif not valid_parent:
            problem = "invalid_parent"
        else:
            try:
                store.move_space(space_id, final[space_id])
            except SpaceNotFoundError:
                problem = "not_found"
            except SpaceDeletedError:
                problem = "space_deleted"
            except SpaceCycleError:
                problem = "cycle"
        results.append(_result({"id": _echo(entry.get("id"))}, problem))
    return results


def _membership(entry: dict[str, Any]) -> tuple[str, str, str] | None:
    """(item id, space id, op) of a membership entry, or None if it is not valid."""
    item_id = _valid_uuid(entry.get("item_id"))
    space_id = _valid_uuid(entry.get("space_id"))
    op = entry.get("op")
    if item_id is None or space_id is None or op not in ("add", "remove"):
        return None
    return item_id, space_id, op


def _apply_capture(
    store: Store, entry: dict[str, Any], removed: set[str]
) -> dict[str, Any]:
    """`removed` are spaces the same push takes the item out of again."""
    client_id = _echo(entry.get("id"))
    failure: dict[str, Any] = {"id": client_id, "item_id": None, "duplicate": False}
    problem = _check_capture(entry)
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
            space_ids=[
                s for s in _uuids(entry.get("space_ids", [])) if s not in removed
            ],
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
