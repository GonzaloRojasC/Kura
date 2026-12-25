import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchPreview, parsePreview } from "./preview";

const EMPTY = { title: null, thumbnail_url: null, author: null };

describe("parsePreview", () => {
  it("reads Open Graph tags, decodes entities and resolves a relative image", () => {
    const html = `<head>
      <meta content="A &amp; B &#39;quoted&#x27;" property="og:title">
      <meta property='og:image' content='/img/a.png'/>
      <meta name="author" content="Ana > Bo">
      <meta property="og:site_name" content="Site"></head>`;
    expect(parsePreview(html, "https://example.com/p/1")).toEqual({
      title: "A & B 'quoted'",
      thumbnail_url: "https://example.com/img/a.png",
      author: "Ana > Bo",
    });
  });

  it("falls back to Twitter card tags and the site name, skipping an author link", () => {
    const html = `<meta name="twitter:title" content="T"><meta name="twitter:image" content="https://cdn.example.com/i.jpg">
      <meta property="article:author" content="https://facebook.com/x"><meta property="og:site_name" content="Site">`;
    expect(parsePreview(html, "https://example.com")).toEqual({
      title: "T",
      thumbnail_url: "https://cdn.example.com/i.jpg",
      author: "Site",
    });
  });

  it("stays empty when the page hides everything or the image is not http", () => {
    expect(parsePreview("<title>Login</title>", "https://example.com")).toEqual(EMPTY);
    expect(parsePreview('<meta property="og:image" content="data:image/png;base64,AA">', "https://example.com")).toEqual(EMPTY);
  });

  it("limits the length of what it keeps", () => {
    const html = `<meta property="og:title" content="${"x".repeat(2000)}">`;
    expect(parsePreview(html, "https://example.com").title).toHaveLength(500);
  });
});

describe("a bounded read, in linear time", () => {
  const tag = (title: string) => `<meta property="og:title" content="${title}">`;

  it("reads tags anywhere in the first 512 KiB, the first one winning", () => {
    const late = `<head><script>var s="</head>"</script><style>${"a".repeat(70_000)}</style>${tag("T")}</head>`;
    expect(parsePreview(late, "https://x.test/").title).toBe("T");
    expect(parsePreview(`<head>${tag("Head")}</head>${tag("Body")}`, "https://x.test/").title).toBe("Head");
    expect(parsePreview(`<body>${tag("Body")}</body>`, "https://x.test/").title).toBe("Body");
    const far = `${" ".repeat(512 * 1024)}${tag("Far")}`;
    expect(parsePreview(far, "https://x.test/")).toEqual(EMPTY);
  });

  it("reads loosely written tags", () => {
    const html = `<META\n  CONTENT = Bare\n  property = "og:title" /><meta name=author content='A "B"'/>`;
    expect(parsePreview(html, "https://x.test/")).toMatchObject({ title: "Bare", author: 'A "B"' });
  });

  it.each([
    ["unterminated openings", "<meta ".repeat(11_000)],
    ["unterminated quotes", '<meta a="'.repeat(7_300)],
    ["a huge attribute name", `<meta ${"a".repeat(60 * 1024)}>`],
    ["huge whitespace", `<meta a${" ".repeat(60 * 1024)}>`],
    ["ampersands in a value", `<meta property="og:title" content="${"&a".repeat(30_000)}">`],
  ])("stays fast with %s", (_name, html) => {
    const started = performance.now();
    parsePreview(html.repeat(8).slice(0, 512 * 1024), "https://x.test/");
    expect(performance.now() - started).toBeLessThan(200);
  });
});

describe("text the PC can store", () => {
  it("never clips a title into half a character", () => {
    const html = `<meta property="og:title" content="${"a".repeat(499)}\u{1F600}">`;
    const { title } = parsePreview(html, "https://x.test/");
    expect(() => encodeURIComponent(title!)).not.toThrow();
  });

  it("drops lone surrogates from every field", () => {
    const html = `<meta property="og:title" content="a&#xD800;b"><meta name="author" content="&#xDFFF;Ana">
      <meta property="og:image" content="https://x.test/&#xD800;.png">`;
    expect(parsePreview(html, "https://x.test/")).toEqual({
      title: "ab",
      author: "Ana",
      thumbnail_url: "https://x.test/.png",
    });
  });
});

describe("fetchPreview", () => {
  afterEach(() => void vi.useRealTimers());

  it("uses YouTube's oEmbed endpoint", async () => {
    const fetch = vi.fn(async () =>
      new Response(JSON.stringify({ title: "Video", author_name: "Channel", thumbnail_url: "https://i.ytimg.com/a.jpg" })),
    );
    for (const url of ["https://youtu.be/abc", "https://m.youtube.com/watch?v=abc"]) {
      expect(await fetchPreview(url, fetch)).toEqual({
        title: "Video",
        author: "Channel",
        thumbnail_url: "https://i.ytimg.com/a.jpg",
      });
      expect(fetch).toHaveBeenLastCalledWith(
        `https://www.youtube.com/oembed?url=${encodeURIComponent(url)}&format=json`,
        expect.anything(),
      );
    }
  });

  it("reads the page itself otherwise", async () => {
    const fetch = vi.fn(async () => new Response('<meta property="og:title" content="Page">'));
    expect(await fetchPreview("https://example.com/a", fetch)).toMatchObject({ title: "Page" });
  });

  it("is empty on an error status, a network failure or a slow page", async () => {
    expect(await fetchPreview("https://example.com", async () => new Response("no", { status: 403 }))).toEqual(EMPTY);
    expect(
      await fetchPreview("https://example.com", async () => {
        throw new TypeError("offline");
      }),
    ).toEqual(EMPTY);
    vi.useFakeTimers();
    const slow = fetchPreview("https://example.com", () => new Promise<Response>(() => {}));
    await vi.advanceTimersByTimeAsync(5_000);
    expect(await slow).toEqual(EMPTY);
  });
});
