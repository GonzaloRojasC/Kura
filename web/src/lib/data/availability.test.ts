import { describe, expect, it } from "vitest";

import { availability } from "./availability";

describe("availability", () => {
  it("is unavailable when the PC could not capture a private or deleted page", () => {
    expect(availability({ status: "failed", metadata: { availability: "unavailable" } })).toBe("unavailable");
  });

  it("is removed when the source was deleted after it was saved", () => {
    expect(availability({ status: "done", metadata: { availability: "removed" } })).toBe("removed");
  });

  it("is null for a normal link or an unknown value", () => {
    expect(availability({ status: "done", metadata: {} })).toBeNull();
    expect(availability({ status: "done", metadata: { availability: "maybe" } })).toBeNull();
  });

  it("ignores a stale unavailable flag once the link is being processed again", () => {
    expect(availability({ status: "pending", metadata: { availability: "unavailable" } })).toBeNull();
  });
});
