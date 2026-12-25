/**
 * Places bento tiles so they cover the whole grid: no holes between tiles and
 * every column ends on the same row. Tiles keep their order and at least their
 * natural size; a tile above a gap grows downward to close it (its image is
 * cropped, never stretched). A wide tile that would leave a gap no tile can
 * close becomes one column wide instead. With too few tiles to reach the last
 * columns, the tiles on the right edge widen to cover them.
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

export function packBento(shapes: TileShape[], columns: number): Placement[] {
  const cols = Math.max(1, Math.floor(columns));
  const narrow = new Set<number>();
  // Each retry narrows one more wide tile, so this ends after at most `shapes.length` runs.
  for (;;) {
    const { places, stuck } = pack(shapes, cols, narrow);
    // A repeat would loop forever; it cannot happen (only wide tiles leave gaps), but stay safe.
    if (stuck === null || narrow.has(stuck)) return places;
    narrow.add(stuck);
  }
}

function pack(shapes: TileShape[], cols: number, narrow: Set<number>): { places: Placement[]; stuck: number | null } {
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

  // Even out the bottom edge over the columns in use.
  const used = cols - last.filter((t) => t === -1).length;
  const bottom = Math.max(0, ...height);
  for (let c = 0; c < used; c++) {
    if (height[c] < bottom && !grow(last[c], bottom)) {
      const t = last[c];
      return { places, stuck: places[t].colSpan > 1 ? t : lastWide(places) };
    }
  }
  // Columns no tile reached: the right-edge tiles cover column `used - 1` top to
  // bottom exactly once, so widening them fills the empty columns without overlap.
  if (used > 0 && used < cols) {
    for (const p of places) if (p.col + p.colSpan === used) p.colSpan += cols - used;
  }
  return { places, stuck: null };
}

/** The latest wide tile, to narrow when a bottom gap cannot be closed otherwise. */
function lastWide(places: Placement[]): number {
  for (let i = places.length - 1; i >= 0; i--) if (places[i].colSpan > 1) return i;
  return places.length - 1;
}
