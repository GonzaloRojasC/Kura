"use client";

import { useEffect, useRef, useState } from "react";

import type { Item, Space } from "@/lib/data";
import { ES } from "@/lib/i18n/es";
import { hostOf } from "@/lib/ui/cover";

import { confirmAction } from "./confirm";
import { Icon } from "./icons";
import { gsap, isPhoneLayout, prefersReducedMotion, useGSAP } from "./motion";

export interface MenuAt {
  id: string;
  x: number;
  y: number;
}

interface ItemMenuProps {
  item: Item;
  at: MenuAt;
  spaces: Space[];
  busy: boolean;
  onClose: () => void;
  onDetails: () => void;
  onSpaces: (id: string, spaceIds: string[]) => void;
  onRetry: (id: string) => void;
  onDelete: (id: string) => void;
}

const WIDTH = 248;

/** Right click on desktop, long press on the phone: quick actions for one link. */
export function ItemMenu({ item, at, spaces, busy, onClose, onDetails, onSpaces, onRetry, onDelete }: ItemMenuProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [copied, setCopied] = useState(false);
  const [phone] = useState(isPhoneLayout);
  const title = item.title || hostOf(item.url) || item.url;

  const { contextSafe } = useGSAP({ scope: ref });
  const close = contextSafe(() => {
    if (prefersReducedMotion()) return onClose();
    gsap.to(".k-scrim", { opacity: 0, duration: 0.2 });
    gsap.to(".k-menu", { ...(phone ? { yPercent: 100 } : { scale: 0.94, opacity: 0 }), duration: 0.18, ease: "power2.in", onComplete: onClose });
  });
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.from(".k-scrim", { opacity: 0, duration: 0.2 });
      if (phone) gsap.from(".k-menu", { yPercent: 100, duration: 0.35, ease: "power3.out" });
      else gsap.from(".k-menu", { scale: 0.94, opacity: 0, duration: 0.18, ease: "power2.out" });
      gsap.from(".k-menu .k-menu-item, .k-menu .k-chips", { opacity: 0, y: 6, duration: 0.25, stagger: 0.025, delay: 0.05 });
    },
    { scope: ref },
  );

  // Close on Escape, and on scroll or resize behind the desktop menu.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    window.addEventListener("resize", onClose);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("resize", onClose);
    };
  }, [onClose]);

  const place = phone
    ? undefined
    : {
        left: Math.min(at.x, window.innerWidth - WIDTH - 8),
        top: Math.min(at.y, window.innerHeight - (300 + spaces.length * 18)),
      };

  const toggle = (id: string) =>
    onSpaces(item.id, item.space_ids.includes(id) ? item.space_ids.filter((other) => other !== id) : [...item.space_ids, id]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(item.url);
      setCopied(true);
      setTimeout(close, 500);
    } catch {
      setCopied(false);
    }
  };
  const remove = async () => {
    onClose();
    if (await confirmAction(ES.detail.confirmDelete(title))) onDelete(item.id);
  };

  return (
    <div ref={ref}>
      <div className={`k-scrim${phone ? "" : " clear"}`} onClick={close} onContextMenu={(event) => (event.preventDefault(), close())} />
      <div className={`k-menu${phone ? " sheet" : ""}`} role="menu" aria-label={title} style={place}>
        {phone && <span className="k-grab" aria-hidden="true" />}
        <p className="k-menu-title">{title}</p>
        <button type="button" role="menuitem" className="k-menu-item" onClick={() => (onClose(), onDetails())}>
          <Icon name="arrow" className="size-[16px]" />
          {ES.menu.details}
        </button>
        <a role="menuitem" className="k-menu-item" href={item.url} target="_blank" rel="noreferrer noopener" onClick={onClose}>
          <Icon name="link" className="size-[16px]" />
          {ES.detail.open}
        </a>
        <button type="button" role="menuitem" className="k-menu-item" onClick={copy}>
          <Icon name={copied ? "check" : "link"} className="size-[16px]" />
          {copied ? ES.menu.copied : ES.menu.copy}
        </button>
        {spaces.length > 0 && (
          <>
            <p className="k-menu-section">{ES.menu.moveTo}</p>
            <div className="k-chips">
              {spaces.map((space) => {
                const on = item.space_ids.includes(space.id);
                return (
                  <button key={space.id} type="button" className="k-chip" aria-pressed={on} disabled={busy} onClick={() => toggle(space.id)}>
                    {on && <Icon name="check" className="size-[13px]" />}
                    {space.name}
                  </button>
                );
              })}
            </div>
          </>
        )}
        {item.status === "failed" && (
          <button type="button" role="menuitem" className="k-menu-item" disabled={busy} onClick={() => (onRetry(item.id), onClose())}>
            <Icon name="retry" className="size-[16px]" />
            {ES.detail.retry}
          </button>
        )}
        <button type="button" role="menuitem" className="k-menu-item danger" disabled={busy} onClick={remove}>
          <Icon name="trash" className="size-[16px]" />
          {ES.detail.delete}
        </button>
      </div>
    </div>
  );
}
