import { Badge, Table } from "flowbite-react";
import { Link } from "react-router-dom";
import { OrderTicketItem } from "../types/orders";
import { PendingOrderBadges } from "./PendingOrderBadges";
import { SalesComparisonChart } from "./SalesComparisonChart";

interface OrderItemsTableProps {
  items: OrderTicketItem[];
  periodLabels?: string[];
  showTicketColumn?: boolean;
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
    <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-black">
      <Table hoverable>
        <Table.Head>
          {showTicketColumn && <Table.HeadCell>Ticket</Table.HeadCell>}
          <Table.HeadCell>SKU</Table.HeadCell>
          <Table.HeadCell>Description</Table.HeadCell>
          <Table.HeadCell className="text-right">Orig Qty</Table.HeadCell>
          <Table.HeadCell className="text-right">Current Qty</Table.HeadCell>
          <Table.HeadCell className="text-right">Received</Table.HeadCell>
          <Table.HeadCell className="text-right">Unit Price</Table.HeadCell>
          <Table.HeadCell className="text-right">Line Total</Table.HeadCell>
          <Table.HeadCell>Sales</Table.HeadCell>
          <Table.HeadCell>Cat</Table.HeadCell>
        </Table.Head>
        <Table.Body className="divide-y dark:divide-neutral-800">
          {items.map((item) => (
            <Table.Row
              key={item.id}
              className={
                item.qtyLoweredByQuote
                  ? "bg-rose-50/40 dark:bg-rose-950/15"
                  : "bg-white dark:bg-black"
              }
            >
              {showTicketColumn && (
                <Table.Cell className="whitespace-nowrap text-xs font-semibold">
                  <Link
                    to={`/orders/${item.ticketId}`}
                    className="text-blue-600 hover:underline dark:text-blue-400"
                  >
                    {item.ticketNumber}
                  </Link>
                  <div className="text-[10px] font-normal text-gray-500">
                    {item.supplierDisplay}
                  </div>
                </Table.Cell>
              )}
              <Table.Cell className="whitespace-nowrap font-mono text-xs font-semibold text-gray-900 dark:text-neutral-100">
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
              </Table.Cell>
              <Table.Cell className="min-w-[220px] text-sm text-gray-800 dark:text-neutral-200">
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
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap text-right font-mono text-xs text-gray-500">
                {item.originalOrderedQty}
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap text-right font-mono text-sm font-bold">
                <span
                  className={
                    item.qtyLoweredByQuote
                      ? "text-rose-700 dark:text-rose-400"
                      : "text-gray-900 dark:text-neutral-100"
                  }
                >
                  {item.currentQty}
                </span>
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap text-right font-mono text-xs">
                {item.receivedQty !== null ? item.receivedQty : "—"}
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap text-right font-mono text-xs">
                {item.unitPrice.toFixed(2)}
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap text-right font-mono text-xs font-semibold">
                {(item.currentQty * item.unitPrice).toFixed(2)}
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap">
                <SalesComparisonChart
                  monthlySales={item.monthlySales}
                  averageSales={item.averageSales}
                  outlierIndices={item.outlierIndices}
                  periodLabels={periodLabels}
                />
              </Table.Cell>
              <Table.Cell className="whitespace-nowrap">
                <Badge color="gray" className="inline-flex">
                  {item.cat}
                </Badge>
              </Table.Cell>
            </Table.Row>
          ))}
        </Table.Body>
      </Table>
    </div>
  );
}
