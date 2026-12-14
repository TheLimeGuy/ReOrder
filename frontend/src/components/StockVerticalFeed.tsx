import { useCallback, useEffect, useRef, useState } from "react";
import { getNewItemKey, TableEntry } from "../lib/stockViewHelpers";
import { AddToCartItemInput, ItemPendingStatus } from "../types/orders";
import { DevicePosition } from "../types/stock";
import { ImageLightbox, LightboxItem } from "./ImageLightbox";
import { NewSupplierItemCard } from "./NewSupplierItemCard";
import { StockDeckCard } from "./StockDeckCard";

interface StockVerticalFeedProps {
  entries: TableEntry[];
  hasSupplierFeeds: boolean;
  altQtyOverrides: Record<string, number>;
  periodLabels?: string[];
  supplierOptions: string[];
  onRecommendedQtyChange: (
    itemNo: string,
    qty: number,
    calculatedQty?: number
  ) => void;
  onAltRecommendedQtyChange: (
    altKey: string,
    qty: number,
    autoAltQty?: number
  ) => void;
  onSupplierChange?: (itemNo: string, supplier: string | null) => void;
  onSplitItem: (itemNo: string, groupMemberNos: string[]) => void;
  savedPosition: DevicePosition | null;
  resetToken: number;
  onActiveEntryChange?: (entryKey: string, itemNo: string) => void;
  getPendingStatus?: (itemNo: string, sku?: string) => ItemPendingStatus;
  onAddToCart?: (items: AddToCartItemInput[]) => void;
  cartBusy?: boolean;
  splitBusy?: boolean;
  newItemQtyOverrides?: Record<string, number>;
  onNewItemQtyChange?: (newItemKey: string, qty: number) => void;
  searchingNewItems?: boolean;
  newSupplierError?: string | null;
}

function getEntryMeta(entry: TableEntry): { entryKey: string; itemNo: string } {
  if (entry.kind === "group") {
    return { entryKey: entry.groupId, itemNo: entry.primary.itemNo };
  }
  if (entry.kind === "new-item") {
    return { entryKey: entry.key, itemNo: entry.item.sku };
  }
  return { entryKey: entry.item.itemNo, itemNo: entry.item.itemNo };
}

/**
 * TikTok-style full-viewport vertical snap feed for mobile Card View.
 * Uses windowed rendering (+/- 2 cards) so hundreds of items swipe smoothly at 60fps.
 */
