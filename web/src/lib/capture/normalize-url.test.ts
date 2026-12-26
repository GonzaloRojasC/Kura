import { describe, expect, it } from "vitest";

import { InvalidUrlError, normalizeUrl } from "./normalize-url";

describe("normalizeUrl", () => {
  describe("tracking parameters", () => {
    it("removes utm_* parameters", () => {
      const { canonicalUrl } = normalizeUrl(
        "https://blog.example.com/post?utm_source=x&utm_medium=social&utm_campaign=launch",
      );

      expect(canonicalUrl).toBe("https://blog.example.com/post");
    });

    it("removes the YouTube si share parameter", () => {
      const { canonicalUrl } = normalizeUrl(
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&si=AbCdEf123",
      );

      expect(canonicalUrl).toBe("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
    });

    it("removes the Instagram igsh and igshid parameters", () => {
      expect(normalizeUrl("https://www.instagram.com/reel/C1abc/?igsh=MWQ1ZGUx").canonicalUrl).toBe(
        "https://www.instagram.com/p/C1abc/",
      );
      expect(normalizeUrl("https://www.instagram.com/p/C2xyz/?igshid=ZmY2").canonicalUrl).toBe(
        "https://www.instagram.com/p/C2xyz/",
      );
    });

    it("removes the Facebook fbclid parameter", () => {
      const { canonicalUrl } = normalizeUrl("https://example.com/article?id=7&fbclid=IwAR0abc");

      expect(canonicalUrl).toBe("https://example.com/article?id=7");
    });

    it("keeps parameters that identify the content", () => {
      const { canonicalUrl } = normalizeUrl("https://example.com/search?q=dbt&page=2&utm_source=x");

      expect(canonicalUrl).toBe("https://example.com/search?q=dbt&page=2");
    });
  });

  describe("YouTube links", () => {
    it("expands youtu.be short links to the watch URL", () => {
      const { canonicalUrl } = normalizeUrl("https://youtu.be/dQw4w9WgXcQ?si=AbCdEf123");

      expect(canonicalUrl).toBe("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
    });

    it("unifies m.youtube.com with www.youtube.com", () => {
      const { canonicalUrl } = normalizeUrl("https://m.youtube.com/watch?v=dQw4w9WgXcQ");

      expect(canonicalUrl).toBe("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
    });

    it("unifies youtube.com without www", () => {
      const { canonicalUrl } = normalizeUrl("https://youtube.com/watch?v=dQw4w9WgXcQ");

      expect(canonicalUrl).toBe("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
    });

    it("rejects a youtu.be link without a video id", () => {
      expect(() => normalizeUrl("https://youtu.be/")).toThrow(InvalidUrlError);
      expect(() => normalizeUrl("https://youtu.be")).toThrow(InvalidUrlError);
    });

    it("leaves other YouTube subdomains such as music.youtube.com alone", () => {
      const { canonicalUrl, source } = normalizeUrl("https://music.youtube.com/watch?v=abc&si=x");

      expect(canonicalUrl).toBe("https://music.youtube.com/watch?v=abc");
      expect(source).toBe("youtube");
    });

    it("maps every share variant of one video to the same canonical URL", () => {
      const variants = [
        "https://youtu.be/dQw4w9WgXcQ?si=one",
        "https://m.youtube.com/watch?v=dQw4w9WgXcQ&si=two",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&utm_source=share",
      ];

      const canonical = new Set(variants.map((url) => normalizeUrl(url).canonicalUrl));

      expect([...canonical]).toEqual(["https://www.youtube.com/watch?v=dQw4w9WgXcQ"]);
    });
  });

  describe("source detection", () => {
    it.each([
      ["https://www.youtube.com/watch?v=abc", "youtube"],
      ["https://youtu.be/abc", "youtube"],
      ["https://www.tiktok.com/@user/video/123", "tiktok"],
      ["https://vm.tiktok.com/ZMabc/", "tiktok"],
      ["https://www.instagram.com/reel/abc/", "instagram"],
      ["https://www.facebook.com/watch?v=123", "facebook"],
      ["https://fb.watch/abc/", "facebook"],
      ["https://x.com/user/status/123", "x"],
      ["https://twitter.com/user/status/123", "x"],
      ["https://www.linkedin.com/posts/user_activity-123", "linkedin"],
      ["https://lnkd.in/p/eHsmD-Vt", "linkedin"],
      ["https://t.co/AbC123", "x"],
      ["https://es.pinterest.com/pin/123/", "pinterest"],
      ["https://pin.it/abc", "pinterest"],
      ["https://medium.com/@user/some-post", "article"],
    ])("detects %s as %s", (url, source) => {
      expect(normalizeUrl(url).source).toBe(source);
    });

    it("does not mistake look-alike domains for known sources", () => {
      expect(normalizeUrl("https://notyoutube.com/watch?v=abc").source).toBe("article");
    });
  });

  describe("input validation", () => {
    it("trims surrounding whitespace", () => {
      expect(normalizeUrl("  https://example.com/a  ").canonicalUrl).toBe("https://example.com/a");
    });

    it.each(["", "not a url", "ftp://example.com/file", "javascript:alert(1)"])(
      "rejects %j",
      (input) => {
        expect(() => normalizeUrl(input)).toThrow(InvalidUrlError);
      },
    );

    it.each([
      ["a NUL character", "https://example.com/a\u0000b"],
      ["a control character", "https://example.com/a\u0007b"],
      ["a lone surrogate", "https://example.com/\ud800"],
    ])("rejects a URL with %s", (_label, input) => {
      expect(() => normalizeUrl(input)).toThrow(InvalidUrlError);
    });

    it("rejects URLs longer than 2048 characters", () => {
      const base = "https://example.com/";

      expect(() => normalizeUrl(base + "a".repeat(2048 - base.length))).not.toThrow();
      expect(() => normalizeUrl(base + "a".repeat(2049 - base.length))).toThrow(InvalidUrlError);
    });

    it("rejects URLs with embedded credentials", () => {
      expect(() => normalizeUrl("https://user:secret@example.com/x")).toThrow(InvalidUrlError);
    });
  });

  describe("same content on one platform is one canonical URL", () => {
    it.each([
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
      "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=10s&list=PL1",
      "https://www.youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
      "https://youtube.com/shorts/dQw4w9WgXcQ?si=x",
      "https://m.youtube.com/shorts/dQw4w9WgXcQ",
      "https://www.youtube.com/live/dQw4w9WgXcQ",
      "https://www.youtube.com/embed/dQw4w9WgXcQ",
      "https://youtu.be/dQw4w9WgXcQ?t=3",
    ])("YouTube %s is the watch URL", (url) => {
      expect(normalizeUrl(url).canonicalUrl).toBe("https://www.youtube.com/watch?v=dQw4w9WgXcQ");
    });

    it("keeps YouTube pages that are not a video", () => {
      expect(normalizeUrl("https://www.youtube.com/@channel/videos").canonicalUrl).toBe(
        "https://www.youtube.com/@channel/videos",
      );
    });

    it.each([
      "https://www.instagram.com/p/C1abc/",
      "https://instagram.com/reel/C1abc/?igsh=x",
      "https://www.instagram.com/reels/C1abc",
      "https://www.instagram.com/tv/C1abc/?utm_source=ig",
      "https://www.instagram.com/someone/reel/C1abc/",
    ])("Instagram %s is the post URL", (url) => {
      expect(normalizeUrl(url).canonicalUrl).toBe("https://www.instagram.com/p/C1abc/");
    });

    it("keeps Instagram profiles", () => {
      expect(normalizeUrl("https://www.instagram.com/someone/").canonicalUrl).toBe("https://www.instagram.com/someone/");
    });

    it("drops the query of TikTok video links", () => {
      expect(
        normalizeUrl("https://www.tiktok.com/@user/video/7300000000000000000?is_from_webapp=1&sender_device=pc").canonicalUrl,
      ).toBe("https://www.tiktok.com/@user/video/7300000000000000000");
      expect(normalizeUrl("https://m.tiktok.com/@user/video/7300000000000000000").canonicalUrl).toBe(
        "https://www.tiktok.com/@user/video/7300000000000000000",
      );
    });

    it.each([
      "https://x.com/user/status/1700000000000000000",
      "https://twitter.com/user/status/1700000000000000000?s=20",
      "https://mobile.twitter.com/someone_else/status/1700000000000000000",
      "https://x.com/i/web/status/1700000000000000000",
    ])("X %s is one post URL", (url) => {
      expect(normalizeUrl(url).canonicalUrl).toBe("https://x.com/i/status/1700000000000000000");
    });

    it("leaves short links that need a redirect as they are", () => {
      expect(normalizeUrl("https://vm.tiktok.com/ZMabc/").canonicalUrl).toBe("https://vm.tiktok.com/ZMabc/");
    });

    it("keeps the same content on two platforms as two links", () => {
      expect(normalizeUrl("https://www.youtube.com/shorts/abc123").canonicalUrl).not.toBe(
        normalizeUrl("https://www.tiktok.com/@user/video/123").canonicalUrl,
      );
    });
  });

  it.each([
    "https://www.instagram.com/reels/audio/1234567890/",
    "https://www.youtube.com/embed/videoseries?list=PL123",
    "https://www.youtube.com/embed/live_stream?channel=UC123",
  ])("keeps %s, which only looks like one piece of content", (url) => {
    expect(normalizeUrl(url).canonicalUrl).toBe(url);
  });
});
