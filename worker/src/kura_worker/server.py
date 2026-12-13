"""The PC's HTTP API (see the API contract in odd/tasks/phase-3-local-first.md).

Requests from the loopback address need no token; any other request needs
`Authorization: Bearer <device token>`. Browsers add an `Origin` header to
cross-site requests, so a loopback request from a page that is not one of our
apps is refused: a random web page cannot drive the API through the user's
browser.
"""

import hmac
import ipaddress
import os
import secrets
import uuid
from datetime import UTC, datetime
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
from .store import ItemNotFoundError, NotFailedError, Store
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


def load_or_create_token(data_dir: Path) -> str:
    """The device token, created on first use in a file only the owner may read."""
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
    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope["headers"]
        }
        if self._has_token(headers.get("authorization", "")):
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
        else:
            response = JSONResponse({"error": "unauthorized"}, status_code=401)
        await response(scope, receive, send)

    def _has_token(self, header: str) -> bool:
        scheme, _, value = header.partition(" ")
        if not self.token:
            return False
        return scheme.lower() == "bearer" and hmac.compare_digest(
            value.strip().encode(), self.token.encode()
        )


def create_app(store: Store, token: str) -> Starlette:
    """Builds the API over `store`. Handlers run store calls in the threadpool."""

    def error(code: str, status: int) -> JSONResponse:
        return JSONResponse({"error": code}, status_code=status)

    async def body_of(request: Request) -> dict[str, Any] | None:
        try:
            body = await request.json()
        except ValueError:
            return None
        return body if isinstance(body, dict) else None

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
        rev, items, deleted = await run_in_threadpool(store.changes_since, since)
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
        Middleware(AuthMiddleware, token=token),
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
    return None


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
