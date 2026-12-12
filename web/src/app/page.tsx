import { AccountStatus } from "./account-status";
import { Library } from "./library/library";

export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-2xl flex-1 flex-col gap-4 p-6">
      <h1 className="text-3xl font-semibold">Kura</h1>
      <AccountStatus />
      <Library />
    </main>
  );
}
