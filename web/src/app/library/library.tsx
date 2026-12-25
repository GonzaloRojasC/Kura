"use client";

import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";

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

import { Devices } from "./devices";
import { ItemCard } from "./item-card";
import { SpacesBar } from "./spaces-bar";
import { SyncBar } from "./sync-bar";
import { WorkerBadge } from "./worker-badge";

const SEARCH_DELAY_MS = 300;
const HEALTH_POLL_MS = 5_000;

const neverChanges = () => () => {};
const desktopBackend = () => asHttpBackend(getBackend());

/** Whether anything in this change set can alter a view or its counts. */
const altersViews = (changes: SyncChanges) =>
  [changes.items, changes.deleted, changes.spaces, changes.deleted_spaces].some((list) => list?.length);

/** The library: capture field, live list, spaces, search, retry, delete and PC status. */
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
  const [link, setLink] = useState("");
  const [saving, setSaving] = useState(false);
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

  const save = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      const url = link.trim();
      if (!url) return;
      setSaving(true);
      try {
        const { item } = await getBackend().capture(url);
        setList((current) => receiveChanges(current, { items: [item], deleted: [] }));
        refresh();
        setLink("");
        setError(null);
      } catch (reason) {
        setError(describeError(reason));
      } finally {
        setSaving(false);
      }
    },
    [link, refresh],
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
  // Null in the static export, so the phone never renders the desktop's section.
  const desktop = useSyncExternalStore(neverChanges, desktopBackend, () => null);
  const searching = query.trim() !== "";
  const filtered = searching || view !== "all";
  const known = spaces?.spaces ?? [];
  const inView = (item: Item) =>
    view === "all" ||
    (view === "inbox" ? !known.some((space) => item.space_ids.includes(space.id)) : item.space_ids.includes(view));
  // Until the view has been read, show what the live list has of it.
  const shown = !filtered ? list.items : search?.view === view ? search.items : list.items.filter(inView);
  return (
    <section className="flex flex-col gap-3">
      {local && <SyncBar backend={local} />}
      {desktop && <Devices backend={desktop} />}
      <WorkerBadge status={pcStatus(health, now)} />
      <form onSubmit={save} className="flex gap-2">
        <input
          type="url"
          value={link}
          onChange={(event) => setLink(event.target.value)}
          placeholder="Paste a link"
          aria-label="Paste a link"
          className="min-w-0 flex-1 rounded border border-neutral-600 bg-transparent px-3 py-2"
        />
        <button type="submit" disabled={saving || !link.trim()} className="rounded border border-neutral-600 px-3 py-2">
          {saving ? "Saving…" : "Save"}
        </button>
      </form>
      <input
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search your library"
        aria-label="Search your library"
        className="rounded border border-neutral-600 bg-transparent px-3 py-2"
      />
      <SpacesBar
        spaces={spaces}
        view={view}
        onView={setSelected}
        onCreate={(name) => changeSpaces(() => getBackend().createSpace(name))}
        onRename={(id, name) => changeSpaces(() => getBackend().renameSpace(id, name))}
        onDelete={(id) => void changeSpaces(() => getBackend().deleteSpace(id))}
      />
      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {shown.length === 0 ? (
        <p className="text-neutral-400">
          {searching
            ? "Nothing matches that search."
            : view === "inbox"
              ? "The Inbox is empty."
              : view === "all"
                ? "Nothing saved yet. Paste a link above."
                : "Nothing in this space yet."}
        </p>
      ) : (
        <ul>
          {shown.map((item) => (
            <ItemCard
              key={item.id}
              item={item}
              busy={busy.has(item.id)}
              spaces={known}
              onSpaces={setItemSpaces}
              onRetry={retry}
              onDelete={remove}
            />
          ))}
        </ul>
      )}
    </section>
  );
}
