import { createRequire } from "node:module";
import { describe, expect, it, vi } from "vitest";

import { item } from "./fixtures";
import { SqliteStore } from "./sqlite-store";

// The device's plugin, played by Node's own SQLite.
const { DatabaseSync } = createRequire(import.meta.url)("node:sqlite") as typeof import("node:sqlite");
const database = new DatabaseSync(":memory:");

vi.mock("@capacitor-community/sqlite", () => {
  const db = {
    open: async () => {},
    execute: async (sql: string) => void database.exec(sql),
    query: async (sql: string, values: string[] = []) => ({ values: database.prepare(sql).all(...values) }),
    executeSet: async (set: { statement: string; values: (string | number)[] }[]) => {
      for (const { statement, values } of set) database.prepare(statement).run(...values);
    },
  };
  return {
    CapacitorSQLite: {},
    SQLiteConnection: class {
      checkConnectionsConsistency = async () => ({ result: false });
      isConnection = async () => ({ result: false });
      createConnection = async () => db;
    },
  };
});

describe("SqliteStore", () => {
  it("opens a database of the previous schema, keeping its rows, and stores spaces", async () => {
    // A row as written before items had spaces.
    const old: Partial<ReturnType<typeof item>> & { id: string; rev: number; created_at: string } = item("a", "2026-12-12T10:00:00Z");
    delete old.space_ids;
    database.exec(`
      CREATE TABLE items (id TEXT PRIMARY KEY NOT NULL, rev INTEGER NOT NULL, created_at TEXT NOT NULL, json TEXT NOT NULL);
      CREATE TABLE meta (key TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL);
      CREATE TABLE queue (seq INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL);
      CREATE TABLE content (id TEXT PRIMARY KEY NOT NULL, md TEXT NOT NULL);
    `);
    database.prepare("INSERT INTO items VALUES (?, ?, ?, ?)").run(old.id, old.rev, old.created_at, JSON.stringify(old));
    database.exec(`INSERT INTO queue (payload) VALUES ('{"kind":"retry","id":"a"}')`);
    const store = new SqliteStore();

    expect(await store.getItem("a")).toEqual({ ...old, space_ids: [] });
    expect(await store.listItems()).toEqual([{ ...old, space_ids: [] }]);
    expect(await store.listQueue()).toEqual([{ seq: 1, kind: "retry", id: "a" }]);
    expect(await store.listSpaces()).toEqual([]);

    const one = { id: "s", name: "One", rev: 0, created_at: old.created_at, updated_at: old.created_at! };
    await store.commit({ putSpaces: [one] });
    expect(await store.listSpaces()).toEqual([one]);
    await store.commit({ removeSpaces: ["s"] });
    expect(await store.listSpaces()).toEqual([]);
  });
});
