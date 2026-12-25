/**
 * The QR the desktop shows: where the PC is, a one-time code, and the key the PC
 * proves itself with before it gets that code. Never a token.
 */

import { KuraError } from "./errors";

export interface PairingQr {
  kura: 1;
  pc: string;
  name: string;
  port: number;
  addrs: string[];
  code: string;
  key: string;
}

const NOT_KURA = "This is not a Kura pairing QR.";

export function isIPv4(text: string): boolean {
  const parts = text.split(".");
  return parts.length === 4 && parts.every((part) => /^\d{1,3}$/.test(part) && Number(part) <= 255);
}

export function parsePairingQr(text: string): PairingQr {
  let data: Partial<Record<keyof PairingQr, unknown>>;
  try {
    data = JSON.parse(text) ?? {};
  } catch {
    throw new KuraError("invalid_qr", NOT_KURA);
  }
  const { kura, pc, name, port, addrs, code, key } = data;
  if (typeof kura === "number" && kura !== 1) {
    throw new KuraError("invalid_qr", "This QR comes from a different version of Kura. Update both apps.");
  }
  const filled = (value: unknown): value is string => typeof value === "string" && value !== "";
  const valid =
    kura === 1 &&
    filled(pc) &&
    typeof name === "string" &&
    typeof port === "number" &&
    Number.isInteger(port) &&
    port > 0 &&
    port <= 65535 &&
    Array.isArray(addrs) &&
    addrs.length > 0 &&
    addrs.every((address) => typeof address === "string" && isIPv4(address)) &&
    filled(code);
  if (!valid) throw new KuraError("invalid_qr", NOT_KURA);
  if (!filled(key)) {
    throw new KuraError("invalid_qr", "This QR comes from an older Kura on the PC. Update the desktop app, then scan a new QR.");
  }
  return { kura, pc, name, port, addrs: addrs as string[], code, key };
}
