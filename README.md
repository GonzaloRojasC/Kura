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
 │ local SQLite copy with full│◄─────►│  ├─ HTTP API on port 8765 (LAN)  │
 │ text, auto-sync on Wi-Fi   │ Wi-Fi │  ├─ mDNS: _kura._tcp.local.      │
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
twice changes nothing, so an interrupted sync is safe to repeat.

**Connection.** Phone and PC sync when they are on the same Wi-Fi: the PC
announces itself with mDNS and the phone finds it by its id, even if its IP
changed. Sync runs when the app opens or comes back to the front, when the
network returns, every 60 seconds while the app is open, after a share, and with
the **Sync** button. Before sending its token to the PC it found, the phone asks
the PC to prove it is the one it paired with. Traffic is plain HTTP, so sync
only on a Wi-Fi you trust.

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

The library lives in `%LOCALAPPDATA%\Kura` (`kura.db` and `kura-server.log`);
the installer puts the program in `%LOCALAPPDATA%\Programs\Kura`. Configuration is by environment variables; see
[`worker/README.md`](worker/README.md#configuration). A `worker/.env` file is
loaded when present.

### Pair your phone

1. Put the phone and the PC on the same Wi-Fi.
2. In the desktop app open **Devices** and choose **Pair a device**: it shows a
   QR code that works once and for 5 minutes.
3. In the Android app open settings, tap **Scan QR** and point it at the code.

Each phone or tablet gets its own token; **Devices** lists them and **Unpair**
cuts one off at once. Without the desktop app, `uv run kura-server pair` prints a
pairing code. The first time the server runs, Windows asks whether Python may use
the network: allow it on **private networks** only.

Requests from the PC itself need no token; requests from anywhere else need a
paired device's token. `KURA_LAN=0` keeps the server on the PC only (no LAN, no
mDNS). Do not put a proxy in front of it: the server would see every request as
coming from the PC itself.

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
- **Chat** (desktop only): ask about what you saved or ask it to organize.
  Claude (through your Claude Code sign-in) uses tools on your PC to search
  the library, read a link, list, create and rename spaces, and add or remove
  links from them. It never deletes links or spaces; each change shows under
  its reply. The PC serves it at `POST /api/chat`, to the desktop app only.
- **Look**: the interface is in Spanish. Links sit in a bento grid whose tile
  shape follows the source (wide YouTube videos, tall reels and TikToks, text
  tiles for articles). Filter by source, frequent tag or time; hover a tile for
  its details, open it for the summary, spaces and tags. Links without a
  thumbnail get a generated cover. Animations use GSAP and respect the
  system's reduced-motion setting.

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
- Phase 3 (done): local-first, no cloud; desktop and Android apps, Anki-like
  sync. [`odd/tasks/phase-3-local-first.md`](odd/tasks/phase-3-local-first.md)
- Phase 4 (done): QR pairing, several devices, sync on the same Wi-Fi, link
  previews and full text on the phone.
  [`odd/tasks/phase-4-connection.md`](odd/tasks/phase-4-connection.md)
- Phase 5 (done): an Inbox and your own Spaces, several per link, chosen when
  sharing from the phone.
  [`odd/tasks/phase-5-organization.md`](odd/tasks/phase-5-organization.md)
- Phase 6 (done): the designed bento UI, animated with GSAP, in Spanish, on
  desktop and phone. [`odd/tasks/phase-6-designed-ui.md`](odd/tasks/phase-6-designed-ui.md)
- Next: [`odd/tasks/roadmap-phases-4-9.md`](odd/tasks/roadmap-phases-4-9.md)
- Later: robust capture and vault export, search by meaning, reels/TikTok
  transcription, images, browser extension.

## License

[MIT](LICENSE)
