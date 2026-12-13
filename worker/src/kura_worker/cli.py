"""`kura-server`: the API and the worker in one process, plus small admin commands."""

import argparse
import asyncio
import logging
import os
import socket
import threading
import warnings
from collections.abc import Sequence

from . import __version__
from .config import Settings
from .server import create_app, load_or_create_token
from .store import Store

log = logging.getLogger(__name__)


def main(argv: Sequence[str] | None = None) -> None:
    # urllib3 warns that its optional SOCKS support is missing; Kura uses no proxy.
    warnings.filterwarnings("ignore", message="SOCKS support")

    parser = argparse.ArgumentParser(
        prog="kura-server", description="Kura on this PC: library, worker and sync API."
    )
    parser.add_argument(
        "--version", action="version", version=f"kura-server {__version__}"
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    run = commands.add_parser("run", help="run the API and the worker (default)")
    run.add_argument(
        "--no-worker",
        action="store_true",
        help="serve the API without processing links",
    )
    commands.add_parser("token", help="print the device token for pairing the phone")
    commands.add_parser(
        "import-supabase",
        help="copy the old Supabase library (DATABASE_URL) into SQLite",
    )
    args = parser.parse_args(argv)

    try:
        settings = Settings.from_env(os.environ)
    except ValueError as error:
        parser.exit(2, f"kura-server: {error}\n")

    command = args.command or "run"
    if command == "token":
        print(load_or_create_token(settings.data_dir))
    elif command == "import-supabase":
        _import_supabase(parser, settings)
    else:
        _run(settings, with_worker=not getattr(args, "no_worker", False))


def _import_supabase(parser: argparse.ArgumentParser, settings: Settings) -> None:
    from .importer import fetch_supabase_rows, import_supabase

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        parser.exit(
            2,
            "kura-server: DATABASE_URL must be set to the Supabase connection string\n",
        )
    store = Store(settings.data_dir / "kura.db")
    try:
        result = import_supabase(store, fetch_supabase_rows(database_url))
    finally:
        store.close()
    print(f"Imported {result.imported} items, skipped {result.skipped} already here.")


def open_sockets(port: int, sync_host: str | None) -> list[socket.socket]:
    """Always 127.0.0.1, plus the sync address (for example the Tailscale IP)."""
    sockets = []
    for host in dict.fromkeys(["127.0.0.1", sync_host]):
        if host is None:
            continue
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.set_inheritable(True)
        sockets.append(sock)
    return sockets


def _run(settings: Settings, *, with_worker: bool) -> None:
    import uvicorn

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    store = Store(settings.data_dir / "kura.db")
    token = load_or_create_token(settings.data_dir)
    app = create_app(store, token)
    sockets = open_sockets(settings.port, settings.sync_host)
    server = uvicorn.Server(uvicorn.Config(app, log_level="info"))

    worker = None
    worker_thread = None
    cleanup = []
    if with_worker:
        worker, cleanup = _build_worker(settings, store)
        worker_thread = threading.Thread(target=worker.run, name="kura-worker")
        worker_thread.start()
    log.info(
        "kura-server %s listening on %s (data in %s)",
        __version__,
        ", ".join(f"{s.getsockname()[0]}:{s.getsockname()[1]}" for s in sockets),
        settings.data_dir,
    )
    try:
        asyncio.run(server.serve(sockets=sockets))
    finally:
        if worker is not None:
            worker.stop()
            worker_thread.join(timeout=15)
        for close in cleanup:
            close()
        store.close()


def _build_worker(settings: Settings, store: Store):
    from .extract.fetch import SafeFetcher
    from .extract.router import ContentExtractor
    from .extract.youtube import youtube_transcripts
    from .pipeline import Pipeline
    from .queue import JobQueue
    from .synthesis import (
        AgentSdkSynthesizer,
        FallbackSynthesizer,
        OpenAICompatibleSynthesizer,
    )
    from .worker import Worker

    fetcher = SafeFetcher()
    writers = []
    if settings.llm_base_url and settings.llm_model:
        writers.append(
            OpenAICompatibleSynthesizer(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                timeout=settings.llm_timeout,
            )
        )
        log.info("Summaries try %s first, then Claude", settings.llm_model)
    writers.append(AgentSdkSynthesizer())
    handler = Pipeline(
        ContentExtractor(fetcher, youtube_transcripts()), FallbackSynthesizer(writers)
    )
    return Worker(settings, JobQueue(store), handler), [fetcher.close]
