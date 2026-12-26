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
const TRACKING_PARAMS = new Set(["si", "igsh", "igshid", "fbclid", "rcm", "rdid", "share_url", "evlk", "mibextid"]);
const TRACKING_PREFIXES = ["utm_"];

/** Registrable domains per source; subdomains (m., www., es.) match too. */
const SOURCE_DOMAINS: Record<Exclude<Source, "article">, string[]> = {
  youtube: ["youtube.com", "youtu.be"],
  tiktok: ["tiktok.com"],
  instagram: ["instagram.com"],
  facebook: ["facebook.com", "fb.watch"],
  x: ["x.com", "twitter.com", "t.co"],
  linkedin: ["linkedin.com", "lnkd.in"],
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
  const host = url.hostname.toLowerCase();
  if (source === "youtube") {
    canonicalizeYouTube(url, input);
  } else if (source === "instagram") {
    const code = INSTAGRAM_POST.exec(url.pathname)?.[1];
    if (code) return { canonicalUrl: `https://www.instagram.com/p/${code}/`, source };
  } else if (source === "tiktok" && !SHORT_HOSTS.has(host)) {
    const video = TIKTOK_VIDEO.exec(url.pathname)?.[0];
    if (video) return { canonicalUrl: `https://www.tiktok.com${video}`, source };
  } else if (source === "x") {
    const status = X_STATUS.exec(url.pathname)?.[1];
    if (status) return { canonicalUrl: `https://x.com/i/status/${status}`, source };
  }

  return { canonicalUrl: url.toString(), source };
}

// Paths that name one piece of content; the captured group identifies it.
/** A YouTube video id is 11 characters; embed/videoseries and embed/live_stream are not videos. */
const YOUTUBE_VIDEO_PATH = /^\/(?:shorts|live|embed|v)\/(?!videoseries|live_stream)([\w-]{11})(?:\/|$)/;
/** reels/audio/<id> is an audio page, not a post. */
const INSTAGRAM_POST = /^\/(?:[\w.]+\/)?(?:p|reels?|tv)\/(?!audio\/)([\w-]+)\/?$/;
const TIKTOK_VIDEO = /^\/@[^/]+\/video\/\d+/;
const X_STATUS = /^\/(?:\w+|i\/web)\/status(?:es)?\/(\d+)/;
/** Share links that only reveal the video after a redirect; the PC resolves them. */
const SHORT_HOSTS = new Set(["vm.tiktok.com", "vt.tiktok.com"]);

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
const YOUTUBE_MAIN_HOSTS = new Set(["www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be"]);

/** Every link to one video becomes www.youtube.com/watch?v=ID; other YouTube pages only change host. */
function canonicalizeYouTube(url: URL, input: string): void {
  const host = url.hostname.toLowerCase();
  if (!YOUTUBE_MAIN_HOSTS.has(host)) return;
  let video: string | null | undefined;
  if (host === "youtu.be") {
    video = url.pathname.slice(1).split("/")[0];
    if (!video) throw new InvalidUrlError(input);
  } else if (url.pathname === "/watch") {
    video = url.searchParams.get("v");
  } else {
    video = YOUTUBE_VIDEO_PATH.exec(url.pathname)?.[1];
  }
  url.hostname = "www.youtube.com";
  if (video) {
    // One video is one item, whatever the start time, playlist or share link.
    url.pathname = "/watch";
    url.search = "";
    url.hash = "";
    url.searchParams.set("v", video);
  }
}
