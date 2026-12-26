# Spaces as folders, chat side bar and lighter transcription

Objective: nested spaces shown as folders, a chat side bar with sources, a Ctrl+S fix, an opt-in lighter transcription, a "+" space chip in the detail view and compact phone filters. Branch: main (trunk). Delivery: commit per unit, push after local checks. Runners: `uv run --no-sync pytest -q` (worker), `npx vitest run` (web).

## Specs

- S1 Spaces as folders: "me gustaria ver todos los espacios como carpeta o similar y poder crear subcarpetas o subespacios". Assumption: a space may have one parent space (any depth); opening a space shows its subspaces as folders plus its own links; deleting a space keeps its subspaces by moving them up one level; links are never deleted. Subspaces sync to the phone and the phone can create them.
- S2 Chat side bar: "el chat no me gusta que salga al medio, creo que me gustaria mas como una barra a la izquierda, y que tenga mas componentes de  un chat, ademas de tener enlaces de las fuentes y asi." Desktop only; replies list the links the model used, each opens the link's detail.
- S3 Ctrl+S: "al volver a darle ctrl + s despues de una vez, debe voler a la barra por default, que se abre y cierra." The second press unpins and the bar collapses back to its hover behavior at once.
- S4 Transcription: "optimiza lo mas que puedas para que consumo lo menos de computo al descargar y hacer transcripcion, sino que sea una opcion de activar y desactivar que descargue y transcriba". A setting on the PC, switchable from the desktop app; lighter download and transcription settings. Assumption: the switch starts on.
- S5 Detail view: "en la parte que sale espacios dentro de leer detalles de una fuente, debe haber un mas como ultima opcion que sea la de crear un espacio."
- S6 Phone: "Checa un poco mejor la UI de movil y mejora que no se vea tan largo los botones de fuentes porque cuando se acumules entre espacios y tipos de fuente, se hara muy largo."

## Tasks

| ID | Specs | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S3, S5 | inline | done | eslint/tsc clean, 268 web tests; unpin blurs focus inside and collapses unless hovered |
| T2 | S4 | inline | done | 666 worker + 269 web tests; switch in meta, GET/PUT /api/settings (loopback), router reads it per job; CPU half cores, beam_size=1 |
| T3 | S1 | inline | done | 677 worker + 278 web tests; spaces.parent_id (additive alter), move_space with cycle check, delete moves children up, space_moves push, vault keeps parents, chat move_space tool. Risk: item 1 (persisted schema) |
| T4 | S1 | inline | done | Folders view (top level in All, children in a space), breadcrumbs, sidebar tree opening the viewed branch, Move select in space actions; checked in the browser against the PC |
| T5 | S2 | inline | done | ChatDock beside the sidebar (GSAP width, keeps the conversation), suggestions, typing dots, action list, source cards opening the link, copy, Enter to send; sources from a SOURCES line or the titles named; checked live (680 worker, 278 web tests) |
| T6 | S6 | inline | done | Phone row: Todo, Inbox and one source picker (native select) instead of every space and source pill; spaces sheet shows the tree indented; checked at 375px |
| T7 | S1–S6 | inline | done (phone install pending) | 684 worker + 281 web tests, lint, build; RDD review-4f9eac7cde30c0f6 approved after 4554b07; desktop reinstalled; APK built in Downloads, waiting for ADB |

## Log

- L1 (2026-12-25, user): "Sobre la opcion de espacios me gustaria ver todos los espacios como carpeta o similar y poder crear subcarpetas o subespacios. Checa mejoras, por ejemplo el chat no me gusta que salga al medio, creo que me gustaria mas como una barra a la izquierda, y que tenga mas componentes de  un chat, ademas de tener enlaces de las fuentes y asi. Ademas al volver a darle ctrl + s despues de una vez, debe voler a la barra por default, que se abre y cierra. Ademas optimiza lo mas que puedas para que consumo lo menos de computo al descargar y hacer transcripcion, sino que sea una opcion de activar y desactivar que descargue y transcriba porque consumo un poco de mas creo. Ademas en la parte que sale espacios dentro de leer detalles de una fuente, debe haber un mas como ultima opcion que sea la de crear un espacio. Checa un poco mejor la UI de movil y mejora que no se vea tan largo los botones de fuentes porque cuando se acumules entre espacios y tipos de fuente, se hara muy largo."
- L2: mapped store.py spaces (no schema version; additive `alter table` pattern), phone sqlite-store spaces as JSON rows, sync pull/push in server.py and local-backend.ts, sidebar pin at ui/sidebar.tsx:61-78, Panel modal hosts the chat, filters.tsx phone scroller, transcribe.py small/int8 with default threads.
- L3: RDD review-4f9eac7cde30c0f6 (risk, reliability; escalated item 1) found 5 issues: SOURCES regex cut "Resources:" replies, the "+" chip read spaces from the list only, create_space ignored the parent of an existing name, the chat dock could stay hidden after a quick close and reopen, and a refused phone move could leave a local cycle. Fixed in 4554b07 (104 lines; tests for each worker and data rule), targeted validation approved and acknowledged. Final checks: 684 worker, 281 web tests, lint, build.
