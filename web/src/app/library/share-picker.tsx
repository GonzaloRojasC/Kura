"use client";

import { useEffect, useState, type FormEvent } from "react";

import { describeError, type Item, type LocalBackend, type SpaceList } from "@/lib/data";

interface SharePickerProps {
  backend: LocalBackend;
  /** The link just saved: it is already safe, in the Inbox unless spaces are chosen. */
  item: Item;
  onClose: (filed: boolean) => void;
}

/** Android only: the sheet shown after a share, to put the link in spaces. */
export function SharePicker({ backend, item, onClose }: SharePickerProps) {
  const [spaces, setSpaces] = useState<SpaceList["spaces"]>([]);
  const [chosen, setChosen] = useState<Set<string>>(new Set());
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    backend.listSpaces().then(
      (list) => active && setSpaces(list.spaces),
      (reason: unknown) => active && setError(describeError(reason)),
    );
    return () => {
      active = false;
    };
  }, [backend]);

  const toggle = (id: string) =>
    setChosen((current) => {
      const next = new Set(current);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const done = async (event: FormEvent) => {
    event.preventDefault();
    setSaving(true);
    try {
      await backend.fileItem(item.id, [...chosen], name);
      onClose(true);
    } catch (reason) {
      setError(describeError(reason));
      setSaving(false);
    }
  };

  return (
    <div className="fixed inset-0 z-10 flex items-end bg-black/60" onClick={() => onClose(false)}>
      <form
        role="dialog"
        aria-label="Choose spaces"
        onSubmit={done}
        onClick={(event) => event.stopPropagation()}
        className="flex max-h-[75vh] w-full flex-col gap-3 rounded-t-lg bg-neutral-900 p-4 text-neutral-100"
      >
        <p className="font-medium">Saved. Add it to spaces?</p>
        <p className="truncate text-neutral-400">{item.url}</p>
        <div className="flex flex-col overflow-y-auto">
          {spaces.map((space) => (
            <label key={space.id} className="flex items-center gap-2 py-2">
              <input
                type="checkbox"
                // A link shared again keeps the spaces it already has.
                checked={item.space_ids.includes(space.id) || chosen.has(space.id)}
                disabled={item.space_ids.includes(space.id)}
                onChange={() => toggle(space.id)}
              />
              {space.name}
            </label>
          ))}
        </div>
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder="New space (optional)"
          aria-label="New space (optional)"
          className="rounded border border-neutral-600 bg-transparent px-3 py-2"
        />
        {error && (
          <p role="alert" className="text-red-400">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-3">
          <button type="button" className="underline" onClick={() => onClose(false)}>
            Keep in Inbox
          </button>
          <button type="submit" disabled={saving} className="rounded border border-neutral-600 px-4 py-2">
            Done
          </button>
        </div>
      </form>
    </div>
  );
}
