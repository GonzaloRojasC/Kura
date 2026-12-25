"use client";

import { useEffect, useState, type FormEvent } from "react";

import { describeError, type Item, type LocalBackend, type SpaceList } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

import { Icon } from "./ui/icons";
import { Panel } from "./ui/panel";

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
    <Panel title={ES.share.title} onClose={() => onClose(false)}>
      <form onSubmit={done} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        <p>{ES.share.saved}</p>
        <p className="k-foot" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
          {item.url}
        </p>
        <div className="k-chips">
          {spaces.map((space) => {
            // A link shared again keeps the spaces it already has.
            const kept = item.space_ids.includes(space.id);
            const on = kept || chosen.has(space.id);
            return (
              <button key={space.id} type="button" className="k-chip" aria-pressed={on} disabled={kept} onClick={() => toggle(space.id)}>
                {on && <Icon name="check" className="size-[14px]" />}
                {space.name}
              </button>
            );
          })}
        </div>
        <input
          className="k-field"
          value={name}
          onChange={(event) => setName(event.target.value)}
          placeholder={ES.share.newSpace}
          aria-label={ES.share.newSpace}
          maxLength={60}
        />
        {error && (
          <p role="alert" className="k-alert">
            {error}
          </p>
        )}
        <div className="k-actions" style={{ justifyContent: "flex-end" }}>
          <button type="button" className="k-btn ghost" onClick={() => onClose(false)}>
            {ES.share.keepInbox}
          </button>
          <button type="submit" disabled={saving} className="k-btn primary">
            {ES.share.done}
          </button>
        </div>
      </form>
    </Panel>
  );
}
