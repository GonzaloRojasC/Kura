/**
 * The phone's `LocalStore` on SQLite (@capacitor-community/sqlite). Only used
 * inside the Android app: the plugin is imported on first use, so the desktop
 * build never loads it. Not unit-tested (it needs a device); the sync logic is
 * tested through `MemoryStore`.
 *
 * Schema: `items` keeps each item's light fields as JSON next to its id, rev
 * and creation time; `queue` holds changes the PC has not acknowledged yet;
 * `meta` holds settings, `last_rev` and `last_synced_at`; `content` keeps each
 * item's full text apart, so listing stays light; `spaces` holds the spaces (an
 * item's memberships are the `space_ids` in its JSON). Every statement is `IF NOT
 * EXISTS`, so an older database gains new tables on open, and rows written
 * before spaces read as being in none.
 */

import type { SQLiteDBConnection } from "@capacitor-community/sqlite";

import type { LocalStore, NewQueueEntry, QueueEntry, StoreCommit, StoredThumb } from "./local-store";
import type { Item, Space } from "./types";

const DB_NAME = "kura";

const SCHEMA = `
CREATE TABLE IF NOT EXISTS items (
  id TEXT PRIMARY KEY NOT NULL,
  rev INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meta (
  key TEXT PRIMARY KEY NOT NULL,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS queue (
  seq INTEGER PRIMARY KEY AUTOINCREMENT,
  payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS content (
  id TEXT PRIMARY KEY NOT NULL,
  md TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS thumbs (
  id TEXT PRIMARY KEY NOT NULL,
  version TEXT NOT NULL,
  data TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS spaces (
  id TEXT PRIMARY KEY NOT NULL,
  json TEXT NOT NULL
);
`;

export class SqliteStore implements LocalStore {
  private connection: Promise<SQLiteDBConnection> | null = null;

  private db(): Promise<SQLiteDBConnection> {
    this.connection ??= open().catch((error: unknown) => {
      this.connection = null; // let the next call try again
      throw error;
    });
    return this.connection;
  }

  async getMeta(key: string): Promise<string | null> {
    const db = await this.db();
    const { values } = await db.query("SELECT value FROM meta WHERE key = ?", [key]);
    return values?.[0]?.value ?? null;
  }

  async listItems(): Promise<Item[]> {
    const db = await this.db();
    const { values } = await db.query("SELECT json FROM items");
    return (values ?? []).map((row) => parseItem(row.json));
  }

  async getItem(id: string): Promise<Item | null> {
    const db = await this.db();
    const { values } = await db.query("SELECT json FROM items WHERE id = ?", [id]);
    return values?.[0] ? parseItem(values[0].json) : null;
  }

  async listSpaces(): Promise<Space[]> {
    const db = await this.db();
    const { values } = await db.query("SELECT json FROM spaces");
    return (values ?? []).map((row) => JSON.parse(row.json) as Space);
  }

  async listQueue(): Promise<QueueEntry[]> {
    const db = await this.db();
    const { values } = await db.query("SELECT seq, payload FROM queue ORDER BY seq");
    return (values ?? []).map((row) => ({ ...JSON.parse(row.payload), seq: row.seq }) as QueueEntry);
  }

  async getContent(id: string): Promise<string | null> {
    const db = await this.db();
    const { values } = await db.query("SELECT md FROM content WHERE id = ?", [id]);
    return values?.[0]?.md ?? null;
  }

  async listThumbs(): Promise<({ id: string } & StoredThumb)[]> {
    const db = await this.db();
    const { values } = await db.query("SELECT id, version, data FROM thumbs");
    return (values ?? []).map((row) => ({ id: row.id, version: row.version, data: row.data }));
  }

  async commit(change: StoreCommit): Promise<void> {
    const set: { statement: string; values: unknown[] }[] = [];
    for (const item of change.put ?? []) {
      set.push({
        statement: "INSERT OR REPLACE INTO items (id, rev, created_at, json) VALUES (?, ?, ?, ?)",
        values: [item.id, item.rev, item.created_at, JSON.stringify(item)],
      });
    }
    for (const id of change.remove ?? []) {
      set.push({ statement: "DELETE FROM items WHERE id = ?", values: [id] });
      set.push({ statement: "DELETE FROM content WHERE id = ?", values: [id] });
      set.push({ statement: "DELETE FROM thumbs WHERE id = ?", values: [id] });
    }
    for (const [id, thumb] of Object.entries(change.thumbs ?? {})) {
      set.push(
        thumb === null
          ? { statement: "DELETE FROM thumbs WHERE id = ?", values: [id] }
          : { statement: "INSERT OR REPLACE INTO thumbs (id, version, data) VALUES (?, ?, ?)", values: [id, thumb.version, thumb.data] },
      );
    }
    for (const space of change.putSpaces ?? []) {
      set.push({ statement: "INSERT OR REPLACE INTO spaces (id, json) VALUES (?, ?)", values: [space.id, JSON.stringify(space)] });
    }
    for (const id of change.removeSpaces ?? []) set.push({ statement: "DELETE FROM spaces WHERE id = ?", values: [id] });
    for (const [id, md] of Object.entries(change.content ?? {})) {
      set.push(
        md === null
          ? { statement: "DELETE FROM content WHERE id = ?", values: [id] }
          : { statement: "INSERT OR REPLACE INTO content (id, md) VALUES (?, ?)", values: [id, md] },
      );
    }
    for (const entry of change.enqueue ?? []) {
      set.push({ statement: "INSERT INTO queue (payload) VALUES (?)", values: [JSON.stringify(entry satisfies NewQueueEntry)] });
    }
    for (const seq of change.dequeue ?? []) set.push({ statement: "DELETE FROM queue WHERE seq = ?", values: [seq] });
    for (const [key, value] of Object.entries(change.meta ?? {})) {
      set.push({ statement: "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", values: [key, value] });
    }
    if (set.length === 0) return;
    const db = await this.db();
    // One transaction: a sync interrupted halfway leaves the previous state.
    await db.executeSet(set, true);
  }
}

function parseItem(json: string): Item {
  return { space_ids: [], ...JSON.parse(json) } as Item;
}

async function open(): Promise<SQLiteDBConnection> {
  const { CapacitorSQLite, SQLiteConnection } = await import("@capacitor-community/sqlite");
  const sqlite = new SQLiteConnection(CapacitorSQLite);
  const consistent = (await sqlite.checkConnectionsConsistency()).result;
  const exists = (await sqlite.isConnection(DB_NAME, false)).result;
  const db =
    consistent && exists
      ? await sqlite.retrieveConnection(DB_NAME, false)
      : await sqlite.createConnection(DB_NAME, false, "no-encryption", 1, false);
  await db.open();
  await db.execute(SCHEMA);
  return db;
}
