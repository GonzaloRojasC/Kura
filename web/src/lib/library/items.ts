/** Items as the library list shows them, and how live changes update the list. */

export type ItemStatus = "pending" | "processing" | "done" | "failed";

export interface LibraryItem {
  id: string;
  url: string;
  canonical_url: string;
  source: string;
  status: ItemStatus;
  last_error: string | null;
  title: string | null;
  author: string | null;
  thumbnail_url: string | null;
  summary: string | null;
  key_points: string[];
  tags: string[];
  content_type: string | null;
  created_at: string;
}

const LIST_FIELDS = [
  "id",
  "url",
  "canonical_url",
  "source",
  "status",
  "last_error",
  "title",
  "author",
  "thumbnail_url",
  "summary",
  "key_points",
  "tags",
  "content_type",
  "created_at",
] as const satisfies readonly (keyof LibraryItem)[];

/** Columns to select; leaves out the full text and the search vector. */
export const ITEM_COLUMNS = LIST_FIELDS.join(",");

export interface ItemChange {
  eventType: "INSERT" | "UPDATE" | "DELETE";
  new: object;
  old: { id?: unknown };
}

/** Applies one Realtime change to the list, keeping it newest first. */
export function applyItemChange(items: LibraryItem[], change: ItemChange): LibraryItem[] {
  if (change.eventType === "DELETE") {
    return items.filter((item) => item.id !== change.old.id);
  }
  const fields = listFields(change.new);
  const existing = items.find((item) => item.id === fields.id);
  const changed = existing ? { ...existing, ...fields } : withDefaults(fields);
  const rest = items.filter((item) => item.id !== changed.id);
  return [...rest, changed].sort(newestFirst);
}

/**
 * Applies one Realtime change to search results: items already shown are
 * updated in place (keeping the ranking) or removed; others are not added,
 * since only the search decides what matches.
 */
export function applyItemChangeToResults(results: LibraryItem[], change: ItemChange): LibraryItem[] {
  if (change.eventType === "DELETE") {
    return results.filter((item) => item.id !== change.old.id);
  }
  const fields = listFields(change.new);
  if (!results.some((item) => item.id === fields.id)) return results;
  return results.map((item) => (item.id === fields.id ? { ...item, ...fields } : item));
}

/**
 * The list columns present in a change. Realtime leaves out large columns that
 * did not change, so missing keys mean "unchanged", not "empty".
 */
function listFields(row: object): Partial<LibraryItem> {
  const values = row as Record<string, unknown>;
  return Object.fromEntries(
    LIST_FIELDS.filter((field) => field in values).map((field) => [field, values[field]]),
  ) as Partial<LibraryItem>;
}

function withDefaults(fields: Partial<LibraryItem>): LibraryItem {
  return { ...fields, tags: fields.tags ?? [], key_points: fields.key_points ?? [] } as LibraryItem;
}

function newestFirst(a: LibraryItem, b: LibraryItem): number {
  // Compare instants: REST and Realtime may format timestamps differently.
  return Date.parse(b.created_at) - Date.parse(a.created_at);
}
