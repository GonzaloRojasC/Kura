"use client";

import { Fragment, useRef } from "react";

import { gsap, prefersReducedMotion, useGSAP } from "./motion";

/** The pixel view title; its letters drop in one by one whenever the view changes. */
export function ViewTitle({ text }: { text: string }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.fromTo(
        ".k-char",
        { yPercent: 110, opacity: 0, rotate: () => gsap.utils.random(-12, 12) },
        { yPercent: 0, opacity: 1, rotate: 0, duration: 0.55, ease: "back.out(2)", stagger: 0.035 },
      );
    },
    { scope: ref, dependencies: [text], revertOnUpdate: true },
  );
  return (
    <h1 ref={ref} className="k-title" aria-label={text}>
      {text.split(" ").map((word, w) => (
        <Fragment key={w}>
          {w > 0 && " "}
          <span className="k-word" aria-hidden="true">
            {[...word].map((char, c) => (
              <span key={c} className="k-char">
                {char}
              </span>
            ))}
          </span>
        </Fragment>
      ))}
    </h1>
  );
}
