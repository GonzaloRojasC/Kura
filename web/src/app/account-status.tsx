"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { getBrowserClient } from "@/lib/supabase/browser";

/** Shows who is signed in; the item list arrives in a later task. */
export function AccountStatus() {
  const [email, setEmail] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    const supabase = getBrowserClient();
    supabase.auth.getSession().then(({ data }) => setEmail(data.session?.user.email ?? null));
    const { data } = supabase.auth.onAuthStateChange((_event, session) =>
      setEmail(session?.user.email ?? null),
    );
    return () => data.subscription.unsubscribe();
  }, []);

  if (email === undefined) return null;
  if (email === null) {
    return (
      <Link href="/login" className="underline">
        Sign in
      </Link>
    );
  }
  return (
    <p className="flex gap-3">
      <span>Signed in as {email}</span>
      <button
        type="button"
        onClick={() => void getBrowserClient().auth.signOut()}
        className="underline"
      >
        Sign out
      </button>
    </p>
  );
}
