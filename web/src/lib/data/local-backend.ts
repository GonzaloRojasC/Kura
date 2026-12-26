/**
 * The Android data layer: a local copy of the library that works offline and
 * syncs with the PC, like Anki. The PC is the authority; the phone queues its
 * captures, retries, deletions and space changes and pushes them on sync, then pulls what is
 * newer than the last revision it saw, full text included. The PC is found by
 * pairing (QR) and followed on the Wi-Fi when its address changes; an address
 * nobody typed must prove it is that PC before it gets the token.
 */

import { KuraError } from "./errors";
import { pcRequest, type FetchLike } from "./http-backend";
import { isPairedPc, isPairingPc } from "./identity";
import type { LocalStore, NewQueueEntry, QueueEntry, StoreCommit, StoredThumb } from "./local-store";
import { parsePairingQr } from "./pairing";
import { normalizeAddress, type PcSettings } from "./pc-settings";
import { PREVIEW_TIMEOUT_MS, type LinkPreview } from "./preview";
import { byName, isInside, spaceName, withChildrenUp } from "./spaces";
import { withTimeout } from "./timeout";
import type {
  CaptureResult,
  Health,
  Item,
  ItemDetail,
  KuraBackend,
  ListOptions,
  Space,
  SpaceList,
  SyncResult,
  Tombstone,
} from "./types";
import { ERRORS } from "@/lib/i18n/errors";

const DEFAULT_LIMIT = 100;
const CAPTURED_FROM = "android";
const REQUEST_TIMEOUT_MS = 60_000;
/** Thumbnails downloaded per sync; the rest come with the next ones. */
const THUMBS_PER_SYNC = 40;
/** Links sent to the PC per request; a long queue goes in several within one sync. */
const CAPTURES_PER_PUSH = 25;
const MAX_PUSH_ROUNDS = 40;
/** Previews fetched again per sync for links saved without internet. */
const PREVIEWS_PER_SYNC = 10;
/** A thumbnail is small: a PC that takes longer is not answering. */
const THUMB_TIMEOUT_MS = 15_000;
const PROBE_TIMEOUT_MS = 3_000;
const PAIR_TIMEOUT_MS = 5_000;
const DISCOVER_LIMIT_MS = 6_000;
/** Errors about the preview alone: the link itself can still be saved. */
const PREVIEW_ERRORS = new Set(["invalid_title", "invalid_author", "invalid_thumbnail_url"]);
const SPACES_ERROR = "invalid_space_ids";
const UNVERIFIED_PC = ERRORS.unverifiedPc;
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
  /** Set once a pull has included spaces. */
  spaces: "spaces_synced",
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

interface Answer {
  id: string;
  ok: boolean;
  error?: string;
}

