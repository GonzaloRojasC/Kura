/** Pulls the link out of what another app shared to Kura. */

export interface SharedContent {
  title: string;
  texts: string[];
  files: unknown[];
}

const URL_PATTERN = /https?:\/\/[^\s<>"']+/i;
// Punctuation that usually follows a link in prose, not part of it.
const TRAILING = /[)\]}.,;:!?]+$/;

/** The first http(s) link in the shared text (then the title), or null. */
export function sharedUrl(share: SharedContent): string | null {
  for (const text of [...share.texts, share.title]) {
    const found = URL_PATTERN.exec(text ?? "");
    if (found) return found[0].replace(TRAILING, "");
  }
  return null;
}
