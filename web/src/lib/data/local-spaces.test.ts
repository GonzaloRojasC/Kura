import { describe, expect, it, vi } from "vitest";

import { item } from "./fixtures";
import { LocalBackend } from "./local-backend";
import { MemoryStore } from "./memory-store";
import type { Item, Space } from "./types";

interface Push {
  space_creates?: { id: string; name: string; parent_id?: string | null }[];
  space_moves?: { id: string; parent_id: string | null }[];
  space_renames?: { id: string; name: string }[];
  captures: { id: string; url: string; space_ids?: string[] }[];
  memberships?: { item_id: string; space_id: string; op: "add" | "remove" }[];
  retries: string[];
  deletes: string[];
  space_deletes?: { id: string }[];
}

const space = (id: string, name: string, rev = 1): Space => ({
  id,
  name,
  rev,
  created_at: "2026-12-11T10:00:00Z",
  updated_at: "2026-12-11T10:00:00Z",
});

/** A PC that answers pushes with a chosen error per id and serves a scripted pull. */
function fakePc() {
  const pc = {
    pushes: [] as Push[],
    pulls: [] as string[],
    errors: {} as Record<string, string>,
    /** Capture id -> id of the item the PC already had for that link. */
    duplicates: {} as Record<string, string>,
    /** What the owner does while the push is on the wire. */
    meanwhile: undefined as undefined | (() => Promise<unknown>),
    /** A PC that predates spaces answers no space arrays. */
    noSpaces: false,
    pull: { rev: 1, items: [] as Item[], deleted: [] as { id: string; rev: number }[], spaces: [] as Space[], deleted_spaces: [] as string[] },
    fetch: async (url: string, init?: RequestInit): Promise<Response> => {
      if (init?.method !== "POST") {
        pc.pulls.push(new URL(url).search);
        return new Response(JSON.stringify(pc.pull));
      }
      const body = JSON.parse(String(init.body)) as Push;
      pc.pushes.push(body);
      await pc.meanwhile?.();
      const result = (key: string) => (pc.errors[key] ? { ok: false, error: pc.errors[key] } : { ok: true });
      const byId = (list: { id: string }[] = []) => list.map(({ id }) => ({ id, ...result(id) }));
      return new Response(
        JSON.stringify({
          rev: 1,
          results: {
            space_creates: byId(body.space_creates),
            space_renames: byId(body.space_renames),
            space_moves: byId(body.space_moves),
            captures: body.captures.map(({ id, space_ids }) =>
              pc.errors[id] && (pc.errors[id] !== "invalid_space_ids" || space_ids)
                ? { id, item_id: null, duplicate: false, error: pc.errors[id] }
                : { id, item_id: pc.duplicates[id] ?? id, duplicate: id in pc.duplicates },
            ),
            memberships: (pc.noSpaces ? [] : body.memberships ?? []).map((m) => ({
              item_id: m.item_id,
              space_id: m.space_id,
              ...result(`${m.item_id}/${m.space_id}`),
            })),
            retries: body.retries.map((id) => ({ id, ok: true })),
            deletes: body.deletes.map((id) => ({ id, ok: true })),
            space_deletes: byId(body.space_deletes),
          },
        }),
      );
    },
  };
  return pc;
}

async function setup(...seeded: Item[]) {
  const pc = fakePc();
  const store = new MemoryStore();
  let ids = 0;
  const backend = new LocalBackend({
    store,
    fetch: pc.fetch,
    now: () => new Date("2026-12-12T12:00:00Z"),
    newId: () => `local-${++ids}`,
  });
  await backend.saveSettings({ address: "100.64.0.7", token: "secret" });
  if (seeded.length) await store.commit({ put: seeded });
  return { pc, store, backend };
}

const a = item("a", "2026-12-12T10:00:00Z");
const b = item("b", "2026-12-12T09:00:00Z");
const spaceIds = async (backend: LocalBackend, id: string) => (await backend.getItem(id)).item.space_ids;
const ids = async (backend: LocalBackend, filter?: string) => (await backend.listItems({ space: filter })).map((it) => it.id);

