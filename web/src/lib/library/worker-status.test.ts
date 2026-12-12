import { describe, expect, it } from "vitest";

import { ONLINE_WINDOW_MS, workerStatus } from "./worker-status";

const now = new Date("2026-12-12T12:00:00Z");
const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();

describe("workerStatus", () => {
  it("is online when a worker beat within the window", () => {
    const status = workerStatus([{ worker_id: "pc", last_seen_at: ago(20_000), current_job_id: 7 }], now);

    expect(status).toEqual({ online: true, busy: true, lastSeen: new Date(ago(20_000)) });
  });

  it("is offline when the last beat is older than the window", () => {
    const status = workerStatus(
      [{ worker_id: "pc", last_seen_at: ago(ONLINE_WINDOW_MS + 1), current_job_id: null }],
      now,
    );

    expect(status.online).toBe(false);
    expect(status.lastSeen).toEqual(new Date(ago(ONLINE_WINDOW_MS + 1)));
  });

  it("uses the most recent of several workers", () => {
    const status = workerStatus(
      [
        { worker_id: "old-pc", last_seen_at: ago(3_600_000), current_job_id: null },
        { worker_id: "pc", last_seen_at: ago(5_000), current_job_id: null },
      ],
      now,
    );

    expect(status).toEqual({ online: true, busy: false, lastSeen: new Date(ago(5_000)) });
  });

  it("has never been seen without heartbeats", () => {
    expect(workerStatus([], now)).toEqual({ online: false, busy: false, lastSeen: null });
  });
});
