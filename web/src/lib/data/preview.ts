/**
 * A light preview of a shared link, read on the phone without AI: Open Graph or
 * Twitter card tags, and oEmbed for YouTube. Anything hidden or failing stays
 * empty.
 */

import type { FetchLike } from "./http-backend";
import { withTimeout } from "./timeout";

export interface LinkPreview {
  title: string | null;
  thumbnail_url: string | null;
  author: string | null;
}

export const PREVIEW_TIMEOUT_MS = 5_000;
const MAX_HTML_CHARS = 512 * 1024;
const MAX_TITLE = 500;
const MAX_AUTHOR = 200;
const MAX_URL = 2000;
const EMPTY: LinkPreview = { title: null, thumbnail_url: null, author: null };
const YOUTUBE_HOST = /^(?:(?:www|m|music)\.)?youtube\.com$|^youtu\.be$/;
const META_TAG = /<meta\b(?:[^>"']|"[^"]*"|'[^']*')*>/gi;
const ATTRIBUTE = /([a-z:_-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/gi;
const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };

export async function fetchPreview(url: string, fetchImpl: FetchLike): Promise<LinkPreview> {
  try {
    return await withTimeout(read(url, fetchImpl), PREVIEW_TIMEOUT_MS);
  } catch {
    return EMPTY;
  }
}

async function read(url: string, fetchImpl: FetchLike): Promise<LinkPreview> {
  const youtube = YOUTUBE_HOST.test(new URL(url).hostname);
  const target = youtube ? `https://www.youtube.com/oembed?url=${encodeURIComponent(url)}&format=json` : url;
  const response = await fetchImpl(target, { method: "GET" });
  if (!response.ok) return EMPTY;
  if (!youtube) return parsePreview((await response.text()).slice(0, MAX_HTML_CHARS), response.url || url);

  const data = (await response.json()) as { title?: unknown; author_name?: unknown; thumbnail_url?: unknown };
  return {
    title: clip(data.title, MAX_TITLE),
    author: clip(data.author_name, MAX_AUTHOR),
    thumbnail_url: webUrl(data.thumbnail_url, url),
  };
}

export function parsePreview(html: string, pageUrl: string): LinkPreview {
  const tags = new Map<string, string>();
  for (const [tag] of html.matchAll(META_TAG)) {
    const attributes: Record<string, string> = {};
    for (const [, name, double, single, bare] of tag.matchAll(ATTRIBUTE)) {
      attributes[name.toLowerCase()] = double ?? single ?? bare;
    }
    const key = (attributes.property ?? attributes.name)?.toLowerCase();
    const content = decode(attributes.content ?? "").trim();
    if (key && content && !tags.has(key)) tags.set(key, content);
  }
  // `article:author` is often a profile link, not a name.
  const author = [tags.get("author"), tags.get("article:author"), tags.get("og:site_name")].find(
    (value) => value && !/^https?:/i.test(value),
  );
  return {
    title: clip(tags.get("og:title") ?? tags.get("twitter:title"), MAX_TITLE),
    author: clip(author, MAX_AUTHOR),
    thumbnail_url: webUrl(tags.get("og:image") ?? tags.get("twitter:image"), pageUrl),
  };
}

function decode(text: string): string {
  return text.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);/gi, (whole, entity: string) => {
    if (entity[0] !== "#") return ENTITIES[entity.toLowerCase()] ?? whole;
    const code = /^#x/i.test(entity) ? parseInt(entity.slice(2), 16) : Number(entity.slice(1));
    return code <= 0x10ffff ? String.fromCodePoint(code) : whole;
  });
}

/** At most `max` characters, never half of one; the PC refuses broken text. */
function clip(value: unknown, max: number): string | null {
  if (typeof value !== "string") return null;
  return Array.from(wellFormed(value).trim()).slice(0, max).join("") || null;
}

/** Drops lone surrogates, which cannot be stored as UTF-8. */
function wellFormed(text: string): string {
  return text.replace(/\p{Surrogate}/gu, "");
}

/** An absolute http(s) address, or null. */
function webUrl(value: unknown, base: string): string | null {
  if (typeof value !== "string" || !value) return null;
  try {
    const url = new URL(wellFormed(value), base);
    return /^https?:$/.test(url.protocol) && url.href.length <= MAX_URL ? url.href : null;
  } catch {
    return null;
  }
}
