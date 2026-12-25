import { describe, expect, it } from "vitest";

import { packBento, type Placement } from "./bento";
import type { TileShape } from "./tile";

/** Every cell of the rectangle covered exactly once: no holes, no overlaps. */
function grid(places: Placement[], columns: number): string[] {
  const rows = Math.max(...places.map((p) => p.row + p.rowSpan));
  const cells = Array.from({ length: rows }, () => Array<string>(columns).fill("."));
  places.forEach((p, index) => {
    for (let r = p.row; r < p.row + p.rowSpan; r++)
      for (let c = p.col; c < p.col + p.colSpan; c++) {
        expect(cells[r][c], `cell ${r},${c} taken twice`).toBe(".");
        cells[r][c] = String.fromCharCode(97 + (index % 26));
      }
  });
  return cells.map((row) => row.join(""));
}

const filled = (lines: string[]) => lines.every((line) => !line.includes("."));

describe("packBento", () => {
  it("keeps the natural sizes when they already fit", () => {
    expect(grid(packBento(["square", "square", "square"], 3), 3)).toEqual(["abc", "abc"]);
  });

  it("covers every cell when tall and square tiles meet", () => {
    const shapes: TileShape[] = ["tall", "square", "square", "wide", "tall", "article", "square"];
    for (const columns of [2, 3, 4, 5, 6]) {
      expect(filled(grid(packBento(shapes, columns), columns)), `${columns} columns`).toBe(true);
    }
  });

  it("covers every cell for many mixed libraries", () => {
    const all: TileShape[] = ["wide", "tall", "square", "article"];
    let seed = 7;
    const next = () => (seed = (seed * 48271) % 2147483647);
    for (let run = 0; run < 200; run++) {
      const shapes = Array.from({ length: 1 + (next() % 30) }, () => all[next() % 4]);
      const columns = 2 + (next() % 5);
      expect(filled(grid(packBento(shapes, columns), columns)), JSON.stringify({ shapes, columns })).toBe(true);
    }
  });

  it("never makes a tile shorter than its shape", () => {
    const shapes: TileShape[] = ["tall", "wide", "square", "tall", "article"];
    const places = packBento(shapes, 4);
    const natural = { wide: 2, tall: 3, square: 2, article: 2 };
    places.forEach((p, i) => expect(p.rowSpan).toBeGreaterThanOrEqual(natural[shapes[i]]));
  });

  it("keeps the order: an earlier tile never starts below a later one in its column", () => {
    const places = packBento(["square", "square", "square", "square"], 2);
    expect(places.map((p) => [p.col, p.row])).toEqual([[0, 0], [1, 0], [0, 2], [1, 2]]);
  });

  it("widens the right-edge tiles when there are too few to reach the last columns", () => {
    expect(grid(packBento(["square", "tall"], 4), 4)).toEqual(["abbb", "abbb", "abbb"]);
  });

  it("keeps columns level instead of stretching one tile down the whole grid", () => {
    const shapes: TileShape[] = ["wide", "square", "wide", "wide", "wide", "wide", "wide", "wide"];
    for (const columns of [3, 4, 5]) {
      const places = packBento(shapes, columns);
      expect(Math.max(...places.map((p) => p.rowSpan)), `${columns} columns`).toBeLessThanOrEqual(4);
    }
  });

  it("fits a wide tile into one column", () => {
    expect(packBento(["wide"], 1)).toEqual([{ col: 0, row: 0, colSpan: 1, rowSpan: 2 }]);
  });
});
