import { describe, expect, it } from "vitest";

import { sharedUrl } from "./share";

describe("sharedUrl", () => {
  it("takes a plain shared link", () => {
    expect(sharedUrl({ title: "", texts: ["https://youtu.be/abc"], files: [] })).toBe("https://youtu.be/abc");
  });

  it("finds the link inside text a browser or app adds around it", () => {
    expect(
      sharedUrl({ title: "A video", texts: ["Watch this: https://www.youtube.com/watch?v=abc&t=3 (great!)"], files: [] }),
    ).toBe("https://www.youtube.com/watch?v=abc&t=3");
  });

  it("falls back to the title and ignores shares without a link", () => {
    expect(sharedUrl({ title: "https://example.com/a", texts: [], files: [] })).toBe("https://example.com/a");
    expect(sharedUrl({ title: "hello", texts: ["no link here"], files: [] })).toBeNull();
  });
});
