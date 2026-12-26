# Roadmap — phases 4 to 9

Objective: plan the work after phase 3 (local-first PC server, Tauri desktop, Capacitor Android): Wi-Fi pairing and sync without Tailscale, Inbox and Spaces, robust capture, smart search with an agent, new sources, and the designed UI.
Branch: `main` (trunk-based since phase 4) · Delivery: commit per work unit, push after local checks · Runners: `pytest` (worker), `vitest` (web), `cargo test` (desktop).

Each phase gets its own feature document (`odd/tasks/phase-<n>-<name>.md`) when it starts; this file holds the agreed scope and order. Quotes are the user's words (2026-12-12).

## Specs

### Phase 4 — Connection: Wi-Fi pairing and sync

- S1 — Sync only on the same Wi-Fi: "Lo que yo quiero es que simplemente se sincronice cuando estén juntos y estén las dos prendidas en una misma red Wi-Fi, ¿no? Por ejemplo, como la forma en que detecta la aplicación de Phone Link". The PC announces itself on the LAN (mDNS `_kura._tcp`); the app finds it with Android NSD even if its IP changes and syncs automatically on app open, when joining Wi-Fi, and periodically while open; the Sync button stays.
- S2 — QR pairing: the desktop app shows a QR (PC id, address hints, device token); the phone scans it once. No manual token copying.
- S3 — Several devices: "me gustaría que sea para más de un dispositivo, o sea, podría utilizarlo en 2 celulares o un celular y una tablet y podría sincronizar a la PC." One token per device; the desktop lists paired devices and can unpair (revoke) one.
- S4 — Drop Tailscale: remove `KURA_SYNC_HOST` from the setup and docs; the server listens on the LAN for paired devices only (token required off loopback, as today). Windows firewall: allow on private networks only.
- S5 — Link preview at share time: "que solamente en el celular se capture la metadata y se sincronice". Title, thumbnail and author from Open Graph/oEmbed, no AI; empty when the page hides them behind a login.
- S6 — Full text on the phone: "mejor que se quede toda las transcripcion en el celular tambien, me retracto". The phone copy includes `content_md` (articles and transcripts).
- S7 — Installer folder: the NSIS default (`%LOCALAPPDATA%\Kura`) must not equal the data directory.

### Phase 5 — Organization: Inbox and Spaces

- S8 — Inbox: "Y todo esto estaría dentro de un inbox, ¿no?" Items with no space.
- S9 — Free, manual Spaces: "Yo creo un espacio y podría al momento de compartir este enlace desde el celular colocarlo en un espacio que corresponda ... que cada uno elija, sea libre." Create, rename, delete on PC and phone.
- S10 — Several spaces per item: "Varios espacios".
- S11 — Space picker at share time on the phone, optional, works offline; default Inbox.
- S12 — Offline conflicts: when a space is deleted while a device still adds items to it, those items return to the Inbox. Space and membership changes sync both ways; the PC applies them in order.
- S13 — Tags stay automatic and separate from spaces. Later (not in this phase): space suggestions for Inbox items that never move anything on their own.

### Phase 6 — Designed UI

- S27 — Custom design with GSAP animations for desktop and Android. Moved ahead of the remaining functional phases (2026-12-25): the main screens exist and are used daily. Starts with design proposals for the user to choose from before any code; later phases follow the chosen design system.
- S19 — Spanish UI: "me gustaría que el principal sea español y posteriormente cambiarlo a una configuración que acepte más de un idioma como inglés y español, pero por el momento que solo sea español." Strings kept in one place so a second language can be added later.

### Phase 7 — Robust capture and the vault

- S14 — Thumbnails kept on the PC (compressed), because social CDN links expire.
- S15 — Deleted sources: "en caso sean la fuente sea un Instagram o TikTok, se haya eliminado la fuente oficial, que te salga un mensajito o un nuevo tag de que indique que ha sido eliminado. Esto sin usar token ... Me gustaría que sea automático o por código."
- S16 — Unreachable sources: "que se quede guardado y que indique que no se puede capturar" (private or deleted at capture time). No AI.
- S17 — Duplicates: "Solamente me interesan los duplicados de una misma plataforma." Same content on two platforms stays as two items.
- S18 — Export the vault: "tendríamos la opción de exportar nuestra bóveda ... y que cada uno independientemente lo guarde en el medio que él desee como forma de respaldo". One file (library, thumbnails, settings) plus an import that restores it. No cloud provider integration for now.

### Phase 8 — Smart search and the agent

