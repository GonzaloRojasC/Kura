import { NETWORK_MESSAGE } from "@/lib/data";
import type { PcStatus } from "@/lib/data";

/** Tells the owner whether Kura on the PC is reachable and processing links. */
export function WorkerBadge({ status }: { status: PcStatus }) {
  switch (status.state) {
    case "busy":
      return <p className="text-sm text-green-400">● PC online and processing a link</p>;
    case "online":
      return <p className="text-sm text-green-400">● PC online</p>;
    case "offline": {
      const since = status.lastSeen ? ` since ${status.lastSeen.toLocaleString()}` : "";
      return (
        <p className="text-sm text-neutral-400">
          ○ PC offline{since}. Saved links wait until the worker runs again.
        </p>
      );
    }
    default:
      return <p className="text-sm text-neutral-400">○ {NETWORK_MESSAGE}</p>;
  }
}
