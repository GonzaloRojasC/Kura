# Phase 4 — Connection: pair by QR, sync on the same Wi-Fi

Objective: phones and tablets pair with the PC by scanning a QR, find it on the home Wi-Fi by themselves and sync automatically; Tailscale is no longer needed. Shares carry a light preview and the phone keeps the full text.
Branch: `main` (trunk-based: commit per work unit, push after local checks) · Delivery: direct to `main` · Runners: `pytest` (worker), `vitest` (web), `cargo test` (desktop).

## Specs

From `odd/tasks/roadmap-phases-4-9.md` S1–S7 (user's words quoted there):

- S1 — Same Wi-Fi only: "Lo que yo quiero es que simplemente se sincronice cuando estén juntos y estén las dos prendidas en una misma red Wi-Fi, ¿no? Por ejemplo, como la forma en que detecta la aplicación de Phone Link". The server listens on the LAN (all interfaces, port `KURA_PORT`) and announces itself with mDNS as `_kura._tcp.local.` (TXT `id=<pc_id>`, `v=1`, `name=<computer name>`). `KURA_LAN=0` turns both off (loopback only). The phone finds the PC whose `id` matches the paired one, even if its IP changed, and syncs on app open, on returning to the app, when the network comes back, and every 60 s while open. The Sync button stays.
- S2 — QR pairing: the desktop app shows a QR; the phone scans it once; no manual token copying. The QR holds a one-time pairing code (expires after 5 minutes, usable once), the PC id, its LAN addresses and the port — never a long-lived token.
- S3 — Several devices: "me gustaría que sea para más de un dispositivo, o sea, podría utilizarlo en 2 celulares o un celular y una tablet y podría sincronizar a la PC." Each paired device gets its own token (stored hashed on the PC). The desktop lists paired devices (name, paired at, last seen) and can unpair one; an unpaired device's token stops working at once.
- S4 — Drop Tailscale: `KURA_SYNC_HOST` is removed from the code and docs. Non-loopback requests still need a device token. Windows firewall: allow on private networks only (documented).
- S5 — Link preview at share time: "que solamente en el celular se capture la metadata y se sincronice". The phone reads Open Graph / oEmbed (title, thumbnail, author) without AI; empty when the page hides them. The preview travels with the capture and the PC shows it until processing replaces it.
- S6 — Full text on the phone: "mejor que se quede toda las transcripcion en el celular tambien, me retracto". Sync can include `content_md`; the phone stores it and reads it offline.
- S8 — PC identity before the token (from the T2 report): a device on the same Wi-Fi could announce the paired `pc_id` and receive the phone's bearer token. The phone must verify the PC with `POST /api/hello` before sending its token to any discovered address. Plain HTTP stays; docs say to sync only on trusted Wi-Fi.
- S7 — Installer folder: the NSIS default (`%LOCALAPPDATA%\Kura`) equals the data directory; install to `%LOCALAPPDATA%\Programs\Kura` instead.

## API contract changes

- `GET /api/pairing/info` (loopback only) → `{pc_id, name, port, addresses: [ipv4...]}`.
- `POST /api/pairing` (loopback only) → 201 `{code, expires_at, qr}` where `qr` is the JSON string encoded in the QR: `{"kura":1,"pc":"<pc_id>","name":"<name>","port":8765,"addrs":["192.168.x.y"],"code":"<code>","key":"<key>"}`. `key` is a random url-safe secret (256 bits) created with the pairing code, stored with it, expiring and invalidated with it; neither side sends it over the network. The phone rejects a QR without `key` and asks to update the desktop app.
- `POST /api/pair/hello` (any address, no token; body capped like `/api/pair`) body `{nonce}` (16–128 chars) → 200 `{pc_id, proof}`, proof = hex HMAC-SHA256(key = the current pairing `key` as UTF-8 bytes, message = `nonce:pc_id:host:port`, host/port as in `/api/hello`); 404 `{error:"no_pairing"}` without an unexpired code; 400 `invalid_body`; 413 `too_large`; 429 `too_many_attempts` after 5 requests from one address within 5 minutes (counted apart from `/api/pair` failures, cleared by a successful pairing). The phone posts the pairing code to a QR address only after this proof and `pc_id` verify for the exact host:port it dialed. A new code replaces the previous unused one.
- `POST /api/pair` (any address, no token) body `{code, device_name}` → 201 `{device_id, token, pc_id, name}`; 400 `{error:"invalid_code"}` if unknown, used or expired. Rate limited: after 5 failed attempts from one address, 429 `{error:"too_many_attempts"}` for 5 minutes.
- `GET /api/devices` (loopback only) → `{devices: [{id, name, created_at, last_seen_at}]}`.
- `DELETE /api/devices/{id}` (loopback only) → 204; 404 `{error:"not_found"}`.
- Auth: a non-loopback request needs `Authorization: Bearer <device token>` of a non-revoked device (constant-time compare of hashes); success updates the device's `last_seen_at`. The old single `token` file is imported once as a device named "Legacy device" so an already-paired phone keeps working until re-paired.
- `GET /api/sync?since=<rev>&content=1` → items also carry `content_md`.
- `POST /api/sync` captures and `POST /api/items` accept optional `title`, `thumbnail_url`, `author` (strings, length-limited, http(s) thumbnail only); stored until the worker writes its own result.
- `POST /api/hello` (any address, no token; body capped like `/api/pair`) body `{device_id, nonce}` → 200 `{pc_id, proof}` where `proof` = hex HMAC-SHA256(key = the device's stored token hash bytes (sha256 of the token), message = `nonce + ":" + pc_id + ":" + host + ":" + port`, where host/port are the PC's local socket address for that connection and, on the phone, the IPv4 and port it dialed — so a proof relayed through another machine does not verify); 404 `{error:"unknown_device"}` for unknown or revoked devices; 400 `{error:"invalid_body"}` for a missing/invalid nonce (16–128 chars). The phone sends its bearer token to a discovered address only after this proof verifies (S8).
- Loopback-only endpoints answer 403 `{error:"loopback_only"}` from other addresses even with a valid token.

## Tasks

| ID | Specs | Route | Status | Commit |
|----|-------|-------|--------|--------|
| T1 | S1, S2, S3, S4, S5 (server side), S6 (server side) | delegated, parallel with T2 (disjoint: `worker/`) | done; verifier PASS; RDD approved | 315386a, 67152ef |
| T2 | S1, S2, S3, S5, S6 (clients) | delegated, parallel with T1 (disjoint: `web/`, `mobile/`) | done (runtime on device pending) | 1f50179 |
| T3 | S7 | inline (desktop config) | done (generated installer.nsi includes the hook; RDD medium, under_budget) | 3f43390 |
| T4 | S4 docs, all | inline: READMEs, device check on the phone | done (device check passed) | 8699796 |
| T5 | S8 + review advisories | delegated (context backstop), worker + web | done; verifier blockers B1–B3 fixed and rechecked PASS; RDD approved | f76b198, 4789d87 |
| T6 | review advisories R1-001 (QR code sent to an unverified address), R1-002 (preview regex backtracking) | delegated | done; verifier PASS; RDD approved | ec202ab, 789f16e |

Route evidence: T1 and T2 are independent units of several hundred lines with disjoint surfaces, launched together against the contract above; the parent context is past the long-session backstop. Risk: item 2 (auth, tokens, pairing, LAN exposure) → independent verifier after T1/T2, RDD assess per commit.

## Log

- L1 (2026-12-25, user): "te acuerdas que tenemais consas instaladas y creadas en dockers, creo que estan que ocupan espacio. Por la parte de supabase y vercel ya estan borradas.  Y arranca con la fase 4"
- L2 (2026-12-25): baseline on `main` 5c534a7: worker 291 passed + ruff clean, web 101 passed + lint clean, desktop 6 passed. Kura's local Supabase containers, volumes, network and images removed from Docker (~8 GB) with the user's approval; `blueflow-lab` untouched.
- L3 (2026-12-25): Tauri's NSIS template sets `StrCpy $INSTDIR "$LOCALAPPDATA\${PRODUCTNAME}"` for currentUser, then `RestorePreviousInstallLocation` (a previous install's folder wins) — confirms S7. Capacitor stays on 8: plugin majors 9 need core 9 (Node 24); use `@capacitor-mlkit/barcode-scanning@8`, `@capacitor/app@8`, `@capacitor/network@8`.
- L4 (2026-12-25): T1 336 passed; independent verifier PASS on S1–S6 server side, no blockers; notes fixed in 67152ef (lone surrogate / deep nesting → 400, `/api/pair` body capped at 4096 → 413, wrong tokens no longer take the write lock); 341 passed. RDD review (risk, resilience, reliability) approved and acknowledged; advisories: legacy token not rotated by replacing the file, no warning for a leftover `KURA_SYNC_HOST`, plain HTTP on the LAN, `token` prints a revoked legacy token silently, preview fields not checked with `is_text`, unpaginated first full-text sync, `last_seen_at` write failure turns a valid request into a 500.
- L5 (2026-12-25): T2 128 web tests, lint, tsc, build, `npm run sync`, `assembleDebug` OK. mDNS via `@devioarts/capacitor-mdns@0.2.0` (peer core ^8). Writer flagged that discovery + plain HTTP lets a spoofer get the token → S8/T5.
- L6 (2026-12-25): T5 writer: `nonce:pc_id` alone can be relayed by an impostor to the real PC's `/api/hello`. Contract amended to bind the proof to the dialed address (`nonce:pc_id:host:port`). ARP spoofing on plain HTTP stays out of scope (trusted Wi-Fi).
- L7 (2026-12-25): verifier on 1f50179+f76b198: B1 cached proof reused after the address moved, B2 stale prefilled form skipped hello, B3 surrogate-clipped preview made the phone drop the capture. Fixed in 4789d87 (hello before every token use, `addressEdited` flag, code-point clipping, rejected captures kept or resent without preview, legacy device tracked by id); recheck PASS; worker 373, web 154. RDD (risk, reliability) approved and acknowledged; advisories R1-001 (the QR code is posted to each QR address before any identity check), R1-002 (preview regexes can backtrack on hostile HTML), R3-001..R3-005 minor. APK and installer built.
- L8 (2026-12-25): T6: QR `key` + `POST /api/pair/hello` so the code only goes to a verified PC; preview uses a linear scanner (pathological inputs were 0.6–1.7 s, now under 200 ms). Worker 389, web 169. A new phone app needs the updated desktop app (QR without `key` is refused).
- L9 (2026-12-25): verifier on ec202ab: no blockers; the head-only cut lost late or body tags, so 789f16e reads the first 512 KiB (first value wins) with the same linear scanner. RDD (risk, reliability) approved and acknowledged; suggestions only (unclosed quote ends the scan; absolute 200 ms timing guard).
- L10 (2026-12-25, user): "listo, ya escaneé el QR y sincronizó" / "Si comparti y se emparejo en ambos lados." Device check on the Redmi Note 13 Pro over Wi-Fi without Tailscale: QR pairing created device `23117RA68G`; a shared YouTube link reached the PC with preview, was processed (done, thumbnail, summary) and showed on the phone. Desktop installed to `%LOCALAPPDATA%\Programs\Kura` by the new hook; server listens on 127.0.0.1 and 0.0.0.0. Phase 4 closed. Left to the user: unpair "Legacy device".
