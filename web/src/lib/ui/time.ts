/** Relative dates in Spanish ("hace 3 h") and the time windows of the library filter. */
export type TimeWindow = "all" | "month" | "week";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const WINDOW_DAYS: Record<TimeWindow, number> = { all: Infinity, month: 30, week: 7 };

function elapsed(iso: string, now: Date): number {
  const time = Date.parse(iso);
  return Number.isNaN(time) ? 0 : Math.max(0, now.getTime() - time);
}

/** How long ago a date was, short and in Spanish. Future or invalid dates read as "recién". */
export function relativeTime(iso: string, now: Date): string {
  const ms = elapsed(iso, now);
  if (ms < MINUTE) return "recién";
  if (ms < HOUR) return `hace ${Math.floor(ms / MINUTE)} min`;
  if (ms < DAY) return `hace ${Math.floor(ms / HOUR)} h`;
  if (ms < 2 * DAY) return "ayer";
  if (ms < 7 * DAY) return `hace ${Math.floor(ms / DAY)} días`;
  if (ms < 30 * DAY) return `hace ${Math.floor(ms / (7 * DAY))} sem`;
  return `hace ${Math.floor(ms / (30 * DAY))} meses`;
}

/** Whether a date falls inside the chosen window, counted back from now. */
export function inWindow(iso: string, window: TimeWindow, now: Date): boolean {
  return elapsed(iso, now) <= WINDOW_DAYS[window] * DAY;
}

/** Hour and minute in the owner's local time, e.g. "14:30". */
export function clockTime(date: Date): string {
  return date.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" });
}
