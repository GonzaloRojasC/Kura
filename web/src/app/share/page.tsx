import type { Metadata } from "next";
import { Suspense } from "react";

import { extractSharedUrl } from "@/lib/share/shared-link";

import { ShareCapture } from "./share-capture";

export const metadata: Metadata = { title: "Save · Kura" };

type SearchParams = PageProps<"/share">["searchParams"];

/** Opened by the OS share sheet (see app/manifest.ts) with title, text and url. */
export default function SharePage(props: PageProps<"/share">) {
  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-4 p-6">
      <Suspense fallback={<h1 className="text-2xl font-semibold">Saving…</h1>}>
        <SharedContent searchParams={props.searchParams} />
      </Suspense>
    </main>
  );
}

async function SharedContent({ searchParams }: { searchParams: SearchParams }) {
  const query = await searchParams;
  const fields = {
    title: first(query.title),
    text: first(query.text),
    url: first(query.url),
  };

  // Sent to the login page so the share survives signing in.
  const returnParams = new URLSearchParams();
  for (const [key, value] of Object.entries(fields)) {
    if (value) returnParams.set(key, value);
  }

  return (
    <ShareCapture
      sharedUrl={extractSharedUrl(fields)}
      returnPath={`/share?${returnParams.toString()}`}
    />
  );
}

function first(value: string | string[] | undefined): string | null {
  return (Array.isArray(value) ? value[0] : value) ?? null;
}
