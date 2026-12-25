/**
 * Proof that an address really is the PC, asked before the phone sends it a
 * secret: anyone on the Wi-Fi can announce the PC's id, but only that PC can sign
 * a fresh nonce, with the QR's key while pairing and with the token's hash
 * afterwards. The signature covers the address the PC was reached on, so
 * relaying it from another fails.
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
  const nonce = newNonce();
  let reply: HelloReply | null;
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
  const tokenHash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(paired.token));
  return reply.proof === (await sign(tokenHash, nonce, paired.pcId, address));
}

/**
 * The same check while pairing, before the address gets the one-time code.
 * Neither the code nor the QR's key is sent.
 */
export async function isPairingPc(
  fetchImpl: FetchLike,
  address: string,
  qr: { key: string; pc: string },
): Promise<boolean> {
  const nonce = newNonce();
  const reply = await pcRequest<HelloReply | null>(fetchImpl, { baseUrl: address }, "POST", "/api/pair/hello", { nonce });
  if (reply?.pc_id !== qr.pc) return false;
  return reply.proof === (await sign(new TextEncoder().encode(qr.key), nonce, qr.pc, address));
}

interface HelloReply {
  pc_id?: unknown;
  proof?: unknown;
}

function newNonce(): string {
  return hex(crypto.getRandomValues(new Uint8Array(16)));
}

/** The proof the PC at `address` must give: hex HMAC-SHA256 of `nonce:pc_id:host:port`. */
async function sign(secret: BufferSource, nonce: string, pcId: string, address: string): Promise<string> {
  const key = await crypto.subtle.importKey("raw", secret, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const { hostname, port } = new URL(address);
  const message = `${nonce}:${pcId}:${hostname}:${port || 80}`;
  return hex(new Uint8Array(await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(message))));
}

function hex(bytes: Uint8Array): string {
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}