export function StockVerticalFeed({
  entries,
  hasSupplierFeeds,
  altQtyOverrides,
  periodLabels,
  supplierOptions,
  onRecommendedQtyChange,
  onAltRecommendedQtyChange,
  onSupplierChange,
  onSplitItem,
  savedPosition,
  resetToken,
  onActiveEntryChange,
  getPendingStatus,
  onAddToCart,
  cartBusy = false,
  splitBusy = false,
  newItemQtyOverrides = {},
  onNewItemQtyChange,
  searchingNewItems = false,
  newSupplierError = null,
}: StockVerticalFeedProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [activeIdx, setActiveIdx] = useState(0);
  const [lightboxItem, setLightboxItem] = useState<LightboxItem | null>(null);
  const hasRestoredRef = useRef(false);
  const lastResetTokenRef = useRef(resetToken);
  const rafRef = useRef<number | null>(null);

  const reportIndex = useCallback(
    (idx: number) => {
      const target = entries[idx];
      if (!target || !onActiveEntryChange) return;
      const { entryKey, itemNo } = getEntryMeta(target);
      onActiveEntryChange(entryKey, itemNo);
    },
    [entries, onActiveEntryChange]
  );

  // Reset to top whenever datasetEpoch / resetToken bumps
  useEffect(() => {
    if (resetToken === lastResetTokenRef.current) return;
    lastResetTokenRef.current = resetToken;
    hasRestoredRef.current = true;
    setActiveIdx(0);
    if (containerRef.current) {
      containerRef.current.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, [resetToken]);

  // Restore device's last viewed item once entries & savedPosition are ready
  useEffect(() => {
    if (hasRestoredRef.current || entries.length === 0 || !savedPosition) {
      return;
    }
    const idx = entries.findIndex((entry) => {
      if (entry.kind === "group") {
        return (
          entry.groupId === savedPosition.entryKey ||
          entry.members.some((m) => m.itemNo === savedPosition.itemNo)
        );
      }
      if (entry.kind === "new-item") {
        return (
          entry.key === savedPosition.entryKey ||
          entry.item.sku === savedPosition.itemNo
        );
      }
      return (
        entry.item.itemNo === savedPosition.entryKey ||
        entry.item.itemNo === savedPosition.itemNo
      );
    });
    hasRestoredRef.current = true;
    if (idx > 0 && containerRef.current) {
      setActiveIdx(idx);
      const slotHeight = containerRef.current.clientHeight;
      if (slotHeight > 0) {
        containerRef.current.scrollTo({
          top: idx * slotHeight,
          behavior: "instant" as ScrollBehavior,
        });
      }
    }
  }, [entries, savedPosition]);

  // Clamp activeIdx if filters shrink entries
  useEffect(() => {
    if (entries.length === 0) {
      setActiveIdx(0);
      return;
    }
    if (activeIdx >= entries.length) {
      setActiveIdx(entries.length - 1);
    }
  }, [entries.length, activeIdx]);

  const handleScroll = () => {
    if (rafRef.current !== null) return;
    rafRef.current = window.requestAnimationFrame(() => {
      rafRef.current = null;
      const el = containerRef.current;
      if (!el || entries.length === 0) return;
      const slotH = el.clientHeight;
      if (slotH <= 0) return;
      const nextIdx = Math.max(
        0,
        Math.min(entries.length - 1, Math.round(el.scrollTop / slotH))
      );
      setActiveIdx((prev) => {
        if (prev !== nextIdx) {
          hasRestoredRef.current = true;
          reportIndex(nextIdx);
        }
        return nextIdx;
      });
    });
  };

  useEffect(() => {
    return () => {
      if (rafRef.current !== null) {
        window.cancelAnimationFrame(rafRef.current);
      }
    };
  }, []);

  const jumpToIndex = (targetIdx: number) => {
    const el = containerRef.current;
    if (!el || entries.length === 0) return;
    const clamped = Math.max(0, Math.min(entries.length - 1, targetIdx));
    hasRestoredRef.current = true;
    setActiveIdx(clamped);
    el.scrollTo({
      top: clamped * el.clientHeight,
      behavior: "smooth",
    });
    reportIndex(clamped);
  };

  if (entries.length === 0) {
    return (
      <div className="rounded-lg border border-gray-200 bg-white py-10 text-center text-sm text-gray-600 shadow-sm dark:border-neutral-800 dark:bg-black dark:text-neutral-400">
        {searchingNewItems
          ? "Searching supplier XML feeds..."
          : newSupplierError
          ? `Supplier feed search error: ${newSupplierError}`
          : "No stock items match the current filters."}
      </div>
    );
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        ref={containerRef}
        onScroll={handleScroll}
        className="min-h-0 flex-1 snap-y snap-mandatory overflow-y-auto overscroll-y-contain"
      >
        {entries.map((entry, idx) => {
          const { entryKey } = getEntryMeta(entry);
          const isRendered = Math.abs(idx - activeIdx) <= 2;
          return (
            <div
              key={entryKey}
              className="flex h-full w-full snap-start snap-always flex-col justify-center py-1"
            >
              {isRendered ? (
                entry.kind === "new-item" ? (
                  <NewSupplierItemCard
                    item={entry.item}
                    qty={newItemQtyOverrides[getNewItemKey(entry.item)] ?? 0}
                    onQtyChange={(k, q) => onNewItemQtyChange?.(k, q)}
                    onOpenLightbox={setLightboxItem}
                    getPendingStatus={getPendingStatus}
                    onAddToCart={onAddToCart}
                    cartBusy={cartBusy}
                    compactForFeed
                  />
                ) : (
                  <StockDeckCard
                    entry={entry}
                    hasSupplierFeeds={hasSupplierFeeds}
                    altQtyOverrides={altQtyOverrides}
                    periodLabels={periodLabels}
                    supplierOptions={supplierOptions}
                    onRecommendedQtyChange={onRecommendedQtyChange}
                    onAltRecommendedQtyChange={onAltRecommendedQtyChange}
                    onSupplierChange={onSupplierChange}
                    onSplitItem={onSplitItem}
                    onOpenLightbox={setLightboxItem}
                    getPendingStatus={getPendingStatus}
                    onAddToCart={onAddToCart}
                    cartBusy={cartBusy}
                    splitBusy={splitBusy}
                    compactForFeed
                  />
                )
              ) : (
                <div className="h-full w-full rounded-xl border border-gray-100 bg-white/40 dark:border-neutral-900 dark:bg-neutral-950/40" />
              )}
            </div>
          );
        })}
      </div>

      {activeIdx > 0 && (
        <button
          type="button"
          onClick={() => jumpToIndex(0)}
          aria-label="Go to top"
          title="Go to top"
          className="absolute bottom-12 right-3 z-20 inline-flex h-10 w-10 items-center justify-center rounded-full bg-blue-600 text-white shadow-lg transition hover:bg-blue-700 active:scale-95 focus:outline-none focus:ring-2 focus:ring-blue-400 dark:bg-blue-500 dark:hover:bg-blue-600"
        >
          <svg
            aria-hidden="true"
            className="h-5 w-5"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2.5}
              d="M5 15l7-7 7 7"
            />
          </svg>
        </button>
      )}

      <div className="flex shrink-0 items-center justify-between gap-2 border-t border-gray-200 bg-white px-2.5 py-1.5 text-xs dark:border-neutral-800 dark:bg-neutral-950">
        <span className="font-mono font-semibold text-gray-700 dark:text-neutral-300">
          {activeIdx + 1} / {entries.length}
        </span>

        <div className="flex items-center gap-1.5">
          <button
            type="button"
            disabled={activeIdx <= 0}
            onClick={() => jumpToIndex(activeIdx - 1)}
            aria-label="Previous item"
            className="inline-flex h-7 w-8 items-center justify-center rounded-md border border-gray-300 bg-gray-50 font-bold text-gray-700 disabled:opacity-40 dark:border-neutral-800 dark:bg-black dark:text-neutral-200"
          >
            ↑
          </button>
          <button
            type="button"
            disabled={activeIdx >= entries.length - 1}
            onClick={() => jumpToIndex(activeIdx + 1)}
            aria-label="Next item"
            className="inline-flex h-7 w-8 items-center justify-center rounded-md border border-gray-300 bg-gray-50 font-bold text-gray-700 disabled:opacity-40 dark:border-neutral-800 dark:bg-black dark:text-neutral-200"
          >
            ↓
          </button>
        </div>
      </div>

      <ImageLightbox
        item={lightboxItem}
        onClose={() => setLightboxItem(null)}
      />
    </div>
  );
}
