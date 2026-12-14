import { useState } from "react";
import { Alert, Badge, Button } from "flowbite-react";
import { Link, useNavigate } from "react-router-dom";
import { DeleteTicketModal } from "../components/DeleteTicketModal";
import { downloadBlobEndpoint } from "../hooks/useSharedCartAndOrders";
import { OrdersDashboardResponse, OrderTicket, TicketStatus } from "../types/orders";

interface OrdersPageProps {
  dashboard: OrdersDashboardResponse;
  onResolveActionTicket: (ticketId: number, note?: string) => Promise<unknown>;
  onReaddShortfall: (ticketId: number) => Promise<unknown>;
  onDeleteTicket: (ticketId: number) => Promise<unknown>;
  ordersLoading?: boolean;
  ordersError?: string | null;
  onRetryOrders?: () => void;
}

const STAGE_SECTIONS: Array<{
  key: "pending_po" | "po_created" | "quote_received" | "dispatched";
  title: string;
  badgeColor: "gray" | "info" | "purple" | "warning";
}> = [
  { key: "pending_po", title: "Pending PO (Upload PO PDF)", badgeColor: "gray" },
  { key: "po_created", title: "PO Created", badgeColor: "info" },
  { key: "quote_received", title: "Quote Received", badgeColor: "purple" },
  { key: "dispatched", title: "Dispatched for Delivery", badgeColor: "warning" },
];

const STATUS_LABELS: Record<TicketStatus, string> = {
  pending_po: "Pending PO",
  po_created: "PO Created",
  quote_received: "Quote Received",
  dispatched: "Dispatched for Delivery",
  booked_in: "Booked In",
  cancelled: "Cancelled",
};

function groupTicketsBySupplier(tickets: OrderTicket[]) {
  const map = new Map<string, { supplierDisplay: string; tickets: OrderTicket[] }>();
  for (const t of tickets) {
    const existing = map.get(t.supplierKey);
    if (existing) {
      existing.tickets.push(t);
    } else {
      map.set(t.supplierKey, { supplierDisplay: t.supplierDisplay, tickets: [t] });
    }
  }
  return Array.from(map.entries()).sort((a, b) =>
    a[1].supplierDisplay.localeCompare(b[1].supplierDisplay)
  );
}

