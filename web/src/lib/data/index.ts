import { findPcAddresses } from "./discovery";
import { HttpBackend } from "./http-backend";
import { LocalBackend } from "./local-backend";
import { discoverServices } from "./native";
import { fetchPreview } from "./preview";
import { SqliteStore } from "./sqlite-store";
import type { KuraBackend } from "./types";

export * from "./auto-sync";
export * from "./errors";
export * from "./merge";
export * from "./pc-settings";
export * from "./share";
export * from "./status";
export * from "./types";
export { HttpBackend } from "./http-backend";
export { LocalBackend } from "./local-backend";

const DEFAULT_API = "http://127.0.0.1:8765";

let backend: KuraBackend | null = null;

/** True inside the Capacitor Android app (Capacitor injects `window.Capacitor` there; nothing is imported). */
export function isAndroidApp(): boolean {
  if (typeof window === "undefined") return false;
  const capacitor = (window as { Capacitor?: { getPlatform?: () => string } }).Capacitor;
  return capacitor?.getPlatform?.() === "android";
}

/** The Android backend (local copy + sync), or null on desktop. */
export function asLocalBackend(candidate: KuraBackend): LocalBackend | null {
  return candidate instanceof LocalBackend ? candidate : null;
}

/** The desktop backend (the only one that can pair devices), or null on Android. */
export function asHttpBackend(candidate: KuraBackend): HttpBackend | null {
  return candidate instanceof HttpBackend ? candidate : null;
}

/**
 * The backend the UI uses. In the Android app: a local SQLite copy that syncs
 * with the PC. Elsewhere (the desktop app, a browser on the PC): HTTP to kura-server.
 */
export function getBackend(): KuraBackend {
  backend ??= isAndroidApp()
    ? new LocalBackend({
        store: new SqliteStore(),
        // Capacitor patches fetch with native HTTP (see mobile/capacitor.config.json).
        fetch: (url, init) => fetch(url, init),
        discover: (pcId) => findPcAddresses(discoverServices, pcId),
        preview: (link) => fetchPreview(link, (url, init) => fetch(url, init)),
      })
    : new HttpBackend({
        baseUrl: process.env.NEXT_PUBLIC_KURA_API || DEFAULT_API,
        token: process.env.NEXT_PUBLIC_KURA_TOKEN,
      });
  return backend;
}
