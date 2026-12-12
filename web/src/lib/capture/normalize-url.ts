/**
 * Turns a shared link into its canonical form so the same content is saved
 * once, no matter which app or device shared it.
 */

export type Source =
  | "youtube"
  | "tiktok"
  | "instagram"
  | "facebook"
  | "x"
  | "linkedin"
  | "pinterest"
  | "article";

export interface NormalizedUrl {
  canonicalUrl: string;
  source: Source;
}

export class InvalidUrlError extends Error {
  constructor(input: string) {
    super(`Not a valid http(s) URL: ${JSON.stringify(input)}`);
    this.name = "InvalidUrlError";
  }
}

/** Longer URLs are almost always junk; browsers and proxies cap around this size too. */
export const MAX_URL_LENGTH = 2048;

/** ASCII control characters, including NUL, which Postgres text cannot store. */
const CONTROL_CHARACTERS = /[\u0000-\u001f\u007f]/;

/** Parameters added by share sheets and ad trackers; they never change the content. */
const TRACKING_PARAMS = new Set(["si", "igsh", "igshid", "fbclid"]);
const TRACKING_PREFIXES = ["utm_"];

/** Registrable domains per source; subdomains (m., www., es.) match too. */
const SOURCE_DOMAINS: Record<Exclude<Source, "article">, string[]> = {
  youtube: ["youtube.com", "youtu.be"],
  tiktok: ["tiktok.com"],
  instagram: ["instagram.com"],
  facebook: ["facebook.com", "fb.watch"],
  x: ["x.com", "twitter.com"],
  linkedin: ["linkedin.com"],
  pinterest: ["pinterest.com", "pin.it"],
};

export function normalizeUrl(input: string): NormalizedUrl {
  const url = parseHttpUrl(input);

  for (const key of [...url.searchParams.keys()]) {
    if (TRACKING_PARAMS.has(key) || TRACKING_PREFIXES.some((prefix) => key.startsWith(prefix))) {
      url.searchParams.delete(key);
    }
  }

  const source = detectSource(url.hostname);
  if (source === "youtube") {
    canonicalizeYouTube(url, input);
  }

  return { canonicalUrl: url.toString(), source };
}

function parseHttpUrl(input: string): URL {
  const trimmed = input.trim();
  if (
    trimmed.length > MAX_URL_LENGTH ||
    CONTROL_CHARACTERS.test(trimmed) ||
    !trimmed.isWellFormed()
  ) {
    throw new InvalidUrlError(input);
  }

  let url: URL;
  try {
    url = new URL(trimmed);
  } catch {
    throw new InvalidUrlError(input);
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new InvalidUrlError(input);
  }
  // Shared links never carry credentials; refuse to store them.
  if (url.username || url.password) {
    throw new InvalidUrlError(input);
  }
  return url;
}

function detectSource(hostname: string): Source {
  const host = hostname.toLowerCase();
  for (const [source, domains] of Object.entries(SOURCE_DOMAINS)) {
    if (domains.some((domain) => matchesDomain(host, domain))) {
      return source as Source;
    }
  }
  // Pinterest also serves country domains such as pinterest.es or pinterest.com.mx.
  if (/(^|\.)pinterest\.[a-z.]+$/.test(host)) {
    return "pinterest";
  }
  return "article";
}

function matchesDomain(host: string, domain: string): boolean {
  return host === domain || host.endsWith(`.${domain}`);
}

/** Hosts that serve the main YouTube site; others (music.youtube.com) stay as they are. */
const YOUTUBE_MAIN_HOSTS = new Set(["youtube.com", "m.youtube.com", "youtu.be"]);

/** youtu.be/ID, m.youtube.com and youtube.com all become www.youtube.com. */
function canonicalizeYouTube(url: URL, input: string): void {
  const host = url.hostname.toLowerCase();
  if (host === "youtu.be") {
    const videoId = url.pathname.slice(1).split("/")[0];
    if (!videoId) {
      throw new InvalidUrlError(input);
    }
    const params = new URLSearchParams(url.searchParams);
    url.pathname = "/watch";
    url.search = "";
    url.searchParams.set("v", videoId);
    params.forEach((value, key) => url.searchParams.append(key, value));
  }
  if (YOUTUBE_MAIN_HOSTS.has(host)) {
    url.hostname = "www.youtube.com";
  }
}
