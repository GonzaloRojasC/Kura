# Offline phone mode, paused queue and devices view

Objective: links saved offline or while the model has no tokens stay queued, usable and finish later; clearer devices view.
Branch: main (trunk). Delivery: work-unit commits pushed after local checks. Runners: `uv run --no-sync pytest -q` (worker), `npx vitest run` (web).

## Specs

- S1 Offline phone links stay usable: "este debe ponerse en cola y procesar solo que se pueda, pero si debe dejar ver el link por ejemplo para acceder, seria una forma mas simple, pero funcional".
  - A link saved on the phone without the PC can be opened (the original URL) straight from its detail and from its long-press menu.
  - Its preview (title, thumbnail) is fetched on the phone when internet is there; if it failed at capture time, it is retried on later syncs.
  - The card says it waits for the PC, in plain words.
- S2 Many queued links: "cuando entre a conexion ya normal se procesa en pc y termina, pero si son varias fuentes". The phone sends its queue to the PC in batches, so a long queue is not one huge request, and all of it gets sent in the same sync.
- S3 Out of tokens: "ademas de saber el escenario si me quedo sin tokens, dejarlo en cola tambien, como un modo sin conexion".
  - When the model refuses for usage limits (rate limit, quota, no credits, HTTP 429/402/529), the link is not failed and no attempt is spent.
  - The PC queue pauses for 15 minutes and then tries again on its own; links stay "En cola".
  - The app shows that the queue is paused because the model hit its limit, and until when.
- S4 Devices view: "ademas de la vista de dispoositivos".
  - Desktop: each paired device shows whether it is online now; unpairing asks first; the panel has clear sections (devices, PC queue, tags, transcription, vault); the PC queue shows how many links wait and whether it is paused.
  - Phone: the settings sheet shows the PC state (connected or not), the last sync time, and how many links wait to be sent.

## Tasks

| ID | Specs | Route | Status | Commit |
|---|---|---|---|---|
| T1 | S3 | inline | pending | |
| T2 | S3, S4 | inline | pending | |
| T3 | S1, S2 | inline | pending | |
| T4 | S1, S3, S4 | inline | pending | |
| T5 | all | inline | pending | |

T1: worker pauses on provider limits. T2: health reports queue size and pause. T3: phone preview retry, batched push. T4: UI texts, devices panel, phone settings. T5: checks, install desktop and phone, push.

## Log

- L1 (2026-12-26, user, verbatim): "mejora el modo sin conexion a pc, desde el cel, ademas de la vista de dispoositivos. Sobre el modo sin conexion, este debe ponerse en cola y procesar solo que se pueda, pero si debe dejar ver el link por ejemplo para acceder, seria una forma mas simple, pero funcional, cuando entre a conexion ya normal se procesa en pc y termina,  pero si son varias fuentes, ademas de saber el escenario si me quedo sin tokens, dejarlo en cola tambien, como un modo sin conexion"
- L2 Map: provider limits are plain retryable errors (5 attempts over ~7 min, then failed with a raw message); phone preview is fetched once at capture; phone push sends the whole queue in one request; the devices panel mixes devices, tags, transcription and vault with no queue state.
