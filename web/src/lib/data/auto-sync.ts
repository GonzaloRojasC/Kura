/** When the phone syncs by itself: on open, on return, when the network is back and while visible. */

export const AUTO_SYNC_INTERVAL_MS = 60_000;

export interface AutoSyncOptions {
  /** Reports its own failures; a rejection is ignored here. */
  sync: () => Promise<unknown>;
  isVisible: () => boolean;
  onResume: (run: () => void) => () => void;
  onReconnect: (run: () => void) => () => void;
}

export interface AutoSync {
  trigger: () => void;
  stop: () => void;
}

export function startAutoSync({ sync, isVisible, onResume, onReconnect }: AutoSyncOptions): AutoSync {
  let running = false;
  let again = false;
  let stopped = false;

  const run = async () => {
    if (stopped) return;
    if (running) {
      // Never two at once; what arrived meanwhile is picked up by one more run.
      again = true;
      return;
    }
    running = true;
    do {
      again = false;
      try {
        await sync();
      } catch {
        // Silent: the next trigger tries again.
      }
    } while (again && !stopped);
    running = false;
  };
  const trigger = () => void run();

  const stopResume = onResume(trigger);
  const stopReconnect = onReconnect(trigger);
  const timer = setInterval(() => {
    if (isVisible()) trigger();
  }, AUTO_SYNC_INTERVAL_MS);
  trigger();

  return {
    trigger,
    stop: () => {
      stopped = true;
      clearInterval(timer);
      stopResume();
      stopReconnect();
    },
  };
}
