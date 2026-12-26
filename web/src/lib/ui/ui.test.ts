import { describe, expect, it } from "vitest";

import { coverTone, hostOf, siteInitial, COVER_TONES } from "./cover";
import { topTags } from "./tags";
import { tileShape } from "./tile";
import { withoutBars } from "@/app/library/ui/thumb";
import { inWindow, relativeTime } from "./time";

describe("tileShape", () => {
  it("makes YouTube videos wide", () => {
    expect(tileShape({ url: "https://www.youtube.com/watch?v=abc", source: "youtube" })).toBe("wide");
    expect(tileShape({ url: "https://youtu.be/abc", source: "youtube" })).toBe("wide");
  });

  it("makes vertical videos tall", () => {
    expect(tileShape({ url: "https://www.youtube.com/shorts/abc", source: "youtube" })).toBe("tall");
    expect(tileShape({ url: "https://www.tiktok.com/@a/video/1", source: "tiktok" })).toBe("tall");
    expect(tileShape({ url: "https://www.instagram.com/reel/abc/", source: "instagram" })).toBe("tall");
    expect(tileShape({ url: "https://www.instagram.com/reels/abc/", source: "instagram" })).toBe("tall");
    expect(tileShape({ url: "https://www.facebook.com/reel/1", source: "facebook" })).toBe("tall");
    expect(tileShape({ url: "https://fb.watch/abc", source: "facebook" })).toBe("tall");
    expect(tileShape({ url: "https://www.pinterest.com/pin/1/", source: "pinterest" })).toBe("tall");
  });

  it("makes articles text tiles", () => {
    expect(tileShape({ url: "https://martinfowler.com/x.html", source: "article" })).toBe("article");
  });

  it("follows the real shape of the kept image when the PC knows it", () => {
    const of = (ratio: number, source = "article") => tileShape({ url: "https://a.dev/x", source, metadata: { thumb_ratio: ratio } });
    expect(of(1.6)).toBe("wide");
    expect(of(1.778, "youtube")).toBe("wide");
    expect(of(0.5625, "facebook")).toBe("tall");
    expect(of(1)).toBe("square");
    expect(tileShape({ url: "https://a.dev/x", source: "article", metadata: { thumb_ratio: "x" } })).toBe("article");
  });

  it("makes everything else square", () => {
    expect(tileShape({ url: "https://www.instagram.com/p/abc/", source: "instagram" })).toBe("square");
    expect(tileShape({ url: "https://x.com/a/status/1", source: "x" })).toBe("square");
    expect(tileShape({ url: "https://www.linkedin.com/posts/a", source: "linkedin" })).toBe("square");
  });
});

describe("relativeTime", () => {
  const now = new Date("2026-12-25T12:00:00Z");
  const ago = (ms: number) => new Date(now.getTime() - ms).toISOString();
  const MIN = 60_000;
  const HOUR = 60 * MIN;
  const DAY = 24 * HOUR;

  it("says how long ago in Spanish", () => {
    expect(relativeTime(ago(20_000), now)).toBe("recién");
    expect(relativeTime(ago(5 * MIN), now)).toBe("hace 5 min");
    expect(relativeTime(ago(3 * HOUR), now)).toBe("hace 3 h");
    expect(relativeTime(ago(30 * HOUR), now)).toBe("ayer");
    expect(relativeTime(ago(4 * DAY), now)).toBe("hace 4 días");
    expect(relativeTime(ago(15 * DAY), now)).toBe("hace 2 sem");
    expect(relativeTime(ago(95 * DAY), now)).toBe("hace 3 meses");
  });

  it("treats future or invalid dates as just now", () => {
    expect(relativeTime(new Date(now.getTime() + HOUR).toISOString(), now)).toBe("recién");
    expect(relativeTime("not a date", now)).toBe("recién");
  });

  it("keeps items inside a time window", () => {
    expect(inWindow(ago(3 * DAY), "week", now)).toBe(true);
    expect(inWindow(ago(8 * DAY), "week", now)).toBe(false);
    expect(inWindow(ago(20 * DAY), "month", now)).toBe(true);
    expect(inWindow(ago(40 * DAY), "month", now)).toBe(false);
    expect(inWindow(ago(400 * DAY), "all", now)).toBe(true);
  });
});

describe("cover", () => {
  it("picks the same warm tone for the same site", () => {
    const tone = coverTone("martinfowler.com");
    expect(COVER_TONES).toContainEqual(tone);
    expect(coverTone("martinfowler.com")).toEqual(tone);
  });

  it("reads the host and initial without www", () => {
    expect(hostOf("https://www.dev.to/a")).toBe("dev.to");
    expect(siteInitial("https://www.dev.to/a")).toBe("D");
    expect(hostOf("not a url")).toBe("");
    expect(siteInitial("not a url")).toBe("?");
  });
});

describe("topTags", () => {
  it("orders tags by use, then by name, and keeps the first n", () => {
    const items = [{ tags: ["b", "a"] }, { tags: ["a", "c"] }, { tags: ["c", "a"] }, { tags: ["d"] }];
    expect(topTags(items, 3)).toEqual(["a", "c", "b"]);
  });
});

describe("withoutBars", () => {
  it("swaps YouTube's barred 4:3 frame for the 16:9 one and leaves other images alone", () => {
    expect(withoutBars("https://i.ytimg.com/vi/XJi8gW2Nx8U/hqdefault.jpg")).toBe("https://i.ytimg.com/vi/XJi8gW2Nx8U/mqdefault.jpg");
    expect(withoutBars("https://cdn.example.com/hqdefault.jpg")).toBe("https://cdn.example.com/hqdefault.jpg");
    expect(withoutBars(null)).toBeNull();
  });
});

describe("isPinShortcut", () => {
  it("is Ctrl+S or Cmd+S and nothing else", async () => {
    const { isPinShortcut } = await import("@/app/library/ui/sidebar");
    const key = (k: string, mods: Partial<{ ctrlKey: boolean; metaKey: boolean; altKey: boolean; shiftKey: boolean }> = {}) =>
      isPinShortcut({ key: k, ctrlKey: false, metaKey: false, altKey: false, shiftKey: false, ...mods });
    expect(key("s", { ctrlKey: true })).toBe(true);
    expect(key("S", { metaKey: true })).toBe(true);
    expect(key("s")).toBe(false);
    expect(key("s", { ctrlKey: true, shiftKey: true })).toBe(false);
    expect(key("a", { ctrlKey: true })).toBe(false);
  });
});
