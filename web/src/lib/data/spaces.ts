/** Rules shared by both backends for spaces. */

import { KuraError } from "./errors";

export const SPACE_NAME_MAX = 60;

/** The trimmed name; 1–60 characters (the PC counts code points too). */
export function spaceName(name: string): string {
  const trimmed = name.trim();
  const length = [...trimmed].length;
  if (length < 1 || length > SPACE_NAME_MAX) throw new KuraError("invalid_name", "invalid_name", 400);
  return trimmed;
}

/** Case-insensitive name order, as the PC lists them. */
export function byName(a: { name: string }, b: { name: string }): number {
  return a.name.localeCompare(b.name, undefined, { sensitivity: "base" });
}
