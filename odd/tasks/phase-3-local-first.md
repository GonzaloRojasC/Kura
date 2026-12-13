# Phase 3 — Local-first: the PC holds the library, the phone syncs like Anki

Objective: drop Supabase and Vercel. The PC keeps the whole library in SQLite and runs the worker and a small HTTP API; a Tauri desktop app and a Capacitor Android app show it; the phone keeps its own copy and syncs with the PC over Tailscale.
Branch: `feat/phase-3-local-first` · Delivery: ask-on-risk · Runners: `pytest` (worker), `vitest` (web).

## Specs

- S1 — No cloud dependency: "quiero que sea como anki que tiene un boton de sincronizar", "porque dependemos menos de suapbase a largo plazo", "me gusta esa de sincronizar que me dices y no depender de nube". Supabase and Vercel are no longer used by the code. Shutting down the cloud projects is the user's own decision, outside this phase.
- S2 — Scope: "realiza los pasos necesarios para cambiar todo, menos pasar a interffaza detallada. Asegurate de actualizar el readme." and "lo importante ahora es lo funcional y las bases". UI stays functional and plain; design and GSAP come in a later session.
- S3 — PC store: one SQLite file (`kura.db`, WAL) under `KURA_DATA_DIR` (default `%LOCALAPPDATA%\Kura` on Windows, `~/.local/share/kura` elsewhere) holding items, jobs, worker status and a sync revision counter. Text search with FTS5 over title, summary, tags and full text, accent-insensitive. The worker claims jobs from it with the same retry/backoff/lease rules as phase 1 (S9 of phase 1) and the same extractors and Claude Haiku synthesis.
- S4 — PC API (`kura-server`): one process runs the worker and an HTTP API. Always listens on `127.0.0.1:<KURA_PORT>` (default 8765); also on `KURA_SYNC_HOST` (for example the PC's Tailscale IP) when set. Requests from loopback need no token; any other request needs `Authorization: Bearer <device token>`; the token is created on first start in the data directory and shown by `kura-server token`. Contract in "API contract" below.
- S5 — Sync (Anki-like): the PC is the authority. Each item change gets the next value of a global revision `rev`; deletions leave a tombstone with its `rev`. A client keeps the last `rev` it saw, pulls everything newer, and pushes its queued captures, retries and deletions, which the PC applies idempotently (captures carry a client-made UUID). Sync runs on app open, after a share, and with a "Sync" button.
- S6 — Desktop app: "con tauri se pueden hacer animaciones con gsap?", "pasamos a no usar supabase y tauri". A Tauri app shows the web UI in its own window; opening it starts `kura-server` if it is not running; closing the window leaves the worker running ("normal que quede activo incluso lo cierro, porque es útil cuando esté viendo videos y quiera hacer la carga").
- S7 — Android app: "no es mejor ir por lago nativo?". A Capacitor app with the same web UI; appears in the Android share sheet; stores its own copy (light fields: everything except the full text) in SQLite; queues captures offline; settings screen for the PC address and device token.
- S8 — Web UI: Next.js static export, no Supabase. A data layer with two implementations: HTTP to the PC (desktop) and local SQLite + sync (Android). Screens: library list with status, search, retry, delete, capture field, PC/worker status, sync button and last sync time (Android), settings (Android).
- S9 — Migration: `kura-server import-supabase` copies existing items from the old Supabase database (`DATABASE_URL`) into SQLite, keeping ids, dates and results; running it twice does not duplicate.
- S10 — README describes the new architecture, setup (worker, desktop app, Android app, Tailscale, pairing) and how to run tests; Supabase/Vercel instructions removed.

## API contract

JSON over HTTP. `Item` = `{id, url, canonical_url, source, status, last_error, captured_from, title, author, published_at, thumbnail_url, summary, key_points, tags, content_type, language, metadata, created_at, updated_at, processed_at, rev}`; full text (`content_md`) only in `GET /api/items/{id}`. Timestamps are ISO 8601 UTC.

- `GET /api/health` → `{version, worker: {id, last_seen_at, current_item_id}}`.
- `POST /api/items` body `{url, captured_from, id?}` → 201 `{item, duplicate: false}` or 200 `{item, duplicate: true}`; 400 `{error: "invalid_url"}`. URL normalization and source detection as in phase 1 (S7 of phase 1), dedupe by canonical URL.
- `GET /api/items?q=&limit=100` → `{items}` newest first, or by search rank when `q` is set.
- `GET /api/items/{id}` → `{item, content_md}`; 404 `{error: "not_found"}`.
- `POST /api/items/{id}/retry` → 200 `{item}`; 404; 409 `{error: "not_failed"}` unless the item failed.
- `DELETE /api/items/{id}` → 204; 404.
- `GET /api/sync?since=<rev>` → `{rev, items: [Item], deleted: [{id, rev}]}` with every change after `since` (light fields).
- `POST /api/sync` body `{captures: [{id, url, captured_from, captured_at}], retries: [id], deletes: [id]}` → `{rev, results: {captures: [{id, item_id, duplicate}], retries: [{id, ok}], deletes: [{id, ok}]}}`; applied in that order, each idempotent.
- Errors: 401 `{error: "unauthorized"}` without a valid token from a non-loopback address.

## Tasks

| ID | Specs | Route | Status | Commit |
|----|-------|-------|--------|--------|
| T1 | S3, S4, S5, S9 | delegated (parallel with T2) | done, verified | 737f17b, 0ff7d5f, eda9610 |
| T2 | S8 | delegated (parallel with T1) | done | f165c54, 21b9b69 |
| T3 | S6 | inline | done | c974751 |
| T4 | S7, S8 | delegated (parallel with T3) | done; share sheet on device pending user check | cd004d7, 8bfc45a, d9870de |
| T5 | S9, S1 | inline, in the user's terminal | done | — |
| T6 | S10 | inline | done | cdd24a9 |

Route evidence: T1 (Python backend) and T2 (web data layer and static export) are independent units with disjoint surfaces (`worker/` vs `web/`), each several hundred lines, launched together; the parent context is also past the long-session backstop.

## Log

- L1 (2026-12-12, user): "Bueno, realiza los pasos necesarios para cambiar todo, menos pasar a interffaza detallada. Asegurate de actualizar el readme. Luego iteraremos en otra sesion posibles ui  que luego incorporaremos, lo importante ahora es lo funcional y las bases."
- L2 (2026-12-12): context from the same conversation, verbatim: "me gusta mas la opcion de anki porque dependemos menos de suapbase a largo plazo, eso era lo que queria"; "me gusta esa de sincronizar que me dices y no depender de nube, de esa forma podriamos tener una app movil y otra de escritorio no?"; "pasamos a no usar supabase y tauri, pero realmente me recomiendas usar PWA? no es mejor ir por lago nativo?". Agreed plan: PC = SQLite + worker + sync server; Tauri desktop; Capacitor Android with SQLite and share sheet; Tailscale between them; Supabase and Vercel dropped.
- L3 (2026-12-12): assumptions — the phone keeps light fields only (full text stays on the PC, fetched on demand); the PC is the single authority, so no merge conflicts; Spanish stemming is replaced by FTS5 accent-insensitive matching. Toolchains missing on the PC: Rust, Android SDK, Tailscale (Java 24 present; Android needs JDK 21); installs need the user's permission.
- L4 (2026-12-12): T2 done — static export, `KuraBackend` + `HttpBackend` (mocked fetch tests), merge/status helpers; Supabase, login, share page, capture route and PWA manifest removed. web: 76 tests, lint, tsc, build OK. T1 done — `store.py` (one sqlite3 connection behind an RLock, `begin immediate` writes, global rev per item change, tombstones), SQLite queue with phase-1 rules, `server.py` (Starlette/uvicorn, loopback without token, bearer otherwise, CORS allow-list, 403 for loopback with unknown Origin), `kura-server run|token|import-supabase`, Python port of URL normalization. worker: 285 tests, ruff clean; smoke run on a temp data dir OK. Gaps: store.py written before its tests (no RED); import-supabase psycopg fetch untested against a live DB. Note: on this PC, folders this app creates under %LOCALAPPDATA% are private to the app, so the real data dir must be created by the user's own processes (desktop app or their terminal).
- L5 (2026-12-12): user authorized toolchain installs ("Sí, instalalas"): VS 2022 Build Tools (C++), Rustup, OpenJDK 21, Android Studio, Tailscale via winget, running.
- L6 (2026-12-12): independent verifier on T1: S3, S5, S9, contract and queue PASS; S4 FAIL with two blockers — B1 DNS rebinding (loopback request with a foreign Host and no Origin got 200), B2 blank token file let "Bearer " through from any address. Fixed in eda9610 (loopback needs a loopback Host name, 403 `forbidden_host`; blank token file is regenerated and an empty token never authorizes); RED observed for the 3 new tests, then 291 passed; verifier probe rechecked: Host evil.com → 403, "Bearer " → 401. Non-blocking notes kept: token file mode is not enforced on Windows; `POST /api/items` with a tombstoned id recreates the item (desktop explicit capture); web client maps every 400 to `invalid_url`; a same-machine reverse proxy (e.g. `tailscale serve`) would make remote clients look like loopback — do not use it, bind `KURA_SYNC_HOST` instead.
- L7 (2026-12-12): all toolchains installed (VS Build Tools C++, Rust stable MSVC, OpenJDK 21, Android Studio, Tailscale). T3 desktop: Tauri 2 (stable; 3.x is alpha) in `desktop/`, inline. T4 Android delegated in parallel (surfaces `mobile/`, `web/`).
- L8 (2026-12-12): T3 done in c974751 — Tauri 2 `desktop/`, launcher with 6 cargo tests (written with the code, no RED observed). Smoke on a scratch data dir: opening the release exe started kura-server hidden; the window polled `/api/sync` and `/api/health` (CORS from the Tauri origin OK); a captured link reached `done` with a real Claude summary; closing the window left the server answering; reopening it started no second server (one "Started server process" in the log). NSIS installer 2.13 MiB.
- L9 (2026-12-12): T4 code done (writer: 101 web tests, RED observed for local backend, share parser, address normalization). Capacitor 9 CLI needs Node >=24; the parent switched to Capacitor 8.7 (Node >=22) and share-target 8.0.70 instead of installing Node 24; `cap add android` + manifest patch OK (SEND text/plain filter, cleartext). `gradlew assembleDebug` not run: Android SDK missing until the user completes the Android Studio first-run wizard. Untested on device: share listener, SQLite plugin calls.
- L10 (2026-12-12): T6 README rewritten (architecture, setup, pairing, sync, import, tests); `supabase/` and `.vercelignore` removed; leftover local Supabase CLI state ignored via `.gitignore`.
- L11 (2026-12-12): APK built (13 MB) after `android.overridePathCheck=true` (repo path has "Ó"); user installed it by hand. In the user's own terminal: `KURA_SYNC_HOST=100.101.89.120` set as a user environment variable (`.env` is off-limits to the agent); desktop app installed silently to `%LOCALAPPDATA%\Programs\Kura` because the NSIS default `%LOCALAPPDATA%\Kura` is also the data directory; server answered on the Tailscale IP; `import-supabase` imported 2 items (both `done`); token copied to the clipboard without being shown. User (verbatim): "listo, ya lo pegué y sincronizó".
- L12 (2026-12-12): follow-up — the installer's default folder equals the data directory; move one of them (installer `/D` or a different default data dir) before others install it.
