import { describe, expect, it } from "vitest";

import { detectPlatform, extractSharedUrl, safeNextPath } from "./shared-link";

describe("extractSharedUrl", () => {
  it("uses the url field when the sharing app fills it", () => {
    expect(extractSharedUrl({ url: "https://blog.example.com/post", text: "Read this" })).toBe(
      "https://blog.example.com/post",
    );
  });

  it("finds the link in the text field, where Android apps such as YouTube put it", () => {
    expect(extractSharedUrl({ text: "https://youtu.be/dQw4w9WgXcQ?si=abc" })).toBe(
      "https://youtu.be/dQw4w9WgXcQ?si=abc",
    );
  });

  it("finds a link surrounded by other words", () => {
    expect(
      extractSharedUrl({ text: "Look at this https://www.instagram.com/reel/C1abc/?igsh=x so good" }),
    ).toBe("https://www.instagram.com/reel/C1abc/?igsh=x");
  });

  it("drops punctuation that closes the sentence after the link", () => {
    expect(extractSharedUrl({ text: "Source: (https://example.com/a)." })).toBe(
      "https://example.com/a",
    );
  });

  it("keeps a closing parenthesis that belongs to the link", () => {
    expect(
      extractSharedUrl({ text: "https://en.wikipedia.org/wiki/Kura_(river) is long" }),
    ).toBe("https://en.wikipedia.org/wiki/Kura_(river)");
  });

  it("falls back to the title when it is the only field with a link", () => {
    expect(extractSharedUrl({ title: "https://example.com/from-title" })).toBe(
      "https://example.com/from-title",
    );
  });

  it("ignores a url field that is not http(s) and looks in the text", () => {
    expect(
      extractSharedUrl({ url: "content://media/1", text: "https://example.com/real" }),
    ).toBe("https://example.com/real");
  });

  it("returns null when nothing shared contains a link", () => {
    expect(extractSharedUrl({ title: "A note", text: "no link here" })).toBeNull();
    expect(extractSharedUrl({})).toBeNull();
  });
});

describe("safeNextPath", () => {
  it("keeps a path inside the app, query included", () => {
    expect(safeNextPath("/share?text=hello")).toBe("/share?text=hello");
  });

  it.each([
    ["an absolute URL", "https://evil.example.com"],
    ["a protocol-relative URL", "//evil.example.com"],
    ["a backslash trick", "/\\evil.example.com"],
    ["a tab the browser strips", "/\t/evil.example.com"],
    ["a line feed the browser strips", "/\n/evil.example.com"],
    ["a carriage return the browser strips", "/\r/evil.example.com"],
    ["a tab before a backslash", "/\t\\evil.example.com"],
    ["a relative path", "share"],
    ["nothing", null],
  ])("falls back to / for %s", (_label, input) => {
    expect(safeNextPath(input)).toBe("/");
  });

  it.each([
    "/share?text=hello",
    "/\t/evil.example.com",
    "/\n/evil.example.com",
    "/\t\\evil.example.com",
    "/%2F%2Fevil.example.com",
    "/.//evil.example.com",
  ])("never leaves this site, whatever %j becomes", (input) => {
    expect(new URL(safeNextPath(input), "http://localhost").origin).toBe("http://localhost");
  });
});

describe("detectPlatform", () => {
  it.each([
    ["Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 Chrome/131.0 Mobile", "android"],
    ["Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15", "ios"],
    ["Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) AppleWebKit/605.1.15", "ios"],
    ["Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0", "web"],
  ])("maps %s to %s", (userAgent, platform) => {
    expect(detectPlatform(userAgent)).toBe(platform);
  });
});
