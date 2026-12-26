"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";

import {
  applyChangesToResults,
  asHttpBackend,
  asLocalBackend,
  describeError,
  finishLoad,
  getBackend,
  pcStatus,
  queueStatus,
  receiveChanges,
  startLoad,
  type Health,
  type Item,
  type LiveList,
  type SpaceList,
  type SyncChanges,
} from "@/lib/data";

import { pathOf } from "@/lib/data/spaces";
import { ES } from "@/lib/i18n/es";
import { topTags } from "@/lib/ui/tags";
import { inWindow, type TimeWindow } from "@/lib/ui/time";

import { DeviceList, QueueState } from "./devices";
import { VaultActions } from "./vault";
import { ChatDock } from "./chat";
import { TranscribeSetting } from "./transcribe-setting";
import { TagSuggestions } from "./tag-suggestions";
import { SpaceActions, SpacesList } from "./spaces";
import { SyncBar } from "./sync-bar";
import { Backdrop } from "./ui/backdrop";
import { Bento } from "./ui/bento";
import { ConfirmHost } from "./ui/confirm";
import { ToTop, scrollToTop } from "./ui/to-top";
import { CreateForm, CreateMenu } from "./ui/create-menu";
import { Detail } from "./ui/detail";
import { ItemMenu, type MenuAt } from "./ui/item-menu";
import { TitleBar, useDesktopShell } from "./ui/title-bar";
import { Filters } from "./ui/filters";
import { Folders } from "./ui/folders";
import { Icon, Mark } from "./ui/icons";
import { Flip, gsap, isPhoneLayout, prefersReducedMotion, useGSAP } from "./ui/motion";
import { Overview } from "./ui/overview";
import { Panel } from "./ui/panel";
import { Sidebar } from "./ui/sidebar";
import { TabBar } from "./ui/tab-bar";
import { Tile } from "./ui/tile";
import { ViewTitle } from "./ui/view-title";

const SEARCH_DELAY_MS = 300;
const HEALTH_POLL_MS = 5_000;

