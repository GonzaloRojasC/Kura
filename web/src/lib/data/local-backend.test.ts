import { createHash, createHmac } from "node:crypto";
import { describe, expect, it, vi } from "vitest";

import { KuraError } from "./errors";
import { item } from "./fixtures";
import { LocalBackend, type LocalBackendOptions } from "./local-backend";
import { MemoryStore } from "./memory-store";
import type { Item } from "./types";
import { ERRORS } from "@/lib/i18n/errors";

interface Reply {
  status: number;
  body?: unknown;
}

interface PushBody {
  captures: { id: string; url: string; captured_from: string; captured_at: string }[];
  retries: string[];
  deletes: string[];
}

/** A tiny PC: applies pushes idempotently and serves changes since a revision. */
class FakePc {
  rev = 0;
  items = new Map<string, Item>();
  tombstones: { id: string; rev: number }[] = [];
  calls: { method: string; path: string; body: unknown; auth: string | null }[] = [];
  down = false;
  /** Lose the response of the next push after applying it (an interrupted sync). */
  dropNextPushResponse = false;

  seed(extra: Item) {
    this.rev += 1;
    this.items.set(extra.id, { ...extra, rev: this.rev });
  }

  fetch = async (url: string, init?: RequestInit): Promise<Response> => {
    const parsed = new URL(url);
    const body = init?.body ? (JSON.parse(String(init.body)) as PushBody) : undefined;
    const auth = new Headers(init?.headers).get("authorization");
    const method = init?.method ?? "GET";
    this.calls.push({ method, path: parsed.pathname + parsed.search, body, auth });
    if (this.down) throw new TypeError("Network request failed");
    const reply = this.handle(method, parsed, body as PushBody);
    if (method === "POST" && this.dropNextPushResponse) {
      this.dropNextPushResponse = false;
      throw new TypeError("connection lost");
    }
    return new Response(JSON.stringify(reply.body ?? null), {
      status: reply.status,
      headers: { "content-type": "application/json" },
    });
  };

  private handle(method: string, url: URL, body: PushBody): Reply {
    if (url.pathname === "/api/health") return { status: 200, body: { version: "1", worker: null } };
    if (url.pathname === "/api/sync" && method === "POST") return { status: 200, body: this.push(body) };
    if (url.pathname === "/api/sync") {
      const since = Number(url.searchParams.get("since"));
      return {
        status: 200,
        body: {
          rev: this.rev,
          items: [...this.items.values()].filter((it) => it.rev > since),
          deleted: this.tombstones.filter((t) => t.rev > since),
        },
      };
    }
    const detail = url.pathname.match(/^\/api\/items\/(.+)$/);
    if (detail) {
      const found = this.items.get(detail[1]);
      return found ? { status: 200, body: { item: found, content_md: "full text" } } : { status: 404, body: { error: "not_found" } };
    }
    return { status: 404 };
  }

  private push(body: PushBody) {
    const captures = body.captures.map((c) => {
      const existing = this.items.get(c.id) ?? [...this.items.values()].find((it) => it.url === c.url);
      if (existing) return { id: c.id, item_id: existing.id, duplicate: true };
      this.rev += 1;
      this.items.set(c.id, item(c.id, c.captured_at, { url: c.url, canonical_url: c.url, rev: this.rev, captured_from: c.captured_from }));
      return { id: c.id, item_id: c.id, duplicate: false };
    });
    const retries = body.retries.map((id) => {
      const found = this.items.get(id);
      if (found?.status !== "failed") return { id, ok: false };
      this.rev += 1;
      this.items.set(id, { ...found, status: "pending", last_error: null, rev: this.rev });
      return { id, ok: true };
    });
    const deletes = body.deletes.map((id) => {
      const ok = this.items.delete(id);
      if (ok) {
        this.rev += 1;
        this.tombstones.push({ id, rev: this.rev });
      }
      return { id, ok };
    });
    return { rev: this.rev, results: { captures, retries, deletes } };
  }
}

function setup(configured = true, extra: Partial<LocalBackendOptions> = {}) {
  const pc = new FakePc();
  const store = new MemoryStore();
  let ids = 0;
  const backend = new LocalBackend({
    store,
    fetch: pc.fetch,
    now: () => new Date("2026-12-12T12:00:00Z"),
    newId: () => `local-${++ids}`,
    ...extra,
  });
  const ready = configured
    ? backend.saveSettings({ address: "100.64.0.7", token: "secret" })
    : Promise.resolve();
  return { pc, store, backend, ready };
}

describe("capture", () => {
  it("stores a pending item at once, offline, and queues it", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    pc.down = true;

    const { item: saved, duplicate } = await backend.capture("https://youtu.be/abc");

    expect(duplicate).toBe(false);
    expect(saved).toMatchObject({ id: "local-1", url: "https://youtu.be/abc", status: "pending", captured_from: "android" });
    expect((await backend.listItems()).map((it) => it.id)).toEqual(["local-1"]);
    expect(await store.listQueue()).toMatchObject([{ kind: "capture", id: "local-1", url: "https://youtu.be/abc", captured_from: "android" }]);
    expect(pc.calls).toHaveLength(0);
    expect(await backend.pendingCount()).toBe(1);
  });

  it("rejects text that is not a web link", async () => {
    const { backend, ready } = setup();
    await ready;
    await expect(backend.capture("hello")).rejects.toMatchObject({ code: "invalid_url" });
  });

  it("does not queue the same link twice", async () => {
    const { store, backend, ready } = setup();
    await ready;
    await backend.capture("https://example.com/a");
    const second = await backend.capture("https://example.com/a");

    expect(second.duplicate).toBe(true);
    expect(await store.listQueue()).toHaveLength(1);
  });
});

