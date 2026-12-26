/**
 * Places bento tiles with no holes between them. Tiles keep their order and at
 * least their natural size; a tile above a gap grows downward to close it. A
 * wide tile that would leave a gap no tile can close becomes one column wide.
 * At the bottom, columns are leveled only as far as the pictures allow: a tile
 * with an image grows at most one row (it is shown whole, over a blurred copy),
 * a tile without one takes any height. Columns no tile reaches stay empty: a
 * few tiles are never stretched across the whole width.
 */

import type { TileShape } from "./tile";

/** Zero-based grid cell and span. */
export interface Placement {
  col: number;
  row: number;
  colSpan: number;
  rowSpan: number;
}

const SIZE: Record<TileShape, { w: number; h: number }> = {
  wide: { w: 2, h: 2 },
  tall: { w: 1, h: 3 },
  square: { w: 1, h: 2 },
  article: { w: 1, h: 2 },
};

/** How far a tile with an image may grow past its natural height, in rows. */
const IMAGE_GROWTH = 1;

/** `flexible[i]` is true for tiles without an image (default: all flexible). */
export function packBento(shapes: TileShape[], columns: number, flexible: boolean[] = []): Placement[] {
  const cols = Math.max(1, Math.floor(columns));
  const canGrow = (t: number, rows: number) => flexible[t] !== false || rows - SIZE[shapes[t]].h <= IMAGE_GROWTH;
  const narrow = new Set<number>();
  // Each retry narrows one more wide tile, so this ends after at most `shapes.length` runs.
  for (;;) {
    const { places, stuck } = pack(shapes, cols, narrow, canGrow);
    // A repeat would loop forever; it cannot happen (only wide tiles leave gaps), but stay safe.
    if (stuck === null || narrow.has(stuck)) return places;
    narrow.add(stuck);
  }
}

function pack(
  shapes: TileShape[],
  cols: number,
  narrow: Set<number>,
  canGrow: (t: number, rows: number) => boolean,
): { places: Placement[]; stuck: number | null } {
  const height = Array<number>(cols).fill(0);
  /** The tile that ends at `height[c]` in column c, or -1. */
  const last = Array<number>(cols).fill(-1);
  const places: Placement[] = [];

  /** Grows tile `t` down to `row`, if every column it covers ends with it. */
  const grow = (t: number, row: number): boolean => {
    const p = places[t];
    for (let c = p.col; c < p.col + p.colSpan; c++) if (last[c] !== t) return false;
    p.rowSpan = row - p.row;
    for (let c = p.col; c < p.col + p.colSpan; c++) height[c] = row;
    return true;
  };

  /** Whether the gaps under a span starting at `col` could be closed by growing tiles. */
  const closable = (col: number, w: number, top: number): boolean => {
    for (let c = col; c < col + w; c++) {
      if (height[c] === top) continue;
      const t = last[c];
      if (t < 0) return false;
      const p = places[t];
      for (let k = p.col; k < p.col + p.colSpan; k++) if (last[k] !== t || k < col || k >= col + w) return false;
    }
    return true;
  };

  for (let i = 0; i < shapes.length; i++) {
    const size = SIZE[shapes[i]];
    let w = narrow.has(i) ? 1 : Math.min(size.w, cols);
    const lowest = Math.min(...height);
    let best: { col: number; top: number; waste: number } | null = null;
    for (let c = 0; c + w <= cols; c++) {
      const span = height.slice(c, c + w);
      const top = Math.max(...span);
      const waste = span.reduce((sum, h) => sum + top - h, 0);
      if (w > 1 && !closable(c, w, top)) continue;
      if (!best || top < best.top || (top === best.top && waste < best.waste)) best = { col: c, top, waste };
    }
    // A wide tile that cannot sit near the lowest column takes that column alone,
    // so no column falls behind (it would end as one very tall tile).
    if (w > 1 && (!best || best.top - lowest >= 2)) {
      w = 1;
      best = { col: height.indexOf(lowest), top: lowest, waste: 0 };
    }
    const { col, top } = best!;
    for (let c = col; c < col + w; c++) {
      if (height[c] < top && !(last[c] >= 0 && grow(last[c], top))) return { places, stuck: i };
    }
    places.push({ col, row: top, colSpan: w, rowSpan: size.h });
    for (let c = col; c < col + w; c++) {
      height[c] = top + size.h;
      last[c] = i;
    }
  }

  // Even out the bottom edge over the columns in use, as far as the pictures allow.
  const bottom = Math.max(0, ...height);
  for (let c = 0; c < cols; c++) {
    const t = last[c];
    if (t < 0 || height[c] >= bottom) continue;
    const p = places[t];
    if (!canGrow(t, bottom - p.row)) continue;
    if (!grow(t, bottom)) return { places, stuck: p.colSpan > 1 ? t : lastWide(places) };
  }
  return { places, stuck: null };
}

/** The latest wide tile, to narrow when a bottom gap cannot be closed otherwise. */
function lastWide(places: Placement[]): number {
  for (let i = places.length - 1; i >= 0; i--) if (places[i].colSpan > 1) return i;
  return places.length - 1;
}
