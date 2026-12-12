/**
 * Helpers for the Web Share Target flow: the OS opens /share with whatever the
 * sharing app sent, and we need the link out of it.
 */

export interface SharedFields {
  title?: string | null;
  text?: string | null;
  url?: string | null;
}

export type Platform = "android" | "ios" | "web";

const URL_PATTERN = /https?:\/\/[^\s<>"']+/i;
/** Characters that usually end a sentence rather than the link itself. */
const TRAILING_PUNCTUATION = ".,;:!?)]}";
/** Browsers silently drop tabs and newlines in URLs, so "/\t/evil" becomes "//evil". */
const UNSAFE_PATH_CHARACTERS = /[\u0000-\u001f\u007f\\]/;
const PLACEHOLDER_ORIGIN = "http://kura.invalid";

/**
 * Returns the first http(s) link found in the url, text or title fields, in that
 * order. Many Android apps leave `url` empty and put the link inside `text`.
 */
export function extractSharedUrl(fields: SharedFields): string | null {
  for (const value of [fields.url, fields.text, fields.title]) {
    const match = value?.match(URL_PATTERN);
    if (match) {
      return trimTrailingPunctuation(match[0]);
    }
  }
  return null;
}

/** A ")" that closes a "(" inside the link, as in Wikipedia URLs, stays. */
function trimTrailingPunctuation(url: string): string {
  let end = url.length;
  while (end > 0 && TRAILING_PUNCTUATION.includes(url[end - 1])) {
    if (url[end - 1] === ")") {
      const kept = url.slice(0, end);
      const opened = kept.split("(").length - 1;
      const closed = kept.split(")").length - 1;
      if (opened >= closed) break;
    }
    end -= 1;
  }
  return url.slice(0, end);
}

/** Where to go after signing in: only paths inside this app, never another site. */
export function safeNextPath(next: string | null | undefined): string {
  if (
    !next ||
    !next.startsWith("/") ||
    next.startsWith("//") ||
    UNSAFE_PATH_CHARACTERS.test(next)
  ) {
    return "/";
  }
  // Last line of defense: resolve it the way the browser will.
  if (new URL(next, PLACEHOLDER_ORIGIN).origin !== PLACEHOLDER_ORIGIN) {
    return "/";
  }
  return next;
}

export function detectPlatform(userAgent: string): Platform {
  if (/android/i.test(userAgent)) return "android";
  if (/iphone|ipad|ipod/i.test(userAgent)) return "ios";
  return "web";
}
