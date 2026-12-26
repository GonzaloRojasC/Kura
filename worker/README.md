# kura-server

Python program that runs on your PC. One process keeps your library in a SQLite
file, runs the worker (extracts content, writes summaries and tags) and serves
the HTTP API that the desktop and Android apps use. Phones and tablets pair with
a one-time code and sync over the home Wi-Fi.

```bash
uv sync
uv run kura-server                 # API + worker; Ctrl+C to stop
uv run kura-server run --no-worker # API only
uv run kura-server pair            # one-time pairing code and the QR text
uv run kura-server devices         # paired devices
uv run kura-server token           # prints the legacy token (older app versions)
uv run kura-server import-supabase # copies the old Supabase library (see below)
uv run kura-server --version
uv run pytest                      # no network, no Claude calls
```

`kura-worker` still exists as an alias of `kura-server`.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `KURA_DATA_DIR` | `%LOCALAPPDATA%\Kura` (Windows), `~/.local/share/kura` | Holds `kura.db` (WAL) and the legacy `token` |
| `KURA_PORT` | `8765` | API port |
| `KURA_LAN` | on | `0` listens on `127.0.0.1` only and turns mDNS off |
| `KURA_WORKER_ID` | computer name | Name shown in the worker status |
| `KURA_POLL_INTERVAL` / `KURA_HEARTBEAT_INTERVAL` / `KURA_JOB_TIMEOUT` | 5 / 30 / 600 s | Worker timings |
| `KURA_LLM_*` | unset | Optional free model tried before Claude (below) |
| `KURA_GROQ_API_KEY` | unset | Optional Groq key: video audio is transcribed there first (below) |
| `DATABASE_URL` | unset | Only for `import-supabase` |

## API and sync

The server listens on every interface and announces itself with mDNS as
`_kura._tcp.local.` (TXT `id`, `v`, `name`), so a paired phone finds it even after
its address changed. When Windows asks about the firewall, allow it on **private
networks only**. `KURA_LAN=0` keeps everything on this computer.

Traffic is plain HTTP, not encrypted: **sync only on a Wi-Fi you trust**. A
leftover `KURA_SYNC_HOST` is ignored, with a warning at startup.

Loopback requests (`127.0.0.1`) need no token. Any other request needs
`Authorization: Bearer <token>` of a paired device. To pair, the PC creates a code
(valid 5 minutes, usable once) shown as a QR, and the phone trades it for its own
token; only token hashes are stored, and unpairing a device stops its token at
once. A `token` file from an earlier version is imported once as "Legacy device",
so a phone paired with it keeps working. Replacing the file's content unpairs the
old legacy token and imports the new one (at the next start or `token` command).
If "Legacy device" was unpaired, `kura-server token` prints no token: it says so
and exits with status 1; pair again with `kura-server pair` or the desktop QR.

Browser pages from origins other than the Kura apps (Tauri, Capacitor,
`localhost`) are refused, and so are loopback requests whose `Host` is not a
loopback name (DNS rebinding). The contract is in
`odd/tasks/phase-4-connection.md`:

- `POST /api/pair/hello` `{nonce}` answers `{pc_id, proof}`, signed with the `key`
  in the QR, so the phone checks an address before posting the code to it.
- `POST /api/pair` `{code, device_name}`, `POST /api/pair/hello` and
  `POST /api/hello` are the only routes open to other computers without a token.
  Five wrong pairing codes block that address for 5 minutes.
