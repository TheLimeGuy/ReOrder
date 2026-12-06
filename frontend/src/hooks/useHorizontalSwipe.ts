import { MouseEvent, TouchEvent, useRef, useState } from "react";

interface UseHorizontalSwipeOptions {
  enabled: boolean;
  onSwipeLeft: () => void;
  onSwipeRight: () => void;
  threshold?: number;
  minHorizontalRatio?: number;
}

const IGNORED_SELECTOR = "input, select, textarea";
const MAX_DRAG_PX = 140;

/**
 * Detects horizontal and diagonal thumb swipes anywhere on a card with live
 * finger-follow drag offset, while suppressing accidental clicks after a swipe.
 */
export function useHorizontalSwipe({
  enabled,
  onSwipeLeft,
  onSwipeRight,
  threshold = 30,
  minHorizontalRatio = 0.75,
}: UseHorizontalSwipeOptions) {
  const [dragOffset, setDragOffset] = useState(0);
  const [isDragging, setIsDragging] = useState(false);
  const suppressClickRef = useRef(false);

  const stateRef = useRef<{
    startX: number;
    startY: number;
    startTime: number;
    lockedHorizontal: boolean;
    ignored: boolean;
  } | null>(null);

  const onTouchStart = (e: TouchEvent) => {
    if (!enabled || e.touches.length !== 1) {
      stateRef.current = null;
      return;
    }
    const target = e.target as HTMLElement | null;
    const ignored = Boolean(target?.closest(IGNORED_SELECTOR));
    stateRef.current = {
      startX: e.touches[0].clientX,
      startY: e.touches[0].clientY,
      startTime: Date.now(),
      lockedHorizontal: false,
      ignored,
    };
  };

  const onTouchMove = (e: TouchEvent) => {
    const start = stateRef.current;
    if (!enabled || !start || start.ignored || e.touches.length !== 1) {
      return;
    }
    const dx = e.touches[0].clientX - start.startX;
    const dy = e.touches[0].clientY - start.startY;

    if (!start.lockedHorizontal) {
      if (Math.abs(dy) > 18 && Math.abs(dy) > Math.abs(dx) * 1.35) {
        start.ignored = true;
        return;
      }
      if (
        Math.abs(dx) > 8 &&
        Math.abs(dx) >= Math.abs(dy) * minHorizontalRatio
      ) {
        start.lockedHorizontal = true;
        setIsDragging(true);
      }
    }

    if (start.lockedHorizontal) {
      const clamped = Math.max(-MAX_DRAG_PX, Math.min(MAX_DRAG_PX, dx));
      setDragOffset(clamped);
    }
  };

  const onTouchEnd = (e: TouchEvent) => {
    const start = stateRef.current;
    stateRef.current = null;
    setDragOffset(0);
    setIsDragging(false);

    if (!enabled || !start || start.ignored || e.changedTouches.length !== 1) {
      return;
    }
    const dx = e.changedTouches[0].clientX - start.startX;
    const dy = e.changedTouches[0].clientY - start.startY;
    const elapsed = Date.now() - start.startTime;

    const angleOk =
      start.lockedHorizontal ||
      Math.abs(dx) >= Math.abs(dy) * minHorizontalRatio;
    const distanceOk =
      Math.abs(dx) >= threshold || (elapsed < 220 && Math.abs(dx) >= 20);
    const didSwipe = angleOk && distanceOk;

    if (start.lockedHorizontal || didSwipe) {
      suppressClickRef.current = true;
      window.setTimeout(() => {
        suppressClickRef.current = false;
      }, 300);
    }

    if (didSwipe) {
      if (dx < 0) {
        onSwipeLeft();
      } else {
        onSwipeRight();
      }
    }
  };

  const onTouchCancel = () => {
    stateRef.current = null;
    setDragOffset(0);
    setIsDragging(false);
  };

  const onClickCapture = (e: MouseEvent) => {
    if (suppressClickRef.current) {
      suppressClickRef.current = false;
      e.preventDefault();
      e.stopPropagation();
    }
  };

  return {
    handlers: {
      onTouchStart,
      onTouchMove,
      onTouchEnd,
      onTouchCancel,
      onClickCapture,
    },
    dragOffset,
    isDragging,
  };
}
