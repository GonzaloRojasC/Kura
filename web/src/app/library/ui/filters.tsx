import type { ReactNode } from "react";

import type { TimeWindow } from "@/lib/ui/time";
import { ES } from "@/lib/i18n/es";

import { Icon, SourceIcon } from "./icons";

interface FiltersProps {
  /** Sources present in the current view, with how many links each has. */
  sources: [string, number][];
  total: number;
  source: string | null;
  onSource: (source: string | null) => void;
  tag: string | null;
  onTag: (tag: string | null) => void;
  when: TimeWindow;
  onWhen: (when: TimeWindow) => void;
  /** Phone: the space pills, shown first in the same scrolling row. */
  phoneLead: ReactNode;
}

const WHEN: TimeWindow[] = ["all", "month", "week"];

/** Source pills, the active tag and the time window; one row on desktop, scrollers on the phone. */
export function Filters({ sources, total, source, onSource, tag, onTag, when, onWhen, phoneLead }: FiltersProps) {
  return (
    <>
      <div className="k-filters k-desk-only">
        <span className="k-label" style={{ marginRight: 6 }}>
          {ES.filters.sources}
        </span>
        <button type="button" className="k-pill" aria-pressed={source === null} onClick={() => onSource(null)}>
          {ES.filters.allSources} <span className="k-c">{total}</span>
        </button>
        {sources.map(([name, count]) => (
          <button key={name} type="button" className="k-pill" aria-pressed={source === name} onClick={() => onSource(source === name ? null : name)}>
            <SourceIcon source={name} />
            {ES.sources[name] ?? name} <span className="k-c">{count}</span>
          </button>
        ))}
        {tag && (
          <span className="k-active-tag">
            #{tag}
            <button type="button" onClick={() => onTag(null)} aria-label={ES.filters.clearTag}>
              <Icon name="close" className="size-[14px]" />
            </button>
          </span>
        )}
        <div className="k-when k-glass">
          {WHEN.map((option) => (
            <button key={option} type="button" aria-pressed={when === option} onClick={() => onWhen(option)}>
              {ES.filters.when[option]}
            </button>
          ))}
        </div>
      </div>
      <div className="k-scroller k-phone-only">
        {phoneLead}
        {sources.length > 1 && (
          <label className="k-pill k-picker" aria-pressed={source !== null}>
            {source ? <SourceIcon source={source} /> : <Icon name="all" className="size-[15px]" />}
            {source ? (ES.sources[source] ?? source) : ES.filters.picker}
            <Icon name="chevron" className="size-[14px]" />
            <select
              aria-label={ES.filters.sources}
              value={source ?? ""}
              onChange={(event) => onSource(event.target.value || null)}
            >
              <option value="">{`${ES.filters.allSources} (${total})`}</option>
              {sources.map(([name, count]) => (
                <option key={name} value={name}>
                  {`${ES.sources[name] ?? name} (${count})`}
                </option>
              ))}
            </select>
          </label>
        )}
        {tag && (
          <button type="button" className="k-pill" aria-pressed="true" onClick={() => onTag(null)} aria-label={ES.filters.clearTag}>
            #{tag} <Icon name="close" className="size-[14px]" />
          </button>
        )}
      </div>
    </>
  );
}
