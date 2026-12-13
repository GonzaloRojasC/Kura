/** Whether Kura on the PC is reachable and its worker is running, from `GET /api/health`. */

import type { Health } from "./types";

/** The worker beats every 30 s; three missed beats mean it is off. */
export const ONLINE_WINDOW_MS = 90_000;

export type PcState = "unreachable" | "offline" | "online" | "busy";

export interface PcStatus {
  state: PcState;
  lastSeen: Date | null;
}

/** `health` is null when the API could not be reached. */
export function pcStatus(health: Health | null, now: Date): PcStatus {
  if (!health) return { state: "unreachable", lastSeen: null };
  const seen = health.worker?.last_seen_at;
  if (!seen) return { state: "offline", lastSeen: null };
  const lastSeen = new Date(seen);
  if (now.getTime() - lastSeen.getTime() > ONLINE_WINDOW_MS) return { state: "offline", lastSeen };
  return { state: health.worker?.current_item_id ? "busy" : "online", lastSeen };
}