describe("sync", () => {
  it("pushes the queue, then pulls and advances last_rev", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    pc.seed(item("pc-1", "2026-12-11T10:00:00Z", { title: "From the PC" }));
    await backend.capture("https://example.com/new");

    const result = await backend.sync();

    expect(pc.calls.map((c) => `${c.method} ${c.path}`)).toEqual(["POST /api/sync", "GET /api/sync?since=0&content=1"]);
    expect(pc.calls[0].auth).toBe("Bearer secret");
    expect(pc.calls[0].body).toMatchObject({
      captures: [{ id: "local-1", url: "https://example.com/new", captured_from: "android", captured_at: "2026-12-12T12:00:00.000Z" }],
      retries: [],
      deletes: [],
    });
    expect(await store.listQueue()).toEqual([]);
    expect(result.rev).toBe(2);
    expect((await backend.listItems()).map((it) => it.id).sort()).toEqual(["local-1", "pc-1"]);
    expect((await backend.listItems()).find((it) => it.id === "local-1")?.rev).toBe(2);
    expect(await backend.lastSyncedAt()).toEqual(new Date("2026-12-12T12:00:00Z"));

    await backend.sync();
    expect(pc.calls.at(-1)?.path).toBe("/api/sync?since=2&content=1");
  });

  it("replaces the pending item with the PC's copy when the link was already saved there", async () => {
    const { pc, backend, ready } = setup();
    await ready;
    pc.seed(item("pc-1", "2026-12-11T10:00:00Z", { url: "https://example.com/a" }));
    await backend.capture("https://example.com/a");
    const local = (await backend.listItems()).map((it) => it.id);
    expect(local).toEqual(["local-1"]);

    const result = await backend.sync();

    expect((await backend.listItems()).map((it) => it.id)).toEqual(["pc-1"]);
    expect(result.deleted.map((t) => t.id)).toContain("local-1");
  });

  it("removes items the PC deleted (tombstones)", async () => {
    const { pc, backend, ready } = setup();
    await ready;
    pc.seed(item("pc-1", "2026-12-11T10:00:00Z"));
    await backend.sync();
    expect(await backend.listItems()).toHaveLength(1);
    pc.items.delete("pc-1");
    pc.rev += 1;
    pc.tombstones.push({ id: "pc-1", rev: pc.rev });

    const result = await backend.sync();

    expect(await backend.listItems()).toEqual([]);
    expect(result.deleted).toEqual([{ id: "pc-1", rev: 2 }]);
  });

  it("keeps the queue and last_rev when the push fails", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    pc.seed(item("pc-1", "2026-12-11T10:00:00Z"));
    await backend.capture("https://example.com/new");
    pc.down = true;

    await expect(backend.sync()).rejects.toMatchObject({ code: "network" });

    expect(await store.listQueue()).toHaveLength(1);
    expect(await store.getMeta("last_rev")).toBeNull();
    expect((await backend.listItems()).map((it) => it.id)).toEqual(["local-1"]);
  });

  it("does not duplicate when a push was applied but its answer was lost", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    await backend.capture("https://example.com/new");
    pc.dropNextPushResponse = true;

    await expect(backend.sync()).rejects.toBeInstanceOf(KuraError);
    expect(await store.listQueue()).toHaveLength(1);

    await backend.sync();

    expect([...pc.items.keys()]).toEqual(["local-1"]);
    expect(await store.listQueue()).toEqual([]);
    expect((await backend.listItems()).map((it) => it.id)).toEqual(["local-1"]);
  });

  it("pushes retries and deletes", async () => {
    const { pc, backend, ready } = setup();
    await ready;
    pc.seed(item("bad", "2026-12-11T10:00:00Z", { status: "failed", last_error: "boom" }));
    pc.seed(item("old", "2026-12-10T10:00:00Z", { status: "done" }));
    await backend.sync();

    const retried = await backend.retry("bad");
    await backend.remove("old");
    expect(retried).toMatchObject({ status: "pending", last_error: null });
    expect((await backend.listItems()).map((it) => it.id)).toEqual(["bad"]);

    await backend.sync();

    expect(pc.calls.find((c) => c.method === "POST" && (c.body as PushBody).retries.length)?.body).toMatchObject({
      retries: ["bad"],
      deletes: ["old"],
    });
    expect(pc.items.has("old")).toBe(false);
    expect(pc.items.get("bad")?.status).toBe("pending");
  });

  it("notifies subscribers with the changes of each sync", async () => {
    const { pc, backend, ready } = setup();
    await ready;
    pc.seed(item("pc-1", "2026-12-11T10:00:00Z"));
    const onChange = vi.fn();
    const onError = vi.fn();
    const stop = backend.subscribe(onChange, onError);

    await backend.sync();
    pc.down = true;
    await backend.sync().catch(() => undefined);
    stop();
    pc.down = false;
    await backend.sync();

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(onChange.mock.calls[0][0].items.map((it: Item) => it.id)).toEqual(["pc-1"]);
    expect(onError).toHaveBeenCalledTimes(1);
  });
});

describe("local changes reach subscribers", () => {
  it("announces a capture (for example from the share sheet) so the list shows it", async () => {
    const { backend, ready } = setup();
    await ready;
    const onChange = vi.fn();
    backend.subscribe(onChange);

    await backend.capture("https://example.com/shared");
    await backend.remove("local-1");

    expect(onChange.mock.calls[0][0].items.map((it: Item) => it.id)).toEqual(["local-1"]);
    expect(onChange.mock.calls[1][0].deleted.map((t: { id: string }) => t.id)).toEqual(["local-1"]);
  });
});

