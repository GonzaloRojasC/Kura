/**
 * The QR the desktop shows: where the PC is, a one-time code, and the key the PC
 * proves itself with before it gets that code. Never a token.
 */

import { KuraError } from "./errors";
import { ERRORS } from "@/lib/i18n/errors";

export interface PairingQr {
  kura: 1;
  pc: string;
  name: string;
  port: number;
  addrs: string[];
  code: string;
  key: string;
}

const NOT_KURA = ERRORS.notKuraQr;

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
    throw new KuraError("invalid_qr", ERRORS.otherVersionQr);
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
    throw new KuraError("invalid_qr", ERRORS.olderPcQr);
  }
  return { kura, pc, name, port, addrs: addrs as string[], code, key };
}
