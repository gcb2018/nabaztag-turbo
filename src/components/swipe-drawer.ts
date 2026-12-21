"use client";

import { useEffect, useRef, useState } from "react";

export interface SwipeDrawerOptions {
  open: boolean;
  setOpen: (open: boolean) => void;
  /** Drawer width in px. */
  width?: number;
  /** A closed drawer only opens for swipes starting this close to the left edge (px). */
  openZone?: number;
  /** Media query the gesture is limited to, e.g. "(max-width: 767px)" when the drawer is static on desktop. */
  media?: string;
}

const COMMIT_THRESHOLD = 80;
const VELOCITY_THRESHOLD = 0.4;

/**
 * Swipe right to open a left drawer, swipe left to close it; the drawer follows the finger and
 * settles open or closed on release by distance or speed. Vertical swipes are left alone.
 * Returns styles for the drawer and its backdrop while dragging (undefined otherwise).
 */
export function useSwipeDrawer({ open, setOpen, width = 256, openZone = 40, media }: SwipeDrawerOptions) {
  const [dragX, setDragX] = useState<number | null>(null);
  const dragStart = useRef<{ x: number; y: number; wasOpen: boolean; time: number } | null>(null);
  const draggingRef = useRef(false);

  useEffect(() => {
    function onTouchStart(e: TouchEvent) {
      if (media && !window.matchMedia(media).matches) return;
      const t = e.touches[0];
      if (!open && t.clientX > openZone) return;
      dragStart.current = { x: t.clientX, y: t.clientY, wasOpen: open, time: Date.now() };
      draggingRef.current = false;
    }

    function onTouchMove(e: TouchEvent) {
      if (!dragStart.current) return;
      const t = e.touches[0];
      const dx = t.clientX - dragStart.current.x;
      const dy = t.clientY - dragStart.current.y;

      if (!draggingRef.current) {
        if (Math.abs(dy) > Math.abs(dx) + 4) {
          dragStart.current = null;
          return;
        }
        if (Math.abs(dx) < 6) return;
        draggingRef.current = true;
        if (!dragStart.current.wasOpen) setOpen(true);
      }

      e.preventDefault();
      const offset = dragStart.current.wasOpen ? dx : dx - width;
      setDragX(Math.min(0, Math.max(-width, offset)));
    }

    function onTouchEnd(e: TouchEvent) {
      if (!dragStart.current || !draggingRef.current) {
        dragStart.current = null;
        draggingRef.current = false;
        setDragX(null);
        return;
      }

      const dx = e.changedTouches[0].clientX - dragStart.current.x;
      const velocity = dx / Math.max(1, Date.now() - dragStart.current.time);
      const shouldOpen = dragStart.current.wasOpen
        ? dx > -COMMIT_THRESHOLD && velocity > -VELOCITY_THRESHOLD
        : dx > COMMIT_THRESHOLD || velocity > VELOCITY_THRESHOLD;

      dragStart.current = null;
      draggingRef.current = false;
      setDragX(null);
      setOpen(shouldOpen);
    }

    document.addEventListener("touchstart", onTouchStart, { passive: true });
    document.addEventListener("touchmove", onTouchMove, { passive: false });
    document.addEventListener("touchend", onTouchEnd, { passive: true });
    return () => {
      document.removeEventListener("touchstart", onTouchStart);
      document.removeEventListener("touchmove", onTouchMove);
      document.removeEventListener("touchend", onTouchEnd);
    };
  }, [open, setOpen, width, openZone, media]);

  return {
    dragging: dragX !== null,
    drawerStyle: dragX !== null ? { transform: `translateX(${dragX}px)`, transition: "none" } : undefined,
    backdropStyle: dragX !== null ? { opacity: ((width + dragX) / width) * 0.6, transition: "none" } : undefined,
  };
}
