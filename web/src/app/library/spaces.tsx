"use client";

import { useState, type FormEvent } from "react";

import type { Space, SpaceList } from "@/lib/data";
import { flattenTree, isInside, pathOf } from "@/lib/data/spaces";
import { ES } from "@/lib/i18n/es";

import { CreateForm } from "./ui/create-menu";
import { confirmAction } from "./ui/confirm";
import { Icon } from "./ui/icons";

interface SpaceActionsProps {
  space: Space;
  /** Every space, to offer where this one can move. */
  spaces: Space[];
  onMove: (parentId: string | null) => void;
  /** Resolves to false when it failed, so the typed name is kept. */
  onRename: (name: string) => Promise<boolean>;
  onDelete: () => void;
}

/** Rename or delete the space being viewed; links in it are never deleted. */
export function SpaceActions({ space, spaces, onMove, onRename, onDelete }: SpaceActionsProps) {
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
      <label className="k-btn ghost small k-move">
        <Icon name="folder" className="size-[14px]" />
        {ES.space.move}
        <select
          aria-label={ES.space.moveTo}
          value={space.parent_id ?? ""}
          onChange={(event) => onMove(event.target.value || null)}
        >
          <option value="">{ES.space.top}</option>
          {spaces
            .filter((other) => !isInside(spaces, other.id, space.id))
            .map((other) => (
              <option key={other.id} value={other.id}>
                {pathOf(spaces, other.id).map((step) => step.name).join(" / ")}
              </option>
            ))}
        </select>
      </label>
      <button type="button" className="k-btn ghost small danger" onClick={remove}>
        <Icon name="trash" className="size-[14px]" />
        {ES.space.delete}
      </button>
    </div>
  );
}

interface SpacesListProps {
  spaces: SpaceList["spaces"];
  view: string;
  onView: (view: string) => void;
  onCreate: (name: string) => Promise<boolean>;
}

/** Phone: every space to jump to, and a field to create one. */
export function SpacesList({ spaces, view, onView, onCreate }: SpacesListProps) {
  return (
    <>
      {spaces.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          {flattenTree(spaces).map(([space, depth]) => (
            <button
              key={space.id}
              type="button"
              className="k-nav"
              style={depth ? { paddingLeft: 12 + depth * 16 } : undefined}
              aria-current={view === space.id ? "page" : undefined}
              onClick={() => onView(space.id)}
            >
              <span className="k-dot">
                <i />
              </span>
              {space.name}
              <span className="k-count">{space.item_count}</span>
            </button>
          ))}
        </div>
      )}
      <span className="k-label k-form-label">{ES.spacesPanel.create}</span>
      <CreateForm mode="space" onLink={async () => false} onSpace={onCreate} onDone={() => {}} cancelable={false} />
    </>
  );
}
