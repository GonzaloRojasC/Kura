/** Whether the worker on the owner's PC is running, from its heartbeats. */

export interface Heartbeat {
  worker_id: string;
  last_seen_at: string;
  current_job_id: number | null;
}

/** The worker beats every 30 s; three missed beats mean it is off. */
export const ONLINE_WINDOW_MS = 90_000;

export interface WorkerStatus {
  online: boolean;
  busy: boolean;
  lastSeen: Date | null;
}

export function workerStatus(heartbeats: Heartbeat[], now: Date): WorkerStatus {
  const latest = heartbeats.reduce<Heartbeat | null>(
    (best, beat) =>
      !best || Date.parse(beat.last_seen_at) > Date.parse(best.last_seen_at) ? beat : best,
    null,
  );
  if (!latest) return { online: false, busy: false, lastSeen: null };
  const lastSeen = new Date(latest.last_seen_at);
  const online = now.getTime() - lastSeen.getTime() <= ONLINE_WINDOW_MS;
  return { online, busy: online && latest.current_job_id !== null, lastSeen };
}
