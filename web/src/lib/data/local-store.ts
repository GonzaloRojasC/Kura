/**
 * The phone's storage, kept behind a small interface so the sync logic can be
 * tested with an in-memory fake. The real implementation is SQLite
 * (`sqlite-store.ts`).
 */

import type { Item, Space } from "./types";

/** A change made on the phone that the PC has not acknowledged yet. */
export type QueueEntry =
  | { seq: number; kind: "capture"; id: string; url: string; captured_from: string; captured_at: string }
  | { seq: number; kind: "retry"; id: string }
  | { seq: number; kind: "delete"; id: string }
  | { seq: number; kind: "space_create"; id: string; name: string }
  /** Left in queues from when spaces could nest; dropped on the next push. */
  | { seq: number; kind: "space_move"; id: string; parent_id: string | null }
  | { seq: number; kind: "space_rename"; id: string; name: string }
  | { seq: number; kind: "space_delete"; id: string }
  | { seq: number; kind: "membership"; item_id: string; space_id: string; op: "add" | "remove" };

export type NewQueueEntry = QueueEntry extends infer E ? (E extends QueueEntry ? Omit<E, "seq"> : never) : never;

/** Everything one step changes, applied all together or not at all. */
export interface StoreCommit {
  put?: Item[];
  remove?: string[];
  putSpaces?: Space[];
  /** Space ids to drop; the items' `space_ids` are the caller's to update. */
  removeSpaces?: string[];
  enqueue?: NewQueueEntry[];
  /** Queue entries (by `seq`) the PC acknowledged. */
  dequeue?: number[];
  meta?: Record<string, string>;
  /** Full text per item id; null drops it. Removing an item drops it too. */
  content?: Record<string, string | null>;
  /** Thumbnail copies per item id; null drops one. Removing an item drops it too. */
  thumbs?: Record<string, StoredThumb | null>;
}

/** A thumbnail the PC kept, as a data URL, with the version it had there. */
export interface StoredThumb {
  version: string;
  data: string;
}

export interface LocalStore {
  getMeta(key: string): Promise<string | null>;
  listItems(): Promise<Item[]>;
  getItem(id: string): Promise<Item | null>;
  listSpaces(): Promise<Space[]>;
  /** Queued changes, oldest first. */
  listQueue(): Promise<QueueEntry[]>;
  getContent(id: string): Promise<string | null>;
  listThumbs(): Promise<({ id: string } & StoredThumb)[]>;
  commit(change: StoreCommit): Promise<void>;
}
