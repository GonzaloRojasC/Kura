"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import { oncePerKey } from "@/lib/share/once-per-key";
import { detectPlatform } from "@/lib/share/shared-link";
import { getBrowserClient } from "@/lib/supabase/browser";

type Outcome =
  | { kind: "saved"; duplicate: boolean }
  | { kind: "login" }
  | { kind: "invalid_link" }
  | { kind: "unavailable" }
  | { kind: "error" };

type State = { kind: "saving" } | { kind: "no_link" } | Exclude<Outcome, { kind: "login" }>;

/**
 * One capture per link for the whole page session: React runs effects twice in
 * development and the router keeps visited pages alive, so several components
 * may ask at once. Only a saved link is final; anything else can be retried.
 */
const captures = oncePerKey<Outcome>(sendCapture, (outcome) => outcome.kind === "saved");

async function sendCapture(url: string): Promise<Outcome> {
  const supabase = getBrowserClient();
  const { data } = await supabase.auth.getSession();
  if (!data.session) return { kind: "login" };

  let response: Response;
  try {
    response = await fetch("/api/capture", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${data.session.access_token}`,
      },
      body: JSON.stringify({ url, capturedFrom: detectPlatform(navigator.userAgent) }),
    });
  } catch {
    return { kind: "error" };
  }

  switch (response.status) {
    case 201:
      return { kind: "saved", duplicate: false };
    case 200:
      return { kind: "saved", duplicate: true };
    case 401:
      // The session was revoked or expired for good: sign in again.
      await supabase.auth.signOut({ scope: "local" });
      return { kind: "login" };
    case 400:
      return { kind: "invalid_link" };
    case 503:
      return { kind: "unavailable" };
    default:
      return { kind: "error" };
  }
}

export function ShareCapture({
  sharedUrl,
  returnPath,
}: {
  sharedUrl: string | null;
  returnPath: string;
}) {
  const router = useRouter();
  const [state, setState] = useState<State>(sharedUrl ? { kind: "saving" } : { kind: "no_link" });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!sharedUrl) return;
    let active = true;
    captures.get(sharedUrl).then(
      (outcome) => {
        if (!active) return;
        if (outcome.kind === "login") {
          router.replace(`/login?next=${encodeURIComponent(returnPath)}`);
        } else {
          setState(outcome);
        }
      },
      (cause: unknown) => {
        // Missing configuration or a failing session read: show the retry button.
        console.error("capture failed", cause);
        if (active) setState({ kind: "error" });
      },
    );
    return () => {
      active = false;
    };
  }, [attempt, returnPath, router, sharedUrl]);

  function retry() {
    if (!sharedUrl) return;
    captures.forget(sharedUrl);
    setState({ kind: "saving" });
    setAttempt((n) => n + 1);
  }

  return (
    <>
      <h1 className="text-2xl font-semibold" role="status">
        {state.kind === "saving" && "Saving…"}
        {state.kind === "saved" && (state.duplicate ? "Already in Kura" : "Saved to Kura")}
        {state.kind === "no_link" && "No link to save"}
        {state.kind === "invalid_link" && "This link can't be saved"}
        {state.kind === "unavailable" && "Kura can't check your session right now"}
        {state.kind === "error" && "Something went wrong"}
      </h1>
      {sharedUrl && <p className="break-all text-sm text-zinc-500">{sharedUrl}</p>}
      {(state.kind === "unavailable" || state.kind === "error") && (
        <button type="button" onClick={retry} className="rounded bg-zinc-900 px-3 py-2 text-white">
          Try again
        </button>
      )}
      {state.kind !== "saving" && (
        <Link href="/" className="underline">
          Go to Kura
        </Link>
      )}
    </>
  );
}
