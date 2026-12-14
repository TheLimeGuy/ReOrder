import { useState } from "react";
import { Spinner } from "flowbite-react";
import { useMergedStockEntries } from "../hooks/useMergedStockEntries";
import { getNewItemKey, StockViewProps } from "../lib/stockViewHelpers";
import { DevicePosition } from "../types/stock";
import { CardToolbar } from "./CardToolbar";
import { ImageLightbox, LightboxItem } from "./ImageLightbox";
import { NewSupplierItemCard } from "./NewSupplierItemCard";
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
  inStockAtSupplierOnly,
  onInStockAtSupplierOnlyChange,
  isMobile = false,
  savedPosition = null,
  resetToken = 0,
  onActiveEntryChange,
  getPendingStatus,
  onAddToCart,
  cartBusy = false,
  splitBusy = false,
  newSupplierItems = [],
  newSupplierTotal = 0,
  newSupplierTruncated = false,
  searchingNewItems = false,
  newSupplierError = null,
  newItemQtyOverrides = {},
  onNewItemQtyChange,
  hasExplicitSort = false,
  sortRevision,
}: StockCardGridProps) {
  const [lightboxItem, setLightboxItem] = useState<LightboxItem | null>(null);
  const baseSupplierOptions = supplierOptions ?? suppliers;
  const entries = useMergedStockEntries({
    items,
    groupSimilar,
    groupPlacement,
    newSupplierItems,
    hasExplicitSort,
    sortKey,
    sortDir,
    newItemQtyOverrides,
    sortRevision,
  });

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
        cartBusy={cartBusy}
        splitBusy={splitBusy}
        newItemQtyOverrides={newItemQtyOverrides}
        onNewItemQtyChange={onNewItemQtyChange}
        searchingNewItems={searchingNewItems}
        newSupplierError={newSupplierError}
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
          inStockAtSupplierOnly={inStockAtSupplierOnly}
          onInStockAtSupplierOnlyChange={onInStockAtSupplierOnlyChange}
        />
      </div>

      {(searchingNewItems || newSupplierError || newSupplierItems.length > 0) && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-1.5 text-xs ${
            newSupplierError
              ? "border-red-200 bg-red-50/70 text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
              : "border-emerald-200 bg-emerald-50/70 text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200"
          }`}
        >
          <div className="flex items-center gap-2">
            {searchingNewItems ? (
              <>
                <Spinner size="xs" />
                <span>Searching supplier XML feeds for new items...</span>
              </>
            ) : newSupplierError ? (
              <span>Supplier feed search error: {newSupplierError}</span>
            ) : (
              <span>
                Including <strong>{newSupplierItems.length}</strong> new supplier{" "}
                {newSupplierItems.length === 1 ? "item" : "items"} not in local stock file
                {newSupplierTruncated
                  ? ` (showing top ${newSupplierItems.length} of ${newSupplierTotal} — refine search to narrow)`
                  : ""}
              </span>
            )}
          </div>
        </div>
      )}

      {pageEntries.length === 0 ? (
        <div className="rounded-lg border border-gray-200 bg-white py-10 text-center text-sm text-gray-500 shadow-sm dark:border-neutral-800 dark:bg-black dark:text-neutral-400">
          {searchingNewItems
            ? "Searching supplier XML feeds..."
            : "No stock items match the current filters."}
        </div>
      ) : (
        <div className="grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 sm:gap-x-6 sm:px-2 lg:grid-cols-3 xl:grid-cols-4">
          {pageEntries.map((entry) => {
            if (entry.kind === "new-item") {
              const newItemKey = getNewItemKey(entry.item);
              return (
                <NewSupplierItemCard
                  key={entry.key}
                  item={entry.item}
                  qty={newItemQtyOverrides[newItemKey] ?? 0}
                  onQtyChange={(k, q) => onNewItemQtyChange?.(k, q)}
                  onOpenLightbox={setLightboxItem}
                  getPendingStatus={getPendingStatus}
                  onAddToCart={onAddToCart}
                  cartBusy={cartBusy}
                />
              );
            }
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
                cartBusy={cartBusy}
                splitBusy={splitBusy}
              />
            );
          })}
        </div>
      )}

      <PaginationBar
        totalEntries={entries.length}
        totalItems={items.length + newSupplierItems.length}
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
