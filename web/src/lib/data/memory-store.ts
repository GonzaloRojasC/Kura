import type { LocalStore, QueueEntry, StoreCommit } from "./local-store";
import type { Item } from "./types";

/** A `LocalStore` held in memory: the fake used by tests. */
export class MemoryStore implements LocalStore {
  private readonly meta = new Map<string, string>();
  private readonly items = new Map<string, Item>();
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

  async listQueue(): Promise<QueueEntry[]> {
    return [...this.queue];
  }

  async commit(change: StoreCommit): Promise<void> {
    for (const item of change.put ?? []) this.items.set(item.id, item);
    for (const id of change.remove ?? []) this.items.delete(id);
    for (const entry of change.enqueue ?? []) this.queue.push({ ...entry, seq: this.nextSeq++ } as QueueEntry);
    const done = new Set(change.dequeue ?? []);
    this.queue = this.queue.filter((entry) => !done.has(entry.seq));
    for (const [key, value] of Object.entries(change.meta ?? {})) this.meta.set(key, value);
  }
}