describe("spaces offline", () => {
  it("creates, renames, files and deletes, then pushes each kind in its own array, in order", async () => {
    const { pc, store, backend } = await setup(a);

    const one = await backend.createSpace("  Recipes ");
    const two = await backend.createSpace("Music");
    await backend.renameSpace(one.id, "Food");
    await backend.setItemSpaces("a", [one.id, two.id, "unknown"]);
    await backend.setItemSpaces("a", [two.id]);
    await backend.deleteSpace(one.id);

    expect(one).toMatchObject({ id: "local-1", name: "Recipes" });
    expect(await spaceIds(backend, "a")).toEqual(["local-2"]);
    expect(pc.pushes).toHaveLength(0);

    await backend.sync();

    expect(pc.pushes[0]).toEqual({
      space_creates: [
        { id: "local-1", name: "Recipes" },
        { id: "local-2", name: "Music" },
      ],
      space_renames: [{ id: "local-1", name: "Food" }],
      captures: [],
      memberships: [
        { item_id: "a", space_id: "local-1", op: "add" },
        { item_id: "a", space_id: "local-2", op: "add" },
        { item_id: "a", space_id: "local-1", op: "remove" },
      ],
      retries: [],
      deletes: [],
      space_deletes: [{ id: "local-1" }],
    });
    expect(await store.listQueue()).toEqual([]);
  });

  it("rejects an unusable name or an unknown space", async () => {
    const { store, backend } = await setup();
    await expect(backend.createSpace("  ")).rejects.toMatchObject({ code: "invalid_name" });
    await expect(backend.createSpace("x".repeat(61))).rejects.toMatchObject({ code: "invalid_name" });
    await expect(backend.renameSpace("nope", "A")).rejects.toMatchObject({ code: "not_found" });
    await expect(backend.deleteSpace("nope")).rejects.toMatchObject({ code: "not_found" });
    await expect(backend.setItemSpaces("nope", [])).rejects.toMatchObject({ code: "not_found" });
    expect(await store.listQueue()).toEqual([]);
  });

  it("filters All, Inbox and a space locally, with counts, spaces ordered by name", async () => {
    const { backend } = await setup(a, b);
    const zoo = await backend.createSpace("zoo");
    const art = await backend.createSpace("Art");
    await backend.setItemSpaces("a", [zoo.id]);

    expect(await ids(backend)).toEqual(["a", "b"]);
    expect(await ids(backend, "inbox")).toEqual(["b"]);
    expect(await ids(backend, zoo.id)).toEqual(["a"]);
    expect(await ids(backend, art.id)).toEqual([]);
    expect(await backend.listSpaces()).toMatchObject({
      spaces: [
        { name: "Art", item_count: 0 },
        { name: "zoo", item_count: 1 },
      ],
      inbox_count: 1,
      all_count: 2,
    });
  });

  it("returns items to the Inbox when their only space is deleted, without deleting them", async () => {
    const { backend } = await setup(a, b);
    const one = await backend.createSpace("One");
    const two = await backend.createSpace("Two");
    await backend.setItemSpaces("a", [one.id]);
    await backend.setItemSpaces("b", [one.id, two.id]);

    await backend.deleteSpace(one.id);

    expect(await ids(backend, "inbox")).toEqual(["a"]);
    expect(await spaceIds(backend, "b")).toEqual([two.id]);
    expect(await ids(backend)).toEqual(["a", "b"]);
  });

  it("announces space changes to subscribers", async () => {
    const { backend } = await setup(a);
    const onChange = vi.fn();
    backend.subscribe(onChange);
    const one = await backend.createSpace("One");
    await backend.setItemSpaces("a", [one.id]);
    await backend.deleteSpace(one.id);

    expect(onChange.mock.calls.map(([c]) => [c.spaces?.length ?? 0, c.items.length, c.deleted_spaces ?? []])).toEqual([
      [1, 0, []],
      [0, 1, []],
      [0, 1, [one.id]],
    ]);
  });
});

describe("spaces sync", () => {
  it("drops every answered entry, errors included, and takes back what the PC refused", async () => {
    const { pc, store, backend } = await setup(a, b);
    const gone = await backend.createSpace("Gone");
    const refused = await backend.createSpace("Refused");
    await backend.setItemSpaces("a", [gone.id]);
    pc.errors = { [refused.id]: "invalid_name", [`a/${gone.id}`]: "space_deleted" };

    const result = await backend.sync();

    expect(result.deleted_spaces?.sort()).toEqual([gone.id, refused.id]);
    expect(await store.listQueue()).toEqual([]);
    expect(await spaceIds(backend, "a")).toEqual([]);
    expect((await backend.listSpaces()).spaces.map((s) => s.name)).toEqual([]);
  });

  it("keeps the queue when an older PC does not answer the space arrays", async () => {
    const { store, backend } = await setup();
    await backend.createSpace("Later");
    const old = new LocalBackend({
      store,
      fetch: async (_url, init) =>
        new Response(
          JSON.stringify(
            init?.method === "POST" ? { rev: 0, results: { captures: [], retries: [], deletes: [] } } : { rev: 0, items: [], deleted: [] },
          ),
        ),
    });
    await old.sync();
    expect(await store.listQueue()).toHaveLength(1);
  });

  it("applies pulled spaces, deletions and item memberships; the PC wins", async () => {
    const { pc, backend } = await setup(a, b);
    const local = await backend.createSpace("Mine");
    await backend.setItemSpaces("a", [local.id]);
    await backend.setItemSpaces("b", [local.id]);
    pc.pull = {
      rev: 9,
      items: [{ ...a, rev: 8, space_ids: ["pc"] }],
      deleted: [],
      spaces: [space("pc", "From PC", 7)],
      deleted_spaces: [local.id],
    };

    const result = await backend.sync();

    expect(await spaceIds(backend, "a")).toEqual(["pc"]);
    expect(await spaceIds(backend, "b")).toEqual([]);
    expect((await backend.listSpaces()).spaces.map((s) => s.name)).toEqual(["From PC"]);
    expect(result.spaces).toEqual([space("pc", "From PC", 7)]);
    expect(result.deleted_spaces).toEqual([local.id]);
  });

  it("pulls everything once on a phone that synced before it had spaces", async () => {
    const { pc, store, backend } = await setup();
    await store.commit({ meta: { last_rev: "5", content_synced: "1" } });
    pc.pull.rev = 6;

    await backend.sync();
    await backend.sync();

    expect(pc.pulls).toEqual(["?since=0&content=1", "?since=6&content=1"]);
  });
});

