/** Bento tile shapes; the library picks one per link from its URL alone. */
export type TileShape = "wide" | "tall" | "square" | "article";

const VERTICAL_PATHS = [/^\/shorts\//, /^\/reels?\//];

/** Wide for YouTube videos, tall for vertical videos and pins, text tiles for articles, square otherwise. */
export function tileShape(item: { url: string; source: string }): TileShape {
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
