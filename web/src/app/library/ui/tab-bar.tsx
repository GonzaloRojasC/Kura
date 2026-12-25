import { ES } from "@/lib/i18n/es";

import { Icon } from "./icons";

interface TabBarProps {
  view: string;
  panel: string | null;
  onView: (view: string) => void;
  onCreate: () => void;
  onSpaces: () => void;
  /** Null where there is nothing to set up. */
  onSettings: (() => void) | null;
}

/** Phone navigation at the bottom, with the orange + in the middle. */
export function TabBar({ view, panel, onView, onCreate, onSpaces, onSettings }: TabBarProps) {
  const current = (on: boolean) => (on ? "page" : undefined);
  return (
    <nav className="k-tabbar" aria-label={ES.nav.libraryTab}>
      <button type="button" aria-current={current(!panel && view === "all")} onClick={() => onView("all")}>
        <Icon name="all" className="size-[22px]" />
        {ES.nav.libraryTab}
      </button>
      <button type="button" aria-current={current(!panel && view === "inbox")} onClick={() => onView("inbox")}>
        <Icon name="inbox" className="size-[22px]" />
        {ES.nav.inbox}
      </button>
      <button type="button" className="k-plus" onClick={onCreate} aria-label={ES.create.open}>
        <Icon name="plus" className="size-[24px]" />
      </button>
      <button type="button" aria-current={current(panel === "spaces")} onClick={onSpaces}>
        <Icon name="folder" className="size-[22px]" />
        {ES.nav.spaces}
      </button>
      <button type="button" aria-current={current(panel === "settings")} onClick={() => onSettings?.()} disabled={!onSettings}>
        <Icon name="settings" className="size-[22px]" />
        {ES.nav.settings}
      </button>
    </nav>
  );
}
