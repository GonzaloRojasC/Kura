import { describe, expect, it } from "vitest";

import { pcStatus, queueStatus, ONLINE_WINDOW_MS } from "./status";
import type { Health } from "./types";

const now = new Date("2026-12-12T12:00:00Z");
const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();
const health = (worker: Health["worker"]): Health => ({ version: "1", worker });

describe("pcStatus", () => {
  it("is unreachable when health could not be read", () => {
    expect(pcStatus(null, now)).toEqual({ state: "unreachable", lastSeen: null });
  });

  it("is online when the worker beat within the window and has no job", () => {
    const status = pcStatus(health({ id: "w", last_seen_at: ago(20_000), current_item_id: null }), now);

    expect(status).toEqual({ state: "online", lastSeen: new Date(ago(20_000)) });
  });

  it("is busy when the worker is processing an item", () => {
    const status = pcStatus(health({ id: "w", last_seen_at: ago(5_000), current_item_id: "x" }), now);

    expect(status.state).toBe("busy");
  });

  it("is offline when the last beat is older than the window, even with a job", () => {
    const status = pcStatus(
      health({ id: "w", last_seen_at: ago(ONLINE_WINDOW_MS + 1), current_item_id: "x" }),
      now,
    );

    expect(status.state).toBe("offline");
    expect(status.lastSeen).toEqual(new Date(ago(ONLINE_WINDOW_MS + 1)));
  });

  it("is offline when the worker never beat", () => {
    expect(pcStatus(health(null), now)).toEqual({ state: "offline", lastSeen: null });
    expect(pcStatus(health({ id: null, last_seen_at: null, current_item_id: null }), now).state).toBe("offline");
  });
});

describe("queueStatus", () => {
  it("reads how many links wait and whether the model limit paused the queue", () => {
    const paused = { ...health(null), queue: { waiting: 3, paused_until: "2026-12-12T12:15:00Z" } };

    expect(queueStatus(paused, now)).toEqual({ waiting: 3, pausedUntil: new Date("2026-12-12T12:15:00Z") });
  });

  it("ignores a pause that already ended, and an older PC without queue data", () => {
    const ended = { ...health(null), queue: { waiting: 0, paused_until: "2026-12-12T11:00:00Z" } };

    expect(queueStatus(ended, now)).toEqual({ waiting: 0, pausedUntil: null });
    expect(queueStatus(health(null), now)).toEqual({ waiting: 0, pausedUntil: null });
    expect(queueStatus(null, now)).toBeNull();
  });
});
