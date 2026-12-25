"use client";

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import {
  applyChangesToResults,
  asHttpBackend,
  asLocalBackend,
  describeError,
  finishLoad,
  getBackend,
  pcStatus,
  receiveChanges,
  startLoad,
  type Health,
  type Item,
  type LiveList,
  type SpaceList,
  type SyncChanges,
} from "@/lib/data";

import { ES } from "@/lib/i18n/es";
import { topTags } from "@/lib/ui/tags";
import { inWindow, type TimeWindow } from "@/lib/ui/time";

import { DeviceList } from "./devices";
import { SpaceActions, SpacesList } from "./spaces";
import { SyncBar } from "./sync-bar";
import { Backdrop } from "./ui/backdrop";
import { CreateForm, CreateMenu } from "./ui/create-menu";
import { Detail } from "./ui/detail";
import { Filters } from "./ui/filters";
import { Icon, Mark } from "./ui/icons";
import { gsap, prefersReducedMotion, useGSAP } from "./ui/motion";
import { Overview } from "./ui/overview";
import { Panel } from "./ui/panel";
import { Sidebar } from "./ui/sidebar";
import { TabBar } from "./ui/tab-bar";
import { Tile } from "./ui/tile";

const SEARCH_DELAY_MS = 300;
const HEALTH_POLL_MS = 5_000;

const neverChanges = () => () => {};
const desktopBackend = () => asHttpBackend(getBackend());

/** Whether anything in this change set can alter a view or its counts. */
const altersViews = (changes: SyncChanges) =>
  [changes.items, changes.deleted, changes.spaces, changes.deleted_spaces].some((list) => list?.length);

type PanelName = "devices" | "settings" | "spaces" | "create" | "link" | "space";

