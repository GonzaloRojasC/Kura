/**
 * The Android data layer: a local copy of the library that works offline and
 * syncs with the PC, like Anki. The PC is the authority; the phone queues its
 * captures, retries and deletions and pushes them on sync, then pulls what is
 * newer than the last revision it saw.
 */

import { KuraError } from "./errors";
import { pcRequest, type FetchLike } from "./http-backend";
import type { LocalStore, QueueEntry, StoreCommit } from "./local-store";
import { normalizeAddress, type PcSettings } from "./pc-settings";
import type {
  CaptureResult,
  Health,
  Item,
  ItemDetail,
  KuraBackend,
  ListOptions,
  SyncResult,
  Tombstone,
} from "./types";

const DEFAULT_LIMIT = 100;
const CAPTURED_FROM = "android";
const META = { address: "pc_address", token: "pc_token", rev: "last_rev", synced: "last_synced_at" } as const;

export interface LocalBackendOptions {
  store: LocalStore;
  fetch?: FetchLike;
  now?: () => Date;
  newId?: () => string;
}

interface PushResponse {
  rev: number;
  results: {
    captures: { id: string; item_id: string; duplicate: boolean }[];
    retries: { id: string; ok: boolean }[];
    deletes: { id: string; ok: boolean }[];
  };
}

/** Lowercase and strip accents, so "canción" matches "cancion". */
export function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{M}+/gu, "").toLowerCase();
}

export class LocalBackend implements KuraBackend {
  private readonly store: LocalStore;
  private readonly fetchImpl: FetchLike;
  private readonly now: () => Date;
  private readonly newId: () => string;
  private readonly listeners = new Set<{ onChange: (c: SyncResult) => void; onError?: (e: unknown) => void }>();
  private syncing: Promise<SyncResult> | null = null;

  constructor(options: LocalBackendOptions) {
    this.store = options.store;
    this.fetchImpl = options.fetch ?? ((url, init) => fetch(url, init));
    this.now = options.now ?? (() => new Date());
    this.newId = options.newId ?? (() => crypto.randomUUID());
  }

  // --- settings ---------------------------------------------------------

  async getSettings(): Promise<PcSettings | null> {
    const [address, token] = await Promise.all([this.store.getMeta(META.address), this.store.getMeta(META.token)]);
    return address && token ? { address, token } : null;
  }

  async saveSettings(input: { address: string; token: string }): Promise<void> {
    const address = normalizeAddress(input.address);
    const token = input.token.trim();
    if (!address || !token) throw new KuraError("not_configured", "A PC address and a device token are both required.");
    await this.store.commit({ meta: { [META.address]: address, [META.token]: token } });
  }

  /** Checks the PC answers with these values, without saving them. */
  async testConnection(input: { address: string; token: string }): Promise<Health> {
    const address = normalizeAddress(input.address);
    if (!address) throw new KuraError("not_configured", "Enter the PC address first.");
    return pcRequest<Health>(this.fetchImpl, { baseUrl: address, token: input.token.trim() }, "GET", "/api/health");
  }

  async lastSyncedAt(): Promise<Date | null> {
    const value = await this.store.getMeta(META.synced);
    return value ? new Date(value) : null;
  }

  /** Changes made on the phone that the PC has not acknowledged yet. */
  async pendingCount(): Promise<number> {
    return (await this.store.listQueue()).length;
  }

  // --- KuraBackend ------------------------------------------------------

  health(): Promise<Health> {
    return this.pc<Health>("GET", "/api/health");
  }

  async listItems(options: ListOptions = {}): Promise<Item[]> {
    const terms = fold(options.q ?? "")
      .split(/\s+/)
      .filter(Boolean);
    const items = (await this.store.listItems()).sort(newestFirst);
    const matching = terms.length
      ? items.filter((entry) => {
          const haystack = fold(
            [entry.title, entry.summary, entry.url, entry.canonical_url, ...entry.tags].filter(Boolean).join(" "),
          );
          return terms.every((term) => haystack.includes(term));
        })
      : items;
    return matching.slice(0, options.limit ?? DEFAULT_LIMIT);
  }

  async getItem(id: string): Promise<ItemDetail> {
    const local = await this.store.getItem(id);
    if (!local) throw new KuraError("not_found", "not_found", 404);
    try {
      const remote = await this.pc<ItemDetail>("GET", `/api/items/${encodeURIComponent(id)}`);
      return { item: local, content_md: remote.content_md };
    } catch {
      // Offline, unconfigured or not on the PC yet: the full text stays on the PC.
      return { item: local, content_md: null };
    }
  }

  async capture(url: string): Promise<CaptureResult> {
    const link = url.trim();
    if (!isWebUrl(link)) throw new KuraError("invalid_url", "invalid_url");
    const existing = (await this.store.listItems()).find((entry) => entry.url === link);
    if (existing) return { item: existing, duplicate: true };

    const stamp = this.now().toISOString();
    const id = this.newId();
    const created: Item = {
      id,
      url: link,
      canonical_url: link,
      source: "link",
      status: "pending",
      last_error: null,
      captured_from: CAPTURED_FROM,
      title: null,
      author: null,
      published_at: null,
      thumbnail_url: null,
      summary: null,
      key_points: [],
      tags: [],
      content_type: null,
      language: null,
      metadata: {},
      created_at: stamp,
      updated_at: stamp,
      processed_at: null,
      rev: 0,
    };
    await this.store.commit({
      put: [created],
      enqueue: [{ kind: "capture", id, url: link, captured_from: CAPTURED_FROM, captured_at: stamp }],
    });
    this.announce({ rev: 0, items: [created], deleted: [] });
    return { item: created, duplicate: false };
  }

