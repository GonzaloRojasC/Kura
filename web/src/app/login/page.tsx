import type { Metadata } from "next";
import { Suspense } from "react";

import { safeNextPath } from "@/lib/share/shared-link";

import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Sign in · Kura" };

type SearchParams = PageProps<"/login">["searchParams"];

export default function LoginPage(props: PageProps<"/login">) {
  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-6 p-6">
      <h1 className="text-2xl font-semibold">Sign in to Kura</h1>
      <Suspense>
        <LoginWithRedirect searchParams={props.searchParams} />
      </Suspense>
    </main>
  );
}

async function LoginWithRedirect({ searchParams }: { searchParams: SearchParams }) {
  const { next } = await searchParams;
  return <LoginForm nextPath={safeNextPath(typeof next === "string" ? next : null)} />;
}
