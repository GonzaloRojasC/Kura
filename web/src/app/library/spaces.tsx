"use client";

import { useState, type FormEvent } from "react";

import type { Space, SpaceList } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

import { confirmAction } from "./ui/confirm";
import { Folders } from "./ui/folders";
import { Icon } from "./ui/icons";

interface SpaceActionsProps {
  space: Space;
  /** Resolves to false when it failed, so the typed name is kept. */
  onRename: (name: string) => Promise<boolean>;
  onDelete: () => void;
}

/** Rename or delete the space being viewed; links in it are never deleted. */
export function SpaceActions({ space, onRename, onDelete }: SpaceActionsProps) {
  const [name, setName] = useState<string | null>(null);

  const rename = async (event: FormEvent) => {
    event.preventDefault();
    if (name?.trim() && (await onRename(name))) setName(null);
  };
  const remove = async () => {
    if (await confirmAction(ES.space.confirmDelete(space.name))) onDelete();
  };

  if (name !== null) {
    return (
      <form onSubmit={rename} className="k-space-actions">
        <input
          className="k-field"
          style={{ height: 36, maxWidth: 260 }}
          value={name}
          onChange={(event) => setName(event.target.value)}
          aria-label={ES.space.name}
          maxLength={60}
          autoFocus
        />
        <button type="submit" className="k-btn primary small" disabled={!name.trim()}>
          {ES.space.save}
        </button>
        <button type="button" className="k-btn ghost small" onClick={() => setName(null)}>
          {ES.space.cancel}
        </button>
      </form>
    );
  }
  return (
    <div className="k-space-actions">
      <button type="button" className="k-btn ghost small" onClick={() => setName(space.name)}>
        <Icon name="pencil" className="size-[14px]" />
        {ES.space.rename}
      </button>
      <button type="button" className="k-btn ghost small danger" onClick={remove}>
        <Icon name="trash" className="size-[14px]" />
        {ES.space.delete}
      </button>
    </div>
  );
}

interface SpacesListProps {
  spaces: SpaceList["spaces"];
  onView: (view: string) => void;
  onCreate: (name: string) => Promise<boolean>;
}

/** Phone: every space as a folder to open, and one more to create a space. */
export function SpacesList({ spaces, onView, onCreate }: SpacesListProps) {
  return <Folders spaces={spaces} onOpen={onView} onCreate={onCreate} />;
}
