"use client";

import { useRef } from "react";

import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";
import { gsap, prefersReducedMotion, useGSAP } from "./motion";

interface TabBarProps {
  view: string;
  panel: string | null;
  onView: (view: string) => void;
  onCreate: () => void;
  onSpaces: () => void;
  /** Null where there is nothing to set up. */
  onSettings: (() => void) | null;
}

/** Phone navigation at the bottom, with the orange + in the middle. */
export function TabBar({ view, panel, onView, onCreate, onSpaces, onSettings }: TabBarProps) {
  const current = (on: boolean) => (on ? "page" : undefined);
  const ref = useRef<HTMLElement>(null);
  // The tab that just became active hops up and settles.
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.fromTo('[aria-current="page"] svg', { y: 0, scale: 1 }, { keyframes: [{ y: -7, scale: 1.15, duration: 0.18, ease: "power2.out" }, { y: 0, scale: 1, duration: 0.45, ease: "bounce.out" }] });
    },
    { scope: ref, dependencies: [view, panel], revertOnUpdate: true },
  );
  return (
    <nav ref={ref} className="k-tabbar" aria-label={ES.nav.libraryTab}>
      <button type="button" aria-current={current(!panel && view === "all")} onClick={() => onView("all")}>
        <Icon name="all" className="size-[22px]" />
        {ES.nav.libraryTab}
      </button>
      <button type="button" aria-current={current(!panel && view === "inbox")} onClick={() => onView("inbox")}>
        <Icon name="inbox" className="size-[22px]" />
        {ES.nav.inbox}
      </button>
      <button type="button" className="k-plus" onClick={onCreate} aria-label={ES.create.open}>
        <Icon name="plus" className="size-[24px]" />
      </button>
      <button type="button" aria-current={current(panel === "spaces")} onClick={onSpaces}>
        <Icon name="folder" className="size-[22px]" />
        {ES.nav.spaces}
      </button>
      <button type="button" aria-current={current(panel === "settings")} onClick={() => onSettings?.()} disabled={!onSettings}>
        <Icon name="settings" className="size-[22px]" />
        {ES.nav.settings}
      </button>
    </nav>
  );
}
