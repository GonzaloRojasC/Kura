import { useState } from "react";

import { getBackend, type Item } from "@/lib/data";

/**
 * The image for an item and what to do when it fails: the PC's copy first, then
 * the link's own thumbnail, then none (the caller draws its cover).
 */
export function useThumb(item: Item): { src: string | null; onError: () => void } {
  const preferred = getBackend().thumbSrc(item);
  const [failed, setFailed] = useState<string[]>([]);
  const candidates = [preferred, item.thumbnail_url].filter((url): url is string => Boolean(url));
  const src = candidates.find((url) => !failed.includes(url)) ?? null;
  return { src, onError: () => src && setFailed((current) => [...current, src]) };
}