interface PushResponse {
  rev: number;
  results: {
    /** The space arrays are absent from a PC that predates them. */
    space_creates?: Answer[];
    space_renames?: Answer[];
    space_moves?: Answer[];
    space_deletes?: Answer[];
    memberships?: { item_id: string; space_id: string; ok: boolean; error?: string }[];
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
  private readonly previewing = new Set<string>();
  /** Phone ids the PC replaced with its own item, for a choice made after that. */
  private readonly aliases = new Map<string, string>();
  /** The last read-then-write of the store; the next one waits for it. */
  private writing: Promise<unknown> = Promise.resolve();
  /** Thumbnail copies in memory, so `thumbSrc` can answer at once. */
  private thumbs = new Map<string, StoredThumb>();
  private thumbsLoaded: Promise<void> | null = null;
  /** Copies the PC answered it lacks, by "id@version": skipped until the app restarts. */
  private readonly thumbsMissing = new Set<string>();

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
    if (!address || !token) throw new KuraError("not_configured", ERRORS.needAddressAndToken);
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
        ? ERRORS.pcNotVerified
        : ERRORS.pcUnreachable,
    );
  }

  /** Checks the PC answers with these values, without saving them. */
  async testConnection(input: TypedSettings): Promise<Health> {
    const address = normalizeAddress(input.address);
    if (!address) throw new KuraError("not_configured", ERRORS.needAddress);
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

  thumbSrc(item: Item): string | null {
    const version = item.metadata?.thumb;
    const kept = this.thumbs.get(item.id);
    return kept && kept.version === version ? kept.data : item.thumbnail_url;
  }

  private loadThumbs(): Promise<void> {
    this.thumbsLoaded ??= this.store
      .listThumbs()
      .then((rows) => {
        this.thumbs = new Map(rows.map(({ id, ...thumb }) => [id, thumb]));
      })
      .catch(() => {
        this.thumbsLoaded = null; // try again next time
      });
    return this.thumbsLoaded;
  }

  /** Downloads the PC's thumbnail copies the phone lacks; a failed one only waits for the next sync. */
  private async pullThumbs(): Promise<void> {
    await this.loadThumbs();
    const missing = (await this.store.listItems()).filter((entry) => {
      const version = entry.metadata?.thumb;
      return (
        typeof version === "string" &&
        version &&
        this.thumbs.get(entry.id)?.version !== version &&
        !this.thumbsMissing.has(`${entry.id}@${version}`)
      );
    });
    const settings = await this.requireSettings();
    const fetchImpl = this.limited(THUMB_TIMEOUT_MS);
    const fetched: Record<string, StoredThumb> = {};
    for (const entry of missing.slice(0, THUMBS_PER_SYNC)) {
      try {
        const response = await fetchImpl(`${settings.address}/api/thumbs/${encodeURIComponent(entry.id)}`, {
          headers: { authorization: `Bearer ${settings.token}` },
        });
        const type = response.headers.get("content-type") ?? "";
        if (!response.ok || !type.startsWith("image/")) {
          this.thumbsMissing.add(`${entry.id}@${entry.metadata.thumb as string}`);
          continue;
        }
        const data = `data:${type.split(";")[0]};base64,${toBase64(new Uint8Array(await response.arrayBuffer()))}`;
        fetched[entry.id] = { version: entry.metadata.thumb as string, data };
      } catch {
        // No network or a slow PC: stop here; the link's own thumbnail shows until next time.
        break;
      }
    }
    if (Object.keys(fetched).length === 0) return;
    await this.exclusive(async () => {
      const present = new Set((await this.store.listItems()).map((entry) => entry.id));
      const kept = Object.fromEntries(Object.entries(fetched).filter(([id]) => present.has(id)));
      await this.store.commit({ thumbs: kept });
      for (const [id, thumb] of Object.entries(kept)) this.thumbs.set(id, thumb);
    });
  }

  async listItems(options: ListOptions = {}): Promise<Item[]> {
    await this.loadThumbs();
    const terms = fold(options.q ?? "")
      .split(/\s+/)
      .filter(Boolean);
    let items = (await this.store.listItems()).sort(newestFirst);
    if (options.space === "inbox") {
      const known = new Set((await this.store.listSpaces()).map((space) => space.id));
      items = items.filter((entry) => !entry.space_ids.some((id) => known.has(id)));
    } else if (options.space) {
      items = items.filter((entry) => entry.space_ids.includes(options.space!));
    }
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
    await this.loadThumbs();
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
      space_ids: [],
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

  // --- spaces -----------------------------------------------------------

  async listSpaces(): Promise<SpaceList> {
    const [spaces, items] = await Promise.all([this.store.listSpaces(), this.store.listItems()]);
    const known = new Set(spaces.map((space) => space.id));
    return {
      spaces: spaces
        .sort(byName)
        .map((space) => ({ ...space, item_count: items.filter((entry) => entry.space_ids.includes(space.id)).length })),
      inbox_count: items.filter((entry) => !entry.space_ids.some((id) => known.has(id))).length,
      all_count: items.length,
    };
  }

  async createSpace(name: string, parentId: string | null = null): Promise<Space> {
    const stamp = this.now().toISOString();
    const parent = parentId ? (await this.requireSpace(parentId)).id : null;
    const space: Space = { id: this.newId(), name: spaceName(name), created_at: stamp, updated_at: stamp, rev: 0, parent_id: parent };
    const entry = { kind: "space_create" as const, id: space.id, name: space.name, ...(parent ? { parent_id: parent } : {}) };
    await this.store.commit({ putSpaces: [space], enqueue: [entry] });
    this.announce({ rev: 0, items: [], deleted: [], spaces: [space] });
    return space;
  }

  async moveSpace(id: string, parentId: string | null): Promise<Space> {
    const space = await this.requireSpace(id);
    if (parentId !== null) {
      await this.requireSpace(parentId);
      if (isInside(await this.store.listSpaces(), parentId, id)) throw new KuraError("cycle", "cycle", 409);
    }
    const next: Space = { ...space, parent_id: parentId, updated_at: this.now().toISOString() };
    await this.store.commit({ putSpaces: [next], enqueue: [{ kind: "space_move", id, parent_id: parentId }] });
    this.announce({ rev: 0, items: [], deleted: [], spaces: [next] });
    return next;
  }

  async renameSpace(id: string, name: string): Promise<Space> {
    const trimmed = spaceName(name);
    const next: Space = { ...(await this.requireSpace(id)), name: trimmed, updated_at: this.now().toISOString() };
    await this.store.commit({ putSpaces: [next], enqueue: [{ kind: "space_rename", id, name: trimmed }] });
    this.announce({ rev: 0, items: [], deleted: [], spaces: [next] });
    return next;
  }

  async deleteSpace(id: string): Promise<void> {
    await this.requireSpace(id);
    const { items, children } = await this.exclusive(async () => {
      const changed = without(await this.store.listItems(), new Set([id]));
      // Its subspaces move up one level here too; the PC does the same.
      const moved = withChildrenUp(await this.store.listSpaces(), id, this.now().toISOString());
      await this.store.commit({ put: changed, putSpaces: moved, removeSpaces: [id], enqueue: [{ kind: "space_delete", id }] });
      return { items: changed, children: moved };
    });
    this.announce({ rev: 0, items, deleted: [], spaces: children, deleted_spaces: [id] });
  }

  async setItemSpaces(itemId: string, spaceIds: string[]): Promise<Item> {
    const next = await this.exclusive(async () => {
      const current = await this.store.getItem(itemId);
      if (!current) throw new KuraError("not_found", "not_found", 404);
      const known = new Set((await this.store.listSpaces()).map((space) => space.id));
      const wanted = new Set(spaceIds.filter((id) => known.has(id)));
      const removed = current.space_ids.filter((id) => !wanted.has(id));
      const added = [...wanted].filter((id) => !current.space_ids.includes(id));
      const item: Item = { ...current, space_ids: [...current.space_ids.filter((id) => wanted.has(id)), ...added] };
      await this.store.commit({
        put: [item],
        enqueue: [...removed.map((id) => membership(itemId, id, "remove")), ...added.map((id) => membership(itemId, id, "add"))],
      });
      return item;
    });
    this.announce({ rev: next.rev, items: [next], deleted: [] });
    return next;
  }

  /**
   * What the share picker does once the link is saved: adds the chosen spaces,
   * and a new one when `newName` is given. Never takes the item out of a space.
   */
  async fileItem(itemId: string, spaceIds: string[], newName = ""): Promise<void> {
    const name = newName.trim() ? spaceName(newName) : null;
    const id = this.aliases.get(itemId) ?? itemId;
    // Checked before a new space is made, so pressing Done again never doubles it.
    if (!this.aliases.has(itemId) && !(await this.store.getItem(id))) throw new KuraError("not_found", "not_found", 404);
    const chosen = name ? [...spaceIds, (await this.createSpace(name)).id] : spaceIds;
    if (chosen.length === 0) return;
    const next = await this.exclusive(async () => {
      // Read inside the lock, and only ever add: a pull cannot be undone from here.
      const current = await this.store.getItem(id);
      const known = new Set((await this.store.listSpaces()).map((space) => space.id));
      const added = [...new Set(chosen)].filter((space) => known.has(space) && !current?.space_ids.includes(space));
      if (added.length === 0) return null;
      const enqueue = added.map((space) => membership(id, space, "add"));
      // The PC's copy of this link has not been pulled yet: queue the additions alone.
      if (!current) {
        if (!this.aliases.has(itemId)) throw new KuraError("not_found", "not_found", 404);
        await this.store.commit({ enqueue });
        return null;
      }
      const item: Item = { ...current, space_ids: [...current.space_ids, ...added] };
      await this.store.commit({ put: [item], enqueue });
      return item;
    });
    if (next) this.announce({ rev: next.rev, items: [next], deleted: [] });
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

  private async requireSpace(id: string): Promise<Space> {
    const found = (await this.store.listSpaces()).find((space) => space.id === id);
    if (!found) throw new KuraError("not_found", "not_found", 404);
    return found;
  }

  /** Runs one read-then-write of items at a time, so none overwrites another's. */
  private exclusive<T>(run: () => Promise<T>): Promise<T> {
    const result = this.writing.then(run);
    this.writing = result.catch(() => undefined);
    return result;
  }

  /** Reads the link's preview after it is saved; a failure just leaves it empty. */
  private enrich(id: string, url: string): void {
    if (!this.preview || this.previewing.has(id)) return;
    this.previewing.add(id);
    const job: Promise<void> = withTimeout(this.preview(url), PREVIEW_TIMEOUT_MS)
      .then((preview) =>
        this.exclusive(async () => {
          const current = await this.store.getItem(id);
          // Deleted meanwhile, or already replaced by the PC's copy.
          if (!current || current.rev !== 0) return;
          const next: Item = { ...current, ...preview };
          await this.store.commit({ put: [next] });
          this.announce({ rev: 0, items: [next], deleted: [] });
        }),
      )
      .catch(() => undefined)
      .finally(() => {
        this.enriching.delete(job);
        this.previewing.delete(id);
      });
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

  /** Links saved without internet get their preview once it is back, PC or not. */
  private async retryPreviews(): Promise<void> {
    const waiting = new Set((await this.store.listQueue()).filter(isCapture).map((entry) => entry.id));
    const bare = (await this.store.listItems()).filter(
      (entry) => waiting.has(entry.id) && entry.rev === 0 && !entry.title && !entry.thumbnail_url,
    );
    for (const entry of bare.slice(0, PREVIEWS_PER_SYNC)) this.enrich(entry.id, entry.url);
    await Promise.all(this.enriching);
  }

  private async runSync(): Promise<SyncResult> {
    await this.retryPreviews();
    await this.followPc();
    const replaced: Tombstone[] = [];
    const refused: string[] = [];
    let after = Number.NEGATIVE_INFINITY;
    for (let round = 0; round < MAX_PUSH_ROUNDS; round += 1) {
      const sent = await this.push(after);
      replaced.push(...sent.replaced);
      refused.push(...sent.refused);
      if (sent.next === null) break;
      after = sent.next;
    }
    // A phone that synced before it kept full text or spaces pulls everything once.
    const [hasText, hasSpaces] = await Promise.all([this.store.getMeta(META.content), this.store.getMeta(META.spaces)]);
    const since = hasText && hasSpaces ? Number((await this.store.getMeta(META.rev)) ?? 0) : 0;
    const pulled = await this.pc<SyncResult & { items: PulledItem[] }>("GET", `/api/sync?since=${since}&content=1`);
    const spaces = pulled.spaces ?? [];
    const deletedSpaces = pulled.deleted_spaces ?? [];

    const items = await this.exclusive(async () => {
      const local = new Map((await this.store.listItems()).map((entry) => [entry.id, entry]));
      const content: Record<string, string | null> = {};
      const fresh = new Map<string, Item>();
      for (const { content_md, ...incoming } of pulled.items) {
        const existing = local.get(incoming.id);
        if (existing && existing.rev > incoming.rev) continue;
        // The PC's memberships win; a PC without spaces says nothing about them.
        fresh.set(incoming.id, { ...incoming, space_ids: incoming.space_ids ?? existing?.space_ids ?? [] });
        if (content_md !== undefined) content[incoming.id] = content_md;
      }
      // A deleted space leaves every item, pulled now or not.
      const current = [...new Map([...local, ...fresh]).values()];
      for (const changed of without(current, new Set(deletedSpaces))) fresh.set(changed.id, changed);
      await this.store.commit({
        put: [...fresh.values()],
        remove: pulled.deleted.map((tombstone) => tombstone.id),
        putSpaces: spaces,
        removeSpaces: deletedSpaces,
        content,
        meta: {
          [META.rev]: String(Math.max(since, pulled.rev)),
          [META.synced]: this.now().toISOString(),
          [META.content]: "1",
          [META.spaces]: "1",
        },
      });
      return [...fresh.values()];
    });
    for (const tombstone of pulled.deleted) this.thumbs.delete(tombstone.id);
    await this.pullThumbs();
    return {
      rev: pulled.rev,
      items,
      deleted: [...replaced, ...pulled.deleted],
      spaces,
      // Spaces the PC refused are gone here too.
      deleted_spaces: [...new Set([...refused, ...deletedSpaces])],
    };
  }

  /**
   * Sends the part of the queue after `after`, up to CAPTURES_PER_PUSH links; returns local
   * placeholders the PC's own copy replaces, the spaces it refused, and where the next part starts.
   */
  private async push(after: number): Promise<{ replaced: Tombstone[]; refused: string[]; next: number | null }> {
    await Promise.all(this.enriching);
    const pending = (await this.store.listQueue()).filter((entry) => entry.seq > after);
    const queue = batchOf(pending, CAPTURES_PER_PUSH);
    const next = queue.length < pending.length ? queue[queue.length - 1].seq : null;
    if (queue.length === 0) return { replaced: [], refused: [], next: null };
    const saved = new Map((await this.store.listItems()).map((entry) => [entry.id, entry]));
    const captures = queue.filter(isCapture);
    const carried = (entry: CaptureEntry) => ({ ...captureFields(entry), ...spaceFields(saved.get(entry.id)) });
    // The PC applies the arrays in a fixed order; the space ones are sent only when used.
    const body = {
      ...optional(
        "space_creates",
        queue.flatMap((e) => (e.kind === "space_create" ? [{ id: e.id, name: e.name, ...(e.parent_id ? { parent_id: e.parent_id } : {}) }] : [])),
      ),
      ...optional("space_renames", queue.flatMap((e) => (e.kind === "space_rename" ? [{ id: e.id, name: e.name }] : []))),
      ...optional("space_moves", queue.flatMap((e) => (e.kind === "space_move" ? [{ id: e.id, parent_id: e.parent_id }] : []))),
      captures: captures.map((entry) => ({ ...carried(entry), ...previewFields(saved.get(entry.id)) })),
      ...optional(
        "memberships",
        queue.flatMap((e) => (e.kind === "membership" ? [{ item_id: e.item_id, space_id: e.space_id, op: e.op }] : [])),
      ),
      retries: queue.filter((e) => e.kind === "retry").map((e) => e.id),
      deletes: queue.filter((e) => e.kind === "delete").map((e) => e.id),
      ...optional("space_deletes", queue.flatMap((e) => (e.kind === "space_delete" ? [{ id: e.id }] : []))),
    };
    const response = await this.pc<PushResponse>("POST", "/api/sync", body);

    const deleted = new Set(body.deletes);
    const results = new Map(response.results.captures.map((r) => [r.id, r]));
    // A preview or spaces the PC cannot take must not cost the link: send it again without them.
    const errorOf = (id: string) => results.get(id)?.error ?? "";
    const bare = captures.filter(
      (e) => (PREVIEW_ERRORS.has(errorOf(e.id)) || errorOf(e.id) === SPACES_ERROR) && !deleted.has(e.id),
    );
    if (bare.length > 0) {
      const again = await this.pc<PushResponse>("POST", "/api/sync", {
        captures: bare.map((e) => (errorOf(e.id) === SPACES_ERROR ? captureFields(e) : carried(e))),
        retries: [],
        deletes: [],
      });
      for (const result of again.results.captures) results.set(result.id, result);
    }

    const { space_creates = [], space_renames = [], space_moves = [], space_deletes = [], memberships = [] } = response.results;
    const acked = {
      retry: new Set(response.results.retries.map((r) => r.id)),
      delete: new Set(response.results.deletes.map((r) => r.id)),
      space_create: new Set(space_creates.map((r) => r.id)),
      space_rename: new Set(space_renames.map((r) => r.id)),
      space_move: new Set(space_moves.map((r) => r.id)),
      space_delete: new Set(space_deletes.map((r) => r.id)),
      membership: new Set(memberships.map((r) => `${r.item_id} ${r.space_id}`)),
    };
    const dequeue: number[] = [];
    const replaced: Tombstone[] = [];
    for (const entry of queue) {
      if (entry.kind !== "capture") {
        // Answered is done, refused or not: the pull shows what the PC holds.
        const key = entry.kind === "membership" ? `${entry.item_id} ${entry.space_id}` : entry.id;
        if (acked[entry.kind].has(key)) dequeue.push(entry.seq);
        continue;
      }
      const result = results.get(entry.id);
      // A link the PC refused stays queued and listed, unless the owner deleted it.
      if (!result || (result.error && !deleted.has(entry.id))) continue;
      dequeue.push(entry.seq);
      // The PC already had this link under another id: drop the phone's placeholder.
      if (!result.error && result.item_id && result.item_id !== entry.id) {
        this.aliases.set(entry.id, result.item_id);
        replaced.push({ id: entry.id, rev: Number.MAX_SAFE_INTEGER });
      }
    }

    // What the PC refused and no pull would mention is taken back here.
    const refusedSpaces = new Set(space_creates.filter((r) => !r.ok).map((r) => r.id));
    for (const result of memberships) {
      if (result.error === "space_deleted") refusedSpaces.add(result.space_id);
    }
    // A link still waiting to be saved keeps its spaces: they go with it.
    const waiting = new Set(captures.filter((e) => !dequeue.includes(e.seq)).map((e) => e.id));
    const refusedAdds = memberships.filter((r) => !r.ok && !waiting.has(r.item_id));

    await this.exclusive(async () => {
      const items = new Map((await this.store.listItems()).map((entry) => [entry.id, entry]));
      const enqueue: NewQueueEntry[] = [];
      // What the PC answered it applied to its own item; everything else moves to its id,
      // including what an older PC left unanswered.
      const answered = new Set(dequeue);
      const gone = new Set(replaced.map((t) => t.id));
      for (const entry of await this.store.listQueue()) {
        if (entry.kind !== "membership" || answered.has(entry.seq) || !gone.has(entry.item_id)) continue;
        dequeue.push(entry.seq);
        enqueue.push(membership(this.aliases.get(entry.item_id)!, entry.space_id, entry.op));
      }
      for (const id of gone) items.delete(id);
      const changed = new Map(without([...items.values()], refusedSpaces).map((entry) => [entry.id, entry]));
      for (const { item_id, space_id } of refusedAdds) {
        const current = changed.get(item_id) ?? items.get(item_id);
        if (current) changed.set(item_id, { ...current, space_ids: current.space_ids.filter((id) => id !== space_id) });
      }
      const change: StoreCommit = {
        dequeue,
        enqueue,
        put: [...changed.values()],
        remove: replaced.map((t) => t.id),
        removeSpaces: [...refusedSpaces],
      };
      await this.store.commit(change);
    });
    const refusedMoves = new Set(space_moves.filter((r) => !r.ok).map((r) => r.id));
    if (refusedMoves.size > 0) await this.restoreParents(refusedMoves);
    return { replaced, refused: [...refusedSpaces], next };
  }

  /** A move the PC refused: take the PC's parent back, since no pull brings an unchanged space. */
  private async restoreParents(ids: Set<string>): Promise<void> {
    try {
      const { spaces } = await this.pc<{ spaces: Space[] }>("GET", "/api/spaces");
      const parents = new Map(spaces.map((space) => [space.id, space.parent_id ?? null]));
      const local = (await this.store.listSpaces()).filter((space) => ids.has(space.id));
      const restored = local.map((space) => ({ ...space, parent_id: parents.get(space.id) ?? null }));
      if (restored.length > 0) await this.store.commit({ putSpaces: restored });
    } catch {
      // Offline again: the tree still shows every space (cycles show at the top) until the next sync.
    }
  }

  private async requireSettings(): Promise<PcSettings> {
    const settings = await this.getSettings();
    if (!settings) throw new KuraError("not_configured", ERRORS.notConfigured);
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

type CaptureEntry = Extract<QueueEntry, { kind: "capture" }>;

function isCapture(entry: QueueEntry): entry is CaptureEntry {
  return entry.kind === "capture";
}

/** A queued capture as the PC takes it, without the preview. */
function captureFields({ id, url, captured_from, captured_at }: CaptureEntry) {
  return { id, url, captured_from, captured_at };
}

/** The spaces chosen for a link not saved on the PC yet. */
function spaceFields(item: Item | undefined): { space_ids?: string[] } {
  return item?.space_ids.length ? { space_ids: item.space_ids } : {};
}

function optional<K extends string, V>(key: K, list: V[]): Partial<Record<K, V[]>> {
  return list.length ? ({ [key]: list } as Record<K, V[]>) : {};
}

function membership(itemId: string, spaceId: string, op: "add" | "remove"): NewQueueEntry {
  return { kind: "membership", item_id: itemId, space_id: spaceId, op };
}

/** The items that were in one of `spaces`, taken out of them. */
function without(items: Item[], spaces: Set<string>): Item[] {
  return items
    .filter((item) => item.space_ids.some((id) => spaces.has(id)))
    .map((item) => ({ ...item, space_ids: item.space_ids.filter((id) => !spaces.has(id)) }));
}

/** The preview read on the phone; empty fields are left out. */
function previewFields(item: Item | undefined): Partial<LinkPreview> {
  const fields = { title: item?.title, thumbnail_url: item?.thumbnail_url, author: item?.author };
  return Object.fromEntries(Object.entries(fields).filter(([, value]) => value));
}

function toBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(binary);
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

/** Queue entries in order, stopping before the link that would pass `limit` links. */
function batchOf(queue: QueueEntry[], limit: number): QueueEntry[] {
  let links = 0;
  const batch: QueueEntry[] = [];
  for (const entry of queue) {
    if (entry.kind === "capture") {
      if (links === limit) break;
      links += 1;
    }
    batch.push(entry);
  }
  return batch;
}
