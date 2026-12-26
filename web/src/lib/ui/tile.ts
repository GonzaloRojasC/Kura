/** Bento tile shapes; the library picks one per link from its URL alone. */
export type TileShape = "wide" | "tall" | "square" | "article";

const VERTICAL_PATHS = [/^\/shorts\//, /^\/reels?\//];

/** At or above this width/height an image is wide; at or below the other, tall. */
const WIDE_RATIO = 1.25;
const TALL_RATIO = 0.8;

/**
 * The shape of the kept image when the PC measured it; otherwise from the URL:
 * wide for YouTube videos, tall for vertical videos and pins, text tiles for
 * articles, square for the rest.
 */
export function tileShape(item: { url: string; source: string; metadata?: Record<string, unknown> }): TileShape {
  const ratio = item.metadata?.thumb_ratio;
  if (typeof ratio === "number" && ratio > 0) return ratio >= WIDE_RATIO ? "wide" : ratio <= TALL_RATIO ? "tall" : "square";
  if (item.source === "article") return "article";
  let path = "";
  let host = "";
  try {
    const url = new URL(item.url);
    path = url.pathname;
    host = url.hostname;
  } catch {
    return "square";
  }
  const vertical = VERTICAL_PATHS.some((pattern) => pattern.test(path));
  switch (item.source) {
    case "youtube":
      return vertical ? "tall" : "wide";
    case "tiktok":
    case "pinterest":
      return "tall";
    case "instagram":
      return vertical ? "tall" : "square";
    case "facebook":
      return vertical || host.endsWith("fb.watch") ? "tall" : "square";
    default:
      return "square";
  }
}
