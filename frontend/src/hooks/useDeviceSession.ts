import { useCallback, useEffect, useRef, useState } from "react";
import { DevicePosition, SessionStateResponse } from "../types/stock";

const POSITION_STORAGE_KEY = "reorder-last-position";

function loadLocalPosition(expectedEpoch: number): DevicePosition | null {
  try {
    const raw = localStorage.getItem(POSITION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<DevicePosition>;
    if (
      parsed &&
      typeof parsed.entryKey === "string" &&
      typeof parsed.itemNo === "string" &&
      parsed.epoch === expectedEpoch
    ) {
      return {
        entryKey: parsed.entryKey,
        itemNo: parsed.itemNo,
        epoch: parsed.epoch,
      };
    }
  } catch {
    // Ignore storage errors
  }
  return null;
}

function saveLocalPosition(pos: DevicePosition | null): void {
  try {
    if (!pos) {
      localStorage.removeItem(POSITION_STORAGE_KEY);
    } else {
      localStorage.setItem(POSITION_STORAGE_KEY, JSON.stringify(pos));
    }
  } catch {
    // Ignore storage errors
  }
}

interface UseDeviceSessionOptions {
  onRemoteDatasetReset: (epoch: number, reason: string | null) => void;
  onCartUpdated?: () => void;
  onOrdersUpdated?: () => void;
}

/**
 * Coordinates cookie-based per-device position persistence with the server
 * and listens for global datasetEpoch resets + shared cart/orders updates via SSE.
 */
export function useDeviceSession({
  onRemoteDatasetReset,
  onCartUpdated,
  onOrdersUpdated,
}: UseDeviceSessionOptions) {
  const [datasetEpoch, setDatasetEpoch] = useState<number>(1);
  const datasetEpochRef = useRef<number>(1);
  const hasInitializedRef = useRef<boolean>(false);
  const [savedPosition, setSavedPosition] = useState<DevicePosition | null>(
    null
  );
  const [activeStockName, setActiveStockName] = useState<string | null>(null);
  const [resetNotice, setResetNotice] = useState<string | null>(null);

  const onRemoteResetRef = useRef(onRemoteDatasetReset);
  onRemoteResetRef.current = onRemoteDatasetReset;
  const onCartUpdatedRef = useRef(onCartUpdated);
  onCartUpdatedRef.current = onCartUpdated;
  const onOrdersUpdatedRef = useRef(onOrdersUpdated);
  onOrdersUpdatedRef.current = onOrdersUpdated;

  const saveTimerRef = useRef<number | null>(null);
  const noticeTimerRef = useRef<number | null>(null);

  const showNotice = useCallback((reason: string | null) => {
    const msg = reason
      ? `${reason} — all recommended quantities and views were reset to the top.`
      : "New stock or supplier data loaded — all views were reset to the top.";
    setResetNotice(msg);
    if (noticeTimerRef.current !== null) {
      window.clearTimeout(noticeTimerRef.current);
    }
    noticeTimerRef.current = window.setTimeout(() => {
      setResetNotice(null);
    }, 6000);
  }, []);

  const applyEpochUpdate = useCallback(
    (nextEpoch: number, reason: string | null, triggerRemoteReset: boolean) => {
      if (nextEpoch <= datasetEpochRef.current) return;
      datasetEpochRef.current = nextEpoch;
      setDatasetEpoch(nextEpoch);
      setSavedPosition(null);
      saveLocalPosition(null);
      if (triggerRemoteReset) {
        showNotice(reason);
        onRemoteResetRef.current(nextEpoch, reason);
      }
    },
    [showNotice]
  );

  const fetchSessionSnapshot = useCallback(
    async (isWakeCheck: boolean) => {
      try {
        const res = await fetch("/api/session", {
          credentials: "same-origin",
        });
        if (!res.ok) return;
        const snap: SessionStateResponse = await res.json();
        setActiveStockName(snap.activeStockName ?? null);

        if (!hasInitializedRef.current) {
          hasInitializedRef.current = true;
          datasetEpochRef.current = snap.datasetEpoch;
          setDatasetEpoch(snap.datasetEpoch);

          const localPos = loadLocalPosition(snap.datasetEpoch);
          setSavedPosition(snap.position ?? localPos);

          // If local browser had a position from an older epoch, clear stale overrides
          try {
            const rawLocal = localStorage.getItem(POSITION_STORAGE_KEY);
            if (rawLocal) {
              const parsed = JSON.parse(rawLocal) as Partial<DevicePosition>;
              if (
                typeof parsed.epoch === "number" &&
                parsed.epoch < snap.datasetEpoch
              ) {
                saveLocalPosition(null);
                onRemoteResetRef.current(
                  snap.datasetEpoch,
                  snap.lastResetReason
                );
              }
            }
          } catch {
            // Ignore
          }
          return;
        }

        if (isWakeCheck && snap.datasetEpoch > datasetEpochRef.current) {
          applyEpochUpdate(snap.datasetEpoch, snap.lastResetReason, true);
        }
      } catch {
        // Ignore transient network errors
      }
    },
    [applyEpochUpdate]
  );

  useEffect(() => {
    void fetchSessionSnapshot(false);

    let es: EventSource | null = null;
    if (typeof EventSource !== "undefined") {
      es = new EventSource("/api/events");
      es.addEventListener("dataset_reset", (ev) => {
        try {
          const payload = JSON.parse((ev as MessageEvent).data) as {
            epoch?: number;
            reason?: string | null;
          };
          if (
            typeof payload.epoch === "number" &&
            payload.epoch > datasetEpochRef.current
          ) {
            applyEpochUpdate(payload.epoch, payload.reason ?? null, true);
          }
        } catch {
          // Ignore malformed event
        }
      });
      es.addEventListener("cart_updated", () => {
        onCartUpdatedRef.current?.();
      });
      es.addEventListener("orders_updated", () => {
        onOrdersUpdatedRef.current?.();
      });
    }

    const handleWake = () => {
      if (document.visibilityState === "visible") {
        void fetchSessionSnapshot(true);
        onCartUpdatedRef.current?.();
        onOrdersUpdatedRef.current?.();
      }
    };
    document.addEventListener("visibilitychange", handleWake);
    window.addEventListener("focus", handleWake);

    return () => {
      es?.close();
      document.removeEventListener("visibilitychange", handleWake);
      window.removeEventListener("focus", handleWake);
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      if (noticeTimerRef.current !== null) {
        window.clearTimeout(noticeTimerRef.current);
      }
    };
  }, [applyEpochUpdate, fetchSessionSnapshot]);

  const syncEpochFromResponse = useCallback(
    (epoch?: number, stockName?: string | null) => {
      if (stockName !== undefined) {
        setActiveStockName(stockName);
      }
      if (typeof epoch === "number" && epoch > datasetEpochRef.current) {
        datasetEpochRef.current = epoch;
        setDatasetEpoch(epoch);
        setSavedPosition(null);
        saveLocalPosition(null);
      }
    },
    []
  );

  const acknowledgeLocalReset = useCallback(
    (epoch?: number, reason?: string | null) => {
      if (typeof epoch === "number" && epoch > datasetEpochRef.current) {
        datasetEpochRef.current = epoch;
        setDatasetEpoch(epoch);
      }
      setSavedPosition(null);
      saveLocalPosition(null);
      if (reason) {
        showNotice(reason);
      }
    },
    [showNotice]
  );

  const reportPosition = useCallback((entryKey: string, itemNo: string) => {
    const epoch = datasetEpochRef.current;
    const nextPos: DevicePosition = { entryKey, itemNo, epoch };
    saveLocalPosition(nextPos);
    setSavedPosition(nextPos);

    if (saveTimerRef.current !== null) {
      window.clearTimeout(saveTimerRef.current);
    }
    saveTimerRef.current = window.setTimeout(() => {
      void fetch("/api/session/position", {
        method: "PUT",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(nextPos),
      }).catch(() => {
        // Ignore transient network errors
      });
    }, 350);
  }, []);

  const dismissResetNotice = useCallback(() => {
    setResetNotice(null);
  }, []);

  return {
    datasetEpoch,
    savedPosition,
    activeStockName,
    resetNotice,
    dismissResetNotice,
    syncEpochFromResponse,
    acknowledgeLocalReset,
    reportPosition,
  };
}
