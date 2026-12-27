import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch } from "../lib/apiClient";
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

export type SseConnectionStatus = "connecting" | "connected" | "reconnecting";

interface UseDeviceSessionOptions {
  enabled?: boolean;
  onRemoteDatasetReset: (
    epoch: number,
    reason: string | null,
    options?: { skipRefetch?: boolean }
  ) => void;
  onCartUpdated?: () => void;
  onOrdersUpdated?: () => void;
  onSupplierSettingsUpdated?: () => void;
}

/**
 * Coordinates cookie-based per-device position persistence with the server
 * and listens for global datasetEpoch resets + shared cart/orders updates via SSE.
 */
export function useDeviceSession({
  enabled = true,
  onRemoteDatasetReset,
  onCartUpdated,
  onOrdersUpdated,
  onSupplierSettingsUpdated,
}: UseDeviceSessionOptions) {
  const [datasetEpoch, setDatasetEpoch] = useState<number>(1);
  const datasetEpochRef = useRef<number>(1);
  const hasInitializedRef = useRef<boolean>(false);
  const [savedPosition, setSavedPosition] = useState<DevicePosition | null>(null);
  const [activeStockName, setActiveStockName] = useState<string | null>(null);
  const [resetNotice, setResetNotice] = useState<string | null>(null);
  const [sseStatus, setSseStatus] = useState<SseConnectionStatus>("connecting");
  const [prevEnabled, setPrevEnabled] = useState(enabled);

  if (enabled !== prevEnabled) {
    setPrevEnabled(enabled);
    if (!enabled) {
      setSseStatus("connecting");
    }
  }

  const onRemoteResetRef = useRef(onRemoteDatasetReset);
  const onCartUpdatedRef = useRef(onCartUpdated);
  const onOrdersUpdatedRef = useRef(onOrdersUpdated);
  const onSupplierSettingsUpdatedRef = useRef(onSupplierSettingsUpdated);

  useEffect(() => {
    onRemoteResetRef.current = onRemoteDatasetReset;
    onCartUpdatedRef.current = onCartUpdated;
    onOrdersUpdatedRef.current = onOrdersUpdated;
    onSupplierSettingsUpdatedRef.current = onSupplierSettingsUpdated;
  }, [onRemoteDatasetReset, onCartUpdated, onOrdersUpdated, onSupplierSettingsUpdated]);

  const saveTimerRef = useRef<number | null>(null);
  const noticeTimerRef = useRef<number | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const retryAttemptRef = useRef<number>(0);
  const wasDisconnectedRef = useRef<boolean>(false);
  const lastWakeAtRef = useRef<number>(0);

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
    (
      nextEpoch: number,
      reason: string | null,
      triggerRemoteReset: boolean,
      skipRefetch = false
    ) => {
      if (nextEpoch <= datasetEpochRef.current) return;
      datasetEpochRef.current = nextEpoch;
      setDatasetEpoch(nextEpoch);
      setSavedPosition(null);
      saveLocalPosition(null);
      if (triggerRemoteReset) {
        showNotice(reason);
        onRemoteResetRef.current(nextEpoch, reason, { skipRefetch });
      }
    },
    [showNotice]
  );

  const fetchSessionSnapshot = useCallback(
    async (isWakeCheck: boolean) => {
      if (!enabled) return;
      try {
        const res = await apiFetch("/api/session");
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
          // without triggering a duplicate mount fetchStockData call.
          try {
            const rawLocal = localStorage.getItem(POSITION_STORAGE_KEY);
            if (rawLocal) {
              const parsed = JSON.parse(rawLocal) as Partial<DevicePosition> | null;
              if (
                parsed &&
                typeof parsed === "object" &&
                typeof parsed.epoch === "number" &&
                parsed.epoch < snap.datasetEpoch
              ) {
                saveLocalPosition(null);
                onRemoteResetRef.current(snap.datasetEpoch, snap.lastResetReason, {
                  skipRefetch: true,
                });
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
    [applyEpochUpdate, enabled]
  );

  useEffect(() => {
    if (!enabled) {
      hasInitializedRef.current = false;
      return;
    }

    let es: EventSource | null = null;
    let disposed = false;

    const loadInitialSnapshot = async () => {
      try {
        const res = await apiFetch("/api/session");
        if (!res.ok || disposed) return;
        const snap: SessionStateResponse = await res.json();
        if (disposed) return;
        setActiveStockName(snap.activeStockName ?? null);

        if (!hasInitializedRef.current) {
          hasInitializedRef.current = true;
          datasetEpochRef.current = snap.datasetEpoch;
          setDatasetEpoch(snap.datasetEpoch);

          const localPos = loadLocalPosition(snap.datasetEpoch);
          setSavedPosition(snap.position ?? localPos);

          try {
            const rawLocal = localStorage.getItem(POSITION_STORAGE_KEY);
            if (rawLocal) {
              const parsed = JSON.parse(rawLocal) as Partial<DevicePosition> | null;
              if (
                parsed &&
                typeof parsed === "object" &&
                typeof parsed.epoch === "number" &&
                parsed.epoch < snap.datasetEpoch
              ) {
                saveLocalPosition(null);
                onRemoteResetRef.current(snap.datasetEpoch, snap.lastResetReason, {
                  skipRefetch: true,
                });
              }
            }
          } catch {
            // Ignore
          }
        }
      } catch {
        // Ignore transient network errors
      }
    };

    void loadInitialSnapshot();

    const connectSse = () => {
      if (disposed || typeof EventSource === "undefined") return;
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
        reconnectTimerRef.current = null;
      }

      const source = new EventSource("/api/events");
      es = source;

      source.onopen = () => {
        if (disposed) return;
        retryAttemptRef.current = 0;
        setSseStatus("connected");
      };

      source.addEventListener("connected", (ev) => {
        if (disposed) return;
        const wasReconnect = wasDisconnectedRef.current;
        wasDisconnectedRef.current = false;
        retryAttemptRef.current = 0;
        setSseStatus("connected");

        try {
          const payload = JSON.parse((ev as MessageEvent).data) as {
            datasetEpoch?: number;
          } | null;
          if (
            payload &&
            typeof payload === "object" &&
            typeof payload.datasetEpoch === "number" &&
            hasInitializedRef.current &&
            payload.datasetEpoch > datasetEpochRef.current
          ) {
            applyEpochUpdate(payload.datasetEpoch, null, true);
          }
        } catch {
          // Ignore malformed connected payload
        }

        if (wasReconnect) {
          onCartUpdatedRef.current?.();
          onOrdersUpdatedRef.current?.();
          onSupplierSettingsUpdatedRef.current?.();
        }
      });

      source.addEventListener("dataset_reset", (ev) => {
        try {
          const payload = JSON.parse((ev as MessageEvent).data) as {
            epoch?: number;
            reason?: string | null;
          } | null;
          if (
            payload &&
            typeof payload === "object" &&
            typeof payload.epoch === "number" &&
            payload.epoch > datasetEpochRef.current
          ) {
            applyEpochUpdate(payload.epoch, payload.reason ?? null, true);
          }
        } catch {
          // Ignore malformed event
        }
      });

      source.addEventListener("cart_updated", () => {
        onCartUpdatedRef.current?.();
      });

      source.addEventListener("orders_updated", () => {
        onOrdersUpdatedRef.current?.();
      });

      source.addEventListener("supplier_settings_updated", () => {
        onSupplierSettingsUpdatedRef.current?.();
      });

      source.onerror = () => {
        if (disposed) return;
        wasDisconnectedRef.current = true;
        setSseStatus("reconnecting");
        source.close();
        if (es === source) {
          es = null;
        }
        const attempt = retryAttemptRef.current;
        retryAttemptRef.current = Math.min(attempt + 1, 10);
        const delayMs = Math.min(30000, 1000 * 2 ** attempt);
        if (reconnectTimerRef.current !== null) {
          window.clearTimeout(reconnectTimerRef.current);
        }
        reconnectTimerRef.current = window.setTimeout(() => {
          reconnectTimerRef.current = null;
          connectSse();
        }, delayMs);
      };
    };

    connectSse();

    const handleWake = () => {
      if (document.visibilityState !== "visible") return;
      const now = Date.now();
      if (now - lastWakeAtRef.current < 2000) return;
      lastWakeAtRef.current = now;
      void fetchSessionSnapshot(true);
      onCartUpdatedRef.current?.();
      onOrdersUpdatedRef.current?.();
      onSupplierSettingsUpdatedRef.current?.();
    };
    document.addEventListener("visibilitychange", handleWake);
    window.addEventListener("focus", handleWake);

    return () => {
      disposed = true;
      es?.close();
      if (reconnectTimerRef.current !== null) {
        window.clearTimeout(reconnectTimerRef.current);
      }
      document.removeEventListener("visibilitychange", handleWake);
      window.removeEventListener("focus", handleWake);
      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      if (noticeTimerRef.current !== null) {
        window.clearTimeout(noticeTimerRef.current);
      }
    };
  }, [applyEpochUpdate, enabled, fetchSessionSnapshot]);

  const syncEpochFromResponse = useCallback((epoch?: number, stockName?: string | null) => {
    if (stockName !== undefined) {
      setActiveStockName(stockName);
    }
    if (typeof epoch === "number" && epoch > datasetEpochRef.current) {
      datasetEpochRef.current = epoch;
      setDatasetEpoch(epoch);
      setSavedPosition(null);
      saveLocalPosition(null);
    }
  }, []);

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

  const reportPosition = useCallback(
    (entryKey: string, itemNo: string) => {
      if (!enabled) return;
      const epoch = datasetEpochRef.current;
      const nextPos: DevicePosition = { entryKey, itemNo, epoch };
      saveLocalPosition(nextPos);
      setSavedPosition(nextPos);

      if (saveTimerRef.current !== null) {
        window.clearTimeout(saveTimerRef.current);
      }
      saveTimerRef.current = window.setTimeout(() => {
        void apiFetch("/api/session/position", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(nextPos),
        }).catch(() => {
          // Ignore transient network errors
        });
      }, 350);
    },
    [enabled]
  );

  const dismissResetNotice = useCallback(() => {
    setResetNotice(null);
  }, []);

  return {
    datasetEpoch,
    savedPosition,
    activeStockName,
    resetNotice,
    sseStatus: enabled ? sseStatus : "connecting",
    dismissResetNotice,
    syncEpochFromResponse,
    acknowledgeLocalReset,
    reportPosition,
  };
}
