import { useState } from "react";
import { Badge, Card } from "flowbite-react";
import { Link } from "react-router-dom";
import { safeHttpUrl } from "../lib/safeHttpUrl";
import { formatNumber, getStockBadgeColor } from "../lib/stockViewHelpers";
import { OrderTicketItem, TicketDiscrepancy } from "../types/orders";
import { ImageLightbox, LightboxItem } from "./ImageLightbox";

function formatCardDiscrepancyBadge(d: TicketDiscrepancy): {
  label: string;
  className: string;
} {
  const prefix = d.docType === "quote" ? "Quote" : "SO";
  switch (d.discrepancyType) {
    case "price_increase":
      return {
        label: `${prefix} Price +${(d.priceDiffPct ?? 0).toFixed(1)}%`,
        className: "bg-rose-100 text-rose-800 dark:bg-rose-950/70 dark:text-rose-300",
      };
    case "price_decrease":
      return {
        label: `${prefix} Price ${(d.priceDiffPct ?? 0).toFixed(1)}%`,
        className: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300",
      };
    case "qty_shortfall":
      return {
        label: `${prefix} Short -${Math.max(0, (d.expectedQty ?? 0) - (d.actualQty ?? 0))}`,
        className: "bg-amber-100 text-amber-800 dark:bg-amber-950/70 dark:text-amber-300",
      };
    case "qty_overage":
      return {
        label: `${prefix} Over +${Math.max(0, (d.actualQty ?? 0) - (d.expectedQty ?? 0))}`,
        className: "bg-purple-100 text-purple-800 dark:bg-purple-950/70 dark:text-purple-300",
      };
    case "missing_item":
      return {
        label: `Missing on ${prefix} (-${d.expectedQty ?? 0})`,
        className: "bg-red-100 text-red-800 dark:bg-red-950/70 dark:text-red-300",
      };
    default:
      return {
        label: `${prefix} Extra +${d.actualQty ?? 0}`,
        className: "bg-indigo-100 text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300",
      };
  }
}
import { PendingOrderBadges } from "./PendingOrderBadges";
import { ProductImage } from "./ProductImage";
import { SalesComparisonChart } from "./SalesComparisonChart";

interface OrderItemsCardGridProps {
  items: OrderTicketItem[];
  periodLabels?: string[];
  showTicketBadge?: boolean;
}

function formatCardDeliveryBadge(item: OrderTicketItem): {
  label: string;
  className: string;
} | null {
  const sources = item.salesOrderSources ?? [];
  const srcText =
    sources.length > 0
      ? sources
          .map((s) => `SO #${s.sequenceNumber ?? s.documentId}${s.label ? ` (${s.label})` : ""}`)
          .join(", ")
      : "SO";
  const pending = item.pendingDeliveryQty ?? 0;

  switch (item.deliveryStatus) {
    case "on_so_not_booked_in":
      return {
        label: `On ${srcText} — Not booked into GRV yet (${pending} pending)`,
        className: "bg-sky-100 text-sky-900 dark:bg-sky-950/70 dark:text-sky-300",
      };
    case "dispatched_awaiting_delivery":
      return {
        label: `Dispatched (${srcText}) — Not delivered yet (${pending})`,
        className: "bg-indigo-100 text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300",
      };
    case "backordered": {
      const bo = sources.find((s) => s.backorderNote)?.backorderNote;
      return {
        label: `On ${srcText} — ${bo || "Backordered"} (${pending} pending)`,
        className: "bg-amber-100 text-amber-900 dark:bg-amber-950/70 dark:text-amber-300",
      };
    }
    case "booked_in":
      return {
        label: "Booked In (GRV)",
        className: "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300",
      };
    default:
      return null;
  }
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
        {items.map((item) => {
          const hasActiveDiscrepancy = (item.discrepancies ?? []).some((d) => !d.acknowledged);
          return (
            <Card
              key={item.id}
              className={`[&>div]:flex [&>div]:flex-1 [&>div]:flex-col [&>div]:gap-0 [&>div]:p-0 ${
                item.qtyLoweredByQuote || hasActiveDiscrepancy
                  ? "border-rose-400 ring-1 ring-rose-400 dark:border-rose-700"
                  : ""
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

              {(() => {
                const safeImageUrl = safeHttpUrl(item.imageUrl);
                return (
                  <ProductImage
                    src={safeImageUrl}
                    alt={item.description}
                    showPlaceholder
                    onOpenLightbox={
                      safeImageUrl
                        ? () =>
                            setLightboxItem({
                              src: safeImageUrl,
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
                );
              })()}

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

                {(item.discrepancies?.length ?? 0) > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {(item.discrepancies ?? []).map((d) => {
                      const badge = formatCardDiscrepancyBadge(d);
                      return (
                        <span
                          key={d.id}
                          className={`inline-flex items-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${badge.className} ${
                            d.acknowledged ? "opacity-55" : ""
                          }`}
                        >
                          {badge.label}
                        </span>
                      );
                    })}
                  </div>
                )}

                {(() => {
                  const deliv = formatCardDeliveryBadge(item);
                  if (!deliv) return null;
                  return (
                    <div className="flex flex-wrap gap-1">
                      <span
                        className={`inline-flex items-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${deliv.className}`}
                      >
                        {deliv.label}
                      </span>
                    </div>
                  );
                })()}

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

                {(item.quotedQty !== null ||
                  (item.salesOrderQty !== null && item.salesOrderQty !== undefined) ||
                  (item.quotedUnitPrice !== null && item.quotedUnitPrice !== undefined) ||
                  (item.salesOrderUnitPrice !== null &&
                    item.salesOrderUnitPrice !== undefined)) && (
                  <div className="flex flex-wrap justify-between gap-2 rounded border border-gray-100 bg-gray-50/60 px-2 py-1 text-[10px] font-mono text-gray-600 dark:border-neutral-800 dark:bg-neutral-900/40 dark:text-neutral-300">
                    {item.quotedQty !== null && (
                      <span>
                        Q: {item.quotedQty}
                        {item.quotedUnitPrice !== null && item.quotedUnitPrice !== undefined
                          ? ` @ ${item.quotedUnitPrice.toFixed(2)}`
                          : ""}
                      </span>
                    )}
                    {item.salesOrderQty !== null && item.salesOrderQty !== undefined && (
                      <span>
                        SO: {item.salesOrderQty}
                        {item.salesOrderUnitPrice !== null && item.salesOrderUnitPrice !== undefined
                          ? ` @ ${item.salesOrderUnitPrice.toFixed(2)}`
                          : ""}
                      </span>
                    )}
                  </div>
                )}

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
            </Card>
          );
        })}
      </div>

      <ImageLightbox item={lightboxItem} onClose={() => setLightboxItem(null)} />
    </>
  );
}
