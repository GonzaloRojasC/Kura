"use client";

import { useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";

import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";
import { gsap, isPhoneLayout, prefersReducedMotion, useGSAP } from "./motion";

/** A modal panel: centered on desktop, a bottom sheet on the phone. */
export function Panel({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const { contextSafe } = useGSAP({ scope: ref });
  const close = contextSafe(() => {
    if (prefersReducedMotion()) return onClose();
    gsap.to(".k-scrim", { opacity: 0, duration: 0.25 });
    gsap.to(".k-panel", { ...(isPhoneLayout() ? { yPercent: 100 } : { y: 16, opacity: 0 }), duration: 0.26, ease: "power2.in", onComplete: onClose });
  });
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.from(".k-scrim", { opacity: 0, duration: 0.25 });
      gsap.from(".k-panel", isPhoneLayout() ? { yPercent: 100, duration: 0.4, ease: "power3.out" } : { y: 16, opacity: 0, duration: 0.3, ease: "power3.out" });
    },
    { scope: ref },
  );
  // On the page itself, so no scrolling row or stacking context can clip or cover it.
  return createPortal(
    <div ref={ref} onKeyDown={(event) => event.key === "Escape" && close()}>
      <div className="k-scrim" onClick={close} />
      <div className="k-panel" role="dialog" aria-modal="true" aria-label={title}>
        <h3>{title}</h3>
        <button type="button" className="k-close" onClick={close} aria-label={ES.detail.close}>
          <Icon name="close" />
        </button>
        {children}
      </div>
    </div>,
    document.body,
  );
}
