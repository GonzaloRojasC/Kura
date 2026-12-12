import type { WorkerStatus } from "@/lib/library/worker-status";

/** Tells the owner whether their PC is processing links right now. */
export function WorkerBadge({ status }: { status: WorkerStatus }) {
  if (status.online) {
    return <p className="text-sm text-green-400">● Your PC is on{status.busy ? " and processing a link" : ""}</p>;
  }
  const since = status.lastSeen ? ` since ${status.lastSeen.toLocaleString()}` : "";
  return (
    <p className="text-sm text-neutral-400">
      ○ Your PC is off{since}. Saved links wait until it starts the worker again.
    </p>
  );
}
