# Phase 7 — Robust capture and the vault

Objective: links keep their thumbnail and stay understandable when the source disappears; same-platform duplicates merge; the whole library can be exported and imported.
Branch: `main` (trunk-based, push after each verified commit). Delivery: work-unit commits. Test runners: `cd worker && uv run pytest -q`; `cd web && npm test`, `npx eslint src`, `npx tsc --noEmit`, `npm run build`.

## Specs

- S1 (roadmap S14) — Thumbnails kept on the PC (compressed), because social CDN links expire.
  - After processing, the PC downloads the thumbnail, resizes it (max 640 px wide) and saves it as WebP in its data folder; the item's `metadata.thumb` records it. A failed download never fails the job.
  - The PC serves it at `GET /api/thumbs/{id}`. The desktop shows the saved copy and falls back to `thumbnail_url`.
  - The phone downloads each saved thumbnail during sync and keeps it locally, so it shows offline.
- S2 (roadmap S16) — Unreachable sources: "que se quede guardado y que indique que no se puede capturar" (private or deleted at capture time). No AI.
  - When processing fails because the page is gone or private (HTTP 401, 403, 404, 410, 451, or a private/removed YouTube video), the item stays saved with its preview and `metadata.availability = "unavailable"`. The UI says it could not be captured (private or deleted) instead of showing a technical error. Retry still works.
- S3 (roadmap S15) — Deleted sources: "en caso sean la fuente sea un Instagram o TikTok, se haya eliminado la fuente oficial, que te salga un mensajito o un nuevo tag de que indique que ha sido eliminado. Esto sin usar token ... Me gustaría que sea automático o por código."
  - The PC rechecks processed links in the background, by code and without tokens: a few links at a time, each at most once a week. Only clear signals count: HTTP 404/410, YouTube oEmbed saying the video is gone, TikTok oEmbed refusing the link.
  - A removed link gets `metadata.availability = "removed"` (and `removed_at`); it syncs to the phone. The tile shows a small "Eliminado" badge and the detail explains it. If the link comes back, the flag is cleared.
- S4 (roadmap S17) — Duplicates: "Solamente me interesan los duplicados de una misma plataforma." Same content on two platforms stays as two items.
  - The canonical URL identifies the content within a platform: YouTube `watch`, `shorts`, `live`, `embed` and `youtu.be` with the same video id are one item; Instagram `p`, `reel`, `reels`, `tv` with the same code are one item; TikTok and X/Twitter status links drop their query; X and Twitter are one host. Python and TypeScript normalizers stay in step.
  - Short links that only reveal the content after a redirect (vm.tiktok.com, tiktok.com/t/…) are resolved by the worker; when the resolved link is already saved, the newer item merges into the older one (spaces kept) and disappears with a tombstone.
- S5 (roadmap S18) — Export the vault: "tendríamos la opción de exportar nuestra bóveda ... y que cada uno independientemente lo guarde en el medio que él desee como forma de respaldo". One file (library, thumbnails, settings) plus an import that restores it. No cloud provider integration for now.
  - The desktop's settings get "Exportar bóveda": the PC writes one `.zip` (library JSON with full text, spaces and memberships, saved thumbnails, non-secret settings) into the user's Downloads folder and the UI shows where.
  - "Importar bóveda" takes that file and merges it: items and spaces that are missing are added, existing ones are kept. Secrets (API keys, device tokens) are never exported.
  - Assumption: export and import run on the desktop (the PC holds the vault); the phone gets imported items through sync.

## Tasks

| ID | Specs | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S4 | inline | done | RED 18 py / 17 ts; GREEN worker 468, web capture 57; Risk: item 1 (startup rewrite of stored canonical URLs + merge, DB backup first) |
| T2 | S2, S3 | inline | done | RED import errors + web helper; GREEN worker 489, web 237; Risk: none (additive metadata keys) |
| T3 | S1 | inline | done | RED missing module/thumbSrc; GREEN worker 498, web 243; Risk: none (new files, new table, new route behind the existing auth) |
| T4 | S5 | inline | done | RED missing vault module / exportVault; GREEN worker 507, web 246; Risk: none (new loopback-only routes, additive) |
| T5 | S1–S5 | inline | done | worker 507, web 246, APK + desktop installer built and installed |

- T1 — Same-platform canonical URLs (Python + TypeScript) and merge after redirect resolution.
- T2 — Unavailable at capture, background recheck for removed sources, badges and messages.
- T3 — Thumbnails saved on the PC, served, used on desktop and cached on the phone.
- T4 — Vault export and import.
- T5 — Full checks, desktop and APK builds, install, device check with the user.

Route evidence: each unit is one behavior; units touch shared files (server.py, store.py, es.ts, tile.tsx), so they run inline one after another (no Writer trigger).

## Log

