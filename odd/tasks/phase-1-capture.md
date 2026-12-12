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
| T2 | S6 | inline | done | bbb5264 |
| T3 | S7 | inline | done | 1ce1037, b25e9f4 |
| T4 | S8 | inline | done | 61ac2cf, ba460a6, 5eb9d8d, (L14 fix) |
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
- L9 (2026-12-12, T2): user confirmed `main` as GitHub default branch and resumed T2. RED: pgTAP suite failed (no tables). Migration `20261212045834_initial_schema.sql`: `items`, `jobs`, `kura_spanish` text search config (unaccent + spanish_stem), fts trigger, owner RLS, `auth.enable_signup=false`. GREEN 22/22. Sign-up check first succeeded because `db reset` does not restart Auth; after `supabase stop/start` POST /auth/v1/signup → 422 `signup_disabled`.
  Risk: item 2 (security: RLS and auth config) → independent verifier: S6 PASS, no blockers. Applied advisories in one correction batch with RED→GREEN tests: revoked default client grants (TRUNCATE bypasses RLS; anon had it), fts trigger now fires on every write (client could persist a tampered vector), composite FK `jobs(item_id, owner_id) → items(id, owner_id)`. Anon reads now raise 42501 (REST 401) instead of returning `[]`. Suite 28/28 PASS.
  Deferred to T8: add `items`/`jobs` to the `supabase_realtime` publication (verifier advisory 4). Note: `edge_runtime` container exits after Docker Desktop restarts; unused in phase 1.
- L10 (RDD, T2): `bbb5264` assessed vs 57edc54 with `--escalate-item 2` → high, review due. User granted consent ("Review this change"). Lenses: review-risk (no findings) and review-reliability (one SUGGESTION, R3-001: T2 commit placeholder in this table — fixed here). State approved; acknowledged with `review acknowledge-approved`, authority burned (lineage review-3cd032428dba952f). Reviewed boundary advances to bbb5264.
- L11 (2026-12-12, T3): user: "Sí, subí y seguí" (pushed T2, started T3). Read Next 16.5 route.md: Web Request/Response handlers, Node runtime default. Added `@supabase/supabase-js`, `vitest` (needed `@types/node@^22`, matches Node 22). RED→GREEN in three slices: `normalizeUrl` (unit), `public.capture_item(owner, url, canonical, source, captured_from)` SQL function (insert item + job in one transaction, `on conflict do nothing` → duplicate; execute revoked from anon/authenticated, granted to service_role), `POST /api/capture` (Bearer token → `auth.getUser`, then RPC with the secret key; 201/200 duplicate/400/401).
  Risk: item 2 (auth, service-role writes) → independent verifier: S7 MET, no blockers (10 parallel captures → one item/one job; RPC denied to anon 401 and user JWT 403). Applied advisories with RED→GREEN tests: reject control characters/NUL and lone surrogates (were 500), URLs > 2048 chars, embedded credentials, `youtu.be` without id; only youtube.com/m.youtube.com/youtu.be are rewritten to www (music.youtube.com kept). Not applied: distinguishing Auth outages (503) from invalid tokens, and fragment stripping — noted for later.
  Checks: unit 35/35, integration 10/10 (`npm run test:integration`, creates and deletes its own user), DB 38/38, lint clean, build OK. `npm test` excludes integration tests so it runs without Docker.
- L12 (2026-12-12, T3 review): commits 1ce1037 (normalizeUrl + vitest) and b25e9f4 (capture_item + /api/capture). RDD: slice bbb5264..HEAD and 819749f..HEAD both stop with `lens_context_budget_exceeded` (package-lock.json diff is over the reviewer budget and cannot be split from package.json), so 1ce1037 has no RDD receipt; covered by the independent verifier and 35 unit tests. b25e9f4 reviewed alone (escalate item 2, lenses risk+reliability, consent granted): approved, acknowledged, lineage review-f9325b132112603b. Advisories (informational): R1-001 raw `url` is stored trimmed while normalizeUrl trims internally — consistent, no action; R3-001 an Auth outage in `getUser` is reported as 401 `invalid_token` — deferred (already noted in L11), revisit before the share target relies on 401 to drop sessions.
- L13 (2026-12-12, T4): user: "Sí, subí y seguí" (pushed T3, started T4). Next 16.5 docs: `app/manifest.ts` with typed `share_target`; install needs only manifest + HTTPS (no service worker); `cacheComponents: true` requires reading `searchParams` inside `<Suspense>`. Built: manifest (standalone, 192/512 PNG placeholder icons generated with `ImageResponse`, share_target GET /share title/text/url), `/login` (email + password, `signInWithPassword`, redirect to a validated `next`), `/share` (first http(s) link from url → text → title; no session → `/login?next=…`; one POST per link via `oncePerKey`; states saved/already/no link/invalid/unavailable+retry/error; 401 → local sign-out and login), minimal home (signed-in email, sign out). `/api/capture` now answers 503 `auth_unavailable` for network failures, 429 and 5xx from Auth (T3 advisory R3-001).
  Browser check (local stack, throwaway user): share without session → login keeps the share → after login exactly one POST, "Saved to Kura", one item + one job with canonical URL; same video via m.youtube.com → "Already in Kura"; no link → "No link to save". Found and fixed two bugs only visible in the real app: prerender error (searchParams outside Suspense) and a lost or doubled capture because the router keeps visited pages alive (now one attempt per link shared across instances).
  Risk: item 2 (login redirect, session handling, auth classification) → independent verifier: one BLOCKER, open redirect — `safeNextPath` accepted `/\t/evil` (browsers strip tab/LF/CR → `//evil`), reproduced in a real browser. Fixed with RED→GREEN tests: reject control characters and backslashes, then require the resolved origin to stay the same. Also applied: Auth 429 → 503 (was 401, would sign the user out), keep a balanced closing ")" in shared links. Verified OK: manifest and icons, 401 and 503 flows in the browser, XSS (shared text rendered as text only), 503 vs 401 matrix against a mock Auth.
  Checks: unit 69/69, integration 12/12, DB 38/38, lint clean, build OK (`/login`, `/share` partial prerender). Not verified: Chrome installability and the Android share sheet (need HTTPS and a device; planned with T9 deploy).
- L14 (RDD, T4): slice b25e9f4..5eb9d8d (escalate item 2, lenses risk+reliability, consent granted): approved, acknowledged, lineage review-229faaf4e196b4dc. Reviewed boundary advances to 5eb9d8d. Uncommitted doc change auto-closed as passive (low risk). Advisories:
  R3-001 (fixed in the following commit): a rejection from `captures.get` (missing env, failing `getSession`) left /share on "Saving…" with no retry; now shows the error state with "Try again". Test-first exception: no component test setup (jsdom/Testing Library) exists, and adding it for a 10-line rejection branch is out of proportion; covered by lint, typecheck and `oncePerKey` tests for rejected attempts.
  R1-001 (design, kept): /share saves on load from GET params, so another site can add a link to a signed-in user's library (inherent to a GET share target). Assumption recorded for T6: since the worker on the PC fetches captured URLs, extractors must refuse private, loopback and link-local addresses (SSRF guard).
- Next: T5 worker skeleton (S9).
