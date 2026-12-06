import { useCallback, useEffect, useState } from "react";
import { ViewMode } from "../types/stock";

const MOBILE_QUERY = "(max-width: 767px)";
const MOBILE_STORAGE_KEY = "reorder-view-mode-mobile";
const DESKTOP_STORAGE_KEY = "reorder-view-mode-desktop";

function getIsMobileViewport(): boolean {
  if (typeof window === "undefined" || !window.matchMedia) {
    return false;
  }
  return window.matchMedia(MOBILE_QUERY).matches;
}

function readStoredViewMode(isMobile: boolean): ViewMode {
  const key = isMobile ? MOBILE_STORAGE_KEY : DESKTOP_STORAGE_KEY;
  const fallback: ViewMode = isMobile ? "cards" : "table";
  try {
    const stored = localStorage.getItem(key);
    if (stored === "table" || stored === "cards") {
      return stored;
    }
  } catch {
    // Ignore storage access errors
  }
  return fallback;
}

/**
 * Manages Table vs Card view mode with independent mobile (<768px -> "cards")
 * and desktop (>=768px -> "table") defaults and persisted user overrides.
 */
export function useViewMode() {
  const [isMobile, setIsMobile] = useState<boolean>(getIsMobileViewport);
  const [viewMode, setViewModeState] = useState<ViewMode>(() =>
    readStoredViewMode(getIsMobileViewport())
  );

  useEffect(() => {
    if (typeof window === "undefined" || !window.matchMedia) return;
    const media = window.matchMedia(MOBILE_QUERY);
    const handleChange = (e: MediaQueryListEvent) => {
      setIsMobile(e.matches);
      setViewModeState(readStoredViewMode(e.matches));
    };
    media.addEventListener("change", handleChange);
    return () => media.removeEventListener("change", handleChange);
  }, []);

  const setViewMode = useCallback(
    (next: ViewMode) => {
      setViewModeState(next);
      const key = isMobile ? MOBILE_STORAGE_KEY : DESKTOP_STORAGE_KEY;
      try {
        localStorage.setItem(key, next);
      } catch {
        // Ignore storage access errors
      }
    },
    [isMobile]
  );

  return { viewMode, setViewMode, isMobile };
}
