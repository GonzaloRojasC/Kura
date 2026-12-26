"use client";

import { ES } from "@/lib/i18n/es";

import { CreateForm } from "./create-menu";
import { Panel } from "./panel";

interface NewSpaceSheetProps {
  /** Resolves to false when it failed, so the typed name is kept. */
  onCreate: (name: string) => Promise<boolean>;
  onClose: () => void;
}

/** Phone: a sheet to name a new space, closed once it is created or dismissed. */
export function NewSpaceSheet({ onCreate, onClose }: NewSpaceSheetProps) {
  return (
    <Panel title={ES.create.newSpace.toUpperCase()} onClose={onClose}>
      <CreateForm mode="space" onLink={async () => false} onSpace={onCreate} onDone={onClose} />
    </Panel>
  );
}
