import { describe, expect, it } from "vitest";

import type { ItemChange, LibraryItem } from "./items";
import { finishLoad, receiveChange, startLoad, type LiveList } from "./live-list";

function item(id: string, createdAt: string, extra: Partial<LibraryItem> = {}): LibraryItem {
  return {
    id,
    url: `https://example.com/${id}`,
    canonical_url: `https://example.com/${id}`,
    source: "article",
    status: "pending",
    last_error: null,
    title: null,
    author: null,
    thumbnail_url: null,
    summary: null,
    key_points: [],
    tags: [],
    content_type: null,
    created_at: createdAt,
    ...extra,
  };
}

const a = item("a", "2026-12-12T10:00:00Z");
const b = item("b", "2026-12-12T11:00:00Z");
const empty: LiveList = { items: [], loading: null };

const update = (row: LibraryItem): ItemChange => ({ eventType: "UPDATE", new: row, old: { id: row.id } });
const insert = (row: LibraryItem): ItemChange => ({ eventType: "INSERT", new: row, old: {} });

describe("live list", () => {
  it("keeps a change that arrives while the list is loading", () => {
    const loading = startLoad(empty, 1);
    const changed = receiveChange(loading, update({ ...a, status: "done" }));

    // The load started before the change, so its snapshot still says pending.
    const loaded = finishLoad(changed, 1, [b, a]);

    expect(loaded.items.map((i) => [i.id, i.status])).toEqual([
      ["b", "pending"],
      ["a", "done"],
    ]);
    expect(loaded.loading).toBeNull();
  });

  it("keeps an item inserted while the list is loading", () => {
    const c = item("c", "2026-12-12T12:00:00Z");
    const loaded = finishLoad(receiveChange(startLoad(empty, 1), insert(c)), 1, [b, a]);

    expect(loaded.items.map((i) => i.id)).toEqual(["c", "b", "a"]);
  });

  it("does not duplicate a change the snapshot already includes", () => {
    const done = { ...a, status: "done" as const };
    const loaded = finishLoad(receiveChange(startLoad(empty, 1), update(done)), 1, [b, done]);

    expect(loaded.items.map((i) => [i.id, i.status])).toEqual([
      ["b", "pending"],
      ["a", "done"],
    ]);
  });

  it("replays changes in the order they arrived", () => {
    let list = startLoad(empty, 1);
    list = receiveChange(list, update({ ...a, status: "processing" }));
    list = receiveChange(list, update({ ...a, status: "done" }));

    expect(finishLoad(list, 1, [a]).items[0].status).toBe("done");
  });

  it("shows changes right away, before the load finishes", () => {
    const list = receiveChange(startLoad({ items: [a], loading: null }, 1), update({ ...a, status: "done" }));

    expect(list.items[0].status).toBe("done");
  });

  it("ignores a load that a newer one replaced", () => {
    // A reconnect starts load 2 while load 1 is still running.
    let list = startLoad(startLoad(empty, 1), 2);
    list = finishLoad(list, 1, [a]);
    expect(list.loading).not.toBeNull();
    expect(list.items).toEqual([]);

    list = finishLoad(list, 2, [b, a]);
    expect(list.items.map((i) => i.id)).toEqual(["b", "a"]);
    expect(list.loading).toBeNull();
  });

  it("refreshes the whole list when a reload finishes after a reconnect", () => {
    // Before the drop the list had "a"; meanwhile "a" was deleted and "b" added.
    const reloaded = finishLoad(startLoad({ items: [a], loading: null }, 2), 2, [b]);

    expect(reloaded.items.map((i) => i.id)).toEqual(["b"]);
  });

  it("applies changes directly when no load is running", () => {
    const list = receiveChange({ items: [a], loading: null }, update({ ...a, title: "Ready" }));

    expect(list.items[0].title).toBe("Ready");
    expect(list.loading).toBeNull();
  });
});
