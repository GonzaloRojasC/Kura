"use client";

import { useEffect, useRef, useSyncExternalStore } from "react";

import { ES } from "@/lib/i18n/es";

import { gsap, isPhoneLayout, prefersReducedMotion, useGSAP } from "./motion";

interface Request {
  message: string;
  action: string;
  resolve: (ok: boolean) => void;
}

let current: Request | null = null;
const listeners = new Set<() => void>();
const publish = (next: Request | null) => {
  current = next;
  for (const listener of listeners) listener();
};

/**
 * Asks before a destructive step, in Kura's own sheet instead of the system's gray box.
 * Resolves false when dismissed; a second request answers the first with false.
 */
export function confirmAction(message: string, action: string = ES.confirm.delete): Promise<boolean> {
  current?.resolve(false);
  return new Promise((resolve) => publish({ message, action, resolve }));
}

/** Mounted once; shows the pending confirmation, if any. */
export function ConfirmHost() {
  const request = useSyncExternalStore(
    (listener) => (listeners.add(listener), () => listeners.delete(listener)),
    () => current,
    () => null,
  );
  return request ? <ConfirmSheet key={request.message + request.action} request={request} /> : null;
}

function ConfirmSheet({ request }: { request: Request }) {
  const ref = useRef<HTMLDivElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  const { contextSafe } = useGSAP({ scope: ref });

  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.from(".k-scrim", { opacity: 0, duration: 0.2 });
      gsap.from(".k-confirm", isPhoneLayout() ? { yPercent: 100, duration: 0.32, ease: "power3.out" } : { y: 12, opacity: 0, duration: 0.22, ease: "power2.out" });
    },
    { scope: ref },
  );
  useEffect(() => cancel.current?.focus(), []);

  const answer = contextSafe((ok: boolean) => {
    const done = () => {
      if (current === request) publish(null);
      request.resolve(ok);
    };
    if (prefersReducedMotion()) return done();
    gsap.to(".k-scrim", { opacity: 0, duration: 0.18 });
    gsap.to(".k-confirm", { ...(isPhoneLayout() ? { yPercent: 100 } : { y: 12, opacity: 0 }), duration: 0.2, ease: "power2.in", onComplete: done });
  });

  return (
    <div ref={ref} className="k-confirm-host" onKeyDown={(event) => event.key === "Escape" && answer(false)}>
      <div className="k-scrim" onClick={() => answer(false)} />
      <div className="k-confirm" role="alertdialog" aria-modal="true" aria-label={request.message}>
        <p>{request.message}</p>
        <div className="k-confirm-actions">
          <button ref={cancel} type="button" className="k-btn ghost" onClick={() => answer(false)}>
            {ES.confirm.cancel}
          </button>
          <button type="button" className="k-btn danger-solid" onClick={() => answer(true)}>
            {request.action}
          </button>
        </div>
      </div>
    </div>
  );
}
