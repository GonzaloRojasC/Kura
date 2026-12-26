"use client";

import { useRef, useState, type FormEvent, type PointerEvent } from "react";

import type { Item, Space } from "@/lib/data";
import { availability } from "@/lib/data/availability";
import { ES } from "@/lib/i18n/es";
import { hostOf } from "@/lib/ui/cover";
import { relativeTime } from "@/lib/ui/time";

import { confirmAction } from "./confirm";
import { Icon } from "./icons";
import { useThumb } from "./thumb";
import { gsap, isPhoneLayout, prefersReducedMotion, useGSAP } from "./motion";
import { NewSpaceSheet } from "./new-space";

interface DetailProps {
  item: Item;
  spaces: Space[];
  busy: boolean;
  waiting: boolean;
  now: Date;
  onClose: () => void;
  onSpaces: (id: string, spaceIds: string[]) => void;
  onRetry: (id: string) => void;
  onDelete: (id: string) => void;
  /** Creates a space and puts this link in it. */
  onNewSpace: (id: string, name: string) => void;
}

/** Everything about one link: side panel on desktop, bottom sheet on the phone. */
export function Detail({ item, spaces, busy, waiting, now, onClose, onSpaces, onRetry, onDelete, onNewSpace }: DetailProps) {
  const gone = availability(item);
  const { src: thumb, onError: thumbFailed } = useThumb(item);
  const ref = useRef<HTMLDivElement>(null);
  const { contextSafe } = useGSAP({ scope: ref });
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.from(".k-scrim", { opacity: 0, duration: 0.25 });
      gsap.from(".k-detail", isPhoneLayout() ? { yPercent: 100, duration: 0.4, ease: "power3.out" } : { x: 40, opacity: 0, duration: 0.3, ease: "power3.out" });
    },
    { scope: ref },
  );

  // Leave the way it came in, then unmount.
  const close = contextSafe(() => {
    if (prefersReducedMotion()) return onClose();
    gsap.to(".k-scrim", { opacity: 0, duration: 0.25 });
    gsap.to(".k-detail", { ...(isPhoneLayout() ? { yPercent: 100 } : { x: 40, opacity: 0 }), duration: 0.28, ease: "power2.in", onComplete: onClose });
  });

  // Phone: drag the top of the sheet down to close it.
  const drag = useRef<{ y: number; dy: number } | null>(null);
  const onDragStart = (event: PointerEvent<HTMLDivElement>) => {
    if (!isPhoneLayout() || (event.target as HTMLElement).closest("button")) return;
    drag.current = { y: event.clientY, dy: 0 };
    event.currentTarget.setPointerCapture(event.pointerId);
  };
  const onDragMove = (event: PointerEvent<HTMLDivElement>) => {
    if (!drag.current) return;
    drag.current.dy = Math.max(0, event.clientY - drag.current.y);
    gsap.set(event.currentTarget.parentElement, { y: drag.current.dy });
  };
  const onDragEnd = (event: PointerEvent<HTMLDivElement>) => {
    const moved = drag.current?.dy ?? 0;
    drag.current = null;
    if (moved > 90) close();
    else gsap.to(event.currentTarget.parentElement, { y: 0, duration: 0.3, ease: "power3.out" });
  };

  const title = item.title || hostOf(item.url) || item.url;
  const toggle = (id: string) =>
    onSpaces(item.id, item.space_ids.includes(id) ? item.space_ids.filter((other) => other !== id) : [...item.space_ids, id]);
  const [naming, setNaming] = useState(false);
  const [sheet, setSheet] = useState(false);
  const [draft, setDraft] = useState("");
  const addSpace = (event: FormEvent) => {
    event.preventDefault();
    const name = draft.trim();
    if (name) onNewSpace(item.id, name);
    setDraft("");
    setNaming(false);
  };
  const remove = async () => {
    if (await confirmAction(ES.detail.confirmDelete(title))) onDelete(item.id);
  };

  return (
    <div ref={ref} onKeyDown={(event) => event.key === "Escape" && close()}>
      <div className="k-scrim" onClick={close} />
      <div className="k-detail" role="dialog" aria-modal="true" aria-label={title}>
        <div className="k-sheet-top" onPointerDown={onDragStart} onPointerMove={onDragMove} onPointerUp={onDragEnd} onPointerCancel={onDragEnd}>
          <span className="k-grab" aria-hidden="true" />
          <button type="button" className="k-close" onClick={close} aria-label={ES.detail.close} autoFocus>
            <Icon name="close" className="size-[16px]" />
          </button>
        </div>
        <div className="k-detail-body">
          {thumb && (
            <div className="k-media">
              {/* eslint-disable-next-line @next/next/no-img-element -- remote thumbnails in a static export. */}
              <img src={thumb} onError={thumbFailed} alt="" referrerPolicy="no-referrer" />
            </div>
          )}
          <div>
            <h2>{title}</h2>
            <div className="k-row">
              <span>{item.author ?? hostOf(item.url)}</span>
              <span>{relativeTime(item.created_at, now)}</span>
            </div>
          </div>

          {gone ? (
            <p className="k-note gone">{gone === "removed" ? ES.detail.removedNote : ES.detail.unavailableNote}</p>
          ) : waiting ? (
            <p className="k-note">{ES.detail.waitingNote}</p>
          ) : item.status === "failed" ? (
            <p className="k-note error">{item.last_error ?? ES.detail.failedNote}</p>
          ) : item.status !== "done" ? (
            <p className="k-note">{item.status === "processing" ? ES.tile.processing : ES.detail.queuedNote}</p>
          ) : null}

          {item.summary && (
            <section>
              <h5>{ES.detail.summary}</h5>
              <p>{item.summary}</p>
            </section>
          )}
          {item.key_points.length > 0 && (
            <section>
              <h5>{ES.detail.keyPoints}</h5>
              <ul className="k-points">
                {item.key_points.map((point) => (
                  <li key={point}>{point}</li>
                ))}
              </ul>
            </section>
          )}

          <section>
            <h5>{ES.detail.spaces}</h5>
            <div className="k-chips">
              {spaces.map((space) => {
                const on = item.space_ids.includes(space.id);
                return (
                  <button key={space.id} type="button" className="k-chip" aria-pressed={on} disabled={busy} onClick={() => toggle(space.id)}>
                    {on && <Icon name="check" className="size-[14px]" />}
                    {space.name}
                  </button>
                );
              })}
              {naming ? (
                <form onSubmit={addSpace} className="k-chip-form">
                  <input
                    className="k-chip k-chip-input"
                    value={draft}
                    maxLength={60}
                    autoFocus
                    placeholder={ES.detail.newSpacePlaceholder}
                    aria-label={ES.detail.newSpace}
                    onChange={(event) => setDraft(event.target.value)}
                    onBlur={() => !draft.trim() && setNaming(false)}
                    onKeyDown={(event) => {
                      if (event.key === "Escape") {
                        event.stopPropagation();
                        setNaming(false);
                      }
                    }}
                  />
                </form>
              ) : (
                <button type="button" className="k-chip k-chip-add" disabled={busy} onClick={() => (isPhoneLayout() ? setSheet(true) : setNaming(true))} aria-label={ES.detail.newSpace} title={ES.detail.newSpace}>
                  <Icon name="plus" className="size-[14px]" />
                </button>
              )}
            </div>
          </section>

          {item.tags.length > 0 && (
            <section>
              <h5>{ES.detail.tags}</h5>
              <div className="k-chips">
                {item.tags.map((tag) => (
                  <span key={tag} className="k-chip">
                    #{tag}
                  </span>
                ))}
              </div>
            </section>
          )}

          <div className="k-actions">
            <a className="k-btn primary" href={item.url} target="_blank" rel="noreferrer noopener">
              <Icon name="link" className="size-[16px]" />
              {ES.detail.open}
            </a>
            {item.status === "failed" && (
              <button type="button" className="k-btn" disabled={busy} onClick={() => onRetry(item.id)}>
                <Icon name="retry" className="size-[16px]" />
                {ES.detail.retry}
              </button>
            )}
            <button type="button" className="k-btn ghost danger" disabled={busy} onClick={remove}>
              <Icon name="trash" className="size-[16px]" />
              {busy ? ES.detail.working : ES.detail.delete}
            </button>
          </div>
        </div>
      </div>
      {sheet && (
        <NewSpaceSheet
          onCreate={async (name) => {
            onNewSpace(item.id, name);
            return true;
          }}
          onClose={() => setSheet(false)}
        />
      )}
    </div>
  );
}