describe("filing a shared link", () => {
  it("saves the capture first and adds the chosen and new spaces after", async () => {
    const { pc, store, backend } = await setup();
    const one = await backend.createSpace("One");
    const { item: saved } = await backend.capture("https://example.com/shared");
    expect(saved.space_ids).toEqual([]);

    await backend.fileItem(saved.id, [one.id], " Two ");

    expect((await store.listQueue()).map((e) => e.kind)).toEqual(["space_create", "capture", "space_create", "membership", "membership"]);
    await backend.sync();
    expect(pc.pushes[0].captures[0]).toMatchObject({ id: saved.id, space_ids: [one.id, "local-3"] });
  });

  it("sends nothing about spaces for a capture left in the Inbox", async () => {
    const { pc, backend } = await setup();
    await backend.capture("https://example.com/shared");
    await backend.sync();
    expect(pc.pushes[0].captures[0]).not.toHaveProperty("space_ids");
    expect(Object.keys(pc.pushes[0]).sort()).toEqual(["captures", "deletes", "retries"]);
  });

  it("keeps existing spaces, and saves nothing when the new name is unusable", async () => {
    const { store, backend } = await setup({ ...a, space_ids: ["one"] });
    await store.commit({ putSpaces: [space("one", "One"), space("two", "Two")] });

    await expect(backend.fileItem("a", ["two"], "x".repeat(61))).rejects.toMatchObject({ code: "invalid_name" });
    expect(await store.listQueue()).toEqual([]);

    await backend.fileItem("a", ["two"]);
    expect(await spaceIds(backend, "a")).toEqual(["one", "two"]);
  });

  it("files the PC's own item when the link turned out to be saved there already", async () => {
    const { pc, store, backend } = await setup();
    const one = await backend.createSpace("One");
    const two = await backend.createSpace("Two");
    const { item: saved } = await backend.capture("https://example.com/shared");
    await backend.fileItem(saved.id, [one.id]);
    pc.duplicates = { [saved.id]: "pc-1" };
    pc.pull.items = [item("pc-1", "2026-12-11T10:00:00Z", { url: "https://example.com/shared", space_ids: [one.id] })];
    // Changed while the push is on the wire, still under the phone's id.
    pc.meanwhile = () => backend.setItemSpaces(saved.id, []);

    await backend.sync();
    // Chosen late, on an id that no longer exists.
    await backend.fileItem(saved.id, [two.id]);

    // What was sent the PC applied to its own item; only the later changes wait, under its id.
    expect((await store.listQueue()).map((e) => e.kind === "membership" && [e.item_id, e.space_id, e.op])).toEqual([
      ["pc-1", one.id, "remove"],
      ["pc-1", two.id, "add"],
    ]);
    expect(await spaceIds(backend, "pc-1")).toEqual([one.id, two.id]);
  });

  it("moves spaces an older PC left unanswered onto its own item, never losing them", async () => {
    const { pc, store, backend } = await setup();
    await store.commit({ putSpaces: [space("one", "One")] });
    const { item: saved } = await backend.capture("https://example.com/shared");
    await backend.fileItem(saved.id, ["one"]);
    pc.noSpaces = true;
    pc.duplicates = { [saved.id]: "pc-1" };

    await backend.sync();

    expect((await store.listQueue()).map((e) => e.kind === "membership" && [e.item_id, e.space_id, e.op])).toEqual([
      ["pc-1", "one", "add"],
    ]);
  });

  it("refuses a link that is gone before creating the new space", async () => {
    const { store, backend } = await setup();
    await expect(backend.fileItem("missing", [], "New")).rejects.toMatchObject({ code: "not_found" });
    expect((await backend.listSpaces()).spaces).toEqual([]);
    expect(await store.listQueue()).toEqual([]);
  });

  it("never takes a link out of a space the PC added while the picker was open", async () => {
    const { store, backend } = await setup({ ...a, space_ids: ["one"] });
    await store.commit({ putSpaces: [space("one", "One"), space("two", "Two")] });
    const read = store.getItem.bind(store);
    let stale = true;
    // The picker read the link before a pull added it to "one".
    store.getItem = async (id: string) => {
      const found = await read(id);
      if (!stale || !found) return found;
      stale = false;
      return { ...found, space_ids: [] };
    };

    await backend.fileItem("a", ["two"]);

    expect(await spaceIds(backend, "a")).toEqual(["one", "two"]);
    expect((await store.listQueue()).map((e) => e.kind === "membership" && e.op)).toEqual(["add"]);
  });

  it("sends a link again without its spaces when the PC cannot read them, never losing it", async () => {
    const { pc, store, backend } = await setup();
    const one = await backend.createSpace("One");
    const { item: saved } = await backend.capture("https://example.com/shared");
    await backend.fileItem(saved.id, [one.id]);
    pc.errors = { [saved.id]: "invalid_space_ids" };

    await backend.sync();

    expect(pc.pushes[1].captures[0]).toMatchObject({ id: saved.id, url: "https://example.com/shared" });
    expect(pc.pushes[1].captures[0]).not.toHaveProperty("space_ids");
    expect(await store.listQueue()).toEqual([]);
  });
});


