import type { LocalStore, QueueEntry, StoreCommit, StoredThumb } from "./local-store";
import type { Item, Space } from "./types";

/** A `LocalStore` held in memory: the fake used by tests. */
export class MemoryStore implements LocalStore {
  private readonly meta = new Map<string, string>();
  private readonly items = new Map<string, Item>();
  private readonly content = new Map<string, string>();
  private readonly spaces = new Map<string, Space>();
  private readonly thumbs = new Map<string, StoredThumb>();
  private queue: QueueEntry[] = [];
  private nextSeq = 1;

  async getMeta(key: string): Promise<string | null> {
    return this.meta.get(key) ?? null;
  }

  async listItems(): Promise<Item[]> {
    return [...this.items.values()];
  }

  async getItem(id: string): Promise<Item | null> {
    return this.items.get(id) ?? null;
  }

  async listSpaces(): Promise<Space[]> {
    return [...this.spaces.values()];
  }

  async listQueue(): Promise<QueueEntry[]> {
    return [...this.queue];
  }

  async getContent(id: string): Promise<string | null> {
    return this.content.get(id) ?? null;
  }

  async listThumbs(): Promise<({ id: string } & StoredThumb)[]> {
    return [...this.thumbs].map(([id, thumb]) => ({ id, ...thumb }));
  }

  async commit(change: StoreCommit): Promise<void> {
    for (const item of change.put ?? []) this.items.set(item.id, item);
    for (const id of change.remove ?? []) {
      this.items.delete(id);
      this.content.delete(id);
      this.thumbs.delete(id);
    }
    for (const [id, thumb] of Object.entries(change.thumbs ?? {})) {
      if (thumb === null) this.thumbs.delete(id);
      else this.thumbs.set(id, thumb);
    }
    for (const space of change.putSpaces ?? []) this.spaces.set(space.id, space);
    for (const id of change.removeSpaces ?? []) this.spaces.delete(id);
    for (const [id, md] of Object.entries(change.content ?? {})) {
      if (md === null) this.content.delete(id);
      else this.content.set(id, md);
    }
    for (const entry of change.enqueue ?? []) this.queue.push({ ...entry, seq: this.nextSeq++ } as QueueEntry);
    const done = new Set(change.dequeue ?? []);
    this.queue = this.queue.filter((entry) => !done.has(entry.seq));
    for (const [key, value] of Object.entries(change.meta ?? {})) this.meta.set(key, value);
  }
}
