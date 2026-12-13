/**
 * The library list across loads and sync changes.
 *
 * A load reads a snapshot while changes keep arriving from sync. Changes that
 * arrive during the load are shown at once and also kept, then replayed on top
 * of the snapshot, so a snapshot read just before a change cannot erase it.
 * Changes arrive in revision order, so replaying them in order leaves each item
 * as it is now.
 */

import type { Item, SyncChanges } from "./types";

/** Applies one change set to the list, keeping it newest first. */
export function applyChanges(items: Item[], changes: SyncChanges): Item[] {
  const byId = new Map(items.map((item) => [item.id, item]));
  for (const incoming of changes.items) {
    const existing = byId.get(incoming.id);
    // A late, older copy must not undo a newer one already shown.
    if (existing && existing.rev > incoming.rev) continue;
    byId.set(incoming.id, incoming);
  }
  for (const tombstone of changes.deleted) byId.delete(tombstone.id);
  return [...byId.values()].sort(newestFirst);
}

/**
 * Applies a change set to search results: items already shown are updated in
 * place (keeping the ranking) or removed; others are not added, since only the
 * search decides what matches.
 */
export function applyChangesToResults(results: Item[], changes: SyncChanges): Item[] {
  const removed = new Set(changes.deleted.map((tombstone) => tombstone.id));
  const updated = new Map(changes.items.map((item) => [item.id, item]));
  return results
    .filter((item) => !removed.has(item.id))
    .map((item) => {
      const next = updated.get(item.id);
      return next && next.rev >= item.rev ? next : item;
    });
}

export interface LiveList {
  items: Item[];
  /** The load in progress, with the change sets received since it started. */
  loading: { id: number; changes: SyncChanges[] } | null;
}

/** Starts load `id`; a later start replaces it, so its result is ignored. */
export function startLoad(list: LiveList, id: number): LiveList {
  return { items: list.items, loading: { id, changes: [] } };
}

/** Applies a change set, and keeps it for the load in progress. */
export function receiveChanges(list: LiveList, changes: SyncChanges): LiveList {
  const items = applyChanges(list.items, changes);
  if (!list.loading) return { items, loading: null };
  return { items, loading: { ...list.loading, changes: [...list.loading.changes, changes] } };
}

/** Replaces the list with load `id`'s snapshot plus the changes received during it. */
export function finishLoad(list: LiveList, id: number, snapshot: Item[]): LiveList {
  if (list.loading?.id !== id) return list;
  return { items: list.loading.changes.reduce(applyChanges, snapshot), loading: null };
}

function newestFirst(a: Item, b: Item): number {
  // Compare instants: timestamps may be formatted with different offsets.
  return Date.parse(b.created_at) - Date.parse(a.created_at);
}
