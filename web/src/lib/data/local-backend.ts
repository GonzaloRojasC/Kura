/**
 * The Android data layer: a local copy of the library that works offline and
 * syncs with the PC, like Anki. The PC is the authority; the phone queues its
 * captures, retries and deletions and pushes them on sync, then pulls what is
 * newer than the last revision it saw, full text included. The PC is found by
 * pairing (QR) and followed on the Wi-Fi when its address changes; an address
 * nobody typed must prove it is that PC before it gets the token.
 */

import { KuraError } from "./errors";
import { pcRequest, type FetchLike } from "./http-backend";
import { isPairedPc, isPairingPc } from "./identity";
import type { LocalStore, QueueEntry, StoreCommit } from "./local-store";
import { parsePairingQr } from "./pairing";
import { normalizeAddress, type PcSettings } from "./pc-settings";
import { PREVIEW_TIMEOUT_MS, type LinkPreview } from "./preview";
import { withTimeout } from "./timeout";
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
const REQUEST_TIMEOUT_MS = 60_000;
const PROBE_TIMEOUT_MS = 3_000;
const PAIR_TIMEOUT_MS = 5_000;
const DISCOVER_LIMIT_MS = 6_000;
/** Errors about the preview alone: the link itself can still be saved. */
const PREVIEW_ERRORS = new Set(["invalid_title", "invalid_author", "invalid_thumbnail_url"]);
const UNVERIFIED_PC = "That address could not prove it is your paired PC. Scan the QR on your PC again.";
const META = {
  address: "pc_address",
  token: "pc_token",
  rev: "last_rev",
  synced: "last_synced_at",
  pcId: "pc_id",
  pcName: "pc_name",
  pcPort: "pc_port",
  /** This phone's id on the PC, to ask it for a proof. */
  deviceId: "pc_device_id",
  /** "1" when the owner typed the saved address by hand. */
  typed: "pc_address_typed",
  /** Set once a pull has included full text. */
  content: "content_synced",
} as const;

export interface LocalBackendOptions {
  store: LocalStore;
  fetch?: FetchLike;
  now?: () => Date;
  newId?: () => string;
  /** Base URLs the PC with this id answers on right now. */
  discover?: (pcId: string) => Promise<string[]>;
  preview?: (url: string) => Promise<LinkPreview>;
}

interface PairResponse {
  device_id: string;
  token: string;
  pc_id: string;
  name: string;
}

/** What the Advanced form holds. */
export interface TypedSettings extends PcSettings {
  /** The owner edited the address field: only then does it count as typed by hand. */
  addressEdited?: boolean;
}

type PulledItem = Item & { content_md?: string | null };