describe("subspaces offline", () => {
  it("creates a space inside another, moves one, and pushes both", async () => {
    const { pc, backend } = await setup();

    const cocina = await backend.createSpace("Cocina");
    const postres = await backend.createSpace("Postres", cocina.id);
    const dulces = await backend.createSpace("Dulces");
    await backend.moveSpace(dulces.id, cocina.id);
    await backend.moveSpace(dulces.id, null);
    await backend.moveSpace(dulces.id, postres.id);

    expect(postres.parent_id).toBe(cocina.id);
    const listed = new Map((await backend.listSpaces()).spaces.map((x) => [x.id, x]));
    expect(listed.get(dulces.id)?.parent_id).toBe(postres.id);

    await backend.sync();

    expect(pc.pushes[0].space_creates).toEqual([
      { id: cocina.id, name: "Cocina" },
      { id: postres.id, name: "Postres", parent_id: cocina.id },
      { id: dulces.id, name: "Dulces" },
    ]);
    expect(pc.pushes[0].space_moves).toEqual([
      { id: dulces.id, parent_id: cocina.id },
      { id: dulces.id, parent_id: null },
      { id: dulces.id, parent_id: postres.id },
    ]);
  });

  it("refuses to put a space inside itself or its own subspaces", async () => {
    const { backend } = await setup();
    const top = await backend.createSpace("A");
    const child = await backend.createSpace("B", top.id);

    await expect(backend.moveSpace(top.id, child.id)).rejects.toMatchObject({ code: "cycle" });
    await expect(backend.moveSpace(top.id, top.id)).rejects.toMatchObject({ code: "cycle" });
  });

  it("moves the subspaces of a deleted space up one level", async () => {
    const { backend } = await setup();
    const top = await backend.createSpace("A");
    const middle = await backend.createSpace("B", top.id);
    const bottom = await backend.createSpace("C", middle.id);

    await backend.deleteSpace(middle.id);

    const listed = new Map((await backend.listSpaces()).spaces.map((x) => [x.id, x]));
    expect(listed.has(middle.id)).toBe(false);
    expect(listed.get(bottom.id)?.parent_id).toBe(top.id);
  });
});


describe("subspaces sync", () => {
  it("takes the PC's parent back when the PC refuses a move", async () => {
    const { pc, backend } = await setup();
    const a = await backend.createSpace("A");
    const b = await backend.createSpace("B");
    await backend.sync();
    await backend.moveSpace(a.id, b.id);
    pc.errors[a.id] = "cycle";
    // The PC moved B inside A meanwhile; A itself did not change there, so no pull brings it.
    pc.pull.spaces = [{ ...space(b.id, "B", 3), parent_id: a.id }];

    await backend.sync();

    const listed = new Map((await backend.listSpaces()).spaces.map((x) => [x.id, x]));
    expect(listed.get(a.id)?.parent_id).toBeNull();
    expect(listed.get(b.id)?.parent_id).toBe(a.id);
  });
});
