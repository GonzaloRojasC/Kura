"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import type { PcStatus, SpaceList } from "@/lib/data";
import { childrenOf, isInside } from "@/lib/data/spaces";
import { ES } from "@/lib/i18n/es";
import { clockTime, relativeTime } from "@/lib/ui/time";

import { Icon, Mark } from "./icons";
import { gsap, prefersReducedMotion, useGSAP } from "./motion";

const COLLAPSED = 56;
const PINNED_KEY = "kura.sidebarPinned";

/** Ctrl+S (Cmd+S on a Mac) pins the sidebar open; again unpins it. */
export function isPinShortcut(event: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "shiftKey">): boolean {
  return (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "s";
}
const EXPANDED = 216;

interface SidebarProps {
  spaces: SpaceList | null;
  view: string;
  onView: (view: string) => void;
  status: PcStatus;
  /** The model's usage limit holds the PC queue until then. */
  pausedUntil?: Date | null;
  now: Date;
  /** Shown on the desktop app only, where devices are paired. */
  onDevices: (() => void) | null;
  onAsk?: (() => void) | null;
}

/** Desktop navigation: icons only, expands on hover. */
export function Sidebar({ spaces, view, onView, status, now, onDevices, onAsk = null, pausedUntil = null }: SidebarProps) {
  const ref = useRef<HTMLElement>(null);
  // Slide the highlight to the active item whenever the view or the list of spaces changes.
  useGSAP(
    () => {
      const side = ref.current;
      const active = side?.querySelector<HTMLElement>('.k-nav[aria-current="page"]');
      const indicator = side?.querySelector(".k-indicator");
      if (!active || !indicator) return;
      gsap.to(indicator, { y: active.offsetTop, opacity: 1, duration: prefersReducedMotion() ? 0 : 0.5, ease: "power3.out" });
      if (!prefersReducedMotion()) gsap.fromTo(active.querySelector("svg, .k-dot"), { scale: 0.7 }, { scale: 1, duration: 0.5, ease: "back.out(3)" });
    },
    { scope: ref, dependencies: [view, spaces?.spaces.length] },
  );
  const [pinned, setPinned] = useState(false);
  const pinnedRef = useRef(false);
  const toggle = (side: HTMLElement, open: boolean) => {
    if (!open && pinnedRef.current) return;
    const duration = prefersReducedMotion() ? 0 : 0.3;
    gsap.to(side, { width: open ? EXPANDED : COLLAPSED, duration, ease: "power3.out", overwrite: true });
    gsap.to(side.querySelectorAll(".k-fade"), { opacity: open ? 1 : 0, duration: duration * 0.8, delay: open ? duration * 0.3 : 0, overwrite: true });
  };
  useEffect(() => {
    // Read after the first paint: the static page always starts collapsed.
    const first = setTimeout(() => setPinned(window.localStorage.getItem(PINNED_KEY) === "1"), 0);
    const onKey = (event: KeyboardEvent) => {
      if (!isPinShortcut(event)) return;
      event.preventDefault();
      setPinned((current) => {
        window.localStorage.setItem(PINNED_KEY, current ? "0" : "1");
        return !current;
      });
    };
    window.addEventListener("keydown", onKey);
    return () => {
      clearTimeout(first);
      window.removeEventListener("keydown", onKey);
    };
  }, []);
  useEffect(() => {
    const wasPinned = pinnedRef.current;
    pinnedRef.current = pinned;
    const side = ref.current;
    if (!side) return;
    if (wasPinned && !pinned) {
      // Unpinning goes back to the hover bar at once: a button focused inside must not hold it open.
      if (side.contains(document.activeElement)) (document.activeElement as HTMLElement).blur();
      toggle(side, side.matches(":hover"));
      return;
    }
    toggle(side, pinned || side.matches(":hover") || side.contains(document.activeElement));
  }, [pinned]);

  const nav = (id: string, label: string, icon: ReactNode, count: number | undefined, strong = false, depth = 0) => (
    <button
      key={id}
      type="button"
      className={`k-nav${depth ? " k-nav-sub" : ""}`}
      style={depth ? { paddingLeft: 12 + depth * 14 } : undefined}
      aria-current={view === id ? "page" : undefined}
      onClick={() => onView(id)}
      title={label}
    >
      {icon}
      <span className="k-fade">{label}</span>
      {count !== undefined && <span className={`k-count k-fade${strong && count > 0 ? " strong" : ""}`}>{count}</span>}
    </button>
  );

  // Top-level spaces, and the subspaces of the branch being viewed.
  const tree = (all: SpaceList["spaces"], parentId: string | null, depth: number): ReactNode[] =>
    childrenOf(all, parentId).flatMap((space) => [
      nav(
        space.id,
        space.name,
        <span className="k-dot">
          <i />
        </span>,
        space.item_count,
        false,
        depth,
      ),
      ...(isInside(all, view, space.id) ? tree(all, space.id, depth + 1) : []),
    ]);

  const statusLabel = pausedUntil
    ? ES.pc.paused(clockTime(pausedUntil))
    : status.state === "busy"
      ? ES.pc.busy
      : status.state === "online"
        ? ES.pc.online
        : status.lastSeen
          ? ES.pc.offlineSince(relativeTime(status.lastSeen.toISOString(), now))
          : ES.pc.offline;

  return (
    <aside
      ref={ref}
      className={`k-side k-glass${pinned ? " pinned" : ""}`}
      onMouseEnter={(event) => toggle(event.currentTarget, true)}
      onMouseLeave={(event) => toggle(event.currentTarget, false)}
      onFocus={(event) => toggle(event.currentTarget, true)}
      onBlur={(event) => !event.currentTarget.contains(event.relatedTarget) && toggle(event.currentTarget, false)}
    >
      <span className="k-indicator" aria-hidden="true" />
      <div className="k-brand">
        <Mark size={28} />
        <span className="k-wordmark k-fade">{ES.appName}</span>
      </div>
      {nav("all", ES.nav.all, <Icon name="all" />, spaces?.all_count)}
      {nav("inbox", ES.nav.inbox, <Icon name="inbox" />, spaces?.inbox_count, true)}
      {(spaces?.spaces.length ?? 0) > 0 && <div className="k-section k-label k-fade">{ES.nav.spacesSection}</div>}
      {spaces && tree(spaces.spaces, null, 0)}
      <div className="k-side-bottom">
        {onAsk && (
          <button type="button" className="k-nav" onClick={onAsk} title={ES.nav.ask}>
            <Icon name="ask" />
            <span className="k-fade">{ES.nav.ask}</span>
          </button>
        )}
        {onDevices && (
          <button type="button" className="k-nav" onClick={onDevices} title={ES.nav.devices}>
            <Icon name="devices" />
            <span className="k-fade">{ES.nav.devices}</span>
          </button>
        )}
        <div className={`k-status${status.state === "busy" ? " busy" : status.state === "online" ? " on" : ""}`} title={statusLabel}>
          <i />
          <span className="k-fade">{statusLabel}</span>
        </div>
      </div>
    </aside>
  );
}
