import { useMemo, useState } from "react";
import {
  buildTableEntries,
  StockViewProps,
} from "../lib/stockViewHelpers";
import { DevicePosition } from "../types/stock";
import { CardToolbar } from "./CardToolbar";
import { ImageLightbox, LightboxItem } from "./ImageLightbox";
import { PaginationBar } from "./PaginationBar";
import { StockDeckCard } from "./StockDeckCard";
import { StockVerticalFeed } from "./StockVerticalFeed";

interface StockCardGridProps extends StockViewProps {
  isMobile?: boolean;
  savedPosition?: DevicePosition | null;
  resetToken?: number;
  onActiveEntryChange?: (entryKey: string, itemNo: string) => void;
}

export function StockCardGrid({
  items,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  onRecommendedQtyChange,
  sortKey,
  sortDir,
  onSort,
  groupSimilar,
  groupPlacement,
  onSplitItem,
  hasSupplierFeeds = false,
  altQtyOverrides,
  onAltRecommendedQtyChange,
  periodLabels,
  suppliers,
  supplierOptions,
  onSupplierChange,
  selectedSuppliers,
  onSelectedSuppliersChange,
  categories,
  selectedCategories,
  onSelectedCategoriesChange,
  isMobile = false,
  savedPosition = null,
  resetToken = 0,
  onActiveEntryChange,
  getPendingStatus,
  onAddToCart,
}: StockCardGridProps) {
  const [lightboxItem, setLightboxItem] = useState<LightboxItem | null>(null);
  const baseSupplierOptions = supplierOptions ?? suppliers;

  const entries = useMemo(
    () => buildTableEntries(items, groupSimilar, groupPlacement),
    [items, groupSimilar, groupPlacement]
  );

  if (isMobile) {
    return (
      <StockVerticalFeed
        entries={entries}
        hasSupplierFeeds={hasSupplierFeeds}
        altQtyOverrides={altQtyOverrides}
        periodLabels={periodLabels}
        supplierOptions={baseSupplierOptions}
        onRecommendedQtyChange={onRecommendedQtyChange}
        onAltRecommendedQtyChange={onAltRecommendedQtyChange}
        onSupplierChange={onSupplierChange}
        onSplitItem={onSplitItem}
        savedPosition={savedPosition}
        resetToken={resetToken}
        onActiveEntryChange={onActiveEntryChange}
        getPendingStatus={getPendingStatus}
        onAddToCart={onAddToCart}
      />
    );
  }

  const effectiveSize =
    pageSize === "all" ? Math.max(1, entries.length) : pageSize;
  const totalPages =
    pageSize === "all"
      ? 1
      : Math.max(1, Math.ceil(entries.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const start = pageSize === "all" ? 0 : (safePage - 1) * effectiveSize;
  const pageEntries =
    pageSize === "all"
      ? entries
      : entries.slice(start, start + effectiveSize);

  return (
    <div className="space-y-4">
      <div className="hidden md:block">
        <CardToolbar
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={onSort}
          suppliers={suppliers}
          selectedSuppliers={selectedSuppliers}
          onSelectedSuppliersChange={onSelectedSuppliersChange}
          categories={categories}
          selectedCategories={selectedCategories}
          onSelectedCategoriesChange={onSelectedCategoriesChange}
        />
      </div>

      {pageEntries.length === 0 ? (
        <div className="rounded-lg border border-gray-200 bg-white py-10 text-center text-sm text-gray-500 shadow-sm dark:border-neutral-800 dark:bg-black dark:text-neutral-400">
          No stock items match the current filters.
        </div>
      ) : (
        <div className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 sm:gap-x-6 sm:px-2 lg:grid-cols-3 xl:grid-cols-4">
          {pageEntries.map((entry) => {
            const key =
              entry.kind === "group" ? entry.groupId : entry.item.itemNo;
            return (
              <StockDeckCard
                key={key}
                entry={entry}
                hasSupplierFeeds={hasSupplierFeeds}
                altQtyOverrides={altQtyOverrides}
                periodLabels={periodLabels}
                supplierOptions={baseSupplierOptions}
                onRecommendedQtyChange={onRecommendedQtyChange}
                onAltRecommendedQtyChange={onAltRecommendedQtyChange}
                onSupplierChange={onSupplierChange}
                onSplitItem={onSplitItem}
                onOpenLightbox={setLightboxItem}
                getPendingStatus={getPendingStatus}
                onAddToCart={onAddToCart}
              />
            );
          })}
        </div>
      )}

      <PaginationBar
        totalEntries={entries.length}
        totalItems={items.length}
        groupSimilar={groupSimilar}
        page={safePage}
        pageSize={pageSize}
        totalPages={totalPages}
        start={start}
        effectiveSize={effectiveSize}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />

      <ImageLightbox
        item={lightboxItem}
        onClose={() => setLightboxItem(null)}
      />
    </div>
  );
}
