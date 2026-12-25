/** The most used tags across items, most used first, ties by name. */
export function topTags(items: { tags: string[] }[], count: number): string[] {
  const uses = new Map<string, number>();
  for (const item of items) for (const tag of item.tags) uses.set(tag, (uses.get(tag) ?? 0) + 1);
  return [...uses.entries()]
    .sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
    .slice(0, count)
    .map(([tag]) => tag);
}
