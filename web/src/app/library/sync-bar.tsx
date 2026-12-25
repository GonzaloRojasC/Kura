"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { describeError, startAutoSync, type Item, type LocalBackend } from "@/lib/data";
import { onAppResume, onNetworkReconnect } from "@/lib/data/native";
import { listenForShares } from "@/lib/data/share-target";

import { PcSettingsForm } from "./pc-settings-form";
import { SharePicker } from "./share-picker";

const PENDING_POLL_MS = 2_000;

/** Android only: Sync button, last sync time, queued changes, share-sheet capture and settings. */
export function SyncBar({ backend }: { backend: LocalBackend }) {
  const [syncing, setSyncing] = useState(false);
  const [lastSynced, setLastSynced] = useState<Date | null>(null);
  const [pending, setPending] = useState(0);
  const [message, setMessage] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  /** The link just shared, while its picker is open. */
  const [shared, setShared] = useState<Item | null>(null);
  const triggerSync = useRef<() => void>(() => {});

  const refresh = useCallback(async () => {
    setLastSynced(await backend.lastSyncedAt());
    setPending(await backend.pendingCount());
  }, [backend]);

  const sync = useCallback(async () => {
    setSyncing(true);
    try {
      await backend.sync();
      setMessage(null);
    } catch (reason) {
      setMessage(describeError(reason));
    } finally {
      setSyncing(false);
      void refresh();
    }
  }, [backend, refresh]);

  useEffect(() => {
    // Sync on open, on return, on reconnect, every minute, and after every link shared from another app.
    const auto = startAutoSync({
      sync,
      isVisible: () => document.visibilityState === "visible",
      onResume: onAppResume,
      onReconnect: onNetworkReconnect,
    });
    triggerSync.current = auto.trigger;
    const stopShares = listenForShares((url) => {
      backend
        .capture(url)
        .then(({ item }) => {
          setShared(item);
          auto.trigger();
        })
        .catch((reason: unknown) => setMessage(describeError(reason)));
    });
    const timer = setInterval(() => void refresh(), PENDING_POLL_MS);
    return () => {
      auto.stop();
      stopShares();
      clearInterval(timer);
    };
  }, [backend, refresh, sync]);

  return (
    <div className="flex flex-col gap-2 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <button type="button" onClick={() => void sync()} disabled={syncing} className="rounded border border-neutral-600 px-3 py-2">
          {syncing ? "Syncing…" : "Sync"}
        </button>
        <span className="text-neutral-400">
          {lastSynced ? `Last synced ${lastSynced.toLocaleString()}` : "Never synced"}
          {pending > 0 && ` · ${pending} change${pending === 1 ? "" : "s"} waiting to sync`}
        </span>
        <button type="button" className="ml-auto underline" onClick={() => setShowSettings((open) => !open)}>
          {showSettings ? "Close settings" : "Settings"}
        </button>
      </div>
      {message && (
        <p role="alert" className="text-red-400">
          {message}
        </p>
      )}
      {shared && (
        <SharePicker
          key={shared.id}
          backend={backend}
          item={shared}
          onClose={(filed) => {
            setShared(null);
            if (filed) triggerSync.current();
          }}
        />
      )}
      {showSettings && <PcSettingsForm backend={backend} onSaved={() => void sync()} />}
    </div>
  );
}
