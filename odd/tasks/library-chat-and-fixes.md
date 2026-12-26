# Library chat and capture fixes
Objective: clean Instagram/Facebook titles, transcribe only the start of long videos, and a chat that acts on the library with tools. Branch: `main` (trunk). Delivery: work-unit commits, push after checks. Runners: `cd worker && uv run --no-sync pytest -q`; `cd web && npx eslint src && npx tsc --noEmit && npx vitest run && npm run build`.

## Specs
- S1 — "para instagram y otras opciones esta bien el corte o captura del titulo como la fuente de instagrama que tengo ahora?" Preview titles like `Felipe Salinas en Instagram: "Clone any voice…"` become the caption (first sentence, short) with the name as author; Facebook titles that start with a counter (`7 mill. reproducciones · 21 mil reacciones | …`) drop the counter. Links already saved are fixed once.
- S2 — "Si son videos largos de youtbe es preferible solo transcribir una parte pequeña creo para ser mas optimos." Audio longer than 10 minutes: only the first 10 minutes are transcribed (instead of skipping videos over 30 minutes). Low-bitrate audio is downloaded; videos over 4 hours are not downloaded.
- S3 — "crea los arreglos y la opcion de un chat que sea el que consulte, que pueda crear espacios, que busque y llene  espacios, etc, que tenga tools de esta." A multi-turn chat on the desktop app whose model uses tools: search the library, read a link, list spaces, create and rename spaces, add links to and remove links from spaces. Changes go through the store (revs), so the phone syncs them. No tool deletes links or spaces.
- Assumptions: the chat runs on Claude (haiku) through the user's Claude Code sign-in, like the summaries; tokens logged as kind "chat". The old one-shot `/api/ask` stays.

## Tasks
| ID | Specs | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S1 | inline | done | 622 tests |
| T2 | S2 | inline | done | 625 tests; real 20-min talk: first 600 s transcribed in 158 s, no audio left |
| T3 | S3 | inline | done | 653 tests; live on a DB copy: created "Agentes IA", added 2 links, 6.4 s, 10.9k in / 0.8k out |
| T4 | S3 | inline | done | 268 web tests; desktop reinstalled; live in app: listed both spaces with their links, plain text, 7.9k tokens |
| T5 | S1–S3 | inline | done | 660 worker + 268 web tests; RDD review-f37c2264391c904b approved and acknowledged after one correction (7a40d16); advisories R1-003/R3-004 fixed |

## Log
- L1 (2026-12-25, user): "crea los arreglos y la opcion de un chat que sea el que consulte, que pueda crear espacios, que busque y llene  espacios, etc, que tenga tools de esta."
- L2 (2026-12-25): the saved Instagram post has no video (yt-dlp: "There is no video in this post"), so it keeps the preview tags. The summarizer already caps text at 40,000 chars (synthesis.MAX_CONTENT_CHARS).

- L3 (2026-12-25): first live run in the app printed Markdown and could not list a space without words; fixed (empty query lists newest, prompt asks for plain text). Titles backfill cleaned 2 saved social titles on the real library.
- L4 (2026-12-25): RDD found long or empty assistant turns broke later chat turns and a failed run hid tool changes; fixed in 7a40d16 and approved. Advisory: social title cleanup now runs per source in the router (also for video titles). Open advisory R3-003: chat replies have no clickable sources yet.
