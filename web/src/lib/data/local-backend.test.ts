import { describe, expect, it, vi } from "vitest";

import { KuraError } from "./errors";
import { item } from "./fixtures";
import { LocalBackend } from "./local-backend";
import { MemoryStore } from "./memory-store";
import type { Item } from "./types";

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

function setup(configured = true) {
  const pc = new FakePc();
  const store = new MemoryStore();
  let ids = 0;
  const backend = new LocalBackend({
    store,
    fetch: pc.fetch,
    now: () => new Date("2026-12-12T12:00:00Z"),
    newId: () => `local-${++ids}`,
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

    expect(pc.calls.map((c) => `${c.method} ${c.path}`)).toEqual(["POST /api/sync", "GET /api/sync?since=0"]);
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
    expect(pc.calls.at(-1)?.path).toBe("/api/sync?since=2");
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
