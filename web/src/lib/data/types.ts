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
  /** The spaces it is in, in the order they were added; none means Inbox. */
  space_ids: string[];
  content_type: string | null;
  language: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  processed_at: string | null;
  rev: number;
}

/** A group of links the owner makes by hand. */
export interface Space {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  rev: number;
  /** The space it sits inside; null or missing at the top level. */
  parent_id?: string | null;
}

export interface SpaceList {
  /** Ordered by name. */
  spaces: (Space & { item_count: number })[];
  inbox_count: number;
  all_count: number;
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
  /** Links the PC still has to process; missing from older PCs. */
  queue?: { waiting: number; paused_until: string | null };
}

/** A one-time pairing code; `qr` is the text the desktop encodes in the QR. */
export interface PairingCode {
  code: string;
  expires_at: string;
  qr: string;
}

/** The library agent's answer: what it found, which links it used, what it cost. */
export interface AskAnswer {
  answer: string;
  sources: { id: string; title: string | null; url: string }[];
  full_text: string[];
  provider: string | null;
  tokens: { input: number; output: number };
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

/** What the chat changed in the library, for the person to see. */
export type ChatAction =
  | { type: "space_created"; space: string; parent?: string }
  | { type: "space_moved"; space: string; to: string | null }
  | { type: "space_renamed"; space: string; from: string }
  | { type: "links_added"; space: string; count: number }
  | { type: "links_removed"; space: string; count: number };

export interface ChatSource {
  id: string;
  title: string;
  url: string;
  source: string;
}

export interface ChatReply {
  reply: string;
  actions: ChatAction[];
  provider: string | null;
  tokens: { input: number | null; output: number | null };
  /** The run failed after some tools had already changed the library. */
  incomplete: boolean;
  /** The links the answer relied on. Missing from older PCs. */
  sources?: ChatSource[];
  /** The saved chat this turn went into; null when none was given. */
  chat_id?: string | null;
}

/** A chat kept on the PC, as the history lists it. */
export interface ChatSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  messages: number;
}

export interface ChatHistory {
  chat: Omit<ChatSummary, "messages">;
  messages: (ChatMessage & { actions: ChatAction[]; sources: ChatSource[]; created_at: string })[];
}

/** A possible duplicate tag the PC found; the owner decides. */
export interface TagSuggestion {
  tag: string;
  candidate: string;
  score: number;
  tag_count: number;
  candidate_count: number;
}

export type TokenUsage = Record<string, { calls: number; input_tokens: number; output_tokens: number }>;

/** What importing a vault file merged into the library. */
export interface VaultImport {
  items_added: number;
  items_kept: number;
  spaces_added: number;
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
  /** Spaces created or renamed. */
  spaces?: Space[];
  /** Ids of deleted spaces. */
  deleted_spaces?: string[];
}

export interface SyncResult extends SyncChanges {
  /** The newest revision these changes bring the client up to. */
  rev: number;
}

export interface ListOptions {
  q?: string;
  limit?: number;
  /** `"inbox"` or a space id; every item when absent. */
  space?: string;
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
  listSpaces(): Promise<SpaceList>;
  /** A new space, inside `parentId` when given. */
  createSpace(name: string, parentId?: string | null): Promise<Space>;
  renameSpace(id: string, name: string): Promise<Space>;
  /** Puts the space inside `parentId`, or at the top level with null. */
  moveSpace(id: string, parentId: string | null): Promise<Space>;
  /** Removes the space only: its items stay, in the Inbox if they have no other. */
  deleteSpace(id: string): Promise<void>;
  /** Replaces the item's spaces. */
  setItemSpaces(itemId: string, spaceIds: string[]): Promise<Item>;
  /** Brings the local view up to date with the PC and returns what changed. */
  sync(): Promise<SyncResult>;
  /** Calls `onChange` with every change set (and `onError` on a failed attempt). Returns an unsubscribe. */
  subscribe(onChange: (changes: SyncResult) => void, onError?: (error: unknown) => void): () => void;
  /** The image to show for an item: the copy the PC kept when there is one, else the link's own. */
  thumbSrc(item: Item): string | null;
}
