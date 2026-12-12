import { describe, expect, it } from "vitest";

import { applyItemChange, applyItemChangeToResults, type LibraryItem } from "./items";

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

const older = item("a", "2026-12-12T10:00:00Z");
const newer = item("b", "2026-12-12T11:00:00Z");

describe("applyItemChange", () => {
  it("adds a new item in date order, newest first", () => {
    const middle = item("c", "2026-12-12T10:30:00Z");

    const result = applyItemChange([newer, older], { eventType: "INSERT", new: middle, old: {} });

    expect(result.map((i) => i.id)).toEqual(["b", "c", "a"]);
  });

  it("replaces an item that changed and keeps only list columns", () => {
    const updated = { ...older, status: "done", title: "Ready", content_md: "long text", fts: "x" };

    const result = applyItemChange([newer, older], { eventType: "UPDATE", new: updated, old: { id: "a" } });

    expect(result[1]).toEqual({ ...older, status: "done", title: "Ready" });
    expect(result[1]).not.toHaveProperty("content_md");
  });

  it("adds an updated item it had not seen yet", () => {
    const result = applyItemChange([older], { eventType: "UPDATE", new: newer, old: { id: "b" } });

    expect(result.map((i) => i.id)).toEqual(["b", "a"]);
  });

  it("does not duplicate an item inserted twice", () => {
    const result = applyItemChange([older], { eventType: "INSERT", new: older, old: {} });

    expect(result).toHaveLength(1);
  });

  it("removes a deleted item", () => {
    const result = applyItemChange([newer, older], { eventType: "DELETE", new: {}, old: { id: "b" } });

    expect(result).toEqual([older]);
  });

  it("keeps columns a Realtime update left out because they did not change", () => {
    const tagged = { ...older, tags: ["cocina"], key_points: ["Uno."] };
    const partial = { ...tagged, status: "done" } as Record<string, unknown>;
    delete partial.tags;
    delete partial.key_points;

    const result = applyItemChange([tagged], { eventType: "UPDATE", new: partial, old: { id: "a" } });

    expect(result[0]).toEqual({ ...tagged, status: "done" });
  });

  it("gives a new item empty tags and key points when the change has none", () => {
    const bare = { ...older } as Record<string, unknown>;
    delete bare.tags;
    delete bare.key_points;

    const [added] = applyItemChange([], { eventType: "INSERT", new: bare, old: {} });

    expect(added.tags).toEqual([]);
    expect(added.key_points).toEqual([]);
  });
});

describe("applyItemChangeToResults", () => {
  const failed = item("f", "2026-12-12T09:00:00Z", { status: "failed", last_error: "Timeout" });

  it("updates a search result in place, keeping the ranking order", () => {
    const retried = { ...failed, status: "pending", last_error: null };

    const result = applyItemChangeToResults([newer, failed, older], {
      eventType: "UPDATE",
      new: retried,
      old: { id: "f" },
    });

    expect(result.map((i) => i.id)).toEqual(["b", "f", "a"]);
    expect(result[1]).toMatchObject({ status: "pending", last_error: null });
  });

  it("leaves results alone for items that are not in them", () => {
    const results = [failed];

    expect(applyItemChangeToResults(results, { eventType: "INSERT", new: newer, old: {} })).toBe(results);
  });

  it("drops a deleted item from the results", () => {
    expect(applyItemChangeToResults([failed, older], { eventType: "DELETE", new: {}, old: { id: "f" } })).toEqual([older]);
  });
});
