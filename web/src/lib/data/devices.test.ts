import { describe, expect, it, vi } from "vitest";

import { HttpBackend } from "./http-backend";

describe("desktop pairing calls", () => {
  it("creates a code, lists devices and unpairs one", async () => {
    const fetch = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "DELETE") return new Response(null, { status: 204 });
      return url.endsWith("/api/pairing")
        ? new Response(JSON.stringify({ code: "c", expires_at: "2026-12-25T12:05:00Z", qr: "{}" }), { status: 201 })
        : new Response(JSON.stringify({ devices: [{ id: "d 1", name: "Phone", created_at: "x", last_seen_at: null }] }));
    });
    const backend = new HttpBackend({ baseUrl: "http://127.0.0.1:8765", fetch });

    expect(await backend.createPairing()).toMatchObject({ code: "c", qr: "{}" });
    expect(await backend.listDevices()).toMatchObject([{ id: "d 1", name: "Phone" }]);
    await backend.unpair("d 1");

    expect(fetch.mock.calls.map(([url, init]) => `${init?.method} ${url.slice("http://127.0.0.1:8765".length)}`)).toEqual([
      "POST /api/pairing",
      "GET /api/devices",
      "DELETE /api/devices/d%201",
    ]);
  });
});