describe("search", () => {
  async function library() {
    const ctx = setup();
    await ctx.ready;
    ctx.pc.seed(item("a", "2026-12-10T10:00:00Z", { title: "Cómo hacer canción", summary: "Música y ritmo" }));
    ctx.pc.seed(item("b", "2026-12-11T10:00:00Z", { title: "Cooking", tags: ["receta", "cocina"] }));
    ctx.pc.seed(item("c", "2026-12-12T10:00:00Z", { title: null, url: "https://example.com/Zebra" }));
    await ctx.backend.sync();
    return ctx.backend;
  }

  it("lists newest first without a query", async () => {
    const backend = await library();
    expect((await backend.listItems()).map((it) => it.id)).toEqual(["c", "b", "a"]);
    expect(await backend.listItems({ limit: 2 })).toHaveLength(2);
  });

  it("matches without caring about accents or case, over title, summary, tags and url", async () => {
    const backend = await library();
    const ids = async (q: string) => (await backend.listItems({ q })).map((it) => it.id);

    expect(await ids("cancion")).toEqual(["a"]);
    expect(await ids("MÚSICA")).toEqual(["a"]);
    expect(await ids("recetá")).toEqual(["b"]);
    expect(await ids("zebra")).toEqual(["c"]);
    expect(await ids("cooking receta")).toEqual(["b"]);
    expect(await ids("nothing")).toEqual([]);
  });
});

describe("settings and PC access", () => {
  it("fails with a typed error until the address and token are set", async () => {
    const { backend } = setup(false);
    await expect(backend.sync()).rejects.toMatchObject({ code: "not_configured" });
    await expect(backend.health()).rejects.toMatchObject({ code: "not_configured" });
    expect(await backend.getSettings()).toBeNull();
  });

  it("stores the normalized address and the token", async () => {
    const { backend, ready } = setup();
    await ready;
    expect(await backend.getSettings()).toEqual({ address: "http://100.64.0.7:8765", token: "secret" });
  });

  it("rejects an unusable address", async () => {
    const { backend } = setup(false);
    await expect(backend.saveSettings({ address: " ", token: "x" })).rejects.toMatchObject({ code: "not_configured" });
  });

  it("tests a connection with the given values without saving them", async () => {
    const { pc, backend } = setup(false);

    const health = await backend.testConnection({ address: "100.64.0.9", token: "t" });

    expect(health.version).toBe("1");
    expect(pc.calls[0]).toMatchObject({ path: "/api/health", auth: "Bearer t" });
    expect(await backend.getSettings()).toBeNull();
  });

  it("reads full text from the PC when reachable and falls back to the local copy", async () => {
    const { pc, backend, ready } = setup();
    await ready;
    pc.seed(item("a", "2026-12-11T10:00:00Z", { title: "A" }));
    await backend.sync();

    expect((await backend.getItem("a")).content_md).toBe("full text");
    pc.down = true;
    expect(await backend.getItem("a")).toMatchObject({ item: { id: "a" }, content_md: null });
    await expect(backend.getItem("zzz")).rejects.toMatchObject({ code: "not_found" });
  });
});

const QR = JSON.stringify({
  kura: 1,
  pc: "pc-abc",
  name: "Desk",
  port: 8765,
  addrs: ["192.168.1.2", "192.168.1.3", "192.168.1.4"],
  code: "c0de",
  key: "qr-key",
});

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

/** What kura-server answers to `/api/hello`, computed apart from the code under test. */
function helloReply(url: string, init: RequestInit | undefined, token: string, pcId = "pc-abc", signedFor?: string) {
  const { nonce } = JSON.parse(String(init?.body)) as { nonce: string };
  const key = createHash("sha256").update(token).digest();
  const { hostname, port } = new URL(url);
  const message = `${nonce}:pc-abc:${signedFor ?? `${hostname}:${port || 80}`}`;
  return json({ pc_id: pcId, proof: createHmac("sha256", key).update(message).digest("hex") });
}

/** What kura-server answers to `/api/pair/hello`, computed apart from the code under test. */
function pairHelloReply(url: string, init: RequestInit | undefined, key = "qr-key", signedFor?: string) {
  const { nonce } = JSON.parse(String(init?.body)) as { nonce: string };
  const { hostname, port } = new URL(url);
  const message = `${nonce}:pc-abc:${signedFor ?? `${hostname}:${port || 80}`}`;
  return json({ pc_id: "pc-abc", proof: createHmac("sha256", key).update(message).digest("hex") });
}

/** A PC that proves itself for the QR and answers `/api/pair` with `reply`. */
const pairingPc = (reply: () => Response) => async (url: string, init?: RequestInit) =>
  url.endsWith("/api/pair/hello") ? pairHelloReply(url, init) : reply();

