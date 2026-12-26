"use client";

import { useState, type FormEvent } from "react";

import type { SpaceList } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";
import { isPhoneLayout } from "./motion";
import { NewSpaceSheet } from "./new-space";

type Listed = SpaceList["spaces"][number];

interface FoldersProps {
  spaces: Listed[];
  onOpen: (id: string) => void;
  /** Resolves to false when it failed, so the typed name is kept. */
  onCreate: (name: string) => Promise<boolean>;
}

/** Every space as a folder, with a last one to create another: named in place on
 * the desktop, in a sheet on the phone. */
export function Folders({ spaces, onOpen, onCreate }: FoldersProps) {
  const [naming, setNaming] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [name, setName] = useState("");

  const create = async (event: FormEvent) => {
    event.preventDefault();
    if (!name.trim()) return;
    if (await onCreate(name)) {
      setName("");
      setNaming(false);
    }
  };

  return (
    <section className="k-folders" aria-label={ES.folders.label}>
      {spaces.map((space) => (
        <button key={space.id} type="button" className="k-folder" onClick={() => onOpen(space.id)}>
          <Icon name="folder" />
          <span className="k-folder-name">{space.name}</span>
          <span className="k-folder-meta">{ES.folders.meta(space.item_count)}</span>
        </button>
      ))}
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
        <button type="button" className="k-folder new" onClick={() => (isPhoneLayout() ? setSheet(true) : setNaming(true))}>
          <Icon name="plus" />
          <span className="k-folder-name">{ES.folders.newTop}</span>
        </button>
      )}
      {sheet && <NewSpaceSheet onCreate={onCreate} onClose={() => setSheet(false)} />}
    </section>
  );
}
