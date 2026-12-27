import {
  Badge,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
} from "flowbite-react";
import { Link } from "react-router-dom";
import { OrderTicketItem, TicketDiscrepancy } from "../types/orders";
import { PendingOrderBadges } from "./PendingOrderBadges";
import { SalesComparisonChart } from "./SalesComparisonChart";

interface OrderItemsTableProps {
  items: OrderTicketItem[];
  periodLabels?: string[];
  showTicketColumn?: boolean;
}

function formatItemDiscrepancyBadge(d: TicketDiscrepancy): {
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

function formatDeliveryBadge(item: OrderTicketItem): {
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

export function OrderItemsTable({
  items,
  periodLabels,
  showTicketColumn = false,
}: OrderItemsTableProps) {
  if (items.length === 0) {
    return (
      <div className="rounded-lg border border-gray-200 bg-white py-10 text-center text-sm text-gray-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-400">
        No line items in this view.
      </div>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-xs dark:border-neutral-800 dark:bg-black">
      <Table hoverable>
        <TableHead>
          <TableRow>
            {showTicketColumn && <TableHeadCell>Ticket</TableHeadCell>}
            <TableHeadCell>SKU</TableHeadCell>
            <TableHeadCell>Description</TableHeadCell>
            <TableHeadCell className="text-right">Orig Qty</TableHeadCell>
            <TableHeadCell className="text-right">Current Qty</TableHeadCell>
            <TableHeadCell className="text-right">Received</TableHeadCell>
            <TableHeadCell className="text-right">Unit Price</TableHeadCell>
            <TableHeadCell className="text-right">Line Total</TableHeadCell>
            <TableHeadCell>Sales</TableHeadCell>
            <TableHeadCell>Cat</TableHeadCell>
          </TableRow>
        </TableHead>
        <TableBody className="divide-y divide-gray-200 dark:divide-neutral-800">
          {items.map((item) => {
            const unackedDiscrepancies = (item.discrepancies ?? []).filter((d) => !d.acknowledged);
            const hasActiveDiscrepancy = unackedDiscrepancies.length > 0;
            return (
              <TableRow
                key={item.id}
                className={
                  item.qtyLoweredByQuote || hasActiveDiscrepancy
                    ? "bg-rose-50/40 dark:bg-rose-950/15"
                    : "bg-white dark:bg-black"
                }
              >
                {showTicketColumn && (
                  <TableCell className="whitespace-nowrap text-xs font-semibold">
                    <Link
                      to={`/orders/${item.ticketId}`}
                      className="text-blue-600 hover:underline dark:text-blue-400"
                    >
                      {item.ticketNumber}
                    </Link>
                    <div className="text-[10px] font-normal text-gray-500">
                      {item.supplierDisplay}
                    </div>
                  </TableCell>
                )}
                <TableCell className="whitespace-nowrap font-mono text-xs font-semibold text-gray-900 dark:text-neutral-100">
                  {item.sku}
                  {(item.needsStockImport || item.isNewItem) && (
                    <div className="mt-0.5 flex flex-wrap items-center gap-1">
                      <span className="inline-flex items-center rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                        New SKU
                      </span>
                      {item.skuTooLong && (
                        <span className="inline-flex items-center rounded-full bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                          &gt;25 chars
                        </span>
                      )}
                    </div>
                  )}
                  {item.isSameBrandDuplicate && (
                    <div className="mt-0.5">
                      <span className="inline-flex items-center rounded-full bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800 dark:bg-blue-950/70 dark:text-blue-300">
                        Same-brand · PO: {item.exportItemNo}
                      </span>
                    </div>
                  )}
                  {item.isAlternative && item.sourceItemNo && (
                    <div className="text-[10px] font-normal text-teal-700 dark:text-teal-400">
                      Alt for {item.sourceItemNo}
                    </div>
                  )}
                </TableCell>
                <TableCell className="min-w-[220px] text-sm text-gray-800 dark:text-neutral-200">
                  <div>{item.description}</div>
                  {item.isSameBrandDuplicate && (
                    <div className="mt-0.5 text-[11px] font-mono text-blue-800 dark:text-blue-300">
                      Add supplier SKU {item.sku} in Fincon (Item Numbers)
                    </div>
                  )}
                  {item.needsStockImport && item.finconDescription && (
                    <div className="mt-0.5 text-[11px] font-mono text-amber-800 dark:text-amber-300">
                      Fincon [{item.finconCategory || "—"}]: {item.finconDescription}
                    </div>
                  )}
                  <div className="mt-1">
                    <PendingOrderBadges
                      isOverRecommended={item.isOverRecommended}
                      confirmedBy={item.confirmedBy}
                      isSpecialOrder={item.isSpecialOrder}
                      qtyLoweredByQuote={item.qtyLoweredByQuote}
                      duplicateTickets={item.duplicateTickets}
                      compact
                    />
                  </div>
                  {(item.discrepancies?.length ?? 0) > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {(item.discrepancies ?? []).map((d) => {
                        const badge = formatItemDiscrepancyBadge(d);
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
                    const deliv = formatDeliveryBadge(item);
                    if (!deliv) return null;
                    return (
                      <div className="mt-1">
                        <span
                          className={`inline-flex items-center rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${deliv.className}`}
                        >
                          {deliv.label}
                        </span>
                      </div>
                    );
                  })()}
                  {item.shortfallReason && (
                    <div className="mt-1 text-[11px] font-medium text-rose-700 dark:text-rose-400">
                      Shortfall ({item.shortfallQty}): {item.shortfallReason}
                    </div>
                  )}
                  {item.quotedQty !== null &&
                    item.quotedQty < item.currentQty &&
                    !item.qtyLoweredByQuote && (
                      <div className="mt-1 text-[11px] font-medium text-purple-700 dark:text-purple-400">
                        Quoted: {item.quotedQty} / {item.currentQty}
                      </div>
                    )}
                </TableCell>
                <TableCell className="whitespace-nowrap text-right font-mono text-xs text-gray-500">
                  {item.originalOrderedQty}
                </TableCell>
                <TableCell className="whitespace-nowrap text-right font-mono text-sm font-bold">
                  <span
                    className={
                      item.qtyLoweredByQuote
                        ? "text-rose-700 dark:text-rose-400"
                        : "text-gray-900 dark:text-neutral-100"
                    }
                  >
                    {item.currentQty}
                  </span>
                  {(item.quotedQty !== null ||
                    (item.salesOrderQty !== null && item.salesOrderQty !== undefined)) && (
                    <div className="mt-0.5 space-y-0.5 text-[10px] font-normal text-gray-500 dark:text-neutral-400">
                      {item.quotedQty !== null && <div>Q: {item.quotedQty}</div>}
                      {item.salesOrderQty !== null && item.salesOrderQty !== undefined && (
                        <div>
                          SO: {item.salesOrderQty}
                          {(item.salesOrderSources?.length ?? 0) > 1 &&
                            ` (${item.salesOrderSources!.map((s) => `#${s.sequenceNumber}:${s.qty}`).join("+")})`}
                        </div>
                      )}
                    </div>
                  )}
                </TableCell>
                <TableCell className="whitespace-nowrap text-right font-mono text-xs">
                  {item.receivedQty !== null ? item.receivedQty : "—"}
                </TableCell>
                <TableCell className="whitespace-nowrap text-right font-mono text-xs">
                  <div>{item.unitPrice.toFixed(2)}</div>
                  {(item.quotedUnitPrice !== null && item.quotedUnitPrice !== undefined) ||
                  (item.salesOrderUnitPrice !== null && item.salesOrderUnitPrice !== undefined) ? (
                    <div className="mt-0.5 space-y-0.5 text-[10px] text-gray-500 dark:text-neutral-400">
                      {item.quotedUnitPrice !== null && item.quotedUnitPrice !== undefined && (
                        <div>Q: {item.quotedUnitPrice.toFixed(2)}</div>
                      )}
                      {item.salesOrderUnitPrice !== null &&
                        item.salesOrderUnitPrice !== undefined && (
                          <div>SO: {item.salesOrderUnitPrice.toFixed(2)}</div>
                        )}
                    </div>
                  ) : null}
                </TableCell>
                <TableCell className="whitespace-nowrap text-right font-mono text-xs font-semibold">
                  {(item.currentQty * item.unitPrice).toFixed(2)}
                </TableCell>
                <TableCell className="whitespace-nowrap">
                  <SalesComparisonChart
                    monthlySales={item.monthlySales}
                    averageSales={item.averageSales}
                    outlierIndices={item.outlierIndices}
                    periodLabels={periodLabels}
                  />
                </TableCell>
                <TableCell className="whitespace-nowrap">
                  <Badge color="gray" className="inline-flex">
                    {item.cat}
                  </Badge>
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
