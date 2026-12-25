import { useRef, type MouseEvent, type PointerEvent } from "react";

const HOLD_MS = 480;
const MOVE_TOLERANCE = 10;

/**
 * Tap opens; right click (mouse) or a long press (touch) asks for the menu at the pointer.
 * A long press swallows the click that follows it.
 */
export function usePress(onTap: () => void, onMenu: (x: number, y: number) => void) {
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const start = useRef({ x: 0, y: 0 });
  const held = useRef(false);

  const cancel = () => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = null;
  };

  return {
    onPointerDown: (event: PointerEvent) => {
      held.current = false;
      if (event.pointerType === "mouse") return;
      start.current = { x: event.clientX, y: event.clientY };
      const { clientX, clientY } = event;
      cancel();
      timer.current = setTimeout(() => {
        held.current = true;
        navigator.vibrate?.(12);
        onMenu(clientX, clientY);
      }, HOLD_MS);
    },
    onPointerMove: (event: PointerEvent) => {
      if (!timer.current) return;
      if (Math.hypot(event.clientX - start.current.x, event.clientY - start.current.y) > MOVE_TOLERANCE) cancel();
    },
    onPointerUp: cancel,
    onPointerCancel: cancel,
    onPointerLeave: cancel,
    onClick: () => {
      if (held.current) {
        held.current = false;
        return;
      }
      onTap();
    },
    onContextMenu: (event: MouseEvent) => {
      event.preventDefault();
      // On touch screens the long-press timer already opened the menu.
      if (held.current || timer.current) return;
      onMenu(event.clientX, event.clientY);
    },
  };
}
