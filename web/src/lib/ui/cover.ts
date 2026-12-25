/** The generated cover of links without a thumbnail: a warm tone per site and its initial. */
export interface CoverTone {
  base: string;
  accent: string;
}

export const COVER_TONES: CoverTone[] = [
  { base: "#5a1d08", accent: "#ff5500" },
  { base: "#4a1410", accent: "#e0442a" },
  { base: "#4d2a12", accent: "#ffb37a" },
  { base: "#3e1a22", accent: "#ff7a59" },
  { base: "#33261a", accent: "#e8a96f" },
];

/** The same site always gets the same tone. */
export function coverTone(host: string): CoverTone {
  let sum = 0;
  for (const char of host) sum += char.codePointAt(0) ?? 0;
  return COVER_TONES[sum % COVER_TONES.length];
}

/** The host without "www.", or "" when the URL cannot be read. */
export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
}

/** The site's first letter, uppercase, for the cover. */
export function siteInitial(url: string): string {
  return hostOf(url).charAt(0).toUpperCase() || "?";
}
