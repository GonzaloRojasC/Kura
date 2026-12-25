# Kura web UI

Next.js static export (`output: "export"`). It has no server of its own: it talks to `kura-server` on the PC over HTTP and is loaded as static files by the desktop (Tauri) and Android (Capacitor) apps.

## Develop

1. Start the PC side (`kura-server`, see the root README). It listens on `http://127.0.0.1:8765`.
2. `npm install` then `npm run dev`, and open http://localhost:3000.

Environment (optional, build-time):

- `NEXT_PUBLIC_KURA_API`: base URL of kura-server (default `http://127.0.0.1:8765`).
- `NEXT_PUBLIC_KURA_TOKEN`: device token, only needed when the API is not on loopback.

## Build and test

- `npm run build` writes the static site to `out/`.
- `npm test` runs the unit tests (vitest); `npm run lint`; `npx tsc --noEmit -p .`.

## Data layer

`src/lib/data/` defines `KuraBackend` (health, list, get, capture, retry, remove, sync, subscribe). `HttpBackend` implements it against the PC API, polling `GET /api/sync?since=<rev>` every 2 s for live updates. `getBackend()` picks the implementation; the Android one (local SQLite + sync) will plug in there.

## Interface

UI copy is Spanish and lives in `src/lib/i18n/` (`es.ts` for the interface, `errors.ts` for every error message), so another language can be added without touching components. The look comes from `src/app/kura.css` (classes start with `k-`): a sidebar on desktop and a bottom tab bar on the phone, both from the same components in `src/app/library/`. Pure helpers in `src/lib/ui/` pick the bento tile shape from the URL, the relative date, the generated cover and the frequent tags; they have unit tests. Motion is GSAP only (`src/app/library/ui/motion.ts`) and stops when the system asks for reduced motion.
