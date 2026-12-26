import { describe, expect, it, vi } from "vitest";

import { KuraError } from "./errors";
import { item } from "./fixtures";
import { HttpBackend } from "./http-backend";

function reply(status: number, body?: unknown) {
  return new Response(body === undefined ? null : JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function setup(response: Response | Error, options: { token?: string } = {}) {
  const fetchMock = vi.fn<(url: string, init?: RequestInit) => Promise<Response>>(async () => {
    if (response instanceof Error) throw response;
    return response;
  });
  const backend = new HttpBackend({ baseUrl: "http://pc:8765/", fetch: fetchMock, ...options });
  const call = () => {
    const [url, init] = fetchMock.mock.calls[0];
    return { url, init: init ?? {}, headers: new Headers(init?.headers) };
  };
  return { backend, call, fetchMock };
}

const a = item("a", "2026-12-12T10:00:00Z");

describe("HttpBackend requests", () => {
  it("reads health", async () => {
    const health = { version: "1", worker: { id: "w", last_seen_at: null, current_item_id: null } };
    const { backend, call } = setup(reply(200, health));

    expect(await backend.health()).toEqual(health);
    expect(call().url).toBe("http://pc:8765/api/health");
    expect(call().init.method ?? "GET").toBe("GET");
  });

  it("lists items with the search text and limit encoded", async () => {
    const { backend, call } = setup(reply(200, { items: [a] }));

    expect(await backend.listItems({ q: "café & té", limit: 20 })).toEqual([a]);
    expect(call().url).toBe("http://pc:8765/api/items?q=caf%C3%A9+%26+t%C3%A9&limit=20");
  });

  it("lists with the default limit and no q when none is given", async () => {
    const { backend, call } = setup(reply(200, { items: [] }));
    await backend.listItems();
    expect(call().url).toBe("http://pc:8765/api/items?limit=100");
  });

  it("gets one item with its text", async () => {
    const { backend, call } = setup(reply(200, { item: a, content_md: "# hi" }));

    expect(await backend.getItem("a/b")).toEqual({ item: a, content_md: "# hi" });
    expect(call().url).toBe("http://pc:8765/api/items/a%2Fb");
  });

  it("captures a link with a client id and returns whether it was a duplicate", async () => {
    const { backend, call } = setup(reply(201, { item: a, duplicate: false }));

    expect(await backend.capture("https://example.com/a")).toEqual({ item: a, duplicate: false });
    const { url, init, headers } = call();
    expect(url).toBe("http://pc:8765/api/items");
    expect(init.method).toBe("POST");
    expect(headers.get("content-type")).toBe("application/json");
    const body = JSON.parse(String(init.body));
    expect(body).toMatchObject({ url: "https://example.com/a", captured_from: "desktop" });
    expect(typeof body.id).toBe("string");
  });

  it("reports a duplicate capture (200)", async () => {
    const { backend } = setup(reply(200, { item: a, duplicate: true }));
    expect((await backend.capture("https://example.com/a")).duplicate).toBe(true);
  });

  it("retries an item", async () => {
    const { backend, call } = setup(reply(200, { item: a }));

    expect(await backend.retry("a")).toEqual(a);
    expect(call().url).toBe("http://pc:8765/api/items/a/retry");
    expect(call().init.method).toBe("POST");
  });

  it("deletes an item (204 without a body)", async () => {
    const { backend, call } = setup(reply(204));

    await expect(backend.remove("a")).resolves.toBeUndefined();
    expect(call().url).toBe("http://pc:8765/api/items/a");
    expect(call().init.method).toBe("DELETE");
  });

  it("sends the bearer token only when one is set", async () => {
    const withToken = setup(reply(200, { items: [] }), { token: "secret" });
    await withToken.backend.listItems();
    expect(withToken.call().headers.get("authorization")).toBe("Bearer secret");

    const without = setup(reply(200, { items: [] }));
    await without.backend.listItems();
    expect(without.call().headers.has("authorization")).toBe(false);
  });
});

describe("HttpBackend errors", () => {
  const cases: [string, Response | Error, string][] = [
    ["400 invalid_url", reply(400, { error: "invalid_url" }), "invalid_url"],
    ["404 not_found", reply(404, { error: "not_found" }), "not_found"],
    ["409 not_failed", reply(409, { error: "not_failed" }), "not_failed"],
    ["401 unauthorized", reply(401, { error: "unauthorized" }), "unauthorized"],
    ["500", reply(500, { error: "boom" }), "server"],
    ["500 with a non-JSON body", new Response("oops", { status: 500 }), "server"],
    ["a failed fetch", new TypeError("Failed to fetch"), "network"],
  ];

  it.each(cases)("maps %s to a typed error", async (_name, response, code) => {
    const { backend } = setup(response);

    const failure = await backend.retry("a").catch((error: unknown) => error);

    expect(failure).toBeInstanceOf(KuraError);
    expect((failure as KuraError).code).toBe(code);
  });

  it("keeps the HTTP status on the error", async () => {
    const { backend } = setup(reply(409, { error: "not_failed" }));
    const failure = (await backend.retry("a").catch((error: unknown) => error)) as KuraError;
    expect(failure.status).toBe(409);
  });
});

describe("HttpBackend sync", () => {
  it("pulls from revision 0 first, then from the newest revision it saw", async () => {
    const first = { rev: 5, items: [a], deleted: [] };
    const second = { rev: 7, items: [], deleted: [{ id: "a", rev: 7 }] };
    const fetchMock = vi
      .fn<(url: string, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(reply(200, first))
      .mockResolvedValueOnce(reply(200, second));
    const backend = new HttpBackend({ baseUrl: "http://pc:8765", fetch: fetchMock });

    expect(await backend.sync()).toEqual(first);
    expect(await backend.sync()).toEqual(second);

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "http://pc:8765/api/sync?since=0",
      "http://pc:8765/api/sync?since=5",
    ]);
  });

  it("does not move the revision forward when a pull fails", async () => {
    const fetchMock = vi
      .fn<(url: string, init?: RequestInit) => Promise<Response>>()
      .mockResolvedValueOnce(reply(200, { rev: 5, items: [], deleted: [] }))
      .mockRejectedValueOnce(new TypeError("down"))
      .mockResolvedValueOnce(reply(200, { rev: 6, items: [], deleted: [] }));
    const backend = new HttpBackend({ baseUrl: "http://pc:8765", fetch: fetchMock });

    await backend.sync();
    await expect(backend.sync()).rejects.toMatchObject({ code: "network" });
    await backend.sync();

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "http://pc:8765/api/sync?since=0",
      "http://pc:8765/api/sync?since=5",
      "http://pc:8765/api/sync?since=5",
    ]);
  });
});

