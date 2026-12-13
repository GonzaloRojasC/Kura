/** Where the phone finds the PC: its address and the device token. */

export interface PcSettings {
  /** Normalized base URL, e.g. `http://100.64.0.7:8765`. */
  address: string;
  token: string;
}

export const DEFAULT_PORT = 8765;

/**
 * Turns what the owner typed (`100.64.0.7`, `pc:9000/`, a full URL) into a base URL.
 * Returns null when it is blank or not an http(s) address.
 */
export function normalizeAddress(input: string): string | null {
  const text = input.trim();
  if (!text) return null;
  if (/^[a-z][a-z0-9+.-]*:\/\//i.test(text) && !/^https?:\/\//i.test(text)) return null;
  const withScheme = /^https?:\/\//i.test(text) ? text : `http://${text}`;
  let url: URL;
  try {
    url = new URL(withScheme);
  } catch {
    return null;
  }
  if (!url.hostname) return null;
  if (!url.port && !/^https?:\/\/[^/]+:\d+/i.test(withScheme) && url.protocol === "http:") url.port = String(DEFAULT_PORT);
  return `${url.protocol}//${url.host}`;
}