/** The library: bento of links, spaces, filters, search, capture, detail, and the PC status. */
export function Library() {
  const [list, setList] = useState<LiveList>({ items: [], loading: null });
  const loads = useRef(0);
  const [health, setHealth] = useState<Health | null>(null);
  const [now, setNow] = useState(() => new Date());
  const [query, setQuery] = useState("");
  // The last finished search or filtered view; kept while the next one runs so the list does not flash.
  const [search, setSearch] = useState<{ view: string; items: Item[] } | null>(null);
  const [spaces, setSpaces] = useState<SpaceList | null>(null);
  const [selected, setSelected] = useState("all");
  /** Bumped on every change, to read the spaces and the filtered view again. */
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((current) => current + 1), []);
  // A space deleted elsewhere falls back to All.
  const view = selected === "inbox" || spaces?.spaces.some((space) => space.id === selected) ? selected : "all";
  const [source, setSource] = useState<string | null>(null);
  const [tag, setTag] = useState<string | null>(null);
  const [when, setWhen] = useState<TimeWindow>("all");
  const [openId, setOpenId] = useState<string | null>(null);
  const [panel, setPanel] = useState<PanelName | null>(null);
  const [busy, setBusy] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const backend = getBackend();
    let active = true;

    const id = ++loads.current;
    setList((current) => startLoad(current, id));
    backend.listItems().then(
      (items) => {
        if (!active || id !== loads.current) return;
        setError(null);
        setList((current) => finishLoad(current, id, items));
      },
      (reason: unknown) => {
        if (!active || id !== loads.current) return;
        setError(describeError(reason));
        setList((current) => (current.loading?.id === id ? { items: current.items, loading: null } : current));
      },
    );

    const stop = backend.subscribe(
      (changes) => {
        setError(null);
        setList((current) => receiveChanges(current, changes));
        // Search results show the same items; keep them live too.
        setSearch((current) => current && { ...current, items: applyChangesToResults(current.items, changes) });
        if (altersViews(changes)) refresh();
      },
      (reason) => setError(describeError(reason)),
    );

    const checkHealth = () =>
      backend.health().then(
        (next) => active && setHealth(next),
        () => active && setHealth(null),
      );
    void checkHealth();
    const healthTimer = setInterval(() => {
      setNow(new Date());
      void checkHealth();
    }, HEALTH_POLL_MS);

    return () => {
      active = false;
      stop();
      clearInterval(healthTimer);
    };
  }, [refresh]);

  useEffect(() => {
    let active = true;
    getBackend()
      .listSpaces()
      .then(
        (next) => active && setSpaces(next),
        (reason: unknown) => active && setError(describeError(reason)),
      );
    return () => {
      active = false;
    };
  }, [revision]);

  useEffect(() => {
    const text = query.trim();
    if (!text && view === "all") return;
    let active = true;
    const timer = setTimeout(
      () => {
        getBackend()
          .listItems({ q: text || undefined, space: view === "all" ? undefined : view })
          .then(
            (items) => active && setSearch({ view, items }),
            (reason: unknown) => active && setError(describeError(reason)),
          );
      },
      text ? SEARCH_DELAY_MS : 0,
    );
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query, view, revision]);

  /** Saves a link; false when it failed, so the typed text is kept. */
  const capture = useCallback(
    async (url: string) => {
      try {
        const { item } = await getBackend().capture(url);
        setList((current) => receiveChanges(current, { items: [item], deleted: [] }));
        refresh();
        setError(null);
        return true;
      } catch (reason) {
        setError(describeError(reason));
        return false;
      }
    },
    [refresh],
  );

  const act = useCallback(async (id: string, run: () => Promise<void>) => {
    setBusy((current) => new Set(current).add(id));
    try {
      await run();
      setError(null);
    } catch (reason) {
      setError(describeError(reason));
    } finally {
      setBusy((current) => {
        const next = new Set(current);
        next.delete(id);
        return next;
      });
    }
  }, []);

  const retry = useCallback(
    (id: string) =>
      act(id, async () => {
        const item = await getBackend().retry(id);
        setList((current) => receiveChanges(current, { items: [item], deleted: [] }));
      }),
    [act],
  );

  const remove = useCallback(
    (id: string) =>
      act(id, async () => {
        await getBackend().remove(id);
        setOpenId((current) => (current === id ? null : current));
        const gone = { items: [], deleted: [{ id, rev: Number.MAX_SAFE_INTEGER }] };
        setList((current) => receiveChanges(current, gone));
        setSearch((current) => current && { ...current, items: applyChangesToResults(current.items, gone) });
        refresh();
      }),
    [act, refresh],
  );

  const setItemSpaces = useCallback(
    (id: string, spaceIds: string[]) =>
      act(id, async () => {
        const changes = { items: [await getBackend().setItemSpaces(id, spaceIds)], deleted: [] };
        setList((current) => receiveChanges(current, changes));
        setSearch((current) => current && { ...current, items: applyChangesToResults(current.items, changes) });
        refresh();
      }),
    [act, refresh],
  );

  /** A change to the spaces themselves; false when it failed. */
  const changeSpaces = useCallback(
    async (run: () => Promise<unknown>) => {
      try {
        await run();
        setError(null);
        return true;
      } catch (reason) {
        setError(describeError(reason));
        return false;
      } finally {
        refresh();
      }
    },
    [refresh],
  );


  const local = asLocalBackend(getBackend());
  // Null in the static export, so the phone never renders the desktop's devices.
  const desktop = useSyncExternalStore(neverChanges, desktopBackend, () => null);
  const searching = query.trim() !== "";
  const filtered = searching || view !== "all";
  const known = useMemo(() => spaces?.spaces ?? [], [spaces]);
  const inView = (item: Item) =>
    view === "all" ||
    (view === "inbox" ? !known.some((space) => item.space_ids.includes(space.id)) : item.space_ids.includes(view));
  // Until the view has been read, show what the live list has of it.
  const shown = !filtered ? list.items : search?.view === view ? search.items : list.items.filter(inView);

  const sources = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of shown) counts.set(item.source, (counts.get(item.source) ?? 0) + 1);
    return [...counts.entries()].sort(([, a], [, b]) => b - a);
  }, [shown]);
  const tags = useMemo(() => topTags(shown, 6), [shown]);
  const visible = shown.filter(
    (item) => (!source || item.source === source) && (!tag || item.tags.includes(tag)) && inWindow(item.created_at, when, now),
  );
  const opened = openId ? (shown.find((item) => item.id === openId) ?? list.items.find((item) => item.id === openId)) : undefined;
  const waiting = (item: Item) => local !== null && item.rev === 0;

  const selectedSpace = known.find((space) => space.id === view);
  const title = view === "all" ? ES.nav.all : view === "inbox" ? ES.nav.inbox : (selectedSpace?.name ?? ES.nav.all);
  const goTo = (next: string) => {
    setSelected(next);
    setSource(null);
    setTag(null);
  };
  const createSpace = (name: string) => changeSpaces(() => getBackend().createSpace(name));
  const closePanel = () => setPanel(null);

  const bento = useRef<HTMLDivElement>(null);
  useGSAP(
    () => {
      if (prefersReducedMotion()) return;
      gsap.from(gsap.utils.toArray(".k-tile").slice(0, 24), { opacity: 0, y: 14, duration: 0.4, ease: "power2.out", stagger: 0.025 });
    },
    { scope: bento, dependencies: [view, source, tag, when, list.loading === null] },
  );

  const emptyText = searching
    ? ES.empty.search
    : shown.length > 0
      ? ES.empty.filtered
      : view === "inbox"
        ? ES.empty.inbox
        : view === "all"
          ? ES.empty.all
          : ES.empty.space;

  return (
    <>
      <Backdrop />
      <div className="k-app">
        <Sidebar spaces={spaces} view={view} onView={goTo} status={pcStatus(health, now)} now={now} onDevices={desktop ? () => setPanel("devices") : null} />
        <main className="k-main">
          <div className="k-phone-only" style={{ alignItems: "center", gap: 10, marginBottom: 14 }}>
            <Mark size={22} />
            <span className="k-wordmark">{ES.appName}</span>
          </div>
          <header className="k-header">
            <div style={{ minWidth: 0 }}>
              <h1 className="k-title">{title}</h1>
              <p className="k-sub">{view === "all" ? ES.header.allSubtitle : ES.header.count(shown.length)}</p>
              {selectedSpace && (
                <SpaceActions
                  key={selectedSpace.id}
                  space={selectedSpace}
                  onRename={(name) => changeSpaces(() => getBackend().renameSpace(selectedSpace.id, name))}
                  onDelete={() => void changeSpaces(() => getBackend().deleteSpace(selectedSpace.id))}
                />
              )}
            </div>
            <label className="k-search k-glass">
              <Icon name="search" />
              <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder={ES.header.search} aria-label={ES.header.search} />
            </label>
          </header>

          {error && (
            <p role="alert" className="k-alert">
              {error}
            </p>
          )}

          {view === "all" && !searching && (
            <Overview
              items={list.items}
              inboxCount={spaces?.inbox_count ?? 0}
              tags={tags}
              activeTag={tag}
              now={now}
              onInbox={() => goTo("inbox")}
              onTag={setTag}
            />
          )}

          <div className="k-scroller k-phone-only">
            <button type="button" className="k-pill" aria-pressed={view === "all"} onClick={() => goTo("all")}>
              {ES.nav.all}
            </button>
            <button type="button" className="k-pill" aria-pressed={view === "inbox"} onClick={() => goTo("inbox")}>
              {ES.nav.inbox} <span className="k-c">{spaces?.inbox_count ?? 0}</span>
            </button>
            {known.map((space) => (
              <button key={space.id} type="button" className="k-pill" aria-pressed={view === space.id} onClick={() => goTo(space.id)}>
                {space.name} <span className="k-c">{space.item_count}</span>
              </button>
            ))}
          </div>

          <Filters sources={sources} total={shown.length} source={source} onSource={setSource} tag={tag} onTag={setTag} when={when} onWhen={setWhen} />

          <div ref={bento}>
            {visible.length === 0 ? (
              <p className="k-empty">{list.loading && shown.length === 0 ? "" : emptyText}</p>
            ) : (
              <div className="k-bento">
                {visible.map((item) => (
                  <Tile key={item.id} item={item} now={now} waiting={waiting(item)} onOpen={(next) => setOpenId(next.id)} />
                ))}
              </div>
            )}
          </div>
        </main>
      </div>

      <CreateMenu onLink={capture} onSpace={createSpace} />
      <TabBar
        view={view}
        onView={goTo}
        onCreate={() => setPanel("create")}
        onSpaces={() => setPanel("spaces")}
        onSettings={local ? () => setPanel("settings") : desktop ? () => setPanel("devices") : null}
        panel={panel}
      />

      {opened && (
        <Detail
          item={opened}
          spaces={known}
          busy={busy.has(opened.id)}
          waiting={waiting(opened)}
          now={now}
          onClose={() => setOpenId(null)}
          onSpaces={setItemSpaces}
          onRetry={retry}
          onDelete={remove}
        />
      )}

      {panel === "devices" && desktop && (
        <Panel title={ES.devices.title} onClose={closePanel}>
          <DeviceList backend={desktop} />
        </Panel>
      )}
      {panel === "spaces" && (
        <Panel title={ES.spacesPanel.title} onClose={closePanel}>
          <SpacesList
            spaces={known}
            view={view}
            onView={(next) => {
              goTo(next);
              closePanel();
            }}
            onCreate={createSpace}
          />
        </Panel>
      )}
      {panel === "create" && (
        <Panel title={ES.create.open.toUpperCase()} onClose={closePanel}>
          <div className="k-actions" style={{ flexDirection: "column" }}>
            <button type="button" className="k-btn" style={{ justifyContent: "flex-start" }} onClick={() => setPanel("link")}>
              <Icon name="link" />
              {ES.create.addLink}
            </button>
            <button type="button" className="k-btn" style={{ justifyContent: "flex-start" }} onClick={() => setPanel("space")}>
              <Icon name="folder" />
              {ES.create.newSpace}
            </button>
          </div>
        </Panel>
      )}
      {(panel === "link" || panel === "space") && (
        <Panel title={(panel === "link" ? ES.create.addLink : ES.create.newSpace).toUpperCase()} onClose={closePanel}>
          <CreateForm mode={panel} onLink={capture} onSpace={createSpace} onDone={closePanel} />
          {error && (
            <p role="alert" className="k-alert">
              {error}
            </p>
          )}
        </Panel>
      )}
      {local && <SyncBar backend={local} open={panel === "settings"} onClose={closePanel} />}
    </>
  );
}
