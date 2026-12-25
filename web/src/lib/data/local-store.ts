/**
 * The phone's storage, kept behind a small interface so the sync logic can be
 * tested with an in-memory fake. The real implementation is SQLite
 * (`sqlite-store.ts`).
 */

import type { Item } from "./types";

/** A change made on the phone that the PC has not acknowledged yet. */
export type QueueEntry =
  | { seq: number; kind: "capture"; id: string; url: string; captured_from: string; captured_at: string }
  | { seq: number; kind: "retry"; id: string }
  | { seq: number; kind: "delete"; id: string };

export type NewQueueEntry = QueueEntry extends infer E ? (E extends QueueEntry ? Omit<E, "seq"> : never) : never;

/** Everything one step changes, applied all together or not at all. */
export interface StoreCommit {
  put?: Item[];
  remove?: string[];
  enqueue?: NewQueueEntry[];
  /** Queue entries (by `seq`) the PC acknowledged. */
  dequeue?: number[];
  meta?: Record<string, string>;
  /** Full text per item id; null drops it. Removing an item drops it too. */
  content?: Record<string, string | null>;
}

export interface LocalStore {
  getMeta(key: string): Promise<string | null>;
  listItems(): Promise<Item[]>;
  getItem(id: string): Promise<Item | null>;
  /** Queued changes, oldest first. */
  listQueue(): Promise<QueueEntry[]>;
  getContent(id: string): Promise<string | null>;
  commit(change: StoreCommit): Promise<void>;
}
