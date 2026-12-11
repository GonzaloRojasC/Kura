# Phase 1 — Capture from phone, find it later

Objective: end-to-end slice (share → queue → PC worker → summary → text search) usable daily.
Branch: `feat/phase-1-foundation` · Delivery: ask-on-risk · Runners: `vitest` (web), `pytest` (worker).

## Specs

- S1 — Daily use and portfolio: "debes entender que tambien quiero usarla para mi uso diario aparte del portafolio".
- S2 — Function before looks: "primero centrarnos en que sea funcional y luego vemos como se verá". GSAP animations come in a later phase.
- S3 — Built from scratch; Karakeep is a reference for ideas only (user choice: "Desde cero, Karakeep de referencia").
- S4 — Done criterion: sharing a YouTube video and an article from Android shows them on the web within minutes with summary and tags, and both are findable by a word in their content.
- S5 — Repo layout: `web/` (Next.js), `worker/` (Python with uv), `supabase/` (CLI + migrations), README, `.env.example`, license. `supabase start` and the web dev server start locally.
- S6 — Schema: `items` and `jobs` tables, Spanish full-text index, single-user RLS with sign-ups disabled; `supabase db push` builds everything from zero.
- S7 — Capture endpoint `/api/capture`: validates session, normalizes URL (`utm_*`, `si`, `igsh`, `fbclid`, `youtu.be`, `m.youtube.com`), detects source, deduplicates by canonical URL, enqueues a job.
- S8 — PWA with Web Share Target (`manifest.json`, `/share` page, Supabase Auth login); Kura appears in Android "Share".
- S9 — Worker skeleton: claims jobs with `FOR UPDATE SKIP LOCKED`, exponential backoff retries, heartbeat so the UI knows whether the PC is on.
- S10 — Extractors: YouTube captions and articles (`trafilatura`), tested with recorded fixtures (no network).
- S11 — Synthesis via Claude Agent SDK (Haiku): summary, key points, tags, type, validated with pydantic; invalid output marks the item `failed` with a visible error.
- S12 — Functional web (no design): item list with status, Realtime updates, full-text search, "retry" button.
- S13 — Deployment: Supabase project, Vercel deploy, installed PWA, worker running on the PC.

## Tasks

| ID | Specs | Route | Status | Commit |
|----|-------|-------|--------|--------|
| T1 | S5 | inline | done | c3a148c, 4ef0ed2 |
| T2 | S6 | inline | pending | — |
| T3 | S7 | inline | pending | — |
| T4 | S8 | inline | pending | — |
| T5 | S9 | inline | pending | — |
| T6 | S10 | inline | pending | — |
| T7 | S11 | inline | pending | — |
| T8 | S12 | inline | pending | — |
| T9 | S13 | inline | pending | — |

Route rationale: sequential dependent units; no Writer trigger (no parallel independent units yet).

## Log

- L1 (2026-12-10, user): "Aca iremos haciendolo, quiero que hagas la primera fase pequeña para esclarecer las tareas necesarias, debes entender que tambien quiero usarla para mi uso diario aparte del portafolio, sobre la ui quiero pensarlo bien y que se vea bacan, primero centrarnos en que sea funcional y luego vemos como se verá, verdad me gustaria animaciones fluidas con gsap y disitintos movimientos dinamicos. aca lo iremos viendo: https://github.com/GonzaloRojasC/Kura.git — Me gusta la base de la opcion de el primer repo que me diste la opcion opensource."
- L2 (2026-12-10, user): chose "Desde cero, Karakeep de referencia (Recommended)"; approved T1 start ("dale").
- L3: Environment — no pnpm (use npm), Supabase CLI via `npx supabase` (3.6.0), Docker installed but daemon not running at T1 start; remote repo empty, work on `feat/phase-1-foundation`.
- L4 (T1): Scaffolded `web/` (Next.js 16.5.1, React 19.3, Tailwind 4, App Router, src dir; its AGENTS.md warns APIs differ — read `node_modules/next/dist/docs/` before coding), `worker/` (uv package `kura-worker`, Python 3.12, pytest + ruff), `supabase/` (`config.jsonc`, Postgres 17). Root README, MIT LICENSE (default, user may change), `.gitattributes` (LF), `.gitignore` (ignores `.atl/`). `.env.example` files could not be written (permission rule denies `.env*`); variables are documented in README tables instead.
  Checks: `uv run pytest` 1 passed; `ruff check` clean; `npm run lint` clean; `npm run build` OK; `next dev` served `/` with HTTP 200. Pending: `npx supabase start` (Docker Desktop not running). The CLI also offered an experimental local stack (`SUPABASE_EXPERIMENTAL_STACK_ENABLED`); not applied, offered to user.
- L5 (RDD): mode on (default). T1 commit c3a148c assessed late against the empty tree: risk medium, `review_due: false`, reason `under_budget` → no native review; stays pending until a high-risk commit or user request.
- L6 (2026-12-10): user opened Docker Desktop and asked to stop unused containers. Stopped (not removed) `blueflow-lab-suricata-1`, `-victim-1`, `-attacker-1` (restart policy unless-stopped, so they stay down). First `npx supabase start` paused at user request mid image pull (9 Supabase images cached, no containers created); CLI process stopped. User: "t2 lo dejamos pa despues".
- L7 (2026-12-11): `npx supabase start` completed. `supabase_vector` (log collector) went unhealthy (cannot read the Docker socket on Windows); disabled `analytics` in `supabase/config.jsonc`. After restart: 10 containers, 0 unhealthy; Auth health 200, Studio 200, Postgres 17.12 answers, `vector` extension available. T1 closed. The CLI again offered the experimental local stack; not applied.
- L8 (RDD): 4ef0ed2 assessed vs c3a148c: medium, under_budget, no review (pending slice c3a148c..4ef0ed2).
- Next: T2 schema (S6), when the user resumes it. Before T2, start Docker Desktop and `npx supabase start`.
