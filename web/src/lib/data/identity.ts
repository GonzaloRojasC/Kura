/**
 * Proof that an address really is the paired PC, asked before the phone sends it
 * its token: anyone on the Wi-Fi can announce the PC's id, but only the PC that
 * paired this device can sign a fresh nonce with the token's hash. The signature
 * covers the address the PC was reached on, so relaying it from another fails.
 */

import { KuraError } from "./errors";
import { pcRequest, type FetchLike } from "./http-backend";

export interface PairedIdentity {
  deviceId: string;
  token: string;
  pcId: string;
}

/** False when the address answers but is not that PC. The token is never sent. */
export async function isPairedPc(fetchImpl: FetchLike, address: string, paired: PairedIdentity): Promise<boolean> {
  const nonce = hex(crypto.getRandomValues(new Uint8Array(16)));
  let reply: { pc_id?: unknown; proof?: unknown } | null;
  try {
    reply = await pcRequest(fetchImpl, { baseUrl: address }, "POST", "/api/hello", {
      device_id: paired.deviceId,
      nonce,
    });
  } catch (error) {
    // The PC does not know this device: it was unpaired there.
    if (error instanceof KuraError && error.code === "not_found") {
      throw new KuraError("unauthorized", "unknown_device", 404);
    }
    throw error;
  }
  if (reply?.pc_id !== paired.pcId) return false;
  const encoder = new TextEncoder();
  const tokenHash = await crypto.subtle.digest("SHA-256", encoder.encode(paired.token));
  const key = await crypto.subtle.importKey("raw", tokenHash, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const { hostname, port } = new URL(address);
  const message = `${nonce}:${paired.pcId}:${hostname}:${port || 80}`;
  const expected = await crypto.subtle.sign("HMAC", key, encoder.encode(message));
  return reply.proof === hex(new Uint8Array(expected));
}

function hex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}