- L1 (2026-12-25, user): "arrancá la fase 7"
- L2: scope taken from the roadmap (`roadmap-phases-4-9.md`, S14–S18). Decisions taken as defaults, recorded here: availability lives in `metadata` (no schema change); weekly background recheck, few links per run; export writes to Downloads; import merges.
- L3: T1 done. YouTube watch/shorts/live/embed/youtu.be → watch?v=ID (start time and playlist dropped), Instagram p/reel/reels/tv → /p/CODE/, TikTok video and X status drop the query (X → x.com/i/status/ID). Opening an older library re-applies the rules once (meta canonical_version=2), backs the database up next to itself, keeps the older item and moves spaces over. vm/vt.tiktok.com and tiktok.com/t/ links take the canonical URL they redirect to, or merge into the saved one. The phone needs no change: the PC answers duplicates with the existing id and syncs tombstones.
- L4: RDD on T1 (granted, lenses risk + reliability): 5 findings, all fixed in one correction (76 lines): Instagram reels/audio pages and YouTube embed/videoseries + embed/live_stream no longer collapse; a short link only takes a redirect target that names one video. Targeted validation could not inspect the frozen trees twice (no verdict, attempt not consumed): blocked, reported to the user. Migration dry run on a copy of the real PC database: 5 items, no change, no backup. Commit fa3f2fe.
- L5: T2 done. Permanent failures with HTTP 401/403/404/410/451 or a private/removed YouTube video set metadata.availability=unavailable (status stays failed, Retry works; a successful retry clears it). SourceChecker runs as the worker's idle task (at most every 10 min, 5 links per run, each link at most weekly): 404/410 on the page, YouTube oEmbed 404, TikTok oEmbed 400/404 mark it removed (+removed_at, new rev); a page that answers again clears it; busy sites, bot walls (403) and network errors change nothing and take no rev. Tiles show "No disponible" / "Eliminado" badges; the detail explains it.
- L6: T3 done. Pillow (added to worker deps) saves `thumbs/<id>.webp` (max 640 px wide, quality 78) after processing, from the page's image or the phone's preview; version = 12-char sha256 in metadata.thumb. GET /api/thumbs/{id} (loopback or device token, ids validated, cached a year since the URL carries ?v=). Idle chores prune files of deleted items. Desktop thumbSrc points at the PC copy (CSP img-src gained http://127.0.0.1:8765); the phone downloads up to 40 copies per sync into a new SQLite `thumbs` table as data URLs and shows them offline. Links saved before T3 keep their CDN thumbnail (no backfill).
- L7: T4 done. `vault.py`: export writes `kura-vault-<date>.zip` to the user's Downloads (vault.json format 1 with items incl. content_md and space_ids, spaces, empty settings; thumbs/<id>.webp stored as is). Devices, pairing keys and API keys are never read. Import merges through store.create_space (keeps ids, skips spaces deleted here) and store.import_item (keeps what exists), restores memberships and thumbnails for new items only; refuses non-vault files (400 invalid_vault), caps vault.json at 512 MB, thumbs at 5 MB, upload at 1 GB; thumbnail names go through the id check. Both routes are loopback_only (a paired phone gets 403). Desktop panel gains a BÓVEDA section with Exportar/Importar; imported items reach the UI through the normal polling.
- L8: T5. Builds OK; desktop reinstalled, APK installed (app.kura.mobile). Real PC: export wrote a zip to Downloads (5 items, 1 space, 0 thumbs: those links predate T3); the word 'token' appears only inside article text, no secrets; importing that same file gave items_added 0, items_kept 5. Pending: the user shares a new link to see a kept thumbnail on desktop and offline on the phone. RDD: T3 (e0bfeee, escalated item 2: file-serving route + CSP) awaits the user's review choice; T2 and T4 assessed medium/under_budget.
- L9: RDD on 1aa23f4..2d6e75b (T3+T4, the T3-only target went stale after the T4 commit; user granted again with the wider scope): lenses risk + reliability, approved and acknowledged (lineage review-b5a667e02b28e58d). Advisory follow-ups fixed in one commit: Pillow decodes only JPEG/PNG/WEBP/GIF/AVIF (restore only WEBP); vault import survives damaged entries (zlib/OSError); phone thumbnail download stops at the first network error, 15 s timeout, skips copies the PC lacks until restart; tile and detail fall back to the link's own thumbnail, then the cover, when an image fails. R3-003 not applicable: set_item_spaces already drops unknown or deleted space ids.
- L10: Device check passed (2026-12-25): a newly shared YouTube link got a kept WebP thumbnail (480x360, 21 KB) served by /api/thumbs; the user confirmed it shows on the phone with Wi-Fi off. Phase 7 closed. Open: T1 review lineage review-df4a26481122e445 has no validator verdict (frozen trees unreadable).