describe("pairing by QR", () => {
  const paired = { device_id: "d1", token: "fresh", pc_id: "pc-abc", name: "Desk" };

  it("tries each address in order, without a token, and stores what the PC answers", async () => {
    const calls: { url: string; auth: string | null; body: unknown }[] = [];
    const { store, backend } = setup(false, {
      fetch: async (url, init) => {
        calls.push({ url, auth: new Headers(init?.headers).get("authorization"), body: JSON.parse(String(init?.body)) });
        if (url.includes("192.168.1.2")) throw new TypeError("no route");
        if (url.endsWith("/api/pair/hello")) return pairHelloReply(url, init);
        if (url.includes("192.168.1.3")) return json({ ...paired, pc_id: "someone-else" }, 201);
        return json(paired, 201);
      },
    });
    await store.commit({ meta: { last_rev: "9" } });

    expect(await backend.pairWithQr(QR, "Pixel 8")).toEqual({ id: "pc-abc", name: "Desk" });

    expect(calls.map((c) => c.url)).toEqual(
      ["2:8765/api/pair/hello", "3:8765/api/pair/hello", "3:8765/api/pair", "4:8765/api/pair/hello", "4:8765/api/pair"].map(
        (end) => `http://192.168.1.${end}`,
      ),
    );
    expect(calls.every((c) => c.auth === null)).toBe(true);
    expect(calls[2].body).toEqual({ code: "c0de", device_name: "Pixel 8" });
    // The key stays on the phone.
    expect(JSON.stringify(calls)).not.toContain("qr-key");
    expect(await backend.getSettings()).toEqual({ address: "http://192.168.1.4:8765", token: "fresh" });
    expect(await backend.getPairedPc()).toEqual({ id: "pc-abc", name: "Desk" });
    expect(await store.getMeta("pc_port")).toBe("8765");
    // Revisions belong to one PC: a new one is pulled from the start.
    expect(await store.getMeta("last_rev")).toBe("0");
  });

  it("stops at once when the PC refuses the code", async () => {
    for (const [status, error, code] of [
      [400, "invalid_code", "invalid_code"],
      [429, "too_many_attempts", "too_many_attempts"],
    ] as const) {
      const fetch = vi.fn(pairingPc(() => json({ error }, status)));
      const { backend } = setup(false, { fetch });
      await expect(backend.pairWithQr(QR, "x")).rejects.toMatchObject({ code });
      expect(fetch).toHaveBeenCalledTimes(2);
      expect(await backend.getSettings()).toBeNull();
    }
  });

  it("explains when no address answers, and calls nothing for a foreign QR", async () => {
    const fetch = vi.fn(async (): Promise<Response> => {
      throw new TypeError("no route");
    });
    const { backend } = setup(false, { fetch });
    await expect(backend.pairWithQr("https://example.com", "x")).rejects.toMatchObject({ code: "invalid_qr" });
    expect(fetch).not.toHaveBeenCalled();
    await expect(backend.pairWithQr(QR, "x")).rejects.toMatchObject({ code: "pairing_failed" });
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it.each([
    ["signed with another key", (url: string, init?: RequestInit) => pairHelloReply(url, init, "guess")],
    ["relayed from the real PC", (url: string, init?: RequestInit) => pairHelloReply(url, init, "qr-key", "192.168.1.4:8765")],
    ["bound to another port", (url: string, init?: RequestInit) => pairHelloReply(url, init, "qr-key", "192.168.1.2:9000")],
    ["from another PC", () => json({ pc_id: "someone-else", proof: "00" })],
    ["a refusal", () => json({ error: "too_many_attempts" }, 429)],
    ["no pairing", () => json({ error: "no_pairing" }, 404)],
  ])("never posts the code to an address whose proof is %s", async (_name, impostor) => {
    const posted: string[] = [];
    const { backend } = setup(false, {
      fetch: async (url, init) => {
        if (url.endsWith("/api/pair/hello")) {
          return url.includes("192.168.1.4") ? pairHelloReply(url, init) : impostor(url, init);
        }
        posted.push(url);
        return json(paired, 201);
      },
    });

    await backend.pairWithQr(QR, "x");

    expect(posted).toEqual(["http://192.168.1.4:8765/api/pair"]);
  });

  it("sends a fresh nonce each time and says why no address could be trusted", async () => {
    for (const [reply, code, message] of [
      [() => json({ error: "no_pairing" }, 404), "invalid_code", "no_pairing"],
      [() => json({ error: "too_many_attempts" }, 429), "too_many_attempts", "too_many_attempts"],
      [() => json({ pc_id: "pc-abc", proof: "00" }), "pairing_failed", ERRORS.pcNotVerified],
    ] as const) {
      const nonces = new Set<string>();
      const urls: string[] = [];
      const { backend } = setup(false, {
        fetch: async (url, init) => {
          urls.push(new URL(url).pathname);
          nonces.add((JSON.parse(String(init?.body)) as { nonce: string }).nonce);
          return reply();
        },
      });

      await expect(backend.pairWithQr(QR, "x")).rejects.toMatchObject({ code, message: expect.stringContaining(message) });
      expect(urls).toEqual(Array(3).fill("/api/pair/hello"));
      expect(nonces.size).toBe(3);
      expect(await backend.getSettings()).toBeNull();
    }
  });

  it("forgets the paired PC when a different token is typed by hand, not when only the address changes", async () => {
    const { store, backend } = setup(false, { fetch: pairingPc(() => json(paired, 201)) });
    await backend.pairWithQr(QR, "x");
    await backend.saveSettings({ address: "192.168.1.50", token: "fresh" });
    expect(await backend.getPairedPc()).toMatchObject({ id: "pc-abc" });
    await store.commit({ meta: { last_rev: "7" } });
    await backend.saveSettings({ address: "192.168.1.50", token: "typed" });
    expect(await backend.getPairedPc()).toBeNull();
    expect(await store.getMeta("last_rev")).toBe("0");
  });
});

describe("finding the paired PC", () => {
  async function paired(found: string[], reachable: string[]) {
    const pc = new FakePc();
    const discover = vi.fn(async () => found);
    const { store, backend } = setup(false, {
      discover,
      fetch: async (url, init) => {
        if (!reachable.some((base) => url.startsWith(base))) throw new TypeError("no route");
        if (url.endsWith("/api/hello")) return helloReply(url, init, "t");
        return pc.fetch(url, init);
      },
    });
    await store.commit({
      meta: { pc_address: "http://192.168.1.4:8765", pc_token: "t", pc_id: "pc-abc", pc_device_id: "d1" },
    });
    return { pc, backend, discover };
  }

  it("moves to the discovered address when the PC's IP changed", async () => {
    const { backend, discover } = await paired(["http://192.168.1.77:8765"], ["http://192.168.1.77"]);
    await backend.sync();
    expect(discover).toHaveBeenCalledWith("pc-abc");
    expect((await backend.getSettings())?.address).toBe("http://192.168.1.77:8765");
  });

  it("falls back to the last working address when nothing is found or the found one does not answer", async () => {
    for (const found of [[], ["http://192.168.1.88:8765"]]) {
      const { backend } = await paired(found, ["http://192.168.1.4"]);
      await backend.sync();
      expect((await backend.getSettings())?.address).toBe("http://192.168.1.4:8765");
    }
  });

  it("still syncs when discovery itself fails, and does not discover without a paired id", async () => {
    const broken = vi.fn(async (): Promise<string[]> => {
      throw new Error("nsd");
    });
    const { pc, backend, ready } = setup(true, { discover: broken });
    await ready;
    await backend.sync();
    expect(broken).not.toHaveBeenCalled();
    expect(pc.calls.at(-1)?.path).toBe("/api/sync?since=0&content=1");
  });
});

describe("checking the PC before sending the token", () => {
  const OLD = "http://192.168.1.4:8765";
  const NEW = "http://192.168.1.77:8765";

  interface Call {
    url: string;
    auth: string | null;
    body: { device_id?: string; nonce?: string } | undefined;
  }

  type Answer = (url: string, init?: RequestInit) => Response;

  /** Every address is the real PC unless `answers` says otherwise. */
  async function world(
    options: { found?: string[]; answers?: Record<string, Answer>; deviceId?: string } = {},
  ) {
    const pc = new FakePc();
    const calls: Call[] = [];
    const extra: Partial<LocalBackendOptions> = {
      discover: async () => options.found ?? [],
      fetch: async (url, init) => {
        const body = url.endsWith("/api/hello") ? JSON.parse(String(init?.body)) : undefined;
        calls.push({ url, auth: new Headers(init?.headers).get("authorization"), body });
        if (url.endsWith("/api/hello")) {
          const other = options.answers?.[new URL(url).origin];
          return other ? other(url, init) : helloReply(url, init, "t");
        }
        return pc.fetch(url, init);
      },
    };
    const { store, backend } = setup(false, extra);
    await store.commit({
      meta: { pc_address: OLD, pc_token: "t", pc_id: "pc-abc", pc_device_id: options.deviceId ?? "d1" },
    });
    const restart = () => new LocalBackend({ store, ...extra });
    return { pc, store, backend, calls, restart };
  }

  const hellos = (calls: Call[]) => calls.filter((call) => call.url.endsWith("/api/hello"));
  const withToken = (calls: Call[], base: string) => calls.filter((c) => c.url.startsWith(base) && c.auth);

  it("asks for a proof with a fresh nonce, without the token, before anything else", async () => {
    const { backend, calls, restart } = await world({ found: [NEW] });

    await backend.sync();

    expect(calls[0]).toMatchObject({ url: `${NEW}/api/hello`, auth: null, body: { device_id: "d1" } });
    expect(calls[0].body?.nonce).toMatch(/^[0-9a-f]{32}$/);
    const first = calls.findIndex((call) => call.auth);
    expect(calls[first].auth).toBe("Bearer t");
    expect(calls[first - 1].url).toBe(`${NEW}/api/hello`);
    expect((await backend.getSettings())?.address).toBe(NEW);
    await restart().sync();
    expect(new Set(hellos(calls).map((call) => call.body?.nonce)).size).toBe(hellos(calls).length);
  });

  it("asks again, with a new nonce, before every use of the token", async () => {
    const { pc, backend, calls } = await world();
    pc.seed(item("a", "2026-12-11T10:00:00Z"));
    await backend.sync();

    for (const use of [
      () => backend.sync(),
      () => backend.health(),
      () => backend.getItem("a"),
      () => backend.testConnection({ address: OLD, token: "t" }),
    ]) {
      calls.length = 0;
      await use();
      calls.forEach((call, index) => {
        if (call.auth) expect(calls[index - 1]?.url).toBe(`${OLD}/api/hello`);
      });
      expect(calls.some((call) => call.auth)).toBe(true);
    }
    expect(new Set(hellos(calls).map((call) => call.body?.nonce)).size).toBe(hellos(calls).length);
  });

  it("re-checks the address on a later sync", async () => {
    const answers: Record<string, Answer> = {};
    const { backend, calls } = await world({ answers });
    await backend.sync();
    calls.length = 0;
    answers[OLD] = (url, init) => helloReply(url, init, "guess");
    await expect(backend.sync()).rejects.toMatchObject({ code: "unverified_pc" });
    expect(withToken(calls, OLD)).toEqual([]);
  });

  it("does not trust a stale prefilled address", async () => {
    const answers: Record<string, Answer> = {};
    const { backend, calls } = await world({ found: [NEW], answers });
    const form = (await backend.getSettings())!;
    await backend.sync(); // moves to NEW
    calls.length = 0;
    answers[OLD] = (url, init) => helloReply(url, init, "guess");
    await expect(backend.testConnection(form)).rejects.toMatchObject({ code: "unverified_pc" });
    expect(withToken(calls, OLD)).toEqual([]);
  });

  it("does not mark a stale prefilled address as typed when it is saved", async () => {
    const answers: Record<string, Answer> = {};
    const found = [NEW];
    const { backend, calls } = await world({ found, answers });
    await backend.saveSettings({ address: OLD, token: "t", addressEdited: true });
    const form = (await backend.getSettings())!;
    await backend.sync(); // moves to NEW
    calls.length = 0;
    answers[OLD] = (url, init) => helloReply(url, init, "guess");
    await backend.saveSettings(form);
    found.length = 0; // the PC is not announcing itself right now
    await expect(backend.sync()).rejects.toMatchObject({ code: "unverified_pc" });
    expect(withToken(calls, OLD)).toEqual([]);
  });

  it("tests an address the owner edited without asking for a proof", async () => {
    const { backend, calls } = await world();
    await backend.testConnection({ address: "192.168.1.50", token: "t", addressEdited: true });
    expect(hellos(calls)).toEqual([]);
    expect(calls[0]).toMatchObject({ auth: "Bearer t" });
  });

  it.each([
    ["a wrong proof", (url: string, init?: RequestInit) => helloReply(url, init, "not-the-token")],
    ["another PC id", (url: string, init?: RequestInit) => helloReply(url, init, "t", "pc-other")],
    [
      "a proof for another host",
      (url: string, init?: RequestInit) => helloReply(url, init, "t", "pc-abc", "192.168.1.5:8765"),
    ],
    [
      "a proof for another port",
      (url: string, init?: RequestInit) => helloReply(url, init, "t", "pc-abc", "192.168.1.77:9000"),
    ],
    ["a refusal", () => json({ error: "unknown_device" }, 404)],
  ])("never sends the token to a discovered address that answers with %s", async (_, answer) => {
    const { backend, calls } = await world({ found: [NEW], answers: { [NEW]: answer } });

    await backend.sync();

    expect(withToken(calls, NEW)).toEqual([]);
    expect((await backend.getSettings())?.address).toBe(OLD);
  });

  it("rejects an impostor that relays the real PC's proof", async () => {
    const impostor = "http://192.168.1.66:8765";
    const { backend, calls } = await world({
      found: [impostor],
      // The real PC signs for the address it was asked on, not for the impostor's.
      answers: { [impostor]: (_, init) => helloReply("http://192.168.1.5:8765", init, "t") },
    });

    await backend.sync();

    expect(withToken(calls, impostor)).toEqual([]);
    expect((await backend.getSettings())?.address).toBe(OLD);
  });

  it("skips an impostor and takes the next discovered address", async () => {
    const real = "http://192.168.1.88:8765";
    const { backend, calls } = await world({
      found: [NEW, real],
      answers: { [NEW]: (url, init) => helloReply(url, init, "guess") },
    });

    await backend.sync();

    expect(withToken(calls, NEW)).toEqual([]);
    expect((await backend.getSettings())?.address).toBe(real);
  });

  it("fails with its own error when the saved address cannot prove itself", async () => {
    const { backend, calls } = await world({ answers: { [OLD]: (url, init) => helloReply(url, init, "guess") } });

    await expect(backend.sync()).rejects.toMatchObject({ code: "unverified_pc" });
    await expect(backend.testConnection({ address: OLD, token: "t" })).rejects.toMatchObject({
      code: "unverified_pc",
    });
    expect(withToken(calls, OLD)).toEqual([]);
  });

  it("reports an unpaired device as a rejected token", async () => {
    const { backend, calls } = await world({ answers: { [OLD]: () => json({ error: "unknown_device" }, 404) } });

    await expect(backend.sync()).rejects.toMatchObject({ code: "unauthorized" });
    expect(withToken(calls, OLD)).toEqual([]);
  });

  it("asks to pair again when the pairing has no device id", async () => {
    const { backend, calls } = await world({ found: [NEW], deviceId: "" });

    await expect(backend.sync()).rejects.toMatchObject({ code: "unverified_pc" });
    expect(calls).toEqual([]);
  });

  it("trusts an address typed by hand, but not one merely saved again", async () => {
    const { backend, calls } = await world();

    await backend.saveSettings({ address: OLD, token: "t" });
    await backend.sync();
    expect(hellos(calls)).toHaveLength(1);

    calls.length = 0;
    await backend.saveSettings({ address: "192.168.1.50", token: "t", addressEdited: true });
    await backend.sync();
    expect(hellos(calls)).toEqual([]);
    expect(calls[0]).toMatchObject({ auth: "Bearer t" });
  });

  it("keeps the device id from pairing and checks the QR's address before using the token", async () => {
    const calls: Call[] = [];
    const pc = new FakePc();
    const { store, backend } = setup(false, {
      fetch: async (url, init) => {
        calls.push({ url, auth: new Headers(init?.headers).get("authorization"), body: undefined });
        if (url.endsWith("/api/pair/hello")) return pairHelloReply(url, init);
        if (url.endsWith("/api/pair")) return json({ device_id: "d9", token: "fresh", pc_id: "pc-abc" }, 201);
        if (url.endsWith("/api/hello")) return helloReply(url, init, "fresh");
        return pc.fetch(url, init);
      },
    });
    await backend.saveSettings({ address: "192.168.1.2", token: "typed-before" });

    await backend.pairWithQr(QR, "x");
    await backend.sync();

    expect(await store.getMeta("pc_device_id")).toBe("d9");
    expect(calls.map((c) => new URL(c.url).pathname).slice(0, 4)).toEqual([
      "/api/pair/hello",
      "/api/pair",
      "/api/hello",
      "/api/sync",
    ]);
    await backend.saveSettings({ address: "192.168.1.2", token: "another" });
    expect(await store.getMeta("pc_device_id")).toBe("");
  });
});

describe("link preview", () => {
  const preview = { title: "A title", thumbnail_url: "https://example.com/t.jpg", author: "Ana" };

  it("saves first, then shows the preview and sends it with the capture", async () => {
    let arrive: (value: typeof preview) => void = () => {};
    const { pc, backend, ready } = setup(true, { preview: () => new Promise((done) => (arrive = done)) });
    await ready;
    const onChange = vi.fn();
    backend.subscribe(onChange);

    const { item: saved } = await backend.capture("https://example.com/a");
    expect(saved.title).toBeNull();
    const syncing = backend.sync();
    arrive(preview);
    await syncing;

    expect(onChange.mock.calls[1][0].items[0]).toMatchObject(preview);
    expect((pc.calls[0].body as PushBody).captures[0]).toMatchObject(preview);
  });

  it("never blocks or loses a capture when the preview fails or hangs", async () => {
    vi.useFakeTimers();
    try {
      for (const failing of [() => Promise.reject(new Error("403")), () => new Promise<never>(() => {})]) {
        const { pc, store, backend, ready } = setup(true, { preview: failing });
        await ready;
        await backend.capture("https://example.com/a");
        expect(await store.listQueue()).toHaveLength(1);
        const syncing = backend.sync();
        await vi.advanceTimersByTimeAsync(10_000);
        await syncing;
        const sent = (pc.calls[0].body as PushBody).captures[0];
        expect(sent.url).toBe("https://example.com/a");
        expect(sent).not.toHaveProperty("title");
      }
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("a capture the PC rejects", () => {
  interface Sent {
    id: string;
    url: string;
    title?: string;
    thumbnail_url?: string;
    author?: string;
  }

  /** A PC whose push answers each capture with `reject(capture)` as its error. */
  function rejecting(reject: (capture: Sent) => string | undefined) {
    const sent: Sent[][] = [];
    const ctx = setup(true, {
      preview: async () => ({ title: "Bad", author: "Ana", thumbnail_url: null }),
      fetch: async (_url, init) => {
        if (init?.method !== "POST") return json({ rev: 0, items: [], deleted: [] });
        const { captures, deletes } = JSON.parse(String(init.body)) as { captures: Sent[]; deletes: string[] };
        sent.push(captures);
        return json({
          rev: 0,
          results: {
            captures: captures.map((c) => {
              const error = reject(c);
              return { id: c.id, item_id: error ? null : c.id, duplicate: false, ...(error && { error }) };
            }),
            retries: [],
            deletes: deletes.map((id) => ({ id, ok: false })),
          },
        });
      },
    });
    return { ...ctx, sent };
  }

  it("keeps a capture the PC rejected", async () => {
    const { backend, ready } = rejecting(() => "invalid_title");
    await ready;
    await backend.capture("https://example.com/a");
    await backend.sync();
    expect(await backend.listItems()).toHaveLength(1);
    expect(await backend.pendingCount()).toBe(1);
  });

  it.each(["invalid_title", "invalid_author", "invalid_thumbnail_url"])(
    "saves the link without its preview after %s",
    async (error) => {
      const { backend, ready, sent } = rejecting((c) => (c.title ? error : undefined));
      await ready;
      await backend.capture("https://example.com/a");
      await backend.sync();
      expect(sent).toHaveLength(2);
      expect(sent[1]).toEqual([expect.objectContaining({ id: "local-1", url: "https://example.com/a" })]);
      expect(sent[1][0]).not.toHaveProperty("title");
      expect(sent[1][0]).not.toHaveProperty("author");
      expect(await backend.listItems()).toHaveLength(1);
      expect(await backend.pendingCount()).toBe(0);
    },
  );

  it("does not resend other errors, and forgets a rejected link the owner deletes", async () => {
    const { backend, ready, sent } = rejecting(() => "invalid_url");
    await ready;
    await backend.capture("https://example.com/a");
    await backend.sync();
    expect(sent).toHaveLength(1);
    expect(await backend.pendingCount()).toBe(1);
    await backend.remove("local-1");
    await backend.sync();
    expect(await backend.pendingCount()).toBe(0);
  });

  it("does not bring back a deleted link by resending it", async () => {
    const { backend, ready, sent } = rejecting((c) => (c.title ? "invalid_title" : undefined));
    await ready;
    await backend.capture("https://example.com/a");
    await vi.waitFor(async () => expect((await backend.listItems())[0].title).toBe("Bad"));
    // Deleted after queuing: nothing left to take a preview from, nothing to resend.
    await backend.remove("local-1");
    await backend.sync();
    expect(sent).toHaveLength(1);
    expect(await backend.pendingCount()).toBe(0);
  });
});

describe("full text on the phone", () => {
  it("stores content_md from the pull and reads it offline", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    pc.seed({ ...item("a", "2026-12-11T10:00:00Z"), content_md: "# offline text" } as Item);

    const result = await backend.sync();
    pc.down = true;

    expect((await backend.getItem("a")).content_md).toBe("# offline text");
    expect(result.items[0]).not.toHaveProperty("content_md");
    expect((await backend.listItems())[0]).not.toHaveProperty("content_md");
    expect(await store.getContent("a")).toBe("# offline text");
    await backend.remove("a");
    expect(await store.getContent("a")).toBeNull();
  });

  it("pulls everything once on a phone that synced before it stored full text", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    await store.commit({ meta: { last_rev: "5" } });
    pc.rev = 5;
    await backend.sync();
    expect(pc.calls.at(-1)?.path).toBe("/api/sync?since=0&content=1");
    await backend.sync();
    expect(pc.calls.at(-1)?.path).toBe("/api/sync?since=5&content=1");
  });
});

describe("thumbnails kept on the PC", () => {
  const webp = new Uint8Array([82, 73, 70, 70, 1, 2, 3, 4]);

  /** FakePc plus `/api/thumbs/{id}`; `failThumbs` makes the image download fail. */
  function withThumbs(options: { failThumbs?: boolean; offlineThumbs?: boolean; missing?: string[] } = {}) {
    const thumbCalls: { path: string; auth: string | null }[] = [];
    const target: { pc?: FakePc } = {};
    const fetchImpl = async (url: string, init?: RequestInit): Promise<Response> => {
      const parsed = new URL(url);
      if (parsed.pathname.startsWith("/api/thumbs/")) {
        thumbCalls.push({ path: parsed.pathname, auth: new Headers(init?.headers).get("authorization") });
        if (options.offlineThumbs) throw new TypeError("Network request failed");
        if (options.failThumbs || options.missing?.some((id) => parsed.pathname.endsWith(`/${id}`)))
          return new Response(null, { status: 404 });
        return new Response(webp, { status: 200, headers: { "content-type": "image/webp" } });
      }
      return target.pc!.fetch(url, init);
    };
    const parts = setup(true, { fetch: fetchImpl });
    target.pc = parts.pc;
    return { ...parts, thumbCalls };
  }

  const withThumb = (id: string, version: string) =>
    item(id, "2026-12-11T10:00:00Z", { thumbnail_url: "https://cdn.example.com/expiring.jpg", metadata: { thumb: version } });

  it("downloads the PC's copy during sync and shows it from the phone", async () => {
    const { pc, backend, ready, thumbCalls } = withThumbs();
    await ready;
    pc.seed(withThumb("pc-1", "v1"));

    await backend.sync();

    expect(thumbCalls).toEqual([{ path: "/api/thumbs/pc-1", auth: "Bearer secret" }]);
    const [saved] = await backend.listItems();
    expect(backend.thumbSrc(saved)).toBe(`data:image/webp;base64,${Buffer.from(webp).toString("base64")}`);
  });

  it("downloads each version once and keeps it after a restart", async () => {
    const { pc, store, backend, ready, thumbCalls } = withThumbs();
    await ready;
    pc.seed(withThumb("pc-1", "v1"));
    await backend.sync();
    await backend.sync();
    expect(thumbCalls).toHaveLength(1);

    const restarted = new LocalBackend({ store, fetch: pc.fetch });
    const [saved] = await restarted.listItems();
    expect(restarted.thumbSrc(saved)).toMatch(/^data:image\/webp;base64,/);
  });

  it("falls back to the link's own thumbnail when the copy cannot be downloaded", async () => {
    const { pc, backend, ready } = withThumbs({ failThumbs: true });
    await ready;
    pc.seed(withThumb("pc-1", "v1"));

    await backend.sync();

    const [saved] = await backend.listItems();
    expect(backend.thumbSrc(saved)).toBe("https://cdn.example.com/expiring.jpg");
  });

  it("drops the copy when the link is deleted on the PC", async () => {
    const { pc, store, backend, ready } = withThumbs();
    await ready;
    pc.seed(withThumb("pc-1", "v1"));
    await backend.sync();
    pc.items.delete("pc-1");
    pc.rev += 1;
    pc.tombstones.push({ id: "pc-1", rev: pc.rev });

    await backend.sync();

    expect(await store.listThumbs()).toEqual([]);
  });

  it("stops downloading at the first network error so sync returns quickly", async () => {
    const { pc, backend, ready, thumbCalls } = withThumbs({ offlineThumbs: true });
    await ready;
    pc.seed(withThumb("pc-1", "v1"));
    pc.seed(withThumb("pc-2", "v1"));

    await backend.sync();

    expect(thumbCalls).toHaveLength(1);
  });

  it("does not ask again for a copy the PC lacked, so the others get their turn", async () => {
    const { pc, backend, ready, thumbCalls } = withThumbs({ missing: ["pc-1"] });
    await ready;
    pc.seed(withThumb("pc-1", "v1"));
    await backend.sync();
    pc.seed(withThumb("pc-2", "v1"));

    await backend.sync();

    expect(thumbCalls.map((call) => call.path)).toEqual(["/api/thumbs/pc-1", "/api/thumbs/pc-2"]);
  });
});

describe("offline links", () => {
  const preview = { title: "A title", thumbnail_url: "https://example.com/t.jpg", author: "Ana" };

  it("fetches a missing preview again on the next sync, even with the PC away", async () => {
    let online = false;
    const { pc, store, backend, ready } = setup(true, {
      preview: async () => {
        if (!online) throw new Error("no internet");
        return preview;
      },
    });
    await ready;
    pc.down = true;
    const saved = await backend.capture("https://example.com/a");
    await new Promise((done) => setTimeout(done, 0));
    expect((await store.getItem(saved.item.id))?.title).toBeNull();

    online = true;
    await expect(backend.sync()).rejects.toBeTruthy();
    expect(await store.getItem(saved.item.id)).toMatchObject(preview);

    pc.down = false;
    await backend.sync();
    const push = pc.calls.find((call) => call.path === "/api/sync" && call.method === "POST");
    expect((push?.body as PushBody).captures[0]).toMatchObject(preview);
  });

  it("sends a long queue in batches within one sync", async () => {
    const { pc, store, backend, ready } = setup();
    await ready;
    pc.down = true;
    for (let n = 0; n < 60; n += 1) await backend.capture(`https://example.com/${n}`);
    pc.down = false;

    await backend.sync();

    const pushes = pc.calls.filter((call) => call.path === "/api/sync" && call.method === "POST");
    expect(pushes.map((call) => (call.body as PushBody).captures.length)).toEqual([25, 25, 10]);
    expect(await store.listQueue()).toHaveLength(0);
    expect(pc.items.size).toBe(60);
  });

  it("does not let refused links block the rest of the queue", async () => {
    const pc = new FakePc();
    // The PC refuses the first 25 links (say, a bad address); it takes the rest.
    const refusing: typeof fetch = async (url, init) => {
      const body = init?.body ? (JSON.parse(String(init.body)) as PushBody) : null;
      const sync = new URL(String(url)).pathname === "/api/sync" && init?.method === "POST";
      if (sync && body?.captures.every((c) => Number(c.url.split("/").pop()) < 25)) {
        const results = { captures: body.captures.map((c) => ({ id: c.id, error: "invalid_url" })), retries: [], deletes: [] };
        return new Response(JSON.stringify({ results }), { status: 200, headers: { "content-type": "application/json" } });
      }
      return pc.fetch(String(url), init);
    };
    const { store, backend, ready } = setup(true, { fetch: refusing });
    await ready;
    for (let n = 0; n < 30; n += 1) await backend.capture(`https://example.com/${n}`);

    await backend.sync();

    expect(pc.items.size).toBe(5);
    expect(await store.listQueue()).toHaveLength(25);
  });
});