interface PushResponse {
  rev: number;
  results: {
    captures: { id: string; item_id: string | null; duplicate: boolean; error?: string }[];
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
  private readonly discover?: LocalBackendOptions["discover"];
  private readonly preview?: LocalBackendOptions["preview"];
  /** Previews still being read; a push waits for them (they time out). */
  private readonly enriching = new Set<Promise<void>>();

  constructor(options: LocalBackendOptions) {
    this.store = options.store;
    this.fetchImpl = options.fetch ?? ((url, init) => fetch(url, init));
    this.now = options.now ?? (() => new Date());
    this.newId = options.newId ?? (() => crypto.randomUUID());
    this.discover = options.discover;
    this.preview = options.preview;
  }

  // --- settings ---------------------------------------------------------

  async getSettings(): Promise<PcSettings | null> {
    const [address, token] = await Promise.all([this.store.getMeta(META.address), this.store.getMeta(META.token)]);
    return address && token ? { address, token } : null;
  }

  async saveSettings(input: TypedSettings): Promise<void> {
    const address = normalizeAddress(input.address);
    const token = input.token.trim();
    if (!address || !token) throw new KuraError("not_configured", "A PC address and a device token are both required.");
    const meta: Record<string, string> = { [META.address]: address, [META.token]: token };
    const previous = await this.store.getMeta(META.token);
    // A prefilled address may be stale by now: it is not trusted just for being saved.
    if (input.addressEdited) meta[META.typed] = "1";
    else if (address !== (await this.store.getMeta(META.address))) meta[META.typed] = "";
    // Another token means possibly another PC: drop the pairing and pull from the start.
    if (previous && token !== previous) {
      Object.assign(meta, {
        [META.pcId]: "",
        [META.pcName]: "",
        [META.pcPort]: "",
        [META.deviceId]: "",
        [META.rev]: "0",
      });
    }
    await this.store.commit({ meta });
  }

  async getPairedPc(): Promise<{ id: string; name: string } | null> {
    const [id, name] = await Promise.all([this.store.getMeta(META.pcId), this.store.getMeta(META.pcName)]);
    return id ? { id, name: name ?? "" } : null;
  }

  /**
   * Exchanges the QR's one-time code for this device's own token, trying each
   * address in turn. An address gets the code only after proving it is the PC.
   */
  async pairWithQr(text: string, deviceName: string): Promise<{ id: string; name: string }> {
    const qr = parsePairingQr(text);
    // Why addresses were passed over; unproven replies never stop the search.
    let blocked: unknown;
    let expired: unknown;
    let unproven = false;
    for (const host of qr.addrs) {
      const address = `http://${host}:${qr.port}`;
      let reply: PairResponse;
      try {
        if (!(await isPairingPc(this.limited(PAIR_TIMEOUT_MS), address, qr))) {
          unproven = true;
          continue;
        }
      } catch (error) {
        if (error instanceof KuraError && error.code === "too_many_attempts") blocked = error;
        if (error instanceof KuraError && error.code === "not_found" && error.message === "no_pairing") expired = error;
        continue;
      }
      try {
        reply = await pcRequest<PairResponse>(
          this.limited(PAIR_TIMEOUT_MS),
          { baseUrl: address },
          "POST",
          "/api/pair",
          { code: qr.code, device_name: deviceName },
        );
      } catch (error) {
        // The PC itself answered: another address would not change its mind.
        if (error instanceof KuraError && (error.code === "invalid_code" || error.code === "too_many_attempts")) throw error;
        continue;
      }
      if (reply?.pc_id !== qr.pc || !reply.token) continue;
      const name = reply.name || qr.name;
      const meta: Record<string, string> = {
        [META.address]: address,
        [META.token]: reply.token,
        [META.pcId]: qr.pc,
        [META.pcName]: name,
        [META.pcPort]: String(qr.port),
        [META.deviceId]: reply.device_id ?? "",
        [META.typed]: "",
      };
      // Revisions belong to one PC.
      if ((await this.store.getMeta(META.pcId)) !== qr.pc) meta[META.rev] = "0";
      await this.store.commit({ meta });
      return { id: qr.pc, name };
    }
    if (blocked) throw blocked;
    if (expired) throw new KuraError("invalid_code", "no_pairing", 404);
    throw new KuraError(
      "pairing_failed",
      unproven
        ? "Could not verify the PC. Generate a new QR on the PC and try again."
        : "Could not reach the PC. Make sure both are on the same Wi-Fi and try again.",
    );
  }

  /** Checks the PC answers with these values, without saving them. */
  async testConnection(input: TypedSettings): Promise<Health> {
    const address = normalizeAddress(input.address);
    if (!address) throw new KuraError("not_configured", "Enter the PC address first.");
    const token = input.token.trim();
    // The paired token goes to an address the owner did not type only after a proof.
    if (!input.addressEdited && token === (await this.store.getMeta(META.token))) {
      await this.requireProof(address, token);
    }
    return pcRequest<Health>(this.fetchImpl, { baseUrl: address, token }, "GET", "/api/health");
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
    const stored = await this.store.getContent(id);
    if (stored !== null) return { item: local, content_md: stored };
    try {
      const remote = await this.pc<ItemDetail>("GET", `/api/items/${encodeURIComponent(id)}`);
      return { item: local, content_md: remote.content_md };
    } catch {
      // Offline, unconfigured or not on the PC yet: there is no full text to show.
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
    this.enrich(id, link);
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

  /** Reads the link's preview after it is saved; a failure just leaves it empty. */
  private enrich(id: string, url: string): void {
    if (!this.preview) return;
    const job: Promise<void> = withTimeout(this.preview(url), PREVIEW_TIMEOUT_MS)
      .then(async (preview) => {
        const current = await this.store.getItem(id);
        // Deleted meanwhile, or already replaced by the PC's copy.
        if (!current || current.rev !== 0) return;
        const next: Item = { ...current, ...preview };
        await this.store.commit({ put: [next] });
        this.announce({ rev: 0, items: [next], deleted: [] });
      })
      .catch(() => undefined)
      .finally(() => this.enriching.delete(job));
    this.enriching.add(job);
  }

  // --- sync -------------------------------------------------------------

  /** Moves to the paired PC's current address on this Wi-Fi; keeps the last working one otherwise. */
  private async followPc(): Promise<void> {
    const { address, token } = await this.requireSettings();
    const pcId = await this.store.getMeta(META.pcId);
    if (!pcId || !this.discover) return;
    const found = await withTimeout(this.discover(pcId), DISCOVER_LIMIT_MS).catch((): string[] => []);
    // The current address first; an impostor or a silent one is skipped.
    const candidates = found.includes(address) ? [address, ...found.filter((other) => other !== address)] : found;
    for (const candidate of candidates) {
      try {
        await this.requireProof(candidate, token);
      } catch {
        continue;
      }
      if (candidate !== address) await this.store.commit({ meta: { [META.address]: candidate, [META.typed]: "" } });
      return;
    }
  }

  /**
   * Throws unless `address` may receive the token: typed by hand, or proven to be
   * the paired PC. Asked before every use, never remembered: the phone may have
   * changed network, or another machine may have taken the address.
   */
  private async requireProof(address: string, token: string): Promise<void> {
    const [pcId, deviceId, saved, typed] = await Promise.all(
      [META.pcId, META.deviceId, META.address, META.typed].map((key) => this.store.getMeta(key)),
    );
    if (!pcId || (typed === "1" && address === saved)) return;
    const paired = deviceId && (await isPairedPc(this.limited(PROBE_TIMEOUT_MS), address, { deviceId, token, pcId }));
    if (!paired) throw new KuraError("unverified_pc", UNVERIFIED_PC);
  }

  private async runSync(): Promise<SyncResult> {
    await this.followPc();
    const replaced = await this.push();
    // A phone that synced before it kept full text pulls everything once.
    const hasText = await this.store.getMeta(META.content);
    const since = hasText ? Number((await this.store.getMeta(META.rev)) ?? 0) : 0;
    const pulled = await this.pc<SyncResult & { items: PulledItem[] }>("GET", `/api/sync?since=${since}&content=1`);

    const local = new Map((await this.store.listItems()).map((entry) => [entry.id, entry]));
    const content: Record<string, string | null> = {};
    const fresh: Item[] = [];
    for (const { content_md, ...incoming } of pulled.items) {
      const existing = local.get(incoming.id);
      if (existing && existing.rev > incoming.rev) continue;
      fresh.push(incoming);
      if (content_md !== undefined) content[incoming.id] = content_md;
    }
    await this.store.commit({
      put: fresh,
      remove: pulled.deleted.map((tombstone) => tombstone.id),
      content,
      meta: {
        [META.rev]: String(Math.max(since, pulled.rev)),
        [META.synced]: this.now().toISOString(),
        [META.content]: "1",
      },
    });
    return {
      rev: pulled.rev,
      items: fresh,
      deleted: [...replaced, ...pulled.deleted],
    };
  }

  /** Sends the queue; returns local placeholders the PC's own copy replaces. */
  private async push(): Promise<Tombstone[]> {
    await Promise.all(this.enriching);
    const queue = await this.store.listQueue();
    if (queue.length === 0) return [];
    const saved = new Map((await this.store.listItems()).map((entry) => [entry.id, entry]));
    const captures = queue.filter(isCapture);
    const body = {
      captures: captures.map((entry) => ({ ...captureFields(entry), ...previewFields(saved.get(entry.id)) })),
      retries: queue.filter((e) => e.kind === "retry").map((e) => e.id),
      deletes: queue.filter((e) => e.kind === "delete").map((e) => e.id),
    };
    const response = await this.pc<PushResponse>("POST", "/api/sync", body);

    const deleted = new Set(body.deletes);
    const results = new Map(response.results.captures.map((r) => [r.id, r]));
    // A preview the PC cannot store must not cost the link: send it again bare.
    const bare = captures.filter((e) => PREVIEW_ERRORS.has(results.get(e.id)?.error ?? "") && !deleted.has(e.id));
    if (bare.length > 0) {
      const again = await this.pc<PushResponse>("POST", "/api/sync", {
        captures: bare.map(captureFields),
        retries: [],
        deletes: [],
      });
      for (const result of again.results.captures) results.set(result.id, result);
    }

    const acked = {
      retry: new Set(response.results.retries.map((r) => r.id)),
      delete: new Set(response.results.deletes.map((r) => r.id)),
    };
    const dequeue: number[] = [];
    const replaced: Tombstone[] = [];
    for (const entry of queue) {
      if (entry.kind !== "capture") {
        if (acked[entry.kind].has(entry.id)) dequeue.push(entry.seq);
        continue;
      }
      const result = results.get(entry.id);
      // A link the PC refused stays queued and listed, unless the owner deleted it.
      if (!result || (result.error && !deleted.has(entry.id))) continue;
      dequeue.push(entry.seq);
      // The PC already had this link under another id: drop the phone's placeholder.
      if (!result.error && result.item_id !== entry.id) replaced.push({ id: entry.id, rev: Number.MAX_SAFE_INTEGER });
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
    await this.requireProof(settings.address, settings.token);
    const target = { baseUrl: settings.address, token: settings.token };
    return pcRequest<T>(this.limited(REQUEST_TIMEOUT_MS), target, method, path, body);
  }

  /** `fetch` that gives up, so a silent address cannot stall a sync. */
  private limited(ms: number): FetchLike {
    return (url, init) => withTimeout(this.fetchImpl(url, init), ms);
  }
}

function isCapture(entry: QueueEntry): entry is Extract<QueueEntry, { kind: "capture" }> {
  return entry.kind === "capture";
}

/** A queued capture as the PC takes it, without the preview. */
function captureFields({ id, url, captured_from, captured_at }: Extract<QueueEntry, { kind: "capture" }>) {
  return { id, url, captured_from, captured_at };
}

/** The preview read on the phone; empty fields are left out. */
function previewFields(item: Item | undefined): Partial<LinkPreview> {
  const fields = { title: item?.title, thumbnail_url: item?.thumbnail_url, author: item?.author };
  return Object.fromEntries(Object.entries(fields).filter(([, value]) => value));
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
