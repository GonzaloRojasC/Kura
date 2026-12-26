# Phase 8 — Smart search and the agent

Objective: find any saved link by meaning without spending tokens, keep one clean Spanish tag vocabulary, and ask questions over the library through a layered agent that spends as few tokens as possible.
Branch: `main` (trunk-based, push after each verified commit). Delivery: work-unit commits. Test runners: `cd worker && uv run --no-sync pytest -q`; `cd web && npx vitest run`, `npx eslint src`, `npx tsc --noEmit`, `npm run build`.

## Specs

- S1 (roadmap S21) — Embeddings and hybrid search on the PC: "FTS5 words + local multilingual embeddings (`sqlite-vec`), no tokens per search."
  - Vectors live in a plain SQLite table and are scanned with NumPy (decision L4).
  - Model: `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` through fastembed (ONNX, CPU, 384 dims, ~240 MB downloaded once into the Kura data folder).
  - Each processed item gets one vector (title + summary + tags + key points); existing items are backfilled while the queue is idle.
  - Library search merges FTS5 and vector results (reciprocal rank fusion); with no model yet, search falls back to FTS5 alone.
- S2 (roadmap S20) — Tag vocabulary in Spanish: "El idioma de las etiquetas también creo que es ajustable, pero vamos a empezar con solo español."
  - Canonical tags in Spanish regardless of the content language; the model gets the existing tag list and reuses it.
  - A new tag is compared locally (embeddings) with existing ones: near-identical ones merge automatically, doubtful ones become suggestions; merges are kept as aliases.
  - One-time pass to unify existing tags. Target vocabulary: about 100–300 tags.
- S3 (roadmap S22) — Layered-search agent: "me gusta la idea que ya habíamos formulado, que sería la de una gente con búsqueda en capas."
  - Local retrieval (0 tokens) → summaries of the top 5–8 results → full text only when needed, filtered by spaces and tags.
  - The answer cites the links it used. The LLM wiki is out of the plan.
- S4 (roadmap S23) — Token measurement: "record the tokens each summary and agent answer uses; clean transcripts (timestamps, repeated lines) before summarizing."

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S4 | inline | done (9 tests RED→GREEN, suite 520) | b862999 |
| T2 | S1 | inline | done (12 tests RED→GREEN, suite 532; verifier fixes) | 6b7ce0f + fix |
| T3 | S2 | inline | done (16 tests RED→GREEN, suite 548) | 37afb29 |
| T4 | S3 | inline | done: backend bb62670, desktop UI 2a155cb | bb62670, 2a155cb |
| T5 | S1–S4 | inline | done except phone install (needs adb port) | see L11 |