  async retry(id: string): Promise<Item> {
    const current = await this.store.getItem(id);
    if (!current) throw new KuraError("not_found", "not_found", 404);
    if (current.status !== "failed") throw new KuraError("not_failed", "not_failed", 409);
    const next: Item = { ...current, status: "pending", last_error: null, updated_at: this.now().toISOString() };
    await this.store.commit({ put: [next], enqueue: [{ kind: "retry", id }] });
    this.announce({ rev: next.rev, items: [next], deleted: [] });
    return next;
  }

  async remove(id: string): Promise<void> {
    if (!(await this.store.getItem(id))) throw new KuraError("not_found", "not_found", 404);
    await this.store.commit({ remove: [id], enqueue: [{ kind: "delete", id }] });
    this.announce({ rev: 0, items: [], deleted: [{ id, rev: Number.MAX_SAFE_INTEGER }] });
  }

  /** One sync at a time: a second call shares the first one's result. */
  sync(): Promise<SyncResult> {
    this.syncing ??= this.runSync().then(
      (result) => {
        this.syncing = null;
        for (const listener of this.listeners) listener.onChange(result);
        return result;
      },
      (error: unknown) => {
        this.syncing = null;
        for (const listener of this.listeners) listener.onError?.(error);
        throw error;
      },
    );
    return this.syncing;
  }

  subscribe(onChange: (changes: SyncResult) => void, onError?: (error: unknown) => void): () => void {
    const listener = { onChange, onError };
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  /** Tells subscribers about a change made on the phone (a share, say), so the list shows it. */
  private announce(changes: SyncResult): void {
    for (const listener of this.listeners) listener.onChange(changes);
  }

  // --- sync -------------------------------------------------------------

  private async runSync(): Promise<SyncResult> {
    await this.requireSettings();
    const replaced = await this.push();
    const since = Number((await this.store.getMeta(META.rev)) ?? 0);
    const pulled = await this.pc<SyncResult>("GET", `/api/sync?since=${since}`);

    const local = new Map((await this.store.listItems()).map((entry) => [entry.id, entry]));
    const fresh = pulled.items.filter((incoming) => {
      const existing = local.get(incoming.id);
      return !existing || existing.rev <= incoming.rev;
    });
    await this.store.commit({
      put: fresh,
      remove: pulled.deleted.map((tombstone) => tombstone.id),
      meta: { [META.rev]: String(Math.max(since, pulled.rev)), [META.synced]: this.now().toISOString() },
    });
    return {
      rev: pulled.rev,
      items: fresh,
      deleted: [...replaced, ...pulled.deleted],
    };
  }

  /** Sends the queue; returns local placeholders the PC's own copy replaces. */
  private async push(): Promise<Tombstone[]> {
    const queue = await this.store.listQueue();
    if (queue.length === 0) return [];
    const body = {
      captures: queue.filter(isCapture).map(({ id, url, captured_from, captured_at }) => ({ id, url, captured_from, captured_at })),
      retries: queue.filter((e) => e.kind === "retry").map((e) => e.id),
      deletes: queue.filter((e) => e.kind === "delete").map((e) => e.id),
    };
    const response = await this.pc<PushResponse>("POST", "/api/sync", body);

    const acked = {
      capture: new Map(response.results.captures.map((r) => [r.id, r])),
      retry: new Set(response.results.retries.map((r) => r.id)),
      delete: new Set(response.results.deletes.map((r) => r.id)),
    };
    const dequeue: number[] = [];
    const replaced: Tombstone[] = [];
    for (const entry of queue) {
      const done =
        entry.kind === "capture" ? acked.capture.get(entry.id) : acked[entry.kind].has(entry.id) ? true : undefined;
      if (!done) continue;
      dequeue.push(entry.seq);
      // The PC already had this link under another id: drop the phone's placeholder.
      if (entry.kind === "capture" && done !== true && done.item_id !== entry.id) {
        replaced.push({ id: entry.id, rev: Number.MAX_SAFE_INTEGER });
      }
    }
    const change: StoreCommit = { dequeue, remove: replaced.map((t) => t.id) };
    await this.store.commit(change);
    return replaced;
  }

  private async requireSettings(): Promise<PcSettings> {
    const settings = await this.getSettings();
    if (!settings) throw new KuraError("not_configured", "Set your PC address and device token in Settings first.");
    return settings;
  }

  private async pc<T>(method: string, path: string, body?: unknown): Promise<T> {
    const settings = await this.requireSettings();
    return pcRequest<T>(this.fetchImpl, { baseUrl: settings.address, token: settings.token }, method, path, body);
  }
}

function isCapture(entry: QueueEntry): entry is Extract<QueueEntry, { kind: "capture" }> {
  return entry.kind === "capture";
}

function isWebUrl(text: string): boolean {
  try {
    const url = new URL(text);
    return (url.protocol === "http:" || url.protocol === "https:") && Boolean(url.hostname);
  } catch {
    return false;
  }
}

function newestFirst(a: Item, b: Item): number {
  return Date.parse(b.created_at) - Date.parse(a.created_at);
}
