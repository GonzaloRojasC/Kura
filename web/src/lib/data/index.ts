import { HttpBackend } from "./http-backend";
import type { KuraBackend } from "./types";

export * from "./errors";
export * from "./merge";
export * from "./status";
export * from "./types";
export { HttpBackend } from "./http-backend";

const DEFAULT_API = "http://127.0.0.1:8765";

let backend: KuraBackend | null = null;

/**
 * The backend the UI uses. Desktop (and a browser on the PC) talk HTTP to
 * kura-server. To add another implementation (Android: local SQLite + sync),
 * implement `KuraBackend` and return it here based on the platform.
 */
export function getBackend(): KuraBackend {
  backend ??= new HttpBackend({
    baseUrl: process.env.NEXT_PUBLIC_KURA_API || DEFAULT_API,
    token: process.env.NEXT_PUBLIC_KURA_TOKEN,
  });
  return backend;
}