Route evidence: one sequential feature, each task builds on the previous one (T3 needs T2's embeddings, T4 needs T2's retrieval and T1's token log), so no parallel writer units. Risk: T2 adds dependencies (fastembed, sqlite-vec) — item 5, gets an independent check.

## Log

- L1 (2026-12-25, user): "mira la idea es que se abarque todo el espacio con los paneles, no se muy bien como arreglar eso porque se tienen tamaños predefinidos, prueba ajustarlo, sino continua con lo faltante y pasa a la siguiente fase"
- L2: Bento packing landed first (30be13d). Phase 8 opened from roadmap S20–S23.
- L3: Feasibility on this PC: fastembed + sqlite-vec v0.1.9 load under Python 3.12 on Windows; model load ~23 s cold, ~240 MB. Nearest-neighbour checks: aprendizaje-automático ↔ machine-learning 0.877, time-series ↔ series-temporales 0.856, tutorial ↔ tutorial-para-principiantes 0.878, unrelated tags < 0.36. A generic tag and its narrower form score as high as true synonyms, so auto-merge needs a high bar (≥ 0.93) and the 0.80–0.93 band goes to suggestions.
- L4: T1 landed (b862999): prompt text drops caption timestamps, sound cues and repeated paragraphs; each summary logs provider and tokens in `token_log`; `GET /api/usage` (desktop only) gives totals. RDD assess: medium, under_budget.
- L5: T2 decision: vectors in a plain `item_vectors` table scanned with NumPy instead of sqlite-vec. sqlite-vec's vec0 is also a full scan in v0.1.x, so it buys nothing at a personal library's size and would need a loadable SQLite extension on every connection; fastembed is the only new dependency.
- L6: T2 on a copy of the real library (6 links): relevant results scored 0.31–0.55 ("estadística" → Estadística Avanzada 0.55, "cómo programar en la terminal" → Gentle Shell 0.54, "machine learning" → Deep Learning 0.43, IA paper 0.35, Data Science 0.31); unrelated queries topped at 0.25–0.27. Threshold set to 0.30. The model loads in a background thread; until then search uses words only.
- L7: T3 landed (37afb29). On the real library the one-time pass merged nothing and first suggested nonsense pairs of unknown one-word names (engram → anova 0.86, skool → engram 0.82); one-word pairs now need 0.90, which leaves only tutorial-para-principiantes → tutorial (0.89). Risk: item 1 (the one-time pass renames stored tags; aliases record each merge).
- L8: Independent verifier on T1+T2 (baseline d7f8394, candidate 6b7ce0f): S1 pass with advisories, S4 partial. Blocker: repeated caption lines inside one timed paragraph survived (youtube `_paragraphs` joined them before cleaning). One correction batch: `_paragraphs` drops a line equal to the previous one and sound cues; `clean_for_prompt` now touches only transcripts (at least half the paragraphs timed), so articles keep brackets and indentation; `search` clamps `limit` and skips links deleted since the last refresh before filling the limit; numpy declared; Hugging Face caches kept under the data folder; the refresher preloads the model. The verifier's probes became regression tests. Server start-up tests had begun downloading the real model; a conftest fixture now stubs the refresher. Suite 553, ruff clean.
- L9: RDD over the whole slice from d7f8394 stopped with `lens_context_budget_exceeded` (the T2 lock file); scope reduced to T3 + fix (base 6b7ce0f), user granted, lenses risk/resilience/reliability approved and acknowledged (lineage review-3c1da1a02c6c1216). T2 is covered by the independent verifier (L8). Advisories applied: only slug-like tags of up to four words reach the prompt (R1-001); a job skips the tag comparison while the model is not loaded (R4-001); a test runs one real refresher round, warming the model then the tidy chore (R3-002). R3-001 (mixed-case tags) does not apply: `Synthesis` lowercases tags before they are stored. Suite 556.
- L10: T4 backend: `POST /api/ask` (desktop only) runs `LibraryAgent`: hybrid search (0 tokens) → summaries of the top 6 done links, fenced in <library> → full text of at most two links only when the model asks for it (12k chars each, cleaned) → answer citing [n]. No match means no model call. Same model chain as summaries (free OpenAI-compatible first, then Claude haiku); each call logged as `agent` in `token_log`.
- L11: Desktop UI: "Preguntar" panel in the sidebar (desktop only) with cited sources that open the link; tag suggestions (Unir / No) and token totals in the Dispositivos panel. Web: 260 tests, eslint, tsc, build OK. Desktop rebuilt and reinstalled. Real check: "¿Qué cursos de programación guardé?" answered by claude:haiku citing 2 links, 2958 in / 443 out tokens, summaries only. Real suggestions: tutorial-para-principiantes→tutorial, data-engineering→data-science. The free model did not answer (no OpenAI-compatible model configured), so Claude was used. The phone APK has no new phase-8 features (desktop only); its bento update waits for the new adb port. Phase 8 closed.
- L12 (2026-12-25, user): "No me gusta que se vean franjas negras, puedes rellenando con colores difunidaos del mismo color de la miniatura o dame otra solucion, la idea es que trate de tener todo su tamaño original posible y el titulo lo mas que se pueda, en caso se tenga paginas sin captura entonces que se tome una captura con el modelo o otro metodo, si es imposible entonces que sean estos los que mas se adapten al tamaño que las que si tiene captura. Si son muy pocos o uno solo creo que estirarlo para toda la columna es demasiado creo. En su mayoria quiero que sea vea completo la imagen de la miniatura. [...] con la opcion de ctrl + s se active la barra izquierda y se quede abierta, con otra vez darle ese atajo que se oculte". Done in dc29ed2 + 911708d: black bars cut from kept images (YouTube hqdefault is 4:3 with baked-in bars; maxresdefault preferred), image ratio stored as `metadata.thumb_ratio`, tiles shaped by it, image shown whole over a blurred copy, image tiles grow at most one row while covers absorb height, few tiles no longer widened, pages with no image get a headless Edge screenshot, a one-time backfill fixed the 7 saved links. Ctrl+S pins the sidebar.
- L13: RDD (lineage review-d869c16386d3f4f5, granted) ended `escalated` with three corroborated findings, fixed here: Edge now goes through a local guard proxy that refuses private/loopback destinations for every request (redirects, scripts), verified live (public page shot in 9.9 s, loopback none); bars are cut only as even pairs on opposite sides; the sidebar pin effect runs only on pin changes and keeps it open while focused. R3-002 (unknown causality) had no readable detail. Worker 586 tests, web 265.
