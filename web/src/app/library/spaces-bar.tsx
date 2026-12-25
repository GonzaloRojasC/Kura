"use client";

import { useState, type FormEvent } from "react";

import type { SpaceList } from "@/lib/data";

const BUTTON = "rounded border border-neutral-600 px-3 py-1";
const INPUT = "min-w-0 flex-1 rounded border border-neutral-600 bg-transparent px-3 py-1";

interface SpacesBarProps {
  spaces: SpaceList | null;
  /** `"all"`, `"inbox"` or a space id. */
  view: string;
  onView: (view: string) => void;
  /** Each resolves to false when the change failed, so the typed name is kept. */
  onCreate: (name: string) => Promise<boolean>;
  onRename: (id: string, name: string) => Promise<boolean>;
  onDelete: (id: string) => void;
}

/** The view selector (All, Inbox, each space) and space management. */
export function SpacesBar({ spaces, view, onView, onCreate, onRename, onDelete }: SpacesBarProps) {
  const [name, setName] = useState("");
  const [renaming, setRenaming] = useState<{ id: string; name: string } | null>(null);
  const selected = spaces?.spaces.find((space) => space.id === view);
  const views = [
    { id: "all", name: "All", count: spaces?.all_count },
    { id: "inbox", name: "Inbox", count: spaces?.inbox_count },
    ...(spaces?.spaces ?? []).map((space) => ({ id: space.id, name: space.name, count: space.item_count })),
  ];

  const create = async (event: FormEvent) => {
    event.preventDefault();
    if (name.trim() && (await onCreate(name))) setName("");
  };
  const rename = async (event: FormEvent) => {
    event.preventDefault();
    if (renaming?.name.trim() && (await onRename(renaming.id, renaming.name))) setRenaming(null);
  };
  const remove = () => {
    if (!selected) return;
    const question = `Delete the space "${selected.name}"? No links are deleted: items in no other space go back to the Inbox.`;
    if (window.confirm(question)) onDelete(selected.id);
  };

  return (
    <div className="flex flex-col gap-2 text-sm">
      <nav aria-label="Views" className="flex flex-wrap gap-2">
        {views.map((entry) => (
          <button
            key={entry.id}
            type="button"
            aria-pressed={view === entry.id}
            className={`${BUTTON} ${view === entry.id ? "bg-neutral-600/40 font-medium" : ""}`}
            onClick={() => onView(entry.id)}
          >
            {entry.name}
            {entry.count !== undefined && ` (${entry.count})`}
          </button>
        ))}
      </nav>
      <form onSubmit={create} className="flex gap-2">
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="New space"
          aria-label="New space"
          className={INPUT}
        />
        <button type="submit" disabled={!name.trim()} className={BUTTON}>
          Create
        </button>
      </form>
      {selected &&
        (renaming?.id === selected.id ? (
          <form onSubmit={rename} className="flex gap-2">
            <input
              value={renaming.name}
              onChange={(event) => setRenaming({ id: selected.id, name: event.target.value })}
              aria-label="Space name"
              className={INPUT}
            />
            <button type="submit" disabled={!renaming.name.trim()} className={BUTTON}>
              Save
            </button>
            <button type="button" className="underline" onClick={() => setRenaming(null)}>
              Cancel
            </button>
          </form>
        ) : (
          <p className="flex gap-3">
            <button type="button" className="underline" onClick={() => setRenaming({ id: selected.id, name: selected.name })}>
              Rename space
            </button>
            <button type="button" className="underline" onClick={remove}>
              Delete space
            </button>
          </p>
        ))}
    </div>
  );
}
