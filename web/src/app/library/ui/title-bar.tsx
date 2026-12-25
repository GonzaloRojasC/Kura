"use client";

import { useEffect, useState, useSyncExternalStore } from "react";

import { isTauri } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";

import { ES } from "@/lib/i18n/es";

const noop = () => () => {};

/** True inside the desktop app (Tauri), false in the browser and on the phone. */
export function useDesktopShell(): boolean {
  return useSyncExternalStore(noop, isTauri, () => false);
}

/**
 * The desktop window has no system frame: this bar draws over the app background,
 * drags the window, and keeps only minimize, maximize and close.
 */
export function TitleBar() {
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    const win = getCurrentWindow();
    let stop: (() => void) | undefined;
    let alive = true;
    const read = () => win.isMaximized().then((value) => alive && setMaximized(value));
    read();
    win.onResized(read).then((unlisten) => (alive ? (stop = unlisten) : unlisten()));
    return () => {
      alive = false;
      stop?.();
    };
  }, []);

  const win = () => getCurrentWindow();
  return (
    <div className="k-titlebar" data-tauri-drag-region>
      <div className="k-winbtns">
        <button type="button" aria-label={ES.window.minimize} onClick={() => win().minimize()}>
          <svg viewBox="0 0 10 10" aria-hidden="true">
            <path d="M0 5h10" />
          </svg>
        </button>
        <button type="button" aria-label={maximized ? ES.window.restore : ES.window.maximize} onClick={() => win().toggleMaximize()}>
          <svg viewBox="0 0 10 10" aria-hidden="true">
            {maximized ? <path d="M2.5 0.5h7v7M0.5 2.5h7v7h-7z" /> : <path d="M0.5 0.5h9v9h-9z" />}
          </svg>
        </button>
        <button type="button" className="close" aria-label={ES.window.close} onClick={() => win().close()}>
          <svg viewBox="0 0 10 10" aria-hidden="true">
            <path d="M0.5 0.5l9 9M9.5 0.5l-9 9" />
          </svg>
        </button>
      </div>
    </div>
  );
}
