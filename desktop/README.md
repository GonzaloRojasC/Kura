# Kura desktop

A Tauri 2 window around the web UI (`web/out`). Opening it starts `kura-server`
(the worker and the local API) as a hidden process when nothing answers on
`127.0.0.1:8765`; closing the window leaves the worker running.

## Requirements (Windows)

- Rust (stable, MSVC) and Visual Studio Build Tools with the C++ workload.
- Node.js 22 and `uv` (the server runs with `uv run kura-server` in `worker/`).

## Build and install

```powershell
npm --prefix web install; npm --prefix web run build
cd desktop; npm install
npm run build     # builds web first, then src-tauri/target/release/bundle/nsis/Kura_<version>_x64-setup.exe
```

Run the installer once; Kura then appears in the Start menu.

## Development

`npm run dev` starts the Next dev server and opens the window on it.
`cargo test` in `src-tauri/` tests the launcher.

## Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `KURA_WORKER_DIR` | the `worker/` folder of the repo the app was built from | where `uv run kura-server` runs; `worker/.env` is loaded when present |
| `KURA_DATA_DIR` | `%LOCALAPPDATA%\Kura` | library, token and `kura-server.log` |
| `KURA_PORT` | `8765` | port checked before starting the server |

The server's output goes to `kura-server.log` in the data directory. To stop
the worker, end `kura-server` in Task Manager.
