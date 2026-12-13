import { describe, expect, it } from "vitest";

import { item } from "./fixtures";
import { applyChanges, applyChangesToResults, finishLoad, receiveChanges, startLoad, type LiveList } from "./merge";
import type { SyncChanges } from "./types";

const a = item("a", "2026-12-12T10:00:00Z");
const b = item("b", "2026-12-12T11:00:00Z");
const none: SyncChanges = { items: [], deleted: [] };
const changes = (partial: Partial<SyncChanges>): SyncChanges => ({ ...none, ...partial });

describe("applyChanges", () => {
  it("inserts new items newest first", () => {
    const c = item("c", "2026-12-12T10:30:00Z");

    expect(applyChanges([b, a], changes({ items: [c] })).map((i) => i.id)).toEqual(["b", "c", "a"]);
  });

  it("replaces an item that changed", () => {
    const result = applyChanges([b, a], changes({ items: [{ ...a, status: "done", title: "Ready", rev: 4 }] }));

    expect(result.map((i) => [i.id, i.status, i.title])).toEqual([
      ["b", "pending", null],
      ["a", "done", "Ready"],
    ]);
  });

  it("removes tombstoned items", () => {
    expect(applyChanges([b, a], changes({ deleted: [{ id: "b", rev: 9 }] })).map((i) => i.id)).toEqual(["a"]);
  });

  it("ignores a stale version of an item it already has at a newer revision", () => {
    const current = { ...a, status: "done" as const, rev: 5 };

    const result = applyChanges([current], changes({ items: [{ ...a, status: "pending", rev: 3 }] }));

    expect(result[0].status).toBe("done");
  });

  it("orders by created_at instant, not by text", () => {
    const early = item("e", "2026-12-12T09:00:00+00:00");
    const late = item("l", "2026-12-12T08:00:00-05:00");

    expect(applyChanges([], changes({ items: [early, late] })).map((i) => i.id)).toEqual(["l", "e"]);
  });

  it("returns a new list and leaves the input untouched", () => {
    const list = [b, a];
    applyChanges(list, changes({ deleted: [{ id: "a", rev: 2 }] }));
    expect(list).toHaveLength(2);
  });
});

describe("applyChangesToResults", () => {
  it("updates shown results in place, keeping their ranking", () => {
    const results = [a, b];

    const result = applyChangesToResults(results, changes({ items: [{ ...b, title: "New", rev: 2 }] }));

    expect(result.map((i) => [i.id, i.title])).toEqual([
      ["a", null],
      ["b", "New"],
    ]);
  });

  it("does not add items the search did not return", () => {
    expect(applyChangesToResults([a], changes({ items: [b] })).map((i) => i.id)).toEqual(["a"]);
  });

  it("removes deleted results", () => {
    expect(applyChangesToResults([a, b], changes({ deleted: [{ id: "a", rev: 3 }] })).map((i) => i.id)).toEqual(["b"]);
  });
});

const empty: LiveList = { items: [], loading: null };

describe("live list", () => {
  it("keeps a change that arrives while the list is loading", () => {
    const list = receiveChanges(startLoad(empty, 1), changes({ items: [{ ...a, status: "done", rev: 2 }] }));

    // The load started before the change, so its snapshot still says pending.
    const loaded = finishLoad(list, 1, [b, a]);

    expect(loaded.items.map((i) => [i.id, i.status])).toEqual([
      ["b", "pending"],
      ["a", "done"],
    ]);
    expect(loaded.loading).toBeNull();
  });

  it("keeps a deletion that arrives while the list is loading", () => {
    const list = receiveChanges(startLoad(empty, 1), changes({ deleted: [{ id: "a", rev: 3 }] }));

    expect(finishLoad(list, 1, [b, a]).items.map((i) => i.id)).toEqual(["b"]);
  });

  it("replays changes in the order they arrived", () => {
    let list = startLoad(empty, 1);
    list = receiveChanges(list, changes({ items: [{ ...a, status: "processing", rev: 2 }] }));
    list = receiveChanges(list, changes({ items: [{ ...a, status: "done", rev: 3 }] }));

    expect(finishLoad(list, 1, [a]).items[0].status).toBe("done");
  });

  it("shows changes right away, before the load finishes", () => {
    const list = receiveChanges(
      startLoad({ items: [a], loading: null }, 1),
      changes({ items: [{ ...a, status: "done", rev: 2 }] }),
    );

    expect(list.items[0].status).toBe("done");
  });

  it("ignores a load that a newer one replaced", () => {
    let list = startLoad(startLoad(empty, 1), 2);
    list = finishLoad(list, 1, [a]);
    expect(list.loading).not.toBeNull();
    expect(list.items).toEqual([]);

    list = finishLoad(list, 2, [b, a]);
    expect(list.items.map((i) => i.id)).toEqual(["b", "a"]);
    expect(list.loading).toBeNull();
  });

  it("applies changes directly when no load is running", () => {
    const list = receiveChanges({ items: [a], loading: null }, changes({ items: [{ ...a, title: "Ready", rev: 2 }] }));

    expect(list.items[0].title).toBe("Ready");
    expect(list.loading).toBeNull();
  });
});