- S20 — Tag vocabulary in Spanish: "El idioma de las etiquetas también creo que es ajustable, pero vamos a empezar con solo español." Canonical tags in Spanish regardless of the content language; the model gets the existing tag list and reuses it; a new tag is compared locally (embeddings) with existing ones: near-identical ones merge automatically, doubtful ones become suggestions; merges are kept as aliases. One-time pass to unify existing tags. Target vocabulary: about 100–300 tags.
- S21 — Embeddings and hybrid search on the PC: FTS5 words + local multilingual embeddings (`sqlite-vec`), no tokens per search.
- S22 — Layered-search agent: "me gusta la idea que ya habíamos formulado, que sería la de una gente con búsqueda en capas." Local retrieval (0 tokens) → summaries of the top 5–8 results → full text only when needed, filtered by spaces and tags. The LLM wiki is out of the plan: "Lo del wiki LLM, podríamos dejarlo para después, todavía no lo agregamos dentro del plan."
- S23 — Token measurement: record the tokens each summary and agent answer uses; clean transcripts (timestamps, repeated lines) before summarizing.

### Phase 9 — New sources

- S24 — Reels, TikTok, LinkedIn and similar posts: audio downloaded with yt-dlp on the PC and transcribed; processing stays on the PC ("mejor es ir por la opción de cola que ya íbamos manejando").
- S25 — Transcription: Groq Whisper (free tier) first, local faster-whisper on the GPU as fallback, same pattern as the free-model layer.
- S26 — "Y sí, que el audio se borre después de escribir. También si es video, también que se elimine, claro."

### Across all phases

- S28 — Public repo: "lo voy a mostrar público para que cualquier persona lo utilice." Setup and docs must work for a new user; README updated each phase.
- S29 — Not now: own notes per item ("Tal vez sea un cambio futuro"), cloud backup integrations, Android background sync, more UI languages, the LLM wiki, DeepSeek or any summarizing on the phone.

## Tasks

| ID | Phase | Specs | Route | Status | Commit |
|----|-------|-------|-------|--------|--------|
| R4 | 4 Connection | S1–S7 | [`phase-4-connection.md`](phase-4-connection.md) | done | 315386a..789f16e |
| R5 | 5 Organization | S8–S13 | [`phase-5-organization.md`](phase-5-organization.md) | done | 399f0a8..a405210 |
| R6 | 6 Designed UI | S27, S19 | [`phase-6-designed-ui.md`](phase-6-designed-ui.md) | done | ad06a21..2e997f1 + app icon |
| R7 | 7 Capture and vault | S14–S18 | [`phase-7-capture-and-vault.md`](phase-7-capture-and-vault.md) | done | |
| R8 | 8 Search and agent | S20–S23 | [`phase-8-search-and-agent.md`](phase-8-search-and-agent.md) | done | |
| R9 | 9 New sources | S24–S26 | [`phase-9-new-sources.md`](phase-9-new-sources.md) | done | 2199024..HEAD |

Order rationale: Spaces sync over the connection of phase 4; robust capture and the vault protect the data before search builds on it; embeddings, the tag vocabulary and the agent share the same local model; new sources reuse the capture states of phase 6; design comes last ("lo importante ahora es lo funcional y las bases").

## Log

- L1 (2026-12-12, user): "Sí, escribilo" — after the proposed order: connection, organization, robust capture, smart search, new sources, UI design.
- L2 (2026-12-12): decisions gathered in conversation, quoted in the specs above. Phase 3 was merged to `main` through stacked PRs #16–#21 before this plan. Rejected options: Tailscale (sync only at home), DeepSeek on the phone (videos and future sources need audio transcription on the PC), on-device LLMs, cloud backup integrations for now.
- L3 (2026-12-25, user): "reordena, pero en un momento inslatare algunas cosas para hacer la UI". The designed UI (S27) moves to phase 6, with the Spanish UI (S19) folded into it; capture and vault become phase 7, search phase 8, new sources phase 9. Waiting for the user's UI tools before starting.
- L4 (2026-12-25, user): "Mantener GSAP". GSAP stays the only animation library for phase 6; the chosen 21st.dev references (built with Motion) are rebuilt with GSAP.
- L5 (2026-12-25, user): "el como se acomodan las miniatturas de las fuentes deben ser en estilo bento, cambia por el tipo de fuente, si es articulo, video vertical (tiktok, instagrma, etc) yooutueb video horizontal y asi". Phase 6 library is a bento grid; tile shape by source type, detected from the URL by code.
- L6 (2026-12-25, user): "tal vez hay problemas de la captura de el titulo por ejemplo con publicaiones de fb, si esto lo vez en una fase posterior, entonces todavia no lo hagas sino que tomalo en cuenta". Phase 9 must fix post titles for Facebook (today the title is the view/reaction counter, e.g. "7 mill. reproducciones · 21 mil reacciones | …"): take the post text or the page owner instead.
