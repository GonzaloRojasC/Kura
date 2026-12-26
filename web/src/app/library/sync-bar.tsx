"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { describeError, startAutoSync, type Item, type LocalBackend, type PcStatus, type QueueStatus } from "@/lib/data";
import { onAppResume, onNetworkReconnect } from "@/lib/data/native";
import { listenForShares } from "@/lib/data/share-target";

import { ES } from "@/lib/i18n/es";
import { clockTime, relativeTime } from "@/lib/ui/time";

import { PcSettingsForm } from "./pc-settings-form";
import { SharePicker } from "./share-picker";
import { Icon } from "./ui/icons";
import { Panel } from "./ui/panel";

const PENDING_POLL_MS = 2_000;

interface SyncBarProps {
  backend: LocalBackend;
  /** The paired PC, as the library last saw it. */
  status: PcStatus;
  queue: QueueStatus | null;
  /** Whether the Settings sheet is open. */
  open: boolean;
  onClose: () => void;
}

/** Android only: syncs in the background, takes shared links, and holds the Settings sheet (sync and pairing). */
export function SyncBar({ backend, status, queue, open, onClose }: SyncBarProps) {
  const [syncing, setSyncing] = useState(false);
  const [lastSynced, setLastSynced] = useState<Date | null>(null);
  const [pending, setPending] = useState(0);
  const [message, setMessage] = useState<string | null>(null);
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
    <>
      {open && (
        <Panel title={ES.settings.title} onClose={onClose}>
          <div className={`k-pc-state${status.state === "unreachable" || status.state === "offline" ? "" : " on"}`} role="status">
            <i />
            <span>
              {status.state === "unreachable" || status.state === "offline"
                ? ES.settings.away
                : queue?.pausedUntil
                  ? ES.queue.paused(clockTime(queue.pausedUntil))
                  : status.state === "busy"
                    ? ES.pc.busy
                    : ES.pc.online}
            </span>
          </div>
          <div className="k-glass" style={{ display: "flex", alignItems: "center", gap: 12, padding: "12px 14px", borderRadius: 14 }}>
            <span style={{ minWidth: 0 }}>
              <span style={{ display: "block", fontSize: 13 }}>
                {lastSynced ? ES.settings.lastSynced(relativeTime(lastSynced.toISOString(), new Date())) : ES.settings.neverSynced}
              </span>
              {pending > 0 && <span className="k-row">{ES.settings.pending(pending)}</span>}
            </span>
            <button type="button" onClick={() => void sync()} disabled={syncing} className="k-btn small" style={{ marginLeft: "auto" }}>
              <Icon name="retry" className="size-[14px]" />
              {syncing ? ES.settings.syncing : ES.settings.sync}
            </button>
          </div>
          {message && (
            <p role="alert" className="k-alert">
              {message}
            </p>
          )}
          <PcSettingsForm backend={backend} onSaved={() => void sync()} />
        </Panel>
      )}
      {!open && message && (
        <button type="button" role="alert" className="k-alert k-toast" onClick={() => setMessage(null)}>
          {message}
        </button>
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
    </>
  );
}
