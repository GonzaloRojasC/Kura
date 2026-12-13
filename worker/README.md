# kura-server

Python program that runs on your PC. One process keeps your library in a SQLite
file, runs the worker (extracts content, writes summaries and tags) and serves
the HTTP API that the desktop and Android apps use.

```bash
uv sync
uv run kura-server                 # API + worker; Ctrl+C to stop
uv run kura-server run --no-worker # API only
uv run kura-server token           # prints the device token (to pair the phone)
uv run kura-server import-supabase # copies the old Supabase library (see below)
uv run kura-server --version
uv run pytest                      # no network, no Claude calls
```

`kura-worker` still exists as an alias of `kura-server`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `KURA_DATA_DIR` | `%LOCALAPPDATA%\Kura` (Windows), `~/.local/share/kura` | Holds `kura.db` (WAL) and `token` |
| `KURA_PORT` | `8765` | API port on `127.0.0.1` |
| `KURA_SYNC_HOST` | unset | Extra address to listen on, such as the PC's Tailscale IP |
| `KURA_WORKER_ID` | computer name | Name shown in the worker status |
| `KURA_POLL_INTERVAL` / `KURA_HEARTBEAT_INTERVAL` / `KURA_JOB_TIMEOUT` | 5 / 30 / 600 s | Worker timings |
| `KURA_LLM_*` | unset | Optional free model tried before Claude (below) |
| `DATABASE_URL` | unset | Only for `import-supabase` |

## API and sync

Loopback requests (`127.0.0.1`) need no token. Any other request needs
`Authorization: Bearer <token>`; the token is created on first start in the data
directory and printed by `kura-server token`. Browser pages from origins other
than the Kura apps (Tauri, Capacitor, `localhost`) are refused, and so are loopback
requests whose `Host` is not a loopback name (DNS rebinding). The contract is in
`odd/tasks/phase-3-local-first.md`:

- `GET /api/health`, `GET|POST /api/items`, `GET|DELETE /api/items/{id}`,
  `POST /api/items/{id}/retry`.
- `GET /api/sync?since=<rev>` returns every item and deletion after `rev`;
  `POST /api/sync` applies queued captures, retries and deletes idempotently.

Every item change takes the next global `rev`; deletions leave a tombstone. The
PC is the only authority, so clients never merge. Search is SQLite FTS5 over
title, summary, tags and full text, ignoring accents.

## Moving from Supabase

```bash
DATABASE_URL=postgresql://... uv run kura-server import-supabase
```

Copies items keeping ids, dates and results. Running it twice adds nothing; items
that had not finished are queued again.

## How the queue works

Jobs live in the same SQLite file (`queue.py`); the rules are the ones from phase 1.

- A claim takes the oldest ready job by priority, so a job is never handed to two workers.
- A finished job marks its item `done`.
- A failure retries later (30 s, 60 s, 120 s... doubling per attempt, at most one
  hour) or fails for good after 5 attempts. Raise `PermanentJobError` from a handler
  to fail at once with a message for the user; any other exception is retried.
- The heartbeat runs every 30 s on its own thread. It tells the apps the worker is on
  and renews the 15-minute lease of the job in progress. If the worker dies, the job
  is claimed again once the lease expires.

A job that runs longer than `KURA_JOB_TIMEOUT` (10 minutes) is failed and retried
later, so a stuck download cannot block the worker. One SQLite connection is shared
by the API threads and the worker threads behind a lock.

## What gets extracted

| Link | How | Saved on the item |
|---|---|---|
| YouTube video (`watch`, `shorts`, `live`, `embed`) | oEmbed for the details, captions with `youtube-transcript-api` (manual before automatic, Spanish, then English, then any) | title, channel, thumbnail, captions as one timestamped paragraph per minute |
| Any other page | `trafilatura` for the article text and metadata | title, author, date, image, language, text as Markdown |
| Pages that only serve preview tags (Instagram, TikTok, X…) | the same, falling back to the preview description | title, image, description as the text |

A video without captions is still saved with its details. Pages that are not
HTML (PDFs, images) fail with a message for now.

## Summaries, key points and tags

After extraction, `synthesis.py` asks Claude (Haiku) for a summary, up to six
key points, a few tags and a content type (`tutorial`, `news`, `job_offer`,
`opinion`, `resource`, `other`). It runs through the Claude Agent SDK with your
own Claude Code login on this PC, so sign in once with `claude` first. If
`ANTHROPIC_API_KEY` is set, the SDK uses that key instead (billed per use).

The answer is checked with pydantic. One that does not fit fails the item for
good with a visible error; a rate limit or an outage is retried later.

Claude runs isolated: no tools, an empty working directory, and none of your
Claude Code settings, `CLAUDE.md`, hooks, MCP servers or plugins. Saved pages
may contain text written to steer an AI, so the content is fenced as data and
the model can only answer.

### Free models first (optional)

To spend less of your Claude usage, the worker can first ask any chat API in
the OpenAI format, such as a local [OmniRoute](https://github.com/diegosouzapw/OmniRoute)
that rotates free models. Add to `worker/.env`:

| Variable | Example | Meaning |
|---|---|---|
| `KURA_LLM_BASE_URL` | `http://127.0.0.1:<port>/v1` | The API's address, up to `/v1` |
| `KURA_LLM_MODEL` | `free-combo` | The model or combo name to ask for |
| `KURA_LLM_API_KEY` | | Its key, if it needs one |
| `KURA_LLM_TIMEOUT` | `60` | Seconds to wait before falling back |

The same prompt, the same fence and the same pydantic check apply. Any failure
(the API is off, a rate limit, an answer that does not fit) falls back to Claude
for that item, and the log says why. Each item records who wrote its summary in
`metadata.synthesized_by` (`openai-compatible:<model>` or `claude:haiku`).

If you run OmniRoute, keep it listening on `127.0.0.1` only, so nobody on your
network can use your provider keys through it.

## Network safety

Links arrive from the share sheet, so the worker treats them as untrusted.
`extract/fetch.py` resolves every host and refuses private, loopback,
link-local and other non-public addresses before connecting, on every
redirect, and connects to the address it checked. It ignores proxy settings,
gives up on pages over 5 MB or slower than 60 seconds, and follows at most five
redirects.