export function OrdersPage({
  dashboard,
  onResolveActionTicket,
  onReaddShortfall,
  onDeleteTicket,
  ordersLoading = false,
  ordersError = null,
  onRetryOrders,
}: OrdersPageProps) {
  const navigate = useNavigate();
  const [deleteTarget, setDeleteTarget] = useState<OrderTicket | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [busyTicketId, setBusyTicketId] = useState<number | null>(null);
  const [exportingScope, setExportingScope] = useState<"active" | "pending_po" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleReaddAction = async (ticketId: number) => {
    if (busyTicketId !== null) return;
    setBusyTicketId(ticketId);
    setError(null);
    try {
      await onReaddShortfall(ticketId);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to re-add shortfall to cart"
      );
    } finally {
      setBusyTicketId(null);
    }
  };

  const handleResolveAction = async (ticketId: number) => {
    if (busyTicketId !== null) return;
    setBusyTicketId(ticketId);
    setError(null);
    try {
      await onResolveActionTicket(ticketId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve ticket");
    } finally {
      setBusyTicketId(null);
    }
  };

  const handleBulkExport = async (scope: "active" | "pending_po") => {
    setExportingScope(scope);
    setError(null);
    try {
      const url = `/api/orders/export-all-po?scope=${scope}`;
      const fallback =
        scope === "pending_po" ? "pending-po-csvs.zip" : "orders-all-po-csvs.zip";
      await downloadBlobEndpoint(url, fallback);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Bulk export failed");
    } finally {
      setExportingScope(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setDeleting(true);
    setError(null);
    try {
      await onDeleteTicket(deleteTarget.id);
      setDeleteTarget(null);
    } catch (err) {
      setDeleteTarget(null);
      setError(err instanceof Error ? err.message : "Failed to delete ticket");
    } finally {
      setDeleting(false);
    }
  };

  const renderTicketCard = (ticket: OrderTicket, isCancelled = false) => (
    <article
      key={ticket.id}
      className="relative flex flex-col justify-between rounded-xl border border-gray-200 bg-white p-3.5 shadow-sm transition hover:border-blue-400 hover:shadow-md focus-within:ring-2 focus-within:ring-blue-500 dark:border-neutral-800 dark:bg-neutral-950 dark:hover:border-blue-700"
    >
      <div className="space-y-2">
        <div className="flex items-center justify-between gap-2">
          <Link
            to={`/orders/${ticket.id}`}
            className="font-mono text-sm font-bold text-gray-900 after:absolute after:inset-0 focus:outline-none dark:text-neutral-100"
          >
            {ticket.ticketNumber}
          </Link>
          <Badge
            color={
              ticket.status === "booked_in"
                ? "success"
                : ticket.status === "cancelled"
                ? "failure"
                : ticket.status === "dispatched"
                ? "warning"
                : ticket.status === "quote_received"
                ? "purple"
                : ticket.status === "pending_po"
                ? "gray"
                : "info"
            }
            size="xs"
          >
            {STATUS_LABELS[ticket.status]}
          </Badge>
        </div>

        <div className="text-xs font-semibold text-gray-700 dark:text-neutral-300">
          {ticket.supplierDisplay}
        </div>

        <div className="flex flex-wrap gap-1.5 text-[11px] text-gray-500 dark:text-neutral-400">
          <span>{ticket.itemCount} item(s)</span>
          <span>·</span>
          <span>{ticket.totalUnits} unit(s)</span>
          <span>·</span>
          <span className="font-mono font-semibold text-gray-800 dark:text-neutral-200">
            {ticket.totalCost.toFixed(2)}
          </span>
        </div>

        <div className="flex flex-wrap gap-1">
          {ticket.status === "pending_po" && (
            <Badge color="warning" size="xs">
              Awaiting PO PDF
            </Badge>
          )}
          {ticket.hasDuplicateSkus && (
            <Badge color="failure" size="xs">
              Duplicate SKUs
            </Badge>
          )}
          {ticket.hasLoweredQty && (
            <Badge color="pink" size="xs">
              Quote Lowered
            </Badge>
          )}
          {ticket.hasOverRecommended && (
            <Badge color="warning" size="xs">
              Over Rec
            </Badge>
          )}
          {(ticket.newItemCount ?? 0) > 0 && (
            <Badge color="warning" size="xs">
              {ticket.newItemCount} New SKU(s)
            </Badge>
          )}
          {(ticket.supplierLinkCount ?? 0) > 0 && (
            <Badge color="info" size="xs">
              {ticket.supplierLinkCount} Link SKU(s)
            </Badge>
          )}
          {(ticket.unacknowledgedDiscrepancyCount ?? 0) > 0 && (
            <Badge color="failure" size="xs">
              {ticket.unacknowledgedDiscrepancyCount}{" "}
              {ticket.unacknowledgedDiscrepancyCount === 1 ? "Discrepancy" : "Discrepancies"}
            </Badge>
          )}
          {(ticket.deliverySummary?.undeliveredItemCount ?? 0) > 0 && (
            <Badge
              color="warning"
              size="xs"
              title={`${ticket.deliverySummary?.undeliveredUnitCount ?? 0} unit(s) remaining undelivered`}
            >
              {ticket.deliverySummary?.undeliveredItemCount} Undelivered
            </Badge>
          )}
          {ticket.documents.length > 0 && (
            <Badge color="gray" size="xs">
              {ticket.documents.length} doc(s)
            </Badge>
          )}
          {(() => {
            const qCount = ticket.documents.filter(
              (d) => d.docType === "quote" && !d.isRevision
            ).length;
            const soCount = ticket.documents.filter(
              (d) => d.docType === "sales_order" && !d.isRevision
            ).length;
            return (
              <>
                {qCount > 1 && (
                  <Badge color="purple" size="xs">
                    {qCount} Quotes
                  </Badge>
                )}
                {soCount > 1 && (
                  <Badge color="indigo" size="xs">
                    {soCount} SOs
                  </Badge>
                )}
              </>
            );
          })()}
        </div>
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-gray-100 pt-2 text-[11px] text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
        <span>
          {ticket.createdAt
            ? new Date(ticket.createdAt).toLocaleDateString()
            : "—"}
        </span>
        {isCancelled ? (
          <Button
            size="xs"
            color="failure"
            className="relative z-10"
            onClick={() => setDeleteTarget(ticket)}
          >
            Delete
          </Button>
        ) : (
          <span className="font-semibold text-blue-600 dark:text-blue-400">
            Open →
          </span>
        )}
      </div>
    </article>
  );

  return (
    <div className="space-y-6">
      {ordersError && (
        <Alert color="failure">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{ordersError}</span>
            {onRetryOrders && (
              <Button size="xs" color="light" onClick={onRetryOrders} disabled={ordersLoading}>
                {ordersLoading ? "Retrying..." : "Retry"}
              </Button>
            )}
          </div>
        </Alert>
      )}
      {error && (
        <Alert color="failure" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}

      {/* 1. Action Required (Always Topmost) */}
      <section className="space-y-3 rounded-xl border border-red-200 bg-red-50/40 p-4 dark:border-red-900/60 dark:bg-red-950/15">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-base font-bold text-red-900 dark:text-red-200">
              Action Required
            </h2>
            <Badge color={dashboard.actionRequired.length > 0 ? "failure" : "gray"} size="xs">
              {dashboard.actionRequired.length}
            </Badge>
          </div>
          <span className="text-xs text-red-800 dark:text-red-300">
            Shortfalls from supplier quotes or GRV receiving
          </span>
        </div>

        {dashboard.actionRequired.length === 0 ? (
          <p className="text-xs text-gray-600 dark:text-neutral-400">
            No shortfall tickets requiring action.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 lg:grid-cols-3">
            {dashboard.actionRequired.map((ar) => (
              <div
                key={ar.id}
                className="flex flex-col justify-between rounded-xl border border-red-300 bg-white p-3.5 shadow-sm dark:border-red-900 dark:bg-neutral-950"
              >
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <Link
                      to={`/orders/${ar.id}`}
                      className="font-mono text-sm font-bold text-red-700 hover:underline dark:text-red-400"
                    >
                      {ar.ticketNumber}
                    </Link>
                    <Badge color="failure" size="xs">
                      {ar.actionReason === "quote_shortfall"
                        ? "Quote Shortfall"
                        : ar.actionReason === "sales_order_shortfall"
                        ? "SO Shortfall"
                        : ar.actionReason === "price_variance"
                        ? "Price Variance"
                        : ar.actionReason === "unexpected_item"
                        ? "Unexpected Item"
                        : "GRV Shortfall"}
                    </Badge>
                  </div>
                  <div className="text-xs font-semibold text-gray-800 dark:text-neutral-200">
                    {ar.supplierDisplay}
                  </div>
                  <div className="text-xs text-gray-600 dark:text-neutral-400">
                    {ar.itemCount} item(s) · {ar.totalShortfallUnits || ar.totalUnits} short unit(s)
                    {ar.parentTicketId && (
                      <>
                        {" · "}
                        <Link
                          to={`/orders/${ar.parentTicketId}`}
                          className="font-semibold text-blue-600 hover:underline dark:text-blue-400"
                        >
                          Parent Order →
                        </Link>
                      </>
                    )}
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5 border-t border-gray-100 pt-2.5 dark:border-neutral-800">
                  <Button
                    size="xs"
                    color="blue"
                    disabled={busyTicketId === ar.id}
                    onClick={() => void handleReaddAction(ar.id)}
                  >
                    {busyTicketId === ar.id ? "Working..." : "Re-add to Cart"}
                  </Button>
                  <Button
                    size="xs"
                    color="light"
                    disabled={busyTicketId === ar.id}
                    onClick={() => void handleResolveAction(ar.id)}
                  >
                    Mark Resolved
                  </Button>
                  <Button
                    size="xs"
                    color="light"
                    onClick={() => navigate(`/orders/${ar.id}`)}
                  >
                    Details
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 2. Aggregate On-Order Summary Cards */}
      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-base font-bold text-gray-900 dark:text-neutral-100">
            On-Order Overview
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            {dashboard.activeByStage.pending_po.length > 0 && (
              <Button
                size="xs"
                color="light"
                disabled={exportingScope !== null}
                onClick={() => void handleBulkExport("pending_po")}
              >
                {exportingScope === "pending_po"
                  ? "Exporting..."
                  : "Export Pending POs (ZIP)"}
              </Button>
            )}
            <Button
              size="xs"
              color="blue"
              disabled={
                dashboard.allOnOrderSummary.ticketCount === 0 ||
                exportingScope !== null
              }
              onClick={() => void handleBulkExport("active")}
            >
              {exportingScope === "active"
                ? "Exporting..."
                : "Export All Active POs (ZIP)"}
            </Button>
          </div>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div
            onClick={() => navigate("/orders/all")}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                navigate("/orders/all");
              }
            }}
            className="cursor-pointer rounded-xl border-2 border-blue-300 bg-blue-50/40 p-3.5 shadow-sm transition hover:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:border-blue-800 dark:bg-blue-950/20"
          >
            <div className="text-xs font-bold uppercase text-blue-800 dark:text-blue-300">
              All Items On Order
            </div>
            <div className="mt-1 text-lg font-bold text-gray-900 dark:text-neutral-100">
              {dashboard.allOnOrderSummary.totalUnits} units
            </div>
            <div className="text-xs text-gray-600 dark:text-neutral-400">
              {dashboard.allOnOrderSummary.ticketCount} active ticket(s) ·{" "}
              {dashboard.allOnOrderSummary.itemCount} line(s) ·{" "}
              <span className="font-mono font-semibold">
                {dashboard.allOnOrderSummary.totalCost.toFixed(2)}
              </span>
            </div>
          </div>

          {dashboard.supplierOnOrderSummaries.map((sup) => (
            <div
              key={sup.supplierKey}
              onClick={() =>
                navigate(`/orders/supplier/${encodeURIComponent(sup.supplierKey)}`)
              }
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  navigate(`/orders/supplier/${encodeURIComponent(sup.supplierKey)}`);
                }
              }}
              className="cursor-pointer rounded-xl border border-gray-200 bg-white p-3.5 shadow-sm transition hover:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:border-neutral-800 dark:bg-neutral-950"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="truncate text-xs font-bold uppercase text-gray-700 dark:text-neutral-300">
                  All On Order: {sup.supplierDisplay}
                </span>
                {sup.hasDuplicateSkus && (
                  <Badge color="failure" size="xs">
                    Dup
                  </Badge>
                )}
              </div>
              <div className="mt-1 text-lg font-bold text-gray-900 dark:text-neutral-100">
                {sup.totalUnits} units
              </div>
              <div className="text-xs text-gray-500 dark:text-neutral-400">
                {sup.ticketCount} ticket(s) · {sup.itemCount} line(s) ·{" "}
                <span className="font-mono font-semibold">
                  {sup.totalCost.toFixed(2)}
                </span>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* 3. Active Orders by Stage (grouped per supplier) */}
      {STAGE_SECTIONS.map((sec) => {
        const list = dashboard.activeByStage[sec.key];
        const bySupplier = groupTicketsBySupplier(list);
        return (
          <section key={sec.key} className="space-y-3">
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-gray-900 dark:text-neutral-100">
                {sec.title}
              </h2>
              <Badge color={sec.badgeColor} size="xs">
                {list.length}
              </Badge>
            </div>
            {list.length === 0 ? (
              <div className="rounded-xl border border-dashed border-gray-200 py-6 text-center text-xs text-gray-600 dark:border-neutral-800 dark:text-neutral-400">
                No tickets in {sec.title}.
              </div>
            ) : (
              <div className="space-y-3">
                {bySupplier.map(([supKey, grp]) => (
                  <div key={supKey} className="space-y-2">
                    <div className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                      {grp.supplierDisplay} ({grp.tickets.length})
                    </div>
                    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
                      {grp.tickets.map((t) => renderTicketCard(t))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        );
      })}

      {/* 4. Booked In */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <h2 className="text-base font-bold text-gray-900 dark:text-neutral-100">
            Booked In
          </h2>
          <Badge color="success" size="xs">
            {dashboard.bookedIn.length}
          </Badge>
        </div>
        {dashboard.bookedIn.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gray-200 py-6 text-center text-xs text-gray-600 dark:border-neutral-800 dark:text-neutral-400">
            No booked-in orders yet.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {dashboard.bookedIn.map((t) => renderTicketCard(t))}
          </div>
        )}
      </section>

      {/* 5. Cancelled */}
      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <h2 className="text-base font-bold text-gray-900 dark:text-neutral-100">
            Cancelled
          </h2>
          <Badge color="failure" size="xs">
            {dashboard.cancelled.length}
          </Badge>
        </div>
        {dashboard.cancelled.length === 0 ? (
          <div className="rounded-xl border border-dashed border-gray-200 py-6 text-center text-xs text-gray-600 dark:border-neutral-800 dark:text-neutral-400">
            No cancelled orders.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {dashboard.cancelled.map((t) => renderTicketCard(t, true))}
          </div>
        )}
      </section>

      {deleteTarget && (
        <DeleteTicketModal
          open={deleteTarget !== null}
          onClose={() => !deleting && setDeleteTarget(null)}
          onConfirm={() => void handleConfirmDelete()}
          ticketNumber={deleteTarget.ticketNumber}
          supplierDisplay={deleteTarget.supplierDisplay}
          busy={deleting}
        />
      )}
    </div>
  );
}