const neverChanges = () => () => {};
const desktopBackend = () => asHttpBackend(getBackend());
/** Touch screens have no hover: the first tap shows a tile's details. */
/** Order of the views, so the phone can slide left or right between them. */
const viewOrder = (view: string, spaceIds: string[]) => (view === "all" ? 0 : view === "inbox" ? 1 : 2 + spaceIds.indexOf(view));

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
  const [chatOpen, setChatOpen] = useState(false);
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

  /** A new space with this link already in it. */
  const newSpaceFor = useCallback(
    (id: string, name: string) =>
      act(id, async () => {
        const backend = getBackend();
        const space = await backend.createSpace(name);
        // The stored item, not the list: a search result may not be loaded there.
        const current = (await backend.getItem(id)).item.space_ids;
        const changes = { items: [await backend.setItemSpaces(id, [...current, space.id])], deleted: [] };
        setList((state) => receiveChanges(state, changes));
        setSearch((state) => state && { ...state, items: applyChangesToResults(state.items, changes) });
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
    // The tab you are already on takes you back to the top.
    if (next === view && !panel) scrollToTop(main.current);
    setSelected(next);
    setSource(null);
    setTag(null);
  };
  const createSpace = (name: string, parentId: string | null = null) => changeSpaces(() => getBackend().createSpace(name, parentId));
  const crumbs = selectedSpace ? pathOf(known, selectedSpace.id).slice(0, -1) : [];
  const folderParent = view === "all" ? null : selectedSpace ? selectedSpace.id : undefined;
  const closePanel = () => setPanel(null);

  const main = useRef<HTMLElement>(null);
  const shell = useDesktopShell();
  const bento = useRef<HTMLDivElement>(null);
  const tiles = () => bento.current?.querySelectorAll<HTMLElement>(".k-tile") ?? [];

  // Changing view: the content slides in from the side of the new view (phone) or rises (desktop),
  // the overview cards follow, and the tiles assemble in a staggered wave.
  const lastOrder = useRef(0);
  const order = viewOrder(view, known.map((space) => space.id));
  const loaded = list.loading === null;
  useGSAP(
    () => {
      const direction = Math.sign(order - lastOrder.current);
      lastOrder.current = order;
      if (prefersReducedMotion()) return;
      const phone = isPhoneLayout();
      const timeline = gsap.timeline({ defaults: { ease: "power3.out" } });
      timeline.from(".k-sub, .k-search, .k-space-actions", { opacity: 0, y: 10, duration: 0.4, stagger: 0.05 }, 0.1);
      timeline.from(".k-stat", phone ? { opacity: 0, y: 16, duration: 0.4, stagger: 0.06 } : { opacity: 0, y: 28, scale: 0.96, duration: 0.6, stagger: 0.08 }, 0.05);
      timeline.from(".k-filters > *, .k-scroller > *", { opacity: 0, x: phone ? 16 * (direction || 1) : 0, y: phone ? 0 : 8, duration: 0.35, stagger: 0.02 }, 0.15);
      timeline.from(
        // The phone animates only what fits on screen, with transforms only (no blur filter).
        gsap.utils.toArray<HTMLElement>(".k-tile").slice(0, phone ? 6 : 24),
        phone
          ? { opacity: 0, x: 32 * direction, y: direction ? 0 : 20, duration: 0.4, ease: "power2.out", clearProps: "transform", stagger: 0.04 }
          : {
              opacity: 0,
              y: 36,
              scale: 0.92,
              filter: "blur(8px)",
              duration: 0.6,
              clearProps: "filter,transform",
              stagger: { each: 0.035, grid: "auto", from: "start" },
            },
        0.12,
      );
    },
    { scope: main, dependencies: [view, loaded], revertOnUpdate: true },
  );

  // Filtering inside a view: tiles that stay glide to their new place, new ones grow in.
  const flipState = useRef<Flip.FlipState | null>(null);
  const flipping = useRef<gsap.core.Timeline | null>(null);
  const leaving = useRef(new Map<string, { rect: DOMRect; node: HTMLElement }>());
  const filtering = useRef(false);
  /** Called from the filter handlers, before the state changes, to remember where each tile was. */
  const rememberTiles = () => {
    flipping.current?.progress(1).kill();
    // Filtering from far down the list: jump back to the filters first, so the cards above
    // never get cut while the page shrinks under the reflowing tiles.
    const scroller = main.current;
    const anchor = scroller?.querySelector<HTMLElement>(".k-filters, .k-scroller");
    if (scroller && anchor && anchor.offsetParent) {
      const above = anchor.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
      if (above < 0) scroller.scrollTop += above - 12;
    }
    if (prefersReducedMotion()) return;
    filtering.current = true;
    const current = bento.current?.querySelectorAll<HTMLElement>(".k-tile");
    if (!current?.length) return; // coming from an empty result: everything that shows up enters
    flipState.current = Flip.getState(current);
    // Keep a copy of every tile where it sits now: the ones the new filter drops leave from there.
    leaving.current = new Map(
      Array.from(current, (tile) => [tile.dataset.flipId ?? "", { rect: tile.getBoundingClientRect(), node: tile.cloneNode(true) as HTMLElement }]),
    );
  };
  useLayoutEffect(() => {
    if (!filtering.current) return;
    filtering.current = false;
    const state = flipState.current;
    flipState.current = null;
    flipping.current?.progress(1).kill();
    const phone = isPhoneLayout();
    // Tiles the filter removed: a fixed copy at their old place shrinks and fades out.
    const present = new Set(Array.from(tiles(), (tile) => tile.dataset.flipId));
    for (const [id, { rect, node }] of leaving.current) {
      // Only tiles on screen get a leaving copy; the rest just go.
      if (present.has(id) || rect.bottom < 0 || rect.top > window.innerHeight) continue;
      Object.assign(node.style, {
        position: "fixed", left: `${rect.left}px`, top: `${rect.top}px`, width: `${rect.width}px`, height: `${rect.height}px`,
        margin: "0", zIndex: "5", pointerEvents: "none",
      });
      document.body.appendChild(node);
      gsap.to(node, { opacity: 0, scale: 0.82, y: 12, duration: 0.38, ease: "power2.in", onComplete: () => node.remove() });
    }
    leaving.current = new Map();
    // Tiles stay in the grid (no absolute positioning): an interrupted reflow can never leave
    // them floating over the cards above.
    const enter = (targets: Element[], delay: number) =>
      gsap.fromTo(
        targets.slice(0, phone ? 6 : 16),
        { opacity: 0, y: 18, scale: 0.94 },
        { opacity: 1, y: 0, scale: 1, duration: phone ? 0.36 : 0.45, ease: "power3.out", delay, stagger: 0.04, clearProps: "transform,opacity" },
      );
    // An empty result: its message fades in where the tiles were.
    const empty = main.current?.querySelector(".k-empty");
    if (empty?.textContent) gsap.fromTo(empty, { opacity: 0, y: 8 }, { opacity: 1, y: 0, duration: 0.35, delay: 0.18, ease: "power2.out" });
    if (!state) {
      // From an empty result there is nothing to glide: the new tiles enter in a short wave.
      const tl = gsap.timeline();
      tl.add(enter(Array.from(tiles()), 0.05));
      flipping.current = tl;
      return;
    }
    flipping.current = Flip.from(state, {
      targets: tiles(),
      duration: phone ? 0.45 : 0.55,
      ease: "power3.inOut",
      stagger: 0.012,
      onEnter: (entering) => enter(entering, 0.15),
    });
  }, [source, tag, when]);
  // Resizing the window mid-reflow: finish it at once so the grid lays out cleanly.
  useEffect(() => {
    const settle = () => flipping.current?.progress(1);
    window.addEventListener("resize", settle);
    return () => window.removeEventListener("resize", settle);
  }, []);
  const filterSource = (next: string | null) => {
    rememberTiles();
    setSource(next);
  };
  const filterTag = (next: string | null) => {
    rememberTiles();
    setTag(next);
  };
  const filterWhen = (next: TimeWindow) => {
    rememberTiles();
    setWhen(next);
  };

  const openTile = (item: Item) => setOpenId(item.id);
  const [menu, setMenu] = useState<MenuAt | null>(null);
  const openMenu = (item: Item, x: number, y: number) => setMenu({ id: item.id, x, y });
  const closeMenu = useCallback(() => setMenu(null), []);
  const menuItem = menu ? list.items.find((item) => item.id === menu.id) : undefined;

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
      {shell && <TitleBar />}
      <div className={`k-app${shell ? " with-titlebar" : ""}`}>
        <Sidebar spaces={spaces} view={view} onView={goTo} status={pcStatus(health, now)} pausedUntil={queueStatus(health, now)?.pausedUntil ?? null} now={now} onDevices={desktop ? () => setPanel("devices") : null} onAsk={desktop ? () => setChatOpen((open) => !open) : null} />
        {desktop && (
          <ChatDock backend={desktop} open={chatOpen} onClose={() => setChatOpen(false)} onChanged={refresh} onOpenLink={setOpenId} />
        )}
        <main ref={main} className="k-main">
          <div className="k-phone-only" style={{ alignItems: "center", gap: 10, marginBottom: 14 }}>
            <Mark size={26} />
            <span className="k-wordmark">{ES.appName}</span>
          </div>
          <header className="k-header">
            <div style={{ minWidth: 0 }}>
              {crumbs.length > 0 && (
                <nav className="k-crumbs" aria-label={ES.folders.label}>
                  {crumbs.map((space) => (
                    <span key={space.id} style={{ display: "contents" }}>
                      <button type="button" onClick={() => goTo(space.id)}>
                        {space.name}
                      </button>
                      <span aria-hidden="true">/</span>
                    </span>
                  ))}
                </nav>
              )}
              <ViewTitle text={title} />
              <p className="k-sub">{view === "all" ? ES.header.allSubtitle : ES.header.count(shown.length)}</p>
              {selectedSpace && (
                <SpaceActions
                  key={selectedSpace.id}
                  space={selectedSpace}
                  spaces={known}
                  onMove={(parentId) => void changeSpaces(() => getBackend().moveSpace(selectedSpace.id, parentId))}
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
              onTag={filterTag}
            />
          )}

          {folderParent !== undefined && !searching && (
            <Folders spaces={known} parentId={folderParent} onOpen={goTo} onCreate={createSpace} />
          )}

          <Filters
            sources={sources}
            total={shown.length}
            source={source}
            onSource={filterSource}
            tag={tag}
            onTag={filterTag}
            when={when}
            onWhen={filterWhen}
            phoneLead={
              <>
                <button type="button" className="k-pill" aria-pressed={view === "all"} onClick={() => goTo("all")}>
                  {ES.nav.all}
                </button>
                <button type="button" className="k-pill" aria-pressed={view === "inbox"} onClick={() => goTo("inbox")}>
                  {ES.nav.inbox} <span className="k-c">{spaces?.inbox_count ?? 0}</span>
                </button>
              </>
            }
          />

          <div ref={bento}>
            {visible.length === 0 ? (
              <p className="k-empty">{list.loading && shown.length === 0 ? "" : emptyText}</p>
            ) : (
              <Bento items={visible}>
                {(item, area) => (
                  <Tile key={item.id} item={item} now={now} waiting={waiting(item)} onOpen={openTile} onMenu={openMenu} area={area} />
                )}
              </Bento>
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
          onNewSpace={newSpaceFor}
        />
      )}

      {menu && menuItem && (
        <ItemMenu
          item={menuItem}
          at={menu}
          spaces={known}
          busy={busy.has(menuItem.id)}
          onClose={closeMenu}
          onDetails={() => setOpenId(menuItem.id)}
          onSpaces={setItemSpaces}
          onRetry={retry}
          onDelete={remove}
        />
      )}

      {panel === "devices" && desktop && (
        <Panel title={ES.devices.title} onClose={closePanel}>
          <DeviceList backend={desktop} />
          <QueueState queue={queueStatus(health, now)} />
          <TagSuggestions backend={desktop} />
          <TranscribeSetting backend={desktop} />
          <VaultActions backend={desktop} />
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
      {local && (
        <SyncBar backend={local} status={pcStatus(health, now)} queue={queueStatus(health, now)} open={panel === "settings"} onClose={closePanel} />
      )}
      <ToTop scroller={main} />
      <ConfirmHost />
    </>
  );
}
