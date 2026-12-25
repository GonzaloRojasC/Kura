"use client";

import { gsap } from "gsap";
import { useGSAP } from "@gsap/react";
import { Flip } from "gsap/Flip";

gsap.registerPlugin(useGSAP, Flip);

/** True when the owner asked the system for less motion; animations then jump to their end. */
export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

/** True on the phone layout (narrower than 768px). */
export function isPhoneLayout(): boolean {
  return typeof window !== "undefined" && window.matchMedia("(max-width: 767px), (hover: none) and (max-height: 600px)").matches;
}

export { Flip, gsap, useGSAP };
