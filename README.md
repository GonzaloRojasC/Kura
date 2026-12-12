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

# 3. Worker
cd worker
uv sync
uv run kura-worker
uv run pytest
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

| Variable | Value |
|---|---|
| `DATABASE_URL` | Postgres connection string (local: `postgresql://postgres:postgres@127.0.0.1:54322/postgres`) |

## Roadmap

Phase 1 (in progress): capture from Android and the web, YouTube and article
extraction, summaries with the Claude Agent SDK, full-text search. See
[`odd/tasks/phase-1-capture.md`](odd/tasks/phase-1-capture.md).

Later: reels/TikTok transcription, images, intent search, Spaces, browser
extension, agent, and the animated UI.

## License

[MIT](LICENSE)
