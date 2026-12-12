import { describe, expect, it, vi } from "vitest";

import { oncePerKey } from "./once-per-key";

describe("oncePerKey", () => {
  it("runs once for concurrent callers with the same key and shares the result", async () => {
    const run = vi.fn(async (key: string) => `done:${key}`);
    const capture = oncePerKey(run, () => true);

    const results = await Promise.all([capture.get("a"), capture.get("a"), capture.get("a")]);

    expect(results).toEqual(["done:a", "done:a", "done:a"]);
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("keeps a final result, so a later caller does not run again", async () => {
    const run = vi.fn(async () => "saved");
    const capture = oncePerKey(run, (result) => result === "saved");

    await capture.get("a");
    await capture.get("a");

    expect(run).toHaveBeenCalledTimes(1);
  });

  it("runs again after a result that is not final, such as needing to sign in", async () => {
    const run = vi.fn().mockResolvedValueOnce("login").mockResolvedValueOnce("saved");
    const capture = oncePerKey(run, (result) => result === "saved");

    expect(await capture.get("a")).toBe("login");
    expect(await capture.get("a")).toBe("saved");
    expect(run).toHaveBeenCalledTimes(2);
  });

  it("runs again after forget, for an explicit retry", async () => {
    const run = vi.fn(async () => "saved");
    const capture = oncePerKey(run, () => true);

    await capture.get("a");
    capture.forget("a");
    await capture.get("a");

    expect(run).toHaveBeenCalledTimes(2);
  });

  it("runs separately for different keys", async () => {
    const run = vi.fn(async (key: string) => key);
    const capture = oncePerKey(run, () => true);

    await Promise.all([capture.get("a"), capture.get("b")]);

    expect(run).toHaveBeenCalledTimes(2);
  });

  it("runs again after the attempt throws", async () => {
    const run = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce("saved");
    const capture = oncePerKey(run, () => true);

    await expect(capture.get("a")).rejects.toThrow("offline");
    expect(await capture.get("a")).toBe("saved");
  });
});
