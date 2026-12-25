"use client";

import { useRef } from "react";

import { gsap, prefersReducedMotion, useGSAP } from "./motion";

/** Three warm blurred blobs drifting slowly behind the whole app. */
export function Backdrop() {
  const ref = useRef<HTMLDivElement>(null);
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      const drift = (target: string, x: string, y: string, duration: number) =>
        gsap.to(target, { x, y, scale: 1.15, duration, ease: "sine.inOut", yoyo: true, repeat: -1 });
      drift(".b1", "22vw", "14vh", 22);
      drift(".b2", "-18vw", "30vh", 26);
      drift(".b3", "-24vw", "-20vh", 30);
    },
    { scope: ref },
  );
  return (
    <div ref={ref} className="k-blobs" aria-hidden="true">
      <div className="k-blob b1" />
      <div className="k-blob b2" />
      <div className="k-blob b3" />
    </div>
  );
}
