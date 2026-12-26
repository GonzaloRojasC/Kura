"use client";

import { useRef, type CSSProperties } from "react";

import type { Item } from "@/lib/data";
import { availability } from "@/lib/data/availability";
import { ES } from "@/lib/i18n/es";
import { coverTone, hostOf, siteInitial } from "@/lib/ui/cover";
import { tileShape } from "@/lib/ui/tile";
import { relativeTime } from "@/lib/ui/time";

import { SourceIcon } from "./icons";
import { usePress } from "./press";
import { useThumb } from "./thumb";
import { gsap, prefersReducedMotion, useGSAP } from "./motion";

const SOCIAL = new Set(["youtube", "tiktok", "instagram", "facebook", "x", "linkedin", "pinterest"]);

interface TileProps {
  item: Item;
  now: Date;
  /** True on the phone for links captured there and not synced yet. */
  waiting: boolean;
  onOpen: (item: Item) => void;
  /** Right click or long press: quick actions at the pointer. */
  onMenu: (item: Item, x: number, y: number) => void;
  /** Where the bento packer put it; without one the CSS default spans apply. */
  area?: CSSProperties;
}

/** One link in the bento grid; its shape comes from the URL alone. */
export function Tile({ item, now, waiting, onOpen, onMenu, area }: TileProps) {
  const shape = tileShape(item);
  const title = item.title || hostOf(item.url) || item.url;
  const { src: thumb, onError: thumbFailed } = useThumb(item);
  const press = usePress(
    () => onOpen(item),
    (x, y) => onMenu(item, x, y),
  );

  if (item.status === "processing") return <LoadingTile shape={shape} item={item} area={area} onOpen={() => onOpen(item)} />;

  const gone = availability(item);
  const badge = gone ? (
    <span className="k-badge gone">
      <i />
      {gone === "removed" ? ES.tile.removed : ES.tile.unavailable}
    </span>
  ) : waiting ? (
    <span className="k-badge">
      <i />
      {ES.tile.waiting}
    </span>
  ) : item.status === "pending" ? (
    <span className="k-badge">
      <i />
      {ES.tile.queued}
    </span>
  ) : item.status === "failed" ? (
    <span className="k-badge failed">
      <i />
      {ES.tile.failed}
    </span>
  ) : null;

  const details = (
    <>
      <div className="k-row">
        <span>{item.author ?? hostOf(item.url)}</span>
        <span>{relativeTime(item.created_at, now)}</span>
      </div>
      {item.tags.length > 0 && (
        <div className="k-tags">
          {item.tags.slice(0, 3).map((tag) => (
            <span key={tag}>#{tag}</span>
          ))}
        </div>
      )}
    </>
  );

  if (!thumb) {
    const tone = coverTone(hostOf(item.url));
    const style = { "--c1": tone.base, "--c2": tone.accent, ...area } as CSSProperties;
    return (
      <button
        type="button"
        className={`k-tile cover ${shape}${badge ? " has-badge" : ""}`}
        data-flip-id={item.id}
        style={style}
        {...press}
        aria-label={title}
      >
        <span className="k-src">
          <SourceIcon source={item.source} />
        </span>
        <span className="k-initial" aria-hidden="true">
          {SOCIAL.has(item.source) ? <SourceIcon source={item.source} className="" /> : siteInitial(item.url)}
        </span>
        <span className="k-host">{hostOf(item.url)}</span>
        <span className="k-headline">{title}</span>
        <span className="k-more">{details}</span>
        {badge}
      </button>
    );
  }

  return (
    <button type="button" className={`k-tile ${shape}`} data-flip-id={item.id} style={area} {...press} aria-label={title}>
      {/* The picture whole, over a blurred copy of itself that fills the rest of the tile. */}
      {/* eslint-disable-next-line @next/next/no-img-element -- remote thumbnails in a static export. */}
      <img className="k-thumb-fill" src={thumb} alt="" aria-hidden="true" loading="lazy" referrerPolicy="no-referrer" />
      {/* eslint-disable-next-line @next/next/no-img-element -- remote thumbnails in a static export. */}
      <img className="k-thumb" src={thumb} onError={thumbFailed} alt="" loading="lazy" referrerPolicy="no-referrer" />
      <span className="k-src">
        <SourceIcon source={item.source} />
      </span>
      {badge}
      <span className="k-info">
        <h4>{title}</h4>
        {details}
      </span>
    </button>
  );
}

/** A link the PC is processing: a dark card at its final size with a warm glow that breathes. */
function LoadingTile({ shape, item, area, onOpen }: { shape: string; item: Item; area?: CSSProperties; onOpen: () => void }) {
  const ref = useRef<HTMLButtonElement>(null);
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.to(".g1", { xPercent: 30, yPercent: -20, scale: 1.2, duration: 3.2, ease: "sine.inOut", yoyo: true, repeat: -1 });
      gsap.to(".g2", { xPercent: -25, yPercent: 25, scale: 0.85, duration: 4, ease: "sine.inOut", yoyo: true, repeat: -1 });
      gsap.fromTo(".k-shimmer", { backgroundPosition: "100% 0" }, { backgroundPosition: "-100% 0", duration: 2.2, ease: "none", repeat: -1 });
      gsap.to(".k-pulse i", { backgroundColor: "#ff5500", duration: 0.5, stagger: 0.25, yoyo: true, repeat: -1 });
    },
    { scope: ref },
  );
  return (
    <button ref={ref} type="button" className={`k-tile loading ${shape}`} data-flip-id={item.id} style={area} onClick={onOpen} aria-label={item.title ?? item.url} aria-busy="true">
      <span className="k-glow g1" />
      <span className="k-glow g2" />
      <span className="k-src">
        <SourceIcon source={item.source} />
      </span>
      <span className="k-loading-foot">
        <span className="k-shimmer">{ES.tile.processing}</span>
        <span className="k-pulse" aria-hidden="true">
          <i />
          <i />
          <i />
        </span>
      </span>
    </button>
  );
}
