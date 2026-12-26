"use client";

import { useState, type FormEvent } from "react";

import type { SpaceList } from "@/lib/data";
import { childrenOf } from "@/lib/data/spaces";
import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";

type Listed = SpaceList["spaces"][number];

interface FoldersProps {
  spaces: Listed[];
  /** The space being viewed, or null for the top level (All). */
  parentId: string | null;
  onOpen: (id: string) => void;
  /** Resolves to false when it failed, so the typed name is kept. */
  onCreate: (name: string, parentId: string | null) => Promise<boolean>;
}

/** The subspaces of the current view as folders, with a last one to create another. */
export function Folders({ spaces, parentId, onOpen, onCreate }: FoldersProps) {
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  const folders = childrenOf(spaces, parentId);

  const create = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    if (await onCreate(name, parentId)) {
      setName("");
      setNaming(false);
    }
  };

  return (
    <section className="k-folders" aria-label={ES.folders.label}>
      {folders.map((space) => {
        const inside = childrenOf(spaces, space.id).length;
        return (
          <button key={space.id} type="button" className="k-folder" onClick={() => onOpen(space.id)}>
            <Icon name="folder" />
            <span className="k-folder-name">{space.name}</span>
            <span className="k-folder-meta">{ES.folders.meta(space.item_count, inside)}</span>
          </button>
        );
      })}
      {naming ? (
        <form className="k-folder new" onSubmit={(event) => void create(event)}>
          <Icon name="folder" />
          <input
            className="k-folder-input"
            value={name}
            maxLength={60}
            autoFocus
            placeholder={ES.folders.placeholder}
            aria-label={ES.folders.placeholder}
            onChange={(event) => setName(event.target.value)}
            onBlur={() => !name.trim() && setNaming(false)}
            onKeyDown={(event) => event.key === "Escape" && setNaming(false)}
          />
        </form>
      ) : (
        <button type="button" className="k-folder new" onClick={() => setNaming(true)}>
          <Icon name="plus" />
          <span className="k-folder-name">{parentId ? ES.folders.newSub : ES.folders.newTop}</span>
        </button>
      )}
    </section>
  );
}