- `POST /api/hello` `{device_id, nonce}` (nonce of 16 to 128 characters) answers
  `{pc_id, proof}`, where `proof` is the hex HMAC-SHA256 of `nonce:pc_id:host:port` (the PC's address for that connection, so a relayed proof fails) keyed
  with the SHA-256 of that device's token. A phone checks it before sending its
  token to an address it found by itself. Unknown or unpaired devices get 404
  `unknown_device`.
- Loopback only: `GET /api/pairing/info`, `POST /api/pairing`, `GET /api/devices`,
  `DELETE /api/devices/{id}`.
- `GET /api/health`, `GET|POST /api/items`, `GET|DELETE /api/items/{id}`,
  `POST /api/items/{id}/retry`.
- `GET /api/sync?since=<rev>` returns every item and deletion after `rev`
  (`&content=1` adds the full text), plus `spaces` changed and `deleted_spaces`
  (ids) deleted after it; `POST /api/sync` applies the queued changes idempotently.
- A capture may carry `title`, `author` and `thumbnail_url` read on the phone;
  they show until processing finds its own.

### Spaces and the Inbox

The contract is in `odd/tasks/phase-5-organization.md`. A space is a group made by
hand (name of 1 to 60 characters, not necessarily unique). An item can be in any
number of them; with none it is in the Inbox. Every item carries `space_ids`, in
the order they were added.

- `GET /api/spaces` answers `{spaces, inbox_count, all_count}`; each space has its
  `item_count`.
- `POST /api/spaces` `{name, id?}` (201, or 200 if the id exists; 409
  `space_deleted`), `PATCH /api/spaces/{id}` `{name}`, `DELETE /api/spaces/{id}`.
  Deleting a space never deletes items, and its id is never used again.
- `PUT /api/items/{id}/spaces` `{space_ids}` replaces the set; `POST /api/items`
  takes optional `space_ids`, added even if the link was already saved. Unknown or
  deleted ids are dropped.
- `GET /api/items?space=<id>|inbox` filters the list, also with `q` and `limit`.
- `POST /api/sync` takes optional `space_creates`, `space_renames` (`[{id, name}]`),
  `captures` (with `space_ids`), `memberships`
  (`[{item_id, space_id, op: "add"|"remove"}]`), `retries`, `deletes` and
  `space_deletes` (`[{id}]`), applied in that order. Each space entry gets
  `{..., ok, error?}`: `invalid_id`, `invalid_name`, `invalid_op`,
  `space_deleted` or `not_found`. A membership may name a capture of the same push
  by the id the phone gave it, even if the link was saved under another; later,
  use the `item_id` of the capture's result.

Every item or space change, memberships included, takes the next global `rev`;
deletions leave a tombstone. The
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
| Video posts (Facebook, Instagram, TikTok, LinkedIn, X) | `yt-dlp` downloads the audio, Whisper transcribes it | the post's real title, author, image, its text plus the transcript |
| Posts with no video, or that need a login | preview tags, as for any page | title, image, description as the text |

A YouTube video without captions is transcribed the same way. Pages that are
not HTML (PDFs, images) fail with a message for now.

### Transcribing videos

The audio goes into a throwaway folder and is deleted as soon as it is
transcribed, also when something fails. The smallest audio stream is
downloaded (about 25 MB an hour). Of audio longer than 10 minutes only the
first 10 minutes are transcribed (`metadata.transcribed_seconds`): it says what
the video is about in a few minutes of work. Videos over 4 hours and live
streams are not downloaded. A failed transcription never fails the link; it
keeps the post text.

- **Local (default):** faster-whisper's `small` model, downloaded once (about
  460 MB) into `models/whisper` in the data folder. It runs on the CPU: 45 s of
  audio take about 12 s. It uses an NVIDIA GPU when its CUDA 12 libraries
  (cuBLAS, cuDNN) are installed. On the CPU it uses half the cores and greedy
  decoding (`beam_size=1`), skipping silence, so the computer stays usable.
- **Groq (optional):** with `KURA_GROQ_API_KEY` set, audio goes to Groq's hosted
  Whisper (`whisper-large-v3-turbo`, free tier, files up to 25 MB) first, and
  to the local model when Groq fails. The key is read from the environment
  only; it is never stored or exported.

Switch it off in the desktop app (**Dispositivos → Transcribir videos**), or
with `PUT /api/settings {"transcribe_videos": false}` from the PC itself: video
posts are then saved from their preview only and nothing is downloaded. The
choice is kept in the database and read for every link; it starts on.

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

## Search, tags and questions

- **Search by meaning.** `GET /api/items?q=` merges word search (SQLite FTS5)
  with meaning search: a small multilingual model
  (`paraphrase-multilingual-MiniLM-L12-v2`, about 240 MB, downloaded once into
  `%LOCALAPPDATA%\Kura\models`) embeds each processed link on the PC. Until the
  model is loaded, search uses words only.
- **One tag vocabulary.** Tags are always Spanish slugs. New tags close to an
  existing one are merged locally (no tokens); doubtful pairs become
  suggestions: `GET /api/tags/suggestions`, `POST /api/tags/merge {from, to}`,
  `POST /api/tags/dismiss {tag, candidate}`.
- **Ask the library.** `POST /api/ask {question, space?, tags?}` searches on
  the PC first (0 tokens), sends the summaries of the best 6 links to the model,
  and the full text of at most two only when the model asks for it. The answer
  cites its links. Nothing found means no model call.
- **Token use.** Every summary and question logs its tokens;
  `GET /api/usage` returns the totals.

These routes answer only the desktop app on this PC (loopback).

## Network safety

Links arrive from the share sheet, so the worker treats them as untrusted.
`extract/fetch.py` resolves every host and refuses private, loopback,
link-local and other non-public addresses before connecting, on every
redirect, and connects to the address it checked. It ignores proxy settings,
gives up on pages over 5 MB or slower than 60 seconds, and follows at most five
redirects.
