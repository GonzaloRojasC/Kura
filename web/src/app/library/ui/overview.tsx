import type { Item } from "@/lib/data";
import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";

const DAY = 86_400_000;

interface OverviewProps {
  items: Item[];
  inboxCount: number;
  tags: string[];
  activeTag: string | null;
  now: Date;
  onInbox: () => void;
  onTag: (tag: string | null) => void;
}

/** Inbox, this week's saves and the frequent tags, above the bento. */
export function Overview({ items, inboxCount, tags, activeTag, now, onInbox, onTag }: OverviewProps) {
  // Links saved on each of the last 7 days, oldest first.
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const days = Array.from({ length: 7 }, (_, index) => {
    const start = today - (6 - index) * DAY;
    return items.filter((item) => {
      const time = Date.parse(item.created_at);
      return time >= start && time < start + DAY;
    }).length;
  });
  const week = days.reduce((sum, count) => sum + count, 0);
  const peak = Math.max(1, ...days);

  return (
    <div className="k-overview">
      <button type="button" className="k-stat accent" onClick={onInbox}>
        <span className="k-label">{ES.overview.inbox}</span>
        <span className="k-big">{inboxCount}</span>
        <span className="k-foot k-desk-only">{ES.overview.inboxFoot(inboxCount)}</span>
        <span className="k-arrow" aria-hidden="true">
          <Icon name="arrow" />
        </span>
      </button>
      <div className="k-stat k-glass">
        <span className="k-label">{ES.overview.week}</span>
        <div className="k-bars" aria-hidden="true">
          {days.map((count, index) => (
            <i key={index} className={index === 6 ? "on" : undefined} style={{ height: `${Math.max(8, (count / peak) * 100)}%` }} />
          ))}
        </div>
        <span className="k-foot">{ES.overview.weekFoot(week)}</span>
      </div>
      <div className="k-stat k-glass">
        <span className="k-label">{ES.overview.tags}</span>
        {tags.length > 0 ? (
          <div className="k-tagcloud">
            {tags.map((tag) => (
              <button key={tag} type="button" aria-pressed={activeTag === tag} onClick={() => onTag(activeTag === tag ? null : tag)}>
                #{tag}
              </button>
            ))}
          </div>
        ) : null}
        <span className="k-foot">{tags.length > 0 ? ES.overview.tagsFoot : ES.overview.tagsEmpty}</span>
      </div>
    </div>
  );
}
