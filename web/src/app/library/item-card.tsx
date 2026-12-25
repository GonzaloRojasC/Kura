import { useState } from "react";

import type { Item, Space } from "@/lib/data";

const STATUS_LABELS: Record<Item["status"], string> = {
  pending: "Waiting for your PC",
  processing: "Processing…",
  done: "Ready",
  failed: "Failed",
};

interface ItemCardProps {
  item: Item;
  busy: boolean;
  /** Every space, ordered by name. */
  spaces: Space[];
  onSpaces: (id: string, spaceIds: string[]) => void;
  onRetry: (id: string) => void;
  onDelete: (id: string) => void;
}

/** One saved link: what Kura learned about it, or why it failed. */
export function ItemCard({ item, busy, spaces, onSpaces, onRetry, onDelete }: ItemCardProps) {
  const [editing, setEditing] = useState(false);
  const inSpaces = spaces.filter((space) => item.space_ids.includes(space.id));
  const label = item.title || item.canonical_url;
  // Items made on the phone have no revision until the PC has them.
  const unsynced = item.rev === 0;
  return (
    <li className="flex gap-3 border-b border-neutral-700 py-3">
      {item.thumbnail_url && (
        // Thumbnails come from any site; they are not optimized in a static export.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={item.thumbnail_url}
          alt=""
          className="h-16 w-24 shrink-0 object-cover"
          loading="lazy"
          referrerPolicy="no-referrer"
        />
      )}
      <div className="flex min-w-0 flex-col gap-1">
        <a href={item.url} target="_blank" rel="noreferrer noopener" className="font-medium underline">
          {label}
        </a>
        <p className="text-sm text-neutral-400">
          {item.source}
          {item.author && ` · ${item.author}`} · {unsynced ? "Saved on this phone, not synced yet" : STATUS_LABELS[item.status]}
          {item.content_type && ` · ${item.content_type}`}
        </p>
        {item.summary && <p className="text-sm">{item.summary}</p>}
        {item.tags.length > 0 && (
          <p className="text-sm text-neutral-400">{item.tags.map((tag) => `#${tag}`).join(" ")}</p>
        )}
        {inSpaces.length > 0 && (
          <ul aria-label="Spaces" className="flex flex-wrap gap-1 text-sm">
            {inSpaces.map((space) => (
              <li key={space.id} className="rounded-full border border-neutral-600 px-2">
                {space.name}
              </li>
            ))}
          </ul>
        )}
        {editing && (
          <fieldset className="flex flex-col text-sm" disabled={busy}>
            <legend className="sr-only">Spaces for {label}</legend>
            {spaces.length === 0 && <p className="text-neutral-400">No spaces yet. Create one above.</p>}
            {spaces.map((space) => {
              const checked = item.space_ids.includes(space.id);
              return (
                <label key={space.id} className="flex items-center gap-2 py-1">
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() =>
                      onSpaces(
                        item.id,
                        checked ? item.space_ids.filter((id) => id !== space.id) : [...item.space_ids, space.id],
                      )
                    }
                  />
                  {space.name}
                </label>
              );
            })}
          </fieldset>
        )}
        {item.status === "failed" && (
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-red-400">{item.last_error ?? "Something went wrong."}</span>
            <button type="button" className="underline" disabled={busy} onClick={() => onRetry(item.id)}>
              {busy ? "Working…" : "Retry"}
            </button>
          </p>
        )}
        <p className="flex gap-3 text-sm">
          <button type="button" className="underline" aria-expanded={editing} onClick={() => setEditing((open) => !open)}>
            {editing ? "Close spaces" : "Spaces"}
          </button>
          <button
            type="button"
            className="underline"
            disabled={busy}
            aria-label={`Delete ${label}`}
            onClick={() => onDelete(item.id)}
          >
            Delete
          </button>
        </p>
      </div>
    </li>
  );
}
