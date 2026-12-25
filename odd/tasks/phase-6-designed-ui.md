# Phase 6 — Designed UI

Objective: replace the plain library UI with the design the user approved, on desktop (Tauri) and Android (Capacitor), in Spanish.
Branch: `main` (trunk-based, push after each verified commit). Delivery: work-unit commits. Test runner: `cd web && npm test` (vitest), plus `npm run lint`, `npx tsc --noEmit`, `npm run build`.

## Specs

- S1 — The look follows the approved prototypes `design/proposals/c-plano.html` (desktop) and `design/proposals/phone.html` (phone). These stay local and gitignored; the rules below are the contract:
  - Flat charcoal cards on near-black, large radii, one solid orange accent card. User: "No me gusta esos detalles azules, quiero algo mas mas estilo el estilo de estas capturas".
  - Warm blurred blobs moving slowly behind the content. User: "te dije que tenga como un ejecto de manchas difumidas en movimiento" and "el azul no me cuadra tanto, busca armoziar mejor todo". Blobs are orange, peach and dark rust; no blue anywhere.
  - Minimal monochrome icons per source, a filter by source, frequent tags, kept tidy. User: "quiero que se tenga los inconos de las fuentes, osea de youtube, instagrama , linkedin y asi, pero minimalista que armonice, tambien lsitar por fuentes y checa si es util agregar otras cosas adicionales como tags o no se, pero que no se vea tan desordenado o lleno en exceso la vista".
  - Pixel-art type (Silkscreen) for the logo, view titles, big numbers and small section labels; Geist for content. User: "la letra p[ixelart creo que busca donde colocarla tambien aparte de elnombre nomas de la app, pero que todfo quede armonizado". Small pixel labels at 11–14 px (user: "el textpo de inbox y similarees es muy oequeño").
  - A time filter and the item's details on hover. User: "fijate en filtros o poner hora o cuando acerco el cursos se ven lso daros de la tarjeta". Hover details sit on a solid dark panel (user: "el fondoo no siempre es a favor de leer el texto que sale").
  - Loading card: a dark card at the final size with a warm breathing glow and step labels, no sweep. User: "quiero que sea vea el tamaño de laa tarjeta de color oscuro como la que salen de crear imagen, con detalles naranja o rojo, tu ve. pero no quiero que sea como un escaner".
  - Thumbnails muted until hovered, so source colors do not clash.
  - Links without a thumbnail get a generated warm cover (tone from the domain, pixel dither, the site's initial or the source icon). User: "no me gusta que se vea gris, crea un estilo mejor tanto para las paginas que no pueden extrearse una captura de navegador (articulo) o etc".
  - The logo stays visible when the left sidebar is collapsed. User: "me gustaria que sea vea el logo tambien cuando esta cerrada la barra izquierda."
- S2 — (roadmap S19) Spanish UI: "me gustaría que el principal sea español y posteriormente cambiarlo a una configuración que acepte más de un idioma como inglés y español, pero por el momento que solo sea español." Every user-facing string lives in one module, error messages included.
- S3 — (roadmap L5) Bento library: "el como se acomodan las miniatturas de las fuentes deben ser en estilo bento, cambia por el tipo de fuente, si es articulo, video vertical (tiktok, instagrma, etc) yooutueb video horizontal y asi". Shape comes from the URL by code: YouTube watch and youtu.be are wide, TikTok, Reels and Shorts are tall, articles are text covers, everything else is square.
- S4 — (roadmap L4) "Mantener GSAP": GSAP (`gsap` + `@gsap/react`) is the only animation library; animations respect `prefers-reduced-motion`.
- S5 — The phone layout: space pills and icon-only source pills, a 2-column bento, a bottom tab bar with the orange add button in the middle, a detail bottom sheet, the share-to-space sheet, and an "En espera" badge on links captured on the phone that the PC has not processed.
- S6 — Nothing that works today is lost: capture, search, spaces (create, rename, delete, file a link), retry, delete, PC status, pairing and devices, PC settings, sync, and the share picker.

## Tasks

| ID | Specs | Route | Status | Evidence |
|---|---|---|---|---|
| T1 | S1, S3 | inline | done | RED (module missing) then GREEN 10 tests |
| T2 | S2, S4 | inline | done | 208 tests pass, lint and tsc clean |
| T3 | S1, S3, S4, S6 | inline | done | browser check 1440x900: sidebar, overview, filters, bento, detail, create menu |
| T4 | S1, S5, S6 | inline | done | browser check 375x812: tab bar, pills, sheet; device test in T5 |
| T5 | S1–S6 | inline | pending | |

- T1 — Pure UI helpers with tests: source kind and tile shape from the URL, relative time in Spanish, cover tone and initial from the domain, frequent tags, time window filter.
- T2 — Foundation: GSAP deps, Silkscreen via `next/font`, theme tokens, `lang="es"`, the Spanish strings module and Spanish error messages.
- T3 — Desktop library: collapsible sidebar, header and search, overview row, filters, bento tiles (muted thumbnails, hover panel, covers, loading card, failed state), create menu, detail panel with spaces, retry, delete.
- T4 — Phone layout and the remaining screens restyled: tab bar, sheets, share picker, sync, settings, devices and pairing.
- T5 — Full checks, desktop and APK builds, install, device check with the user.

Route evidence: no Writer trigger reason. The units share the same components (tiles, strings, tokens), so they are not independent; the parent writes inline.

## Log

- L1 (2026-12-25, user): "por ahora si, ahora continuemos con lo que tengamos" (after approving the prototypes; phase 6 starts implementation).
- L2 (2026-12-25): the design came out of a long prototype iteration; S1 collects the user's verbatim corrections. The user retired the local design skill ("No uses la skill mejor a partir de ahora poque te limita"); it is archived and not used.
- L3 (2026-12-25): T3 and T4 landed in one commit: desktop and phone share the same components and one stylesheet, so splitting them would leave a half-styled app in between. The phone tab bar uses Espacios instead of Dispositivos (pairing lives in Ajustes on the phone). Processing tiles show "Procesando…" instead of fake step names, since the PC does not report steps. 208 tests, lint, tsc and build pass.
- L4 (2026-12-25, user): "La barra izquierda de la opcion de escritorio me gustaria mas delgada. Ademas sobre la app movil deberia salir el titulo o texto cuando le doy ligeramente con el dedo, no solo que se vea con mas color sin el filtro. ademas ajusta las animaciones, cuando se cambia de un lado a otro o cambio de vista debe tener animacion elaborada con gsap, ademas fijate que hay botones muy pegados o mal colocados en la app movil. Ademas quiero que ajustes la barra superior de escritorio (minimizar, maximizar y cerrar) al igual que la barra superior de la app movil (donde se ve la hora y notificaciones), las otras apps colocan la barra del mismo color del fondo para armonia, pero cuando veo la app en mi celular se poen gris noma y se ve feo"
- L5: sidebar 56/216 px with a sliding highlight; first tap on touch shows the details, second opens; view changes animate title letters, cards and a tile wave (GSAP), filters reflow with GSAP Flip, sheets animate out; one pill row on the phone (spaces, divider, source icons) and a fade under the tab bar; phone layout also in landscape on touch screens. System bars: the web draws edge to edge (viewport-fit=cover, Capacitor SystemBars style DARK) with a background band behind the status bar; Android window background #0a0a0a; Windows 11 title bar painted #0a0a0a through DWM (windows-sys). Checked in the browser (375x812, 1440x900) and on the phone over ADB (insets 41/15 px read from the WebView).
- L6 (2026-12-25, user): "me molesta que no se vea el titulo, mejor que las iamigenes se vean normales sion filtro, pero se vea al oscuro en la parte de abajo de las miniaturas (para escritorio y movil) y el texto del titulo, esto para que exista contraste, corrige que salga biblioteca arriba de el logo. y la vista de espacio en la app movil esta mal colocado el boton, se ve muy junto del espacio a escribir. Ademas en la opcion de escritor. Al cambiar de fuente desde  muy abajo, se ve un corte feo de las tarjetas de inbox y esta semana, corrije todo estos detalles"
- L7: thumbnails unfiltered with an always-visible title (and author/date) on a dark bottom gradient, tags on hover; tap opens directly (peek removed); status badge moved to the top right on thumbnails; "Biblioteca" section label removed from the sidebar; create and rename forms put their buttons on their own row with spacing, no cancel in the phone spaces sheet; changing a filter from far down scrolls back to the filters before the Flip reflow. Checked in the browser (1440x900, 375x812) and on the installed desktop app; APK installed over ADB.
- L8 (2026-12-25, user): "este cambio con degradado para los titulos que tenemos, fijate que no se solape con las fuentes sin caratula. ademas quiero que arregles la barra de windows, se ve negro y no me gusta, quiero que se vea como el del celular, que se acople al fondo y que solo destaque los botenes de minimizar, maximizar y cerrar. Ademas con el ultimo cambio se volvió a ver la franja superior de la version movil, ahora sale negro y no se mimetiza con el fondo de la app como antes si lo habias arreglado"
- L9: desktop window is frameless (decorations false) with our own transparent title bar (drag region, minimize/maximize-restore/close; window permissions added to the capability; @tauri-apps/api added to web); phone status band is a blur that fades out instead of a black strip; cover tiles keep their text below the corner icons (top padding, safe alignment, 2-line headline on hover). Checked in the browser with forced cover tiles (desktop and phone), on the installed desktop app (maximize/restore) and on the phone over ADB.
