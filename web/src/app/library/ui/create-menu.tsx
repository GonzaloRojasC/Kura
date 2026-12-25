"use client";

import { useRef, useState, type FormEvent } from "react";

import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";
import { gsap, prefersReducedMotion, useGSAP } from "./motion";

type Mode = "menu" | "link" | "space";

interface CreateFormProps {
  mode: "link" | "space";
  /** Each resolves to false when it failed, so the typed text is kept. */
  onLink: (url: string) => Promise<boolean>;
  onSpace: (name: string) => Promise<boolean>;
  onDone: () => void;
  /** Hide the cancel button where there is nothing to close (the phone spaces sheet). */
  cancelable?: boolean;
}

/** The form to add a link or create a space; used by the desktop menu and the phone sheet. */
export function CreateForm({ mode, onLink, onSpace, onDone, cancelable = true }: CreateFormProps) {
  const [text, setText] = useState("");
  const [saving, setSaving] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const value = text.trim();
    if (!value) return;
    setSaving(true);
    const ok = await (mode === "link" ? onLink(value) : onSpace(value));
    setSaving(false);
    if (ok) {
      setText("");
      onDone();
    }
  };
  return (
    <form onSubmit={submit} className="k-create-form">
      <input
        className="k-field"
        type={mode === "link" ? "url" : "text"}
        value={text}
        onChange={(event) => setText(event.target.value)}
        placeholder={mode === "link" ? ES.create.linkPlaceholder : ES.create.spacePlaceholder}
        aria-label={mode === "link" ? ES.create.linkPlaceholder : ES.create.spacePlaceholder}
        autoFocus
        maxLength={mode === "space" ? 60 : undefined}
        autoCapitalize={mode === "link" ? "none" : undefined}
      />
      <div className="k-actions" style={{ justifyContent: "flex-end" }}>
        {cancelable && (
          <button type="button" className="k-btn ghost small" onClick={onDone}>
            {ES.create.cancel}
          </button>
        )}
        <button type="submit" className="k-btn primary small" disabled={saving || !text.trim()}>
          {saving ? ES.create.saving : mode === "link" ? ES.create.save : ES.create.create}
        </button>
      </div>
    </form>
  );
}

/** Desktop: the orange + that opens into a small menu. */
export function CreateMenu({ onLink, onSpace }: Omit<CreateFormProps, "mode" | "onDone">) {
  const ref = useRef<HTMLDivElement>(null);
  const [mode, setMode] = useState<Mode | null>(null);
  const { contextSafe } = useGSAP({ scope: ref, dependencies: [mode] });

  useGSAP(
    () => {
      if (!mode || prefersReducedMotion()) return;
      gsap.from(".k-create-menu", { scale: 0.6, opacity: 0, duration: 0.28, ease: "back.out(1.6)" });
    },
    { scope: ref, dependencies: [mode === null] },
  );

  const toggle = contextSafe(() => {
    if (!prefersReducedMotion()) gsap.to(".k-create-btn svg", { rotate: mode ? 0 : 45, duration: 0.25, ease: "power2.out" });
    setMode(mode ? null : "menu");
  });
  const close = contextSafe(() => {
    if (!prefersReducedMotion()) gsap.to(".k-create-btn svg", { rotate: 0, duration: 0.25 });
    setMode(null);
  });

  return (
    <div ref={ref} className="k-create" onKeyDown={(event) => event.key === "Escape" && close()}>
      {mode && (
        <div className="k-create-menu" role="menu">
          {mode === "menu" ? (
            <>
              <button type="button" role="menuitem" className="k-menu-item" onClick={() => setMode("link")}>
                <Icon name="link" />
                {ES.create.addLink}
              </button>
              <button type="button" role="menuitem" className="k-menu-item" onClick={() => setMode("space")}>
                <Icon name="folder" />
                {ES.create.newSpace}
              </button>
            </>
          ) : (
            <CreateForm mode={mode} onLink={onLink} onSpace={onSpace} onDone={close} />
          )}
        </div>
      )}
      <button type="button" className="k-create-btn" onClick={toggle} aria-label={ES.create.open} aria-expanded={mode !== null}>
        <Icon name="plus" className="size-[24px]" />
      </button>
    </div>
  );
}
