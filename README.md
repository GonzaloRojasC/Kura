# Kura

Kura (蔵, "storehouse") is a personal library for the links you share from your
phone or PC: videos, reels, articles, posts and images. It saves a link in one
tap, extracts its content in the background (captions, transcript, article
text), summarizes and tags it, and lets you find it again by words or intent.

Kura is self-hosted: each person runs their own Supabase project, web app and
worker, with their own Claude subscription.

## Architecture

```
Phone / PC (PWA, Share Target)
   │  POST /api/capture
   ▼
Supabase (Postgres + pgvector, Auth, Storage, Realtime)  ← single source of truth
   ▲  claims jobs (FOR UPDATE SKIP LOCKED)
   │
Worker on your PC (Python): extract → transcribe → summarize → embed
```

| Folder | What it holds |
|---|---|
| `web/` | Next.js app: capture API, PWA, library UI |
| `worker/` | Python worker (uv): extractors, transcription, synthesis |
| `supabase/` | Supabase CLI config and SQL migrations |
| `odd/tasks/` | Phase plans and progress logs |

## Requirements

- Node.js 22+ and npm
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- Docker Desktop, running (for the local Supabase stack)
- Supabase CLI, used through `npx supabase`

## Local setup

```bash
# 1. Database (needs Docker running)
npx supabase start
npx supabase status        # prints the local URL and keys
npx supabase db reset      # rebuilds the schema from supabase/migrations
npx supabase test db       # runs the pgTAP tests in supabase/tests

# 2. Web app
cd web
npm install
npm run dev                # http://localhost:3000
npm test                   # unit tests
npm run test:integration   # API tests against the local Supabase stack

# 3. Worker (summaries use your Claude Code login: run `claude` once to sign in)
cd worker
uv sync
uv run --env-file .env kura-worker   # Ctrl+C to stop
uv run pytest                        # needs the local Supabase stack
```

### Your account

Kura is single-user, so public sign-ups are disabled. Create your account once:

- Local: open Studio at http://127.0.0.1:54323 → Authentication → Add user.
- Hosted: in the Supabase dashboard, add the user under Authentication, and
  turn off "Allow new users to sign up" in the Auth settings.

Row level security makes every row visible only to its owner, and anonymous
visitors see nothing.

### Environment variables

`web/.env.local`:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | API URL from `npx supabase status` (local: `http://127.0.0.1:54321`) |
| `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` | Publishable key from `npx supabase status` |
| `SUPABASE_SECRET_KEY` | Secret key; server-only, used by `/api/capture` |

`worker/.env`:

`DATABASE_URL` connects as the database owner (`postgres`): the queue functions
are closed to the API roles, so only this connection can run them. Treat it like
the secret key and keep it on your PC only.

| Variable | Value |
|---|---|
| `DATABASE_URL` | Postgres connection string (local: `postgresql://postgres:postgres@127.0.0.1:54322/postgres`) |
| `KURA_WORKER_ID` | Optional. Name shown in heartbeats and job locks; defaults to the computer name |
| `KURA_POLL_INTERVAL` | Optional. Seconds between queue checks when idle (default `5`; must be positive) |
| `KURA_HEARTBEAT_INTERVAL` | Optional. Seconds between heartbeats (default `30`; must be positive) |
| `KURA_JOB_TIMEOUT` | Optional. Seconds a link may take before the worker gives up and retries it later (default `600`; must be positive) |

## Capture API

`POST /api/capture` saves a link for the signed-in user.

```http
POST /api/capture
Authorization: Bearer <Supabase access token>
Content-Type: application/json

{ "url": "https://youtu.be/dQw4w9WgXcQ?si=abc", "capturedFrom": "android" }
```

`capturedFrom` is optional (`android`, `ios`, `extension` or `web`; default
`web`). The URL is normalized before saving: tracking parameters (`utm_*`,
`si`, `igsh`, `igshid`, `fbclid`) are removed and YouTube links (`youtu.be`,
`m.youtube.com`) become `https://www.youtube.com/watch?v=…`, so the same
content is saved once. URLs longer than 2048 characters, with control
characters, with embedded credentials (`user:pass@`) or a `youtu.be` link
without a video id are rejected with `invalid_url`.

| Status | Body | Meaning |
|---|---|---|
| 201 | `{ "id", "status": "pending", "duplicate": false }` | Saved and queued for processing |
| 200 | `{ "id", "status", "duplicate": true }` | Already saved; nothing new is queued |
| 400 | `{ "error": "invalid_body" }` or `{ "error": "invalid_url" }` | Missing or invalid fields |
| 401 | `{ "error": "missing_token" }` or `{ "error": "invalid_token" }` | No valid session |
| 503 | `{ "error": "auth_unavailable" }` | Supabase Auth could not be reached; keep the session and retry |

## Share from your phone

Kura is a Progressive Web App. Once installed, it appears in Android's
"Share" sheet:

1. Open Kura in Chrome on Android (it must be served over HTTPS, so use the
   deployed site, not `localhost`) and sign in.
2. Chrome menu → **Install app** (or **Add to Home screen**).
3. In any app (YouTube, Instagram, the browser…) tap **Share → Kura**. The
   `/share` page saves the link and tells you if it was already saved.

Many apps send the link inside the shared text instead of the URL field;
`/share` takes the first `http(s)` link from `url`, `text` or `title`. Without a
session it sends you to `/login` and saves the link right after you sign in.

You can try the page on a computer too:
`http://localhost:3000/share?text=https://youtu.be/dQw4w9WgXcQ`.

## Your library

Open Kura and sign in to see everything you saved, newest first. The list
updates live (Supabase Realtime) as your PC processes links:

- **Status**: waiting for your PC, processing, ready or failed. Failed items
  show why and have a **Retry** button that queues them again with fresh
  attempts.
- **Search**: full-text over titles, tags, summaries and content, ignoring
  accents and matching word forms (`guardado` finds `guardados`). Web-style
  operators work: `arroz -receta`, `"exact phrase"`. Searching by meaning, and
  across languages, comes later with embeddings.
- **Your PC**: shows whether the worker is running. It counts as off after 90
  seconds without a heartbeat; links saved meanwhile wait in the queue.

## Deploy

Kura runs on a Supabase project, a Vercel project and your PC.

1. **Supabase**: create a project, then from the repo root run
   `npx supabase login`, `npx supabase link --project-ref <ref>` and
   `npx supabase db push --remote`. In Authentication, turn off "Allow new
   users to sign up", create your user with "Auto Confirm User", and set the
   Site URL to your Vercel URL.
2. **Vercel**: from the repo root run `npx vercel login` and
   `npx vercel link`, set Root Directory to `web` in the project settings, add
   `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` and
   `SUPABASE_SECRET_KEY` (`npx vercel env add`, the secret one with
   `--sensitive`), then `npx vercel deploy --prod`. `.vercelignore` uploads only
   `web/`.
3. **Worker**: put the Supabase **Session pooler** connection string (port
   5432) in `worker/.env` as `DATABASE_URL`, then run it as in Local setup.
4. **Phone**: open the site in Chrome, ⋮ → **Install app** (not "Add to home
   screen"). In apps with their own share menu, such as YouTube, Kura is under
   **More**.

## Roadmap

Phase 1 (done): capture from Android and the web, YouTube and article
extraction, summaries with the Claude Agent SDK, full-text search. See
[`odd/tasks/phase-1-capture.md`](odd/tasks/phase-1-capture.md).

Later: reels/TikTok transcription, images, intent search, Spaces, browser
extension, agent, and the animated UI.

## License

[MIT](LICENSE)
