"use client";

import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";

import { getBackend, type Item } from "@/lib/data";
import { packBento } from "@/lib/ui/bento";
import { tileShape } from "@/lib/ui/tile";

/**
 * The bento grid, packed so the tiles cover all of it. CSS still decides how
 * many columns fit: an empty twin grid is measured (the real one would also
 * count the columns its placed tiles create), and each tile is placed explicitly.
 */
export function Bento({ items, children }: { items: Item[]; children: (item: Item, area: CSSProperties | undefined) => ReactNode }) {
  const probe = useRef<HTMLDivElement>(null);
  const [columns, setColumns] = useState(0);

  useLayoutEffect(() => {
    const grid = probe.current;
    if (!grid) return;
    const measure = () => {
      const tracks = getComputedStyle(grid).gridTemplateColumns.split(" ").filter(Boolean).length;
      setColumns((current) => (current === tracks ? current : tracks));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(grid);
    return () => observer.disconnect();
  }, []);

  const areas = useMemo(() => {
    if (columns === 0) return null;
    const backend = getBackend();
    // Tiles without an image (generated covers) take the extra height; pictures stay whole.
    const flexible = items.map((item) => !(backend.thumbSrc(item) || item.thumbnail_url));
    return packBento(items.map(tileShape), columns, flexible).map(
      (p): CSSProperties => ({ gridColumn: `${p.col + 1} / span ${p.colSpan}`, gridRow: `${p.row + 1} / span ${p.rowSpan}` }),
    );
  }, [items, columns]);

  return (
    <>
      <div ref={probe} className="k-bento" aria-hidden style={{ height: 0, margin: 0, visibility: "hidden" }} />
      <div className="k-bento">{items.map((item, index) => children(item, areas?.[index]))}</div>
    </>
  );
}
