/** Whether a link's source can still be read, as the PC recorded it in `metadata.availability`. */

import type { Item } from "./types";

/** unavailable: private or gone when captured. removed: deleted at the source after it was saved. */
export type Availability = "unavailable" | "removed";

export function availability(item: Pick<Item, "status" | "metadata">): Availability | null {
  const value = item.metadata?.availability;
  if (value === "removed") return "removed";
  // A retried link is processed again; the old verdict no longer applies.
  if (value === "unavailable" && item.status === "failed") return "unavailable";
  return null;
}
