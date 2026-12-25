import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { startAutoSync } from "./auto-sync";

function setup(sync: () => Promise<unknown> = async () => undefined) {
  const calls = vi.fn(sync);
  let visible = true;
  let resume = () => {};
  let reconnect = () => {};
  const stopResume = vi.fn();
  const stopReconnect = vi.fn();
  const auto = startAutoSync({
    sync: calls,
    isVisible: () => visible,
    onResume: (run) => ((resume = run), stopResume),
    onReconnect: (run) => ((reconnect = run), stopReconnect),
  });
  return {
    auto,
    calls,
    stopResume,
    stopReconnect,
    resume: () => resume(),
    reconnect: () => reconnect(),
    hide: () => (visible = false),
  };
}

const flush = () => vi.advanceTimersByTimeAsync(0);

describe("startAutoSync", () => {
  beforeEach(() => void vi.useFakeTimers());
  afterEach(() => void vi.useRealTimers());

  it("syncs on open, resume, reconnect and every 60 s while visible", async () => {
    const ctx = setup();
    await flush();
    expect(ctx.calls).toHaveBeenCalledTimes(1);
    ctx.resume();
    await flush();
    ctx.reconnect();
    await flush();
    expect(ctx.calls).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(60_000);
    expect(ctx.calls).toHaveBeenCalledTimes(4);
    ctx.hide();
    await vi.advanceTimersByTimeAsync(120_000);
    expect(ctx.calls).toHaveBeenCalledTimes(4);
  });

  it("never overlaps: triggers during a run cause one more run afterwards", async () => {
    const running: (() => void)[] = [];
    const ctx = setup(() => new Promise<void>((done) => running.push(done)));
    ctx.resume();
    ctx.reconnect();
    ctx.auto.trigger();
    await flush();
    expect(ctx.calls).toHaveBeenCalledTimes(1);
    running[0]();
    await flush();
    expect(ctx.calls).toHaveBeenCalledTimes(2);
    running[1]();
    await flush();
    expect(ctx.calls).toHaveBeenCalledTimes(2);
  });

  it("keeps going after a failed sync and stops everything when told", async () => {
    const ctx = setup(async () => {
      throw new Error("offline");
    });
    await flush();
    ctx.resume();
    await flush();
    expect(ctx.calls).toHaveBeenCalledTimes(2);
    ctx.auto.stop();
    ctx.resume();
    await vi.advanceTimersByTimeAsync(120_000);
    expect(ctx.calls).toHaveBeenCalledTimes(2);
    expect(ctx.stopResume).toHaveBeenCalled();
    expect(ctx.stopReconnect).toHaveBeenCalled();
  });
});