describe("HttpBackend subscribe", () => {
  it("polls sync every 2 seconds until unsubscribed", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = vi.fn(async () => reply(200, { rev: 1, items: [], deleted: [] }));
      const backend = new HttpBackend({ baseUrl: "http://pc:8765", fetch: fetchMock });
      const seen: number[] = [];

      const stop = backend.subscribe((changes) => seen.push(changes.rev));
      await vi.advanceTimersByTimeAsync(0);
      expect(seen).toHaveLength(1);

      await vi.advanceTimersByTimeAsync(2000);
      expect(seen).toHaveLength(2);

      stop();
      await vi.advanceTimersByTimeAsync(10_000);
      expect(seen).toHaveLength(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("reports a failed poll and keeps polling", async () => {
    vi.useFakeTimers();
    try {
      const fetchMock = vi
        .fn<(url: string, init?: RequestInit) => Promise<Response>>()
        .mockRejectedValueOnce(new TypeError("down"))
        .mockResolvedValue(reply(200, { rev: 1, items: [], deleted: [] }));
      const backend = new HttpBackend({ baseUrl: "http://pc:8765", fetch: fetchMock });
      const errors: unknown[] = [];
      const changes: unknown[] = [];

      const stop = backend.subscribe((c) => changes.push(c), (e) => errors.push(e));
      await vi.advanceTimersByTimeAsync(0);
      expect(errors).toHaveLength(1);
      await vi.advanceTimersByTimeAsync(2000);
      expect(changes).toHaveLength(1);
      stop();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("HttpBackend spaces", () => {
  const space = { id: "s1", name: "Recipes", created_at: "2026-12-12T10:00:00Z", updated_at: "2026-12-12T10:00:00Z", rev: 3 };
  const sent = (call: ReturnType<typeof setup>["call"]) => {
    const { url, init } = call();
    return [init.method ?? "GET", url.replace("http://pc:8765", ""), init.body ? JSON.parse(String(init.body)) : undefined];
  };

  it("lists spaces with their counts", async () => {
    const listing = { spaces: [{ ...space, item_count: 2 }], inbox_count: 1, all_count: 3 };
    const { backend, call } = setup(reply(200, listing));

    expect(await backend.listSpaces()).toEqual(listing);
    expect(sent(call)).toEqual(["GET", "/api/spaces", undefined]);
  });

  it("creates a space with a client id and a trimmed name", async () => {
    const { backend, call } = setup(reply(201, { space }));

    expect(await backend.createSpace("  Recipes ")).toEqual(space);
    const [method, path, body] = sent(call);
    expect([method, path, body.name]).toEqual(["POST", "/api/spaces", "Recipes"]);
    expect(body.id).toMatch(/^[0-9a-f-]{36}$/);
  });

  it("renames and deletes a space", async () => {
    const renamed = setup(reply(200, { space }));
    expect(await renamed.backend.renameSpace("s/1", " Food ")).toEqual(space);
    expect(sent(renamed.call)).toEqual(["PATCH", "/api/spaces/s%2F1", { name: "Food" }]);

    const deleted = setup(reply(204));
    await deleted.backend.deleteSpace("s1");
    expect(sent(deleted.call)).toEqual(["DELETE", "/api/spaces/s1", undefined]);
  });

  it("replaces an item's spaces", async () => {
    const { backend, call } = setup(reply(200, { item: a }));

    expect(await backend.setItemSpaces("a", ["s1", "s2"])).toEqual(a);
    expect(sent(call)).toEqual(["PUT", "/api/items/a/spaces", { space_ids: ["s1", "s2"] }]);
  });

  it.each([
    ["inbox", "/api/items?space=inbox&limit=100"],
    ["s1", "/api/items?space=s1&limit=100"],
  ])("filters the list by %s", async (filter, path) => {
    const { backend, call } = setup(reply(200, { items: [] }));
    await backend.listItems({ space: filter });
    expect(sent(call)[1]).toBe(path);
  });

  it.each([
    [400, "invalid_name"],
    [409, "space_deleted"],
    [400, "invalid_space_ids", "invalid_space"],
    [400, "invalid_space", "invalid_space"],
  ])("types a %i %s answer", async (status, error, code = error) => {
    const { backend } = setup(reply(status, { error }));
    await expect(backend.createSpace("x")).rejects.toMatchObject({ code });
  });

  it("rejects an unusable name without calling the PC", async () => {
    const { backend, fetchMock } = setup(reply(200, {}));
    await expect(backend.createSpace("   ")).rejects.toMatchObject({ code: "invalid_name" });
    await expect(backend.renameSpace("s1", "x".repeat(61))).rejects.toMatchObject({ code: "invalid_name" });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("HttpBackend thumbnails", () => {
  it("uses the copy kept on the PC, versioned so the browser can cache it", () => {
    const { backend } = setup(reply(200));
    const kept = item("a", "2026-12-12T10:00:00Z", { thumbnail_url: "https://cdn.example.com/x.jpg", metadata: { thumb: "abc123" } });

    expect(backend.thumbSrc(kept)).toBe("http://pc:8765/api/thumbs/a?v=abc123");
  });

  it("uses the link's own thumbnail when the PC kept none", () => {
    const { backend } = setup(reply(200));

    expect(backend.thumbSrc(item("a", "2026-12-12T10:00:00Z", { thumbnail_url: "https://cdn.example.com/x.jpg" }))).toBe(
      "https://cdn.example.com/x.jpg",
    );
  });
});

describe("HttpBackend vault", () => {
  it("asks the library a question and returns the answer with its sources", async () => {
    const answer = { answer: "Tienes un curso [1].", sources: [{ id: "a", title: "Curso", url: "https://a.dev" }], full_text: [], provider: "claude:haiku", tokens: { input: 900, output: 40 } };
    const { backend, call } = setup(reply(200, answer));

    const result = await backend.ask("machine learning");

    expect(call().url).toBe("http://pc:8765/api/ask");
    expect(call().init.method).toBe("POST");
    expect(JSON.parse(String(call().init.body))).toEqual({ question: "machine learning" });
    expect(result).toEqual(answer);
  });

  it("explains when the agent cannot answer", async () => {
    const { backend } = setup(reply(502, { error: "agent_unavailable" }));

    await expect(backend.ask("hola")).rejects.toMatchObject({ code: "agent_unavailable" });
  });

  it("lists, merges and dismisses tag suggestions", async () => {
    const list = setup(reply(200, { suggestions: [{ tag: "a-b", candidate: "c", score: 0.85, tag_count: 1, candidate_count: 3 }] }));
    expect(await list.backend.tagSuggestions()).toHaveLength(1);
    expect(list.call().url).toBe("http://pc:8765/api/tags/suggestions");

    const merge = setup(reply(200, { items: 2 }));
    expect(await merge.backend.mergeTags("a-b", "c")).toBe(2);
    expect(JSON.parse(String(merge.call().init.body))).toEqual({ from: "a-b", to: "c" });

    const dismiss = setup(reply(204));
    await dismiss.backend.dismissTagSuggestion("a-b", "c");
    expect(dismiss.call().url).toBe("http://pc:8765/api/tags/dismiss");
    expect(JSON.parse(String(dismiss.call().init.body))).toEqual({ tag: "a-b", candidate: "c" });
  });

  it("reads the token totals", async () => {
    const { backend, call } = setup(reply(200, { usage: { summary: { calls: 2, input_tokens: 10, output_tokens: 4 } } }));

    expect(await backend.tokenUsage()).toEqual({ summary: { calls: 2, input_tokens: 10, output_tokens: 4 } });
    expect(call().url).toBe("http://pc:8765/api/usage");
  });

  it("asks the PC to write the vault file and returns where it went", async () => {
    const { backend, call } = setup(reply(200, { path: "C:\\Users\\me\\Downloads\\kura-vault-20261225-120000.zip" }));

    const result = await backend.exportVault();

    expect(call().url).toBe("http://pc:8765/api/vault/export");
    expect(call().init.method).toBe("POST");
    expect(result.path).toMatch(/kura-vault-.*\.zip$/);
  });

  it("sends the chosen file as is and returns what was merged", async () => {
    const { backend, call } = setup(reply(200, { items_added: 3, items_kept: 2, spaces_added: 1 }));
    const file = new Blob([new Uint8Array([80, 75, 3, 4])], { type: "application/zip" });

    const result = await backend.importVault(file);

    expect(call().url).toBe("http://pc:8765/api/vault/import");
    expect(call().init.method).toBe("POST");
    expect(call().headers.get("content-type")).toBe("application/zip");
    expect(call().init.body).toBe(file);
    expect(result).toEqual({ items_added: 3, items_kept: 2, spaces_added: 1 });
  });

  it("reports a file that is not a vault", async () => {
    const { backend } = setup(reply(400, { error: "invalid_vault", message: "This file is not a Kura vault." }));

    await expect(backend.importVault(new Blob(["junk"]))).rejects.toBeInstanceOf(KuraError);
  });
});

describe("HttpBackend chat", () => {
  it("sends the conversation and returns the reply with its actions", async () => {
    const answer = { reply: "Listo.", actions: [{ type: "space_created", space: "Datos" }], provider: "claude:haiku", tokens: { input: 10, output: 2 }, incomplete: false };
    const { backend, call } = setup(reply(200, answer));
    const messages = [{ role: "user" as const, content: "creá Datos" }];

    const result = await backend.chat(messages, "c1");

    expect(call().url).toBe("http://pc:8765/api/chat");
    expect(call().init.method).toBe("POST");
    expect(JSON.parse(String(call().init.body))).toEqual({ messages, chat_id: "c1", tz_offset: new Date().getTimezoneOffset() });
    expect(result).toEqual(answer);
  });

  it("lists, reads and deletes saved chats", async () => {
    const summary = { id: "c1", title: "Hola", created_at: "x", updated_at: "x", messages: 2 };
    const listed = setup(reply(200, { chats: [summary] }));
    expect(await listed.backend.listChats()).toEqual([summary]);
    expect(listed.call().url).toBe("http://pc:8765/api/chats");

    const history = { chat: { id: "c1", title: "Hola", created_at: "x", updated_at: "x" }, messages: [] };
    const read = setup(reply(200, history));
    expect(await read.backend.getChat("c1")).toEqual(history);
    expect(read.call().url).toBe("http://pc:8765/api/chats/c1");

    const removed = setup(reply(204));
    await removed.backend.deleteChat("c1");
    expect(removed.call().init.method).toBe("DELETE");
    expect(removed.call().url).toBe("http://pc:8765/api/chats/c1");
  });
});

describe("HttpBackend settings", () => {
  it("reads and switches video transcription", async () => {
    const { backend, call } = setup(reply(200, { transcribe_videos: false }));

    const result = await backend.setTranscribeVideos(false);

    expect(call().url).toBe("http://pc:8765/api/settings");
    expect(call().init.method).toBe("PUT");
    expect(JSON.parse(String(call().init.body))).toEqual({ transcribe_videos: false });
    expect(result).toBe(false);
  });
});

describe("HttpBackend subspaces", () => {
  it("moves a space with PATCH parent_id", async () => {
    const moved = { id: "s", name: "Postres", parent_id: "p", rev: 2, created_at: "x", updated_at: "x" };
    const { backend, call } = setup(reply(200, { space: moved }));

    const result = await backend.moveSpace("s", "p");

    expect(call().url).toBe("http://pc:8765/api/spaces/s");
    expect(call().init.method).toBe("PATCH");
    expect(JSON.parse(String(call().init.body))).toEqual({ parent_id: "p" });
    expect(result).toEqual(moved);
  });

  it("explains a move into its own subspace", async () => {
    const { backend } = setup(reply(409, { error: "cycle" }));

    await expect(backend.moveSpace("s", "child")).rejects.toMatchObject({ code: "cycle" });
  });
});
