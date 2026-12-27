import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useDeviceSession } from "../hooks/useDeviceSession";
import { fuzzyMatchScore, prepareSearchQuery } from "../lib/fuzzySearch";
import {
  loadQtyOverrides,
  pruneStaleQtyOverrides,
  QTY_OVERRIDES_STORAGE_KEY,
} from "../lib/qtyOverridesStorage";
import { EMPTY_DICTIONARY } from "./testFixtures";

class MockEventSource {
  static instances: MockEventSource[] = [];
  url: string;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Array<(ev: MessageEvent) => void>>();
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, cb: EventListenerOrEventListenerObject) {
    const arr = this.listeners.get(type) ?? [];
    arr.push(cb as (ev: MessageEvent) => void);
    this.listeners.set(type, arr);
  }

  emit(type: string, data: unknown) {
    const ev = new MessageEvent(type, { data: JSON.stringify(data) });
    for (const cb of this.listeners.get(type) ?? []) {
      cb(ev);
    }
  }

  triggerError() {
    this.onerror?.(new Event("error"));
  }

  close() {
    this.closed = true;
  }
}

describe("SSE lifecycle, wake throttling, localStorage hygiene, and fuzzy search", () => {
  const OriginalEventSource = globalThis.EventSource;

  beforeEach(() => {
    MockEventSource.instances = [];
    localStorage.clear();
    vi.useFakeTimers();
    (globalThis as unknown as { EventSource: typeof EventSource }).EventSource =
      MockEventSource as unknown as typeof EventSource;
  });

  afterEach(() => {
    vi.useRealTimers();
    (globalThis as unknown as { EventSource: typeof EventSource }).EventSource =
      OriginalEventSource;
  });

  it("reconnects SSE with exponential backoff on error and resyncs state on connected", async () => {
    const onRemoteDatasetReset = vi.fn();
    const onCartUpdated = vi.fn();
    const onOrdersUpdated = vi.fn();
    const onSupplierSettingsUpdated = vi.fn();

    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          deviceId: "dev-1",
          datasetEpoch: 1,
          lastResetReason: null,
          activeStockName: "STOCKLEVELINFO.TXT",
          position: null,
        }),
        { status: 200 }
      )
    );

    const { result } = renderHook(() =>
      useDeviceSession({
        onRemoteDatasetReset,
        onCartUpdated,
        onOrdersUpdated,
        onSupplierSettingsUpdated,
      })
    );

    await act(async () => {
      await Promise.resolve();
    });

    expect(MockEventSource.instances).toHaveLength(1);
    const firstEs = MockEventSource.instances[0];
    act(() => {
      firstEs.emit("connected", { datasetEpoch: 1 });
    });
    expect(result.current.sseStatus).toBe("connected");
    expect(onCartUpdated).not.toHaveBeenCalled();
    expect(onSupplierSettingsUpdated).not.toHaveBeenCalled();

    // Simulate backend SSE drop
    act(() => {
      firstEs.triggerError();
    });
    expect(firstEs.closed).toBe(true);
    expect(result.current.sseStatus).toBe("reconnecting");

    // Advance 1000ms for first exponential backoff attempt
    act(() => {
      vi.advanceTimersByTime(1000);
    });
    expect(MockEventSource.instances).toHaveLength(2);

    // Server sends connected with bumped datasetEpoch
    const secondEs = MockEventSource.instances[1];
    act(() => {
      secondEs.emit("connected", { datasetEpoch: 3 });
    });
    expect(result.current.sseStatus).toBe("connected");
    expect(result.current.datasetEpoch).toBe(3);
    expect(onRemoteDatasetReset).toHaveBeenCalledWith(3, null, {
      skipRefetch: false,
    });
    expect(onCartUpdated).toHaveBeenCalledTimes(1);
    expect(onOrdersUpdated).toHaveBeenCalledTimes(1);
    expect(onSupplierSettingsUpdated).toHaveBeenCalledTimes(1);
  });

  it("throttles visibilitychange + focus wake fetches and ignores null JSON localStorage", async () => {
    localStorage.setItem("reorder-last-position", "null");
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          deviceId: "dev-1",
          datasetEpoch: 2,
          lastResetReason: null,
          activeStockName: null,
          position: null,
        }),
        { status: 200 }
      )
    );
    const onCartUpdated = vi.fn();
    const onOrdersUpdated = vi.fn();
    const onSupplierSettingsUpdated = vi.fn();

    renderHook(() =>
      useDeviceSession({
        onRemoteDatasetReset: vi.fn(),
        onCartUpdated,
        onOrdersUpdated,
        onSupplierSettingsUpdated,
      })
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);

    Object.defineProperty(document, "visibilityState", {
      configurable: true,
      get: () => "visible",
    });

    vi.advanceTimersByTime(3000);
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
      window.dispatchEvent(new Event("focus"));
    });

    // Only 1 wake fetch despite both visibilitychange and focus firing together
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(onCartUpdated).toHaveBeenCalledTimes(1);
    expect(onOrdersUpdated).toHaveBeenCalledTimes(1);
    expect(onSupplierSettingsUpdated).toHaveBeenCalledTimes(1);
  });

  it("filters prototype keys in sanitizeQtyMap and prunes stale newItem overrides", () => {
    localStorage.setItem(
      QTY_OVERRIDES_STORAGE_KEY,
      '{"recommended":{"ITEM-1":3,"__proto__":9,"constructor":4,"prototype":2},"alt":{},"newItem":{"SupA::SKU-1":2}}'
    );
    const loaded = loadQtyOverrides();
    expect(loaded.recommended).toEqual({ "ITEM-1": 3 });
    expect(Object.prototype.hasOwnProperty.call(loaded.recommended, "__proto__")).toBe(false);
    expect(Object.prototype.hasOwnProperty.call(loaded.recommended, "constructor")).toBe(false);

    const pruned = pruneStaleQtyOverrides(
      { "ITEM-1": 3, MISSING: 1 },
      { "ITEM-1::ALT": 2, "MISSING::ALT": 1 },
      new Set(["ITEM-1", "SKU-IN-CATALOG"]),
      {
        "SupA::SKU-1": 2,
        "SupRemoved::SKU-2": 4,
        "SupA::SKU-IN-CATALOG": 5,
      },
      new Set(["SupA"])
    );
    expect(pruned.changed).toBe(true);
    expect(pruned.recommended).toEqual({ "ITEM-1": 3 });
    expect(pruned.alt).toEqual({ "ITEM-1::ALT": 2 });
    expect(pruned.newItem).toEqual({ "SupA::SKU-1": 2 });
  });

  it("computes fuzzy search scores accurately with prepared query", () => {
    const dict = {
      ...EMPTY_DICTIONARY,
      typos: { sandsk: "sandisk" },
    };
    const prep = prepareSearchQuery("sandsk 64gb", dict);
    expect(
      fuzzyMatchScore(
        "sandsk 64gb",
        "ITEM-1",
        "sandisk 64gb usb flash drive",
        "SanDisk 64GB USB Flash Drive",
        dict,
        prep
      )
    ).toBeGreaterThanOrEqual(90);

    expect(
      fuzzyMatchScore("sandsk 64gb", "ITEM-2", "kingston 1tb ssd", "Kingston 1TB SSD", dict, prep)
    ).toBe(0);
  });
});
