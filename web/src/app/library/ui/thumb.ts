import { useState } from "react";

import { getBackend, type Item } from "@/lib/data";

/**
 * The image for an item and what to do when it fails: the PC's copy first, then
 * the link's own thumbnail, then none (the caller draws its cover).
 */
export function useThumb(item: Item): { src: string | null; onError: () => void } {
  const preferred = getBackend().thumbSrc(item);
  const [failed, setFailed] = useState<string[]>([]);
  const candidates = [preferred, withoutBars(item.thumbnail_url)].filter((url): url is string => Boolean(url));
  const src = candidates.find((url) => !failed.includes(url)) ?? null;
  return { src, onError: () => src && setFailed((current) => [...current, src]) };
}

/** YouTube's hqdefault is 4:3 with black bars baked in; mqdefault is the same frame at 16:9. */
export function withoutBars(url: string | null | undefined): string | null {
  if (!url) return null;
  return url.replace(/^(https:\/\/i\.ytimg\.com\/vi\/[\w-]+\/)(?:hq|sd)default\.jpg/, "$1mqdefault.jpg");
}
