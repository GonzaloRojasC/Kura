# Phase 5 — Organization: Inbox and Spaces

Objective: the user groups links in Spaces they create by hand; links without a space live in the Inbox; spaces can be chosen when sharing from the phone and sync both ways. Tags stay automatic and separate.
Branch: `main` (trunk-based: commit per work unit, push after local checks) · Delivery: direct to `main` · Runners: `pytest` (worker), `vitest` (web).

## Specs

From `odd/tasks/roadmap-phases-4-9.md` S8–S13 (user's words quoted there):

- S1 — Inbox: "Y todo esto estaría dentro de un inbox, ¿no?" The Inbox is every item that belongs to no space. A shared or pasted link with no space chosen lands there.
- S2 — Free, manual Spaces: "Yo creo un espacio y podría al momento de compartir este enlace desde el celular colocarlo en un espacio que corresponda ... que cada uno elija, sea libre." Create, rename and delete spaces on the PC and on the phone. A name is 1–60 characters after trimming; names need not be unique.
- S3 — Several spaces per item: "Varios espacios". An item can be in any number of spaces; add and remove it from the PC or the phone.
- S4 — Space picker at share time on the phone: optional, works offline, default Inbox. The capture is saved first (never lost or delayed by the picker); the choice then adds memberships.
- S5 — Offline conflicts: a space deleted while a device still adds items to it → those additions are ignored and the items stay in, or return to, the Inbox if they have no other space. Deleting a space never deletes items. Space and membership changes sync both ways; the PC applies them in a fixed order.
- S6 — Tags stay automatic and separate from spaces. Space suggestions are out of scope for this phase.
- S7 — Views: the library can show All, Inbox, or one space, with item counts; each item shows its spaces. Plain functional UI (the designed UI is phase 9); UI copy in English for now.

## API contract

Data on the PC: table `spaces` (id TEXT uuid, made by the client or the server; name; created_at; updated_at; rev); table `item_spaces` (item_id, space_id, added_at; primary key both). Deleted spaces leave a tombstone in the same global `rev` sequence (table `space_tombstones` or a kind column; a tombstoned id can never be created again). Every space change takes the next global `rev`; every membership change bumps the item's `rev`.

Item JSON gains `space_ids: string[]` (sorted by when it was added), in list, get and sync payloads.

Desktop (loopback or token, like the rest of the API):
- `GET /api/spaces` → `{spaces: [{id, name, created_at, updated_at, rev, item_count}]}` ordered by name (case-insensitive), plus `{inbox_count, all_count}`.
- `POST /api/spaces` body `{name, id?}` → 201 `{space}`; 400 `{error:"invalid_name"}`; 409 `{error:"space_deleted"}` if `id` is tombstoned; same `id` again → 200 with the existing space (idempotent).
- `PATCH /api/spaces/{id}` body `{name}` → 200 `{space}`; 404 `not_found`; 400 `invalid_name`.
- `DELETE /api/spaces/{id}` → 204 (memberships removed, affected items' rev bumped, tombstone written); 404 `not_found`.
- `PUT /api/items/{id}/spaces` body `{space_ids: [...]}` → 200 `{item}` (replaces the set; unknown or deleted space ids are dropped silently); 404 `not_found`.
- `GET /api/items?space=<id>` or `?space=inbox` filters the list (works with `q` and `limit`).
- `POST /api/items` accepts optional `space_ids` (unknown/deleted ids dropped).

Sync:
- `GET /api/sync?since=` also returns `spaces` (changed since) and `deleted_spaces` (ids tombstoned since).
- `POST /api/sync` body gains optional arrays, applied in this order: `space_creates [{id, name}]` → `space_renames [{id, name}]` → `captures` (now with optional `space_ids`) → `memberships [{item_id, space_id, op: "add"|"remove"}]` → `retries` → `deletes` → `space_deletes [{id}]`. Results gain matching arrays with one entry per input `{id | item_id+space_id, ok: bool, error?}`; errors: `invalid_name`, `space_deleted`, `not_found`. Replaying the same push changes nothing (idempotent). A membership `add` to a tombstoned or unknown space is ignored with `space_deleted`/`not_found`; the phone then drops it from its queue and, after the pull, shows the PC's truth.

Phone (LocalBackend): keeps `spaces` and memberships locally (SQLite, safe migration), queues space and membership operations with the existing queue, applies them optimistically, and replaces local state with the PC's on pull (the PC is the authority).

## Tasks

| ID | Specs | Route | Status | Commit |
|----|-------|-------|--------|--------|
| T1 | S1–S6 server side | delegated, parallel with T2 (disjoint: `worker/`) | done; verifier PASS | ea9fd37, b5bfef5 |
| T2 | S1–S7 clients (desktop HttpBackend + phone LocalBackend + UI + share picker) | delegated, parallel with T1 (disjoint: `web/`, `mobile/`) | done; verifier PASS; device check passed | dcd2706, a405210 |
| T3 | docs + device check | inline | done | (READMEs in ea9fd37, dcd2706) |

Route evidence: two independent units of several hundred lines each with disjoint surfaces, launched together against the contract above; the parent context is past the long-session backstop. Risk: item 1 (persisted format: new tables and item JSON field, migrations of existing libraries on PC and phone) → independent verifier after T1/T2, RDD per commit.

## Log

- L1 (2026-12-25, user): "Arrancá la fase 5"
- L2 (2026-12-25): baseline on `main` 6a3011b (phase 4 closed): worker 389 passed, web 169 passed. Design choices (assumptions, not user requirements): names not unique; the capture is saved before the picker; membership travels on the item (`space_ids`, item rev), spaces travel as their own sync stream.
- L3 (2026-12-25): worker 438, web 195. Independent verifier: no blockers; PC and phone migrations keep all rows; real uvicorn + real phone LocalBackend end to end matched counts on both sides; replayed push byte-identical. Fixed a pre-existing 500 on non-text ids in `retries`/`deletes` (now 400). Recorded behavior (assumption): concurrent renames of one space resolve as last push wins, not PC wins — acceptable for one user; revisit if it bothers. Minor races noted (pull may briefly show PC state over an unsent local change; picker `not_found` on a removed duplicate) — corrected by the next sync.
- L4 (2026-12-25): RDD on 399f0a8..b5bfef5 (risk, resilience, reliability) approved and acknowledged; warnings fixed next: `fileItem` now checks the link before making a new space and only adds, under the store lock (a pull is never undone); memberships an older PC left unanswered move to the PC's item id instead of being lost. UI interaction tests remain a gap (no DOM test setup); covered by the device check.
- L5 (2026-12-25, user): "parece que si fuciona". Device check: APK installed over wireless ADB; on the PC, space `prueba` holds 2 items, Inbox 2, All 4, synced from the phone. Phase 5 closed.
