/**
 * The library list across loads and live changes.
 *
 * A load reads a snapshot of the table while Realtime keeps sending changes.
 * Changes that arrive during the load are shown at once and also kept, then
 * replayed on top of the snapshot, so a snapshot read just before a change
 * cannot erase it. Changes arrive in commit order, so replaying them in order
 * leaves each item as it is now.
 */

import { applyItemChange, type ItemChange, type LibraryItem } from "./items";

export interface LiveList {
  items: LibraryItem[];
  /** The load in progress, with the changes received since it started. */
  loading: { id: number; changes: ItemChange[] } | null;
}

/** Starts load `id`; a later start replaces it, so its result is ignored. */
export function startLoad(list: LiveList, id: number): LiveList {
  return { items: list.items, loading: { id, changes: [] } };
}

/** Applies a Realtime change, and keeps it for the load in progress. */
export function receiveChange(list: LiveList, change: ItemChange): LiveList {
  const items = applyItemChange(list.items, change);
  if (!list.loading) return { items, loading: null };
  return { items, loading: { ...list.loading, changes: [...list.loading.changes, change] } };
}

/** Replaces the list with load `id`'s snapshot plus the changes received during it. */
export function finishLoad(list: LiveList, id: number, snapshot: LibraryItem[]): LiveList {
  if (list.loading?.id !== id) return list;
  return { items: list.loading.changes.reduce(applyItemChange, snapshot), loading: null };
}
