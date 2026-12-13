# Kura

Kura (蔵, "storehouse") is a personal library for the links you share from your
phone or PC: videos, reels, articles, posts and images. It saves a link in one
tap, extracts its content in the background (captions, transcript, article
text), summarizes and tags it, and lets you find it again by words.

Kura is local-first and needs no cloud service: your PC keeps the whole library
and does the processing, and your phone keeps its own copy and syncs with the
PC, like Anki. Summaries use your own Claude subscription.

## Architecture

```
 Android phone (Capacitor app)                 PC
 ┌────────────────────────────┐       ┌──────────────────────────────────┐
 │ Share sheet → capture queue│ sync  │ kura-server                      │
 │ local SQLite copy (no full │◄─────►│  ├─ HTTP API  127.0.0.1:8765     │
 │ text), Sync button         │Tailscale│  │            + Tailscale IP    │
 └────────────────────────────┘       │  ├─ worker: extract → summarize  │
                                      │  └─ kura.db (SQLite + FTS5)       │
                                      │ Kura desktop app (Tauri window)   │
                                      └──────────────────────────────────┘
```

| Part | Folder | What it does |
|---|---|---|
| Server and worker | [`worker/`](worker/README.md) | `kura-server`: the library in SQLite, the job queue, extraction and Claude Haiku summaries, the HTTP API and sync. |
| Web UI | [`web/`](web/README.md) | Next.js static export shared by both apps. Talks to the PC over HTTP (desktop) or to the local copy (Android). |
| Desktop app | [`desktop/`](desktop/README.md) | Tauri 2 window. Opening it starts `kura-server` if it is not running; closing it leaves the worker running. |
| Android app | [`mobile/`](mobile/README.md) | Capacitor app: appears in the share sheet, keeps a local copy, queues captures offline and syncs with the PC. |

**Sync.** The PC is the single authority. Every change to an item takes the
next global revision number; a deleted item leaves a tombstone. The phone
pushes what it queued (captures with ids it made itself, retries, deletes), then
asks for everything newer than the last revision it saw. Pushing the same queue
twice changes nothing, so an interrupted sync is safe to repeat. Sync runs when
the app opens, after a share, and with the **Sync** button.

**While the PC is off** nothing is processed or synced: the phone keeps showing
its copy, and new captures wait in its queue until the next sync.

## Requirements

- Windows PC (the code also runs on Linux/macOS, but the setup below is Windows).
- [uv](https://docs.astral.sh/uv/) and Python 3.12 for the server.
- Node.js 22 for the web UI and the app tooling.
- Claude Code signed in (`claude`, once): the worker summarizes with the Claude
  Agent SDK on your subscription.
- Desktop app: Rust (stable, MSVC) and Visual Studio Build Tools (C++).
- Android app: JDK 21 and Android Studio (Android SDK).
- [Tailscale](https://tailscale.com/) on the PC and the phone, signed in to the
  same account.

## Setup

```powershell
# 1. Server and worker
cd worker; uv sync
uv run kura-server            # API on http://127.0.0.1:8765, worker included

# 2. Desktop app (builds the web UI too)
cd ..\desktop; npm install; npm run build
# then run src-tauri\target\release\bundle\nsis\Kura_0.1.0_x64-setup.exe
```

After installing, open **Kura** from the Start menu: it starts `kura-server`
for you, so step 1 is only needed for development.

The library lives in `%LOCALAPPDATA%\Kura` (`kura.db`, the device token and
`kura-server.log`). Configuration is by environment variables; see
[`worker/README.md`](worker/README.md#configuration). A `worker/.env` file is
loaded when present.

### Pair your phone

1. On the PC, find its Tailscale IP (`tailscale ip -4`, starts with `100.`).
2. Let `kura-server` listen on it as well: set `KURA_SYNC_HOST=<that IP>` in
   `worker/.env`, then restart the server (end `kura-server` in Task Manager and
   open Kura again).
3. Print the device token: `uv run kura-server token` in `worker/`.
4. In the Android app's settings, enter `http://<Tailscale IP>:8765` and the
   token, then **Test connection**.

Requests from the PC itself need no token; requests from anywhere else need it.
The server never listens on your LAN unless you point `KURA_SYNC_HOST` at it.
Do not put `tailscale serve` or another proxy in front of it: the server would
see every request as coming from the PC itself.

Building and installing the Android app is described in
[`mobile/README.md`](mobile/README.md).

### Moving from Supabase

Phase 1 and 2 kept the library in Supabase. To copy it to the PC once:

```powershell
cd worker
# DATABASE_URL = the old Supabase Postgres connection string (in worker/.env)
uv run --env-file .env kura-server import-supabase
```

It keeps ids, dates, summaries and tags, re-queues unfinished items, and is safe
to run twice. After checking the library in the desktop app, you can shut down
the Supabase project and the Vercel deployment; nothing in Kura uses them any
more.

## Your library

- **Capture**: paste a link in the app, or share it from any Android app. URLs
  are normalized (tracking parameters removed, `youtu.be` expanded) and
  duplicates point to the saved item.
- **Status**: waiting, processing, ready or failed. Failed items show why and
  have a **Retry** button.
- **Search**: over titles, tags, summaries and content, ignoring accents.
  Searching by meaning comes later with embeddings.
- **Your PC**: the desktop app shows whether the worker is online, busy or off.

## Tests

```powershell
cd worker; uv run pytest -q; uv run ruff check
cd ..\web; npm test; npm run lint
cd ..\desktop\src-tauri; cargo test
```

## Roadmap

- Phase 1 (done): capture, YouTube and article extraction, summaries, search.
  [`odd/tasks/phase-1-capture.md`](odd/tasks/phase-1-capture.md)
- Phase 2 (done): optional free models before Claude.
- Phase 3 (this): local-first, no cloud; desktop and Android apps, Anki-like
  sync. [`odd/tasks/phase-3-local-first.md`](odd/tasks/phase-3-local-first.md)
- Later: the designed and animated UI (GSAP), reels/TikTok transcription,
  images, search by meaning, browser extension.

## License

[MIT](LICENSE)
