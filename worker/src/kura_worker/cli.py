"""`kura-server`: the API and the worker in one process, plus small admin commands."""

import argparse
import asyncio
import logging
import os
import socket
import sys
import threading
import warnings
from collections.abc import Sequence
from contextlib import closing

from . import __version__
from .config import Settings
from .discovery import Announcer, lan_addresses
from .server import (
    create_app,
    import_legacy_token,
    load_or_create_token,
    pairing_payload,
)
from .store import Store
from .thumbs import ThumbnailStore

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
    commands.add_parser(
        "token", help="print the legacy token (phones now pair with a code)"
    )
    commands.add_parser("devices", help="list the paired devices")
    commands.add_parser("pair", help="print a one-time pairing code and its QR text")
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
        _print_token(settings)
    elif command == "devices":
        _print_devices(settings)
    elif command == "pair":
        _print_pairing(settings)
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


def _open_store(settings: Settings) -> Store:
    return Store(settings.data_dir / "kura.db")


def _print_token(settings: Settings) -> None:
    token = load_or_create_token(settings.data_dir)
    # Registered now, so it works even with a server that is already running.
    with closing(_open_store(settings)) as store:
        import_legacy_token(store, settings.data_dir)
        unpaired = store.is_revoked(token)
    if unpaired:
        print(
            "kura-server: the legacy token was unpaired and no longer works. "
            "Pair again with `kura-server pair` or the QR in the desktop app.",
            file=sys.stderr,
        )
        sys.exit(1)
    print(token)


def _print_devices(settings: Settings) -> None:
    with closing(_open_store(settings)) as store:
        devices = store.list_devices()
    if not devices:
        print("No paired devices.")
    for device in devices:
        print(
            f"{device['id']}  {device['name']}  paired {device['created_at']}"
            f"  last seen {device['last_seen_at'] or 'never'}"
        )


def _print_pairing(settings: Settings) -> None:
    addresses = lan_addresses() if settings.lan else []
    with closing(_open_store(settings)) as store:
        payload = pairing_payload(store, socket.gethostname(), settings.port, addresses)
    print(f"Pairing code (single use, 5 minutes): {payload['code']}")
    if not addresses:
        print("No LAN address: a phone cannot reach this PC.", file=sys.stderr)
    print(payload["qr"])


def open_sockets(port: int, lan: bool) -> list[socket.socket]:
    """127.0.0.1, plus every interface when devices on the LAN may connect.

    Windows allows both at once, and binding loopback too makes a second server
    fail loudly there. Elsewhere 0.0.0.0 already includes loopback.
    """
    if not lan:
        hosts = ["127.0.0.1"]
    elif os.name == "nt":
        hosts = ["127.0.0.1", "0.0.0.0"]
    else:
        hosts = ["0.0.0.0"]
    sockets = []
    for host in hosts:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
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
    if "KURA_SYNC_HOST" in os.environ:
        log.warning(
            "KURA_SYNC_HOST is ignored now: devices on the local network can "
            "connect (KURA_LAN=0 keeps Kura on this PC only)."
        )
    store = Store(settings.data_dir / "kura.db")
    import_legacy_token(store, settings.data_dir)
    name = socket.gethostname()
    addresses = lan_addresses if settings.lan else list
    thumbs = ThumbnailStore(settings.data_dir / "thumbs")
    from .embeddings import FastEmbedder, VectorIndex, VectorRefresher
    from .tags import TagNormalizer

    embedder = FastEmbedder(settings.data_dir / "models")
    vectors = VectorIndex(store, embedder)
    tags = TagNormalizer(store, embedder)
    refresher = VectorRefresher(vectors, after=[tags.unify_once])
    app = create_app(
        store,
        port=settings.port,
        computer_name=name,
        lan_addresses=addresses,
        thumbs=thumbs,
        vectors=vectors,
        agent=_build_agent(settings, store, vectors),
        chat=_build_chat(store, vectors),
    )
    sockets = open_sockets(settings.port, settings.lan)
    # No proxy in front: never let a header change who the client appears to be.
    server = uvicorn.Server(uvicorn.Config(app, log_level="info", proxy_headers=False))

    worker = None
    worker_thread = None
    cleanup = []
    if with_worker:
        worker, cleanup = _build_worker(settings, store, thumbs, tags)
        worker_thread = threading.Thread(target=worker.run, name="kura-worker")
        worker_thread.start()
    log.info(
        "kura-server %s listening on %s (data in %s)",
        __version__,
        ", ".join(f"{s.getsockname()[0]}:{s.getsockname()[1]}" for s in sockets),
        settings.data_dir,
    )
    refresher.start()
    announcer = None
    if settings.lan:
        announcer = Announcer(store.pc_id, name, settings.port, lan_addresses)
        announcer.start()
    try:
        asyncio.run(server.serve(sockets=sockets))
    finally:
        refresher.close()
        if announcer is not None:
            announcer.close()
        if worker is not None:
            worker.stop()
            worker_thread.join(timeout=15)
        for close in cleanup:
            close()
        store.close()


def _build_chat(store: Store, vectors):
    from .chat import ChatAgent

    return ChatAgent(store, vectors)


def _build_agent(settings: Settings, store: Store, vectors):
    """The library agent asks the same models as the summaries, cheapest first."""
    from .agent import AgentSdkAnswerer, LibraryAgent, OpenAICompatibleAnswerer

    models = []
    if settings.llm_base_url and settings.llm_model:
        models.append(
            OpenAICompatibleAnswerer(
                base_url=settings.llm_base_url,
                api_key=settings.llm_api_key,
                model=settings.llm_model,
                timeout=settings.llm_timeout,
            )
        )
    models.append(AgentSdkAnswerer())
    return LibraryAgent(store, vectors, models)


def _build_transcriber(settings: Settings):
    from .transcribe import FallbackTranscriber, GroqWhisper, LocalWhisper

    local = LocalWhisper(settings.data_dir / "models" / "whisper")
    if not settings.groq_api_key:
        return local
    log.info("Video audio goes to Groq first, then the local model")
    return FallbackTranscriber([GroqWhisper(settings.groq_api_key), local])


def _build_worker(settings: Settings, store: Store, thumbs: ThumbnailStore, tags=None):
    from .extract.fetch import SafeFetcher
    from .extract.router import ContentExtractor
    from .extract.video import YtDlpDownloader
    from .extract.youtube import youtube_transcripts
    from .pipeline import Pipeline
    from .queue import JobQueue
    from .recheck import SourceChecker
    from .screenshot import EdgeCamera
    from .synthesis import (
        AgentSdkSynthesizer,
        FallbackSynthesizer,
        OpenAICompatibleSynthesizer,
    )
    from .thumb_backfill import ThumbnailBackfill
    from .title_backfill import TitleBackfill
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
        ContentExtractor(
            fetcher,
            youtube_transcripts(),
            YtDlpDownloader(),
            _build_transcriber(settings),
            enabled=store.transcribe_videos,
        ),
        FallbackSynthesizer(writers),
        thumbs=thumbs,
        fetcher=fetcher,
        tags=tags,
        camera=EdgeCamera(),
    )
    checker = SourceChecker(store, fetcher)
    backfill = ThumbnailBackfill(store, thumbs, handler)

    def chores() -> None:
        checker.run_once()
        backfill.run_once()
        TitleBackfill(store).run_once()
        thumbs.prune(store)

    worker = Worker(settings, JobQueue(store), handler, idle_task=chores)
    return worker, [fetcher.close]
