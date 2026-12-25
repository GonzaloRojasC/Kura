/** Shared shapes of the Kura data layer (they mirror the PC API contract). */

export type ItemStatus = "pending" | "processing" | "done" | "failed";

export interface Item {
  id: string;
  url: string;
  canonical_url: string;
  source: string;
  status: ItemStatus;
  last_error: string | null;
  captured_from: string | null;
  title: string | null;
  author: string | null;
  published_at: string | null;
  thumbnail_url: string | null;
  summary: string | null;
  key_points: string[];
  tags: string[];
  content_type: string | null;
  language: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
  rev: number;
}

export interface Tombstone {
  id: string;
  rev: number;
}

export interface Health {
  version: string;
  worker: {
    id: string | null;
    last_seen_at: string | null;
    current_item_id: string | null;
  } | null;
}

/** A one-time pairing code; `qr` is the text the desktop encodes in the QR. */
export interface PairingCode {
  code: string;
  expires_at: string;
  qr: string;
}

export interface PairedDevice {
  id: string;
  name: string;
  created_at: string;
  last_seen_at: string | null;
}

/** What changed since a revision: items to insert or replace, and removed ids. */
export interface SyncChanges {
  items: Item[];
  deleted: Tombstone[];
}

export interface SyncResult extends SyncChanges {
  /** The newest revision these changes bring the client up to. */
  rev: number;
}

export interface ListOptions {
  q?: string;
  limit?: number;
}

export interface CaptureResult {
  item: Item;
  duplicate: boolean;
}

export interface ItemDetail {
  item: Item;
  content_md: string | null;
}

/**
 * Where the UI gets its data. The desktop talks HTTP to the PC; a future
 * Android implementation keeps a local copy and syncs with the PC.
 */
export interface KuraBackend {
  health(): Promise<Health>;
  listItems(options?: ListOptions): Promise<Item[]>;
  getItem(id: string): Promise<ItemDetail>;
  capture(url: string): Promise<CaptureResult>;
  retry(id: string): Promise<Item>;
  remove(id: string): Promise<void>;
  /** Brings the local view up to date with the PC and returns what changed. */
  sync(): Promise<SyncResult>;
  /** Calls `onChange` with every change set (and `onError` on a failed attempt). Returns an unsubscribe. */
  subscribe(onChange: (changes: SyncResult) => void, onError?: (error: unknown) => void): () => void;
}
