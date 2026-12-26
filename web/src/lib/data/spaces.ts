/** Rules shared by both backends for spaces. */

import { KuraError } from "./errors";
import type { Space } from "./types";

export const SPACE_NAME_MAX = 60;

/** The trimmed name; 1–60 characters (the PC counts code points too). */
export function spaceName(name: string): string {
  const trimmed = name.trim();
  const length = [...trimmed].length;
  if (length < 1 || length > SPACE_NAME_MAX) throw new KuraError("invalid_name", "invalid_name", 400);
  return trimmed;
}

/** Case-insensitive name order, as the PC lists them. */
export function byName(a: { name: string }, b: { name: string }): number {
  return a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
}

// Spaces form a tree through `parent_id`. A space whose parent is missing
// (deleted on another device and not synced yet) counts as top level.

/** Its parent, or null when the parent is missing or the space is part of a cycle (shown at the top). */
const parentOf = (spaces: readonly Space[], space: Space): string | null => {
  if (!space.parent_id || !spaces.some((other) => other.id === space.parent_id)) return null;
  return isInside(spaces, space.parent_id, space.id) ? null : space.parent_id;
};

/** The direct children of `parentId`, or the top level for null, in the given order. */
export function childrenOf<S extends Space>(spaces: readonly S[], parentId: string | null): S[] {
  return spaces.filter((space) => parentOf(spaces, space) === parentId);
}

/** Whether `id` is `ancestorId` or lies anywhere below it. */
export function isInside(spaces: readonly Space[], id: string, ancestorId: string): boolean {
  const byId = new Map(spaces.map((space) => [space.id, space]));
  const seen = new Set<string>();
  for (let current: string | null | undefined = id; current; current = byId.get(current)?.parent_id) {
    if (current === ancestorId) return true;
    if (seen.has(current)) return false; // a broken tree must not loop forever
    seen.add(current);
  }
  return false;
}

/** The spaces from the top level down to `id`, inclusive. */
export function pathOf(spaces: readonly Space[], id: string): Space[] {
  const byId = new Map(spaces.map((space) => [space.id, space]));
  const path: Space[] = [];
  for (let current = byId.get(id); current && !path.includes(current); current = current.parent_id ? byId.get(current.parent_id) : undefined) {
    path.unshift(current);
  }
  return path;
}

/** The children of a space about to be deleted, moved up to its parent. */
export function withChildrenUp(spaces: readonly Space[], deletedId: string, stamp: string): Space[] {
  const deleted = spaces.find((space) => space.id === deletedId);
  const parent = deleted ? parentOf(spaces, deleted) : null;
  return spaces.filter((space) => space.parent_id === deletedId).map((space) => ({ ...space, parent_id: parent, updated_at: stamp }));
}

/** Every space depth first, each with how deep it sits (0 at the top level). */
export function flattenTree<S extends Space>(spaces: readonly S[]): [S, number][] {
  const walk = (parentId: string | null, depth: number): [S, number][] =>
    childrenOf(spaces, parentId).flatMap((space) => [[space, depth] as [S, number], ...walk(space.id, depth + 1)]);
  return walk(null, 0);
}
