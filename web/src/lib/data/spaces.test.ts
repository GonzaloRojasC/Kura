import { describe, expect, it } from "vitest";

import { childrenOf, flattenTree, isInside, pathOf, withChildrenUp } from "./spaces";
import type { Space } from "./types";

const s = (id: string, parent_id: string | null = null, name = id): Space => ({
  id,
  name,
  parent_id,
  rev: 1,
  created_at: "2026-12-11T10:00:00Z",
  updated_at: "2026-12-11T10:00:00Z",
});

const tree = [s("a"), s("b", "a"), s("c", "b"), s("d"), s("x", "gone")];

describe("space tree", () => {
  it("lists the children of a space, and the top level for null", () => {
    expect(childrenOf(tree, null).map((x) => x.id)).toEqual(["a", "d", "x"]);
    expect(childrenOf(tree, "a").map((x) => x.id)).toEqual(["b"]);
  });

  it("knows when a space is inside another, at any depth", () => {
    expect(isInside(tree, "c", "a")).toBe(true);
    expect(isInside(tree, "a", "a")).toBe(true);
    expect(isInside(tree, "a", "c")).toBe(false);
    expect(isInside(tree, "d", "a")).toBe(false);
  });

  it("gives the path from the top to a space", () => {
    expect(pathOf(tree, "c").map((x) => x.id)).toEqual(["a", "b", "c"]);
    expect(pathOf(tree, "x").map((x) => x.id)).toEqual(["x"]);
  });

  it("moves the children of a deleted space up one level", () => {
    const moved = withChildrenUp(tree, "b", "2026-12-12T00:00:00Z");

    expect(moved).toEqual([{ ...s("c", "a"), updated_at: "2026-12-12T00:00:00Z" }]);
  });

  it("lists the whole tree depth first, with each space's depth", () => {
    expect(flattenTree(tree).map(([x, depth]) => `${x.id}${depth}`)).toEqual(["a0", "b1", "c2", "d0", "x0"]);
  });

  it("shows spaces caught in a cycle at the top level instead of hiding them", () => {
    const looped = [s("a", "b"), s("b", "a"), s("c", "a")];

    expect(childrenOf(looped, null).map((x) => x.id)).toEqual(["a", "b"]);
    expect(flattenTree(looped).map(([x]) => x.id)).toEqual(["a", "c", "b"]);
  });
});
