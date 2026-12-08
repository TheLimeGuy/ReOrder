import { useState } from "react";
import { Badge } from "flowbite-react";
import { Link } from "react-router-dom";
import { formatNumber, getStockBadgeColor } from "../lib/stockViewHelpers";
import { OrderTicketItem } from "../types/orders";
import { ImageLightbox, LightboxItem } from "./ImageLightbox";
import { PendingOrderBadges } from "./PendingOrderBadges";
import { ProductImage } from "./ProductImage";
import { SalesComparisonChart } from "./SalesComparisonChart";

interface OrderItemsCardGridProps {
  items: OrderTicketItem[];
  periodLabels?: string[];
  showTicketBadge?: boolean;
}

export function OrderItemsCardGrid({
  items,
  periodLabels,
  showTicketBadge = false,
}: OrderItemsCardGridProps) {
  const [lightboxItem, setLightboxItem] = useState<LightboxItem | null>(null);

  if (items.length === 0) {
    return (
      <div className="rounded-lg border border-gray-200 bg-white py-10 text-center text-sm text-gray-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-400">
        No line items in this view.
      </div>
    );
  }

  return (
    <>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
        {items.map((item) => (
          <div
            key={item.id}
            className={`flex flex-col rounded-xl border bg-white shadow-sm dark:bg-neutral-950 ${
              item.qtyLoweredByQuote
                ? "border-rose-400 ring-1 ring-rose-400 dark:border-rose-700"
                : "border-gray-200 dark:border-neutral-800"
            }`}
          >
            <div className="flex h-8 items-center justify-between gap-2 rounded-t-xl border-b border-gray-200 bg-gray-50 px-3 text-[11px] dark:border-neutral-800 dark:bg-neutral-900">
              <div className="flex min-w-0 items-center gap-1.5">
                <span className="truncate font-mono font-semibold text-gray-800 dark:text-neutral-200">
                  {item.sku}
                </span>
                {(item.needsStockImport || item.isNewItem) && (
                  <span className="inline-flex shrink-0 items-center rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                    New SKU
                  </span>
                )}
                {item.isSameBrandDuplicate && (
                  <span className="inline-flex shrink-0 items-center rounded-full bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800 dark:bg-blue-950/70 dark:text-blue-300">
                    Link SKU
                  </span>
                )}
              </div>
              {showTicketBadge ? (
                <Link
                  to={`/orders/${item.ticketId}`}
                  className="font-semibold text-blue-600 hover:underline dark:text-blue-400"
                >
                  {item.ticketNumber}
                </Link>
              ) : (
                <span className="text-gray-500 dark:text-neutral-400">
                  {item.isNewItem ? "New" : `Rec: ${item.calculatedRecommendedQty}`}
                </span>
              )}
            </div>

            <ProductImage
              src={item.imageUrl}
              alt={item.description}
              showPlaceholder
              onOpenLightbox={
                item.imageUrl
                  ? () =>
                      setLightboxItem({
                        src: item.imageUrl as string,
                        sku: item.sku,
                        description: item.description,
                      })
                  : undefined
              }
              overlays={
                <>
                  <div className="pointer-events-none absolute left-2 top-2">
                    <Badge color="gray" size="xs">
                      {item.cat}
                    </Badge>
                  </div>
                  <div className="pointer-events-none absolute right-2 top-2">
                    <Badge color={getStockBadgeColor(item.inStock)} size="xs">
                      Stock: {formatNumber(item.inStock)}
                    </Badge>
                  </div>
                </>
              }
            />

            <div className="flex flex-1 flex-col gap-2 p-3">
              <div className="line-clamp-2 min-h-[2.5rem] text-sm font-medium text-gray-900 dark:text-neutral-100">
                {item.description}
              </div>
              {item.isSameBrandDuplicate && (
                <div className="truncate text-[11px] font-mono text-blue-800 dark:text-blue-300">
                  PO: {item.exportItemNo} · Add SKU {item.sku} in Fincon
                </div>
              )}
              {item.needsStockImport && item.finconDescription && (
                <div className="truncate text-[11px] font-mono text-amber-800 dark:text-amber-300">
                  Fincon [{item.finconCategory || "—"}]: {item.finconDescription}
                </div>
              )}

              <PendingOrderBadges
                isOverRecommended={item.isOverRecommended}
                confirmedBy={item.confirmedBy}
                isSpecialOrder={item.isSpecialOrder}
                qtyLoweredByQuote={item.qtyLoweredByQuote}
                duplicateTickets={item.duplicateTickets}
                compact
              />

              {item.shortfallReason && (
                <div className="rounded bg-rose-50 px-2 py-1 text-[11px] font-medium text-rose-800 dark:bg-rose-950/40 dark:text-rose-300">
                  Shortfall ({item.shortfallQty}): {item.shortfallReason}
                </div>
              )}

              {item.quotedQty !== null &&
                item.quotedQty < item.currentQty &&
                !item.qtyLoweredByQuote && (
                  <div className="rounded bg-purple-50 px-2 py-1 text-[11px] font-medium text-purple-800 dark:bg-purple-950/40 dark:text-purple-300">
                    Quoted: {item.quotedQty} / {item.currentQty}
                  </div>
                )}

              <div className="grid grid-cols-3 gap-2 rounded-lg border border-gray-100 bg-gray-50/70 px-2.5 py-1.5 text-xs dark:border-neutral-800 dark:bg-black/60">
                <div>
                  <div className="text-[10px] uppercase text-gray-500">Orig</div>
                  <div className="font-mono font-semibold">{item.originalOrderedQty}</div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-gray-500">Current</div>
                  <div
                    className={`font-mono font-bold ${
                      item.qtyLoweredByQuote
                        ? "text-rose-700 dark:text-rose-400"
                        : "text-gray-900 dark:text-neutral-100"
                    }`}
                  >
                    {item.currentQty}
                  </div>
                </div>
                <div>
                  <div className="text-[10px] uppercase text-gray-500">Total</div>
                  <div className="font-mono font-semibold">
                    {(item.currentQty * item.unitPrice).toFixed(2)}
                  </div>
                </div>
              </div>

              <div className="mt-auto flex items-center justify-between gap-2 rounded-lg border border-gray-100 bg-gray-50/70 px-2.5 py-1.5 dark:border-neutral-800 dark:bg-black/60">
                <span className="text-[11px] font-medium text-gray-500">Sales</span>
                <SalesComparisonChart
                  monthlySales={item.monthlySales}
                  averageSales={item.averageSales}
                  outlierIndices={item.outlierIndices}
                  periodLabels={periodLabels}
                />
              </div>
            </div>
          </div>
        ))}
      </div>

      <ImageLightbox
        item={lightboxItem}
        onClose={() => setLightboxItem(null)}
      />
    </>
  );
}
