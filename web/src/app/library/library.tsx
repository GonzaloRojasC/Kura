"use client";

import type { Session } from "@supabase/supabase-js";
import { useCallback, useEffect, useRef, useState } from "react";

import { applyItemChangeToResults, ITEM_COLUMNS, type ItemChange, type LibraryItem } from "@/lib/library/items";
import { finishLoad, receiveChange, startLoad, type LiveList } from "@/lib/library/live-list";
import { workerStatus, type Heartbeat } from "@/lib/library/worker-status";
import { getBrowserClient } from "@/lib/supabase/browser";

import { ItemCard } from "./item-card";
import { WorkerBadge } from "./worker-badge";

const PAGE_SIZE = 100;
const SEARCH_DELAY_MS = 300;
const CLOCK_TICK_MS = 15_000;

/** The signed-in owner's library: live list, search, retry and PC status. */
export function Library() {
  const [session, setSession] = useState<Session | null | undefined>(undefined);

  useEffect(() => {
    const supabase = getBrowserClient();
    supabase.auth.getSession().then(({ data }) => setSession(data.session));
    const { data } = supabase.auth.onAuthStateChange((_event, next) => setSession(next));
    return () => data.subscription.unsubscribe();
  }, []);

  if (!session) return null;
  return <SignedInLibrary key={session.user.id} />;
}

function SignedInLibrary() {
  const [list, setList] = useState<LiveList>({ items: [], loading: null });
  const loads = useRef(0);
  const [heartbeats, setHeartbeats] = useState<Heartbeat[]>([]);
  const [now, setNow] = useState(() => new Date());
  const [query, setQuery] = useState("");
  // The last finished search; kept while the next one runs so the list does not flash.
  const [search, setSearch] = useState<{ query: string; items: LibraryItem[] } | null>(null);
  const [retrying, setRetrying] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  // Bumped after a reconnect so an open search runs again.
  const [reconnects, setReconnects] = useState(0);

  useEffect(() => {
    const supabase = getBrowserClient();
    let active = true;
    let subscribedBefore = false;

    const failLoad = (id: number, message: string) => {
      setError(`Could not load your library: ${message}`);
      // Stop keeping changes for a load that will not finish.
      setList((current) => (current.loading?.id === id ? { items: current.items, loading: null } : current));
    };

    // Reads the list and the PC status. Runs on open and each time live updates
    // (re)connect, so changes missed while disconnected show up.
    const load = () => {
      const id = ++loads.current;
      setList((current) => startLoad(current, id));
      supabase
        .from("items")
        .select(ITEM_COLUMNS)
        .order("created_at", { ascending: false })
        .limit(PAGE_SIZE)
        .then(
          ({ data, error: loadError }) => {
            // A newer load replaced this one; only the newest reports.
            if (!active || id !== loads.current) return;
            if (loadError) failLoad(id, loadError.message);
            else {
              setError(null);
              setList((current) => finishLoad(current, id, data as unknown as LibraryItem[]));
            }
          },
          (reason: unknown) => {
            if (active && id === loads.current) failLoad(id, String(reason));
          },
        );
      supabase
        .from("worker_heartbeats")
        .select("worker_id,last_seen_at,current_job_id")
        .then(({ data }) => active && data && setHeartbeats(data));
    };

    load();
    const channel = supabase
      .channel("library")
      .on("postgres_changes", { event: "*", schema: "public", table: "items" }, (payload) => {
        const change = payload as unknown as ItemChange;
        setList((current) => receiveChange(current, change));
        // Search results show the same items; keep them live too.
        setSearch((current) => current && { ...current, items: applyItemChangeToResults(current.items, change) });
      })
      .on("postgres_changes", { event: "*", schema: "public", table: "worker_heartbeats" }, (payload) => {
        const beat = payload.new as Heartbeat;
        if (!beat?.worker_id) return;
        setHeartbeats((current) => [...current.filter((b) => b.worker_id !== beat.worker_id), beat]);
      })
      .subscribe((status) => {
        if (!active) return;
        if (status === "SUBSCRIBED") {
          setLiveError(null);
          // Changes before this point were not sent to us: read the list again.
          load();
          if (subscribedBefore) setReconnects((count) => count + 1);
          subscribedBefore = true;
        } else if (status === "CHANNEL_ERROR" || status === "TIMED_OUT") {
          setLiveError("Live updates paused; reconnecting…");
        }
      });

    const clock = setInterval(() => setNow(new Date()), CLOCK_TICK_MS);
    return () => {
      active = false;
      clearInterval(clock);
      void supabase.removeChannel(channel);
    };
  }, []);

  useEffect(() => {
    const text = query.trim();
    if (!text) return;
    let active = true;
    const timer = setTimeout(async () => {
      const { data, error: searchError } = await getBrowserClient()
        .rpc("search_items", { p_query: text })
        .select(ITEM_COLUMNS);
      if (!active) return;
      if (searchError) {
        setError(`Search failed: ${searchError.message}`);
      } else {
        setError(null);
        setSearch({ query: text, items: data as unknown as LibraryItem[] });
      }
    }, SEARCH_DELAY_MS);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [query, reconnects]);

  const retry = useCallback(async (id: string) => {
    setRetrying((current) => new Set(current).add(id));
    const { error: retryError } = await getBrowserClient().rpc("retry_item", { p_item_id: id });
    setError(retryError ? `Could not retry: ${retryError.message}` : null);
    setRetrying((current) => {
      const next = new Set(current);
      next.delete(id);
      return next;
    });
  }, []);

  const searching = query.trim() !== "";
  const shown = searching && search ? search.items : list.items;
  return (
    <section className="flex flex-col gap-3">
      <WorkerBadge status={workerStatus(heartbeats, now)} />
      <input
        type="search"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Search your library"
        aria-label="Search your library"
        className="rounded border border-neutral-600 bg-transparent px-3 py-2"
      />
      {error && (
        <p role="alert" className="text-sm text-red-400">
          {error}
        </p>
      )}
      {liveError && (
        <p role="status" className="text-sm text-amber-400">
          {liveError}
        </p>
      )}
      {shown.length === 0 ? (
        <p className="text-neutral-400">
          {searching ? "Nothing matches that search." : "Nothing saved yet. Share a link to Kura from your phone."}
        </p>
      ) : (
        <ul>
          {shown.map((item) => (
            <ItemCard key={item.id} item={item} retrying={retrying.has(item.id)} onRetry={retry} />
          ))}
        </ul>
      )}
    </section>
  );
}
