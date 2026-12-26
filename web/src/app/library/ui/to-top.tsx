"use client";

import { useEffect, useRef, useState, type RefObject } from "react";

import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";
import { gsap, prefersReducedMotion, useGSAP } from "./motion";

/** Shown once the list is this many screens down and the owner starts scrolling back up. */
const FAR_SCREENS = 1.5;
/** Upward travel, in px, that counts as heading back. */
const UP_TRAVEL = 24;

/** Scrolls `scroller` back to the top; see `useToTop` for when it appears. */
export function scrollToTop(scroller: HTMLElement | null) {
  scroller?.scrollTo({ top: 0, behavior: prefersReducedMotion() ? "auto" : "smooth" });
}

/** A round arrow that appears when you are far down and swipe a little up. */
export function ToTop({ scroller }: { scroller: RefObject<HTMLElement | null> }) {
  const [shown, setShown] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const node = scroller.current;
    if (!node) return;
    let last = node.scrollTop;
    let climbed = 0;
    const onScroll = () => {
      const top = node.scrollTop;
      const far = top > node.clientHeight * FAR_SCREENS;
      climbed = top < last ? climbed + (last - top) : 0;
      last = top;
      setShown(far && climbed > UP_TRAVEL ? true : !far || climbed === 0 ? false : (current) => current);
    };
    node.addEventListener("scroll", onScroll, { passive: true });
    return () => node.removeEventListener("scroll", onScroll);
  }, [scroller]);

  useGSAP(
    () => {
      const node = ref.current;
      if (!node) return;
      const duration = prefersReducedMotion() ? 0 : 0.22;
      gsap.to(node, { autoAlpha: shown ? 1 : 0, y: shown ? 0 : 16, scale: shown ? 1 : 0.9, duration, ease: shown ? "back.out(2)" : "power2.in" });
    },
    { dependencies: [shown] },
  );

  return (
    <button
      ref={ref}
      type="button"
      className="k-to-top"
      aria-label={ES.toTop}
      title={ES.toTop}
      tabIndex={shown ? 0 : -1}
      style={{ opacity: 0, visibility: "hidden" }}
      onClick={() => {
        setShown(false);
        scrollToTop(scroller.current);
      }}
    >
      <Icon name="up" />
    </button>
  );
}
