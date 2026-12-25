import { describe, expect, it } from "vitest";

import { parsePairingQr } from "./pairing";
import { ERRORS } from "@/lib/i18n/errors";

const QR = { kura: 1, pc: "pc-abc", name: "Desk", port: 8765, addrs: ["192.168.1.5", "10.0.0.2"], code: "c0de", key: "k3y" };

describe("parsePairingQr", () => {
  it("reads a Kura pairing code", () => {
    expect(parsePairingQr(JSON.stringify(QR))).toEqual(QR);
  });

  it("rejects text that is not a Kura QR", () => {
    for (const text of ["https://example.com", "{}", "null", "[1]", JSON.stringify({ ...QR, kura: undefined })]) {
      expect(() => parsePairingQr(text)).toThrow(ERRORS.notKuraQr);
    }
  });

  it("rejects another version with its own message", () => {
    expect(() => parsePairingQr(JSON.stringify({ ...QR, kura: 2 }))).toThrow(ERRORS.otherVersionQr);
  });

  it("asks to update the desktop app when the QR has no key", () => {
    for (const key of [undefined, "", 5]) {
      expect(() => parsePairingQr(JSON.stringify({ ...QR, key }))).toThrow(ERRORS.olderPcQr);
    }
  });

  it("rejects missing or unusable fields", () => {
    const bad = [{ pc: "" }, { code: "" }, { port: 0 }, { port: "8765" }, { addrs: [] }, { addrs: ["evil.example.com"] }, { addrs: ["999.1.1.1"] }];
    for (const change of bad) {
      expect(() => parsePairingQr(JSON.stringify({ ...QR, ...change }))).toThrow(ERRORS.notKuraQr);
    }
  });
});
