import { describe, expect, it } from "vitest";

import { normalizeAddress } from "./pc-settings";

describe("normalizeAddress", () => {
  it("adds http and the default port to a bare Tailscale IP", () => {
    expect(normalizeAddress("100.101.102.103")).toBe("http://100.101.102.103:8765");
  });

  it("keeps an explicit port and drops trailing slashes and spaces", () => {
    expect(normalizeAddress("  100.64.0.7:9000/  ")).toBe("http://100.64.0.7:9000");
  });

  it("keeps a full URL as given", () => {
    expect(normalizeAddress("http://my-pc.tailnet.ts.net:8765")).toBe("http://my-pc.tailnet.ts.net:8765");
  });

  it("returns null for blank or unusable input", () => {
    expect(normalizeAddress("   ")).toBeNull();
    expect(normalizeAddress("ftp://pc")).toBeNull();
  });
});
