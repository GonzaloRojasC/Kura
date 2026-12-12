import { AccountStatus } from "./account-status";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-4 p-6">
      <h1 className="text-3xl font-semibold">Kura</h1>
      <p>Share a link from your phone and find it here later.</p>
      <AccountStatus />
    </main>
  );
}
