import type { Item } from "./types";

export function item(id: string, createdAt: string, extra: Partial<Item> = {}): Item {
  return {
    id,
    url: `https://example.com/${id}`,
    canonical_url: `https://example.com/${id}`,
    source: "article",
    status: "pending",
    last_error: null,
    captured_from: "desktop",
    title: null,
    author: null,
    published_at: null,
    thumbnail_url: null,
    summary: null,
    key_points: [],
    tags: [],
    space_ids: [],
    content_type: null,
    language: null,
    metadata: {},
    created_at: createdAt,
    updated_at: createdAt,
    processed_at: null,
    rev: 1,
    ...extra,
  };
}
