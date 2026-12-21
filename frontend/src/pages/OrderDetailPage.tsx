import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
  TextInput,
} from "flowbite-react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CancelTicketModal } from "../components/CancelTicketModal";
import { DeleteTicketModal } from "../components/DeleteTicketModal";
import { OrderItemsCardGrid } from "../components/OrderItemsCardGrid";
import { OrderItemsTable } from "../components/OrderItemsTable";
import { UploadTicketDocModal } from "../components/UploadTicketDocModal";
import { useOptionalAuth } from "../hooks/useAuth";
import { downloadBlobEndpoint, triggerFileDownload } from "../hooks/useSharedCartAndOrders";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import { safeDocumentUrl } from "../lib/safeHttpUrl";
import {
  AggregateOrderDetailResponse,
  OrderTicket,
  QuoteReconciliationMode,
  TicketDiscrepancy,
  TicketDocType,
  TicketStatus,
  UnexpectedLineInput,
} from "../types/orders";
import { ViewMode } from "../types/stock";

interface OrderDetailPageProps {
  mode: "ticket" | "all" | "supplier";
  viewMode: ViewMode;
  periodLabels?: string[];
  onUploadDocument: (
    ticketId: number,
    params: {
      file?: File;
      files?: File[];
      docType: TicketDocType;
      isRevision: boolean;
      label?: string;
      labels?: string[];
      notes?: string;
      uploadedBy?: string;
      poNumber?: string;
      reconciliation?: Array<{
        itemId: number;
        quotedQty?: number;
        salesOrderQty?: number;
        receivedQty?: number;
        unitPrice?: number;
        lineTotal?: number;
        sourceFilename?: string;
        reason?: string;
      }>;
      reconciliationMode?: QuoteReconciliationMode;
      unexpectedLines?: UnexpectedLineInput[];
    }
  ) => Promise<OrderTicket>;
  onCancelTicket: (ticketId: number, reason?: string) => Promise<OrderTicket>;
  onDeleteTicket: (ticketId: number) => Promise<void>;
  onResolveActionTicket: (ticketId: number, note?: string) => Promise<OrderTicket>;
  onReaddShortfall: (ticketId: number) => Promise<void>;
  onAcknowledgeDiscrepancies?: (
    ticketId: number,
    params: {
      discrepancyId?: number;
      acknowledgeAll?: boolean;
      actorName?: string;
      note?: string;
    }
  ) => Promise<OrderTicket>;
  onEscalateDiscrepancies?: (
    ticketId: number,
    params?: {
      discrepancyIds?: number[];
      actorName?: string;
      note?: string;
    }
  ) => Promise<OrderTicket>;
  onRescanDocuments?: (ticketId: number) => Promise<OrderTicket>;
  onOpenImportDefaults?: () => void;
  ordersRevision?: number;
}

const STATUS_LABELS: Record<TicketStatus, string> = {
  pending_po: "Pending PO",
  po_created: "PO Created",
  quote_received: "Quote Received",
  dispatched: "Dispatched for Delivery",
  booked_in: "Booked In",
  cancelled: "Cancelled",
};

const DOC_SHORT_LABELS: Record<TicketDocType, string> = {
  po: "PO",
  quote: "Quote",
  sales_order: "Sales Order",
  grv: "GRV",
};

function formatDiscrepancyBadgeLabel(d: TicketDiscrepancy): string {
  switch (d.discrepancyType) {
    case "qty_shortfall":
      return `Qty Short -${Math.max(0, (d.expectedQty ?? 0) - (d.actualQty ?? 0))}`;
    case "missing_item":
      return `Missing -${d.expectedQty ?? 0}`;
    case "qty_overage":
      return `Qty Over +${Math.max(0, (d.actualQty ?? 0) - (d.expectedQty ?? 0))}`;
    case "unexpected_item":
      return `Extra +${d.actualQty ?? 0}`;
    case "price_increase":
      return `Price +${(d.priceDiffPct ?? 0).toFixed(1)}%`;
    case "price_decrease":
      return `Price ${(d.priceDiffPct ?? 0).toFixed(1)}%`;
  }
}

function formatDiscrepancyDetail(d: TicketDiscrepancy): string {
  if (d.discrepancyType === "price_increase" || d.discrepancyType === "price_decrease") {
    const exp = d.expectedUnitPrice !== null ? d.expectedUnitPrice.toFixed(2) : "—";
    const act = d.actualUnitPrice !== null ? d.actualUnitPrice.toFixed(2) : "—";
    const diff =
      d.priceDiff !== null ? `${d.priceDiff > 0 ? "+" : ""}${d.priceDiff.toFixed(2)}` : "";
    const pct =
      d.priceDiffPct !== null
        ? ` (${d.priceDiffPct > 0 ? "+" : ""}${d.priceDiffPct.toFixed(1)}%)`
        : "";
    return `PO ${exp} → Doc ${act} [${diff}${pct}]`;
  }
  if (d.discrepancyType === "unexpected_item") {
    const act = d.actualQty ?? 0;
    const p = d.actualUnitPrice !== null ? ` @ ${d.actualUnitPrice.toFixed(2)}` : "";
    return `Doc Qty ${act} (+${act} extra)${p}`;
  }
  const exp = d.expectedQty ?? 0;
  const act = d.actualQty ?? 0;
  if (d.discrepancyType === "missing_item") {
    return `PO Qty ${exp} → Doc Qty 0 (-${exp} under)`;
  }
  if (d.discrepancyType === "qty_shortfall") {
    return `PO Qty ${exp} → Doc Qty ${act} (-${Math.max(0, exp - act)} under)`;
  }
  return `PO Qty ${exp} → Doc Qty ${act} (+${Math.max(0, act - exp)} over)`;
}

export function OrderDetailPage({
  mode,
  viewMode,
  periodLabels,
  onUploadDocument,
  onCancelTicket,
  onDeleteTicket,
  onResolveActionTicket,
  onReaddShortfall,
  onAcknowledgeDiscrepancies,
  onEscalateDiscrepancies,
  onRescanDocuments,
  onOpenImportDefaults,
  ordersRevision = 0,
}: OrderDetailPageProps) {
  const auth = useOptionalAuth();
  const signedInUsername = auth?.user?.username ?? null;
  const navigate = useNavigate();
  const { ticketId, supplierKey } = useParams<{
    ticketId?: string;
    supplierKey?: string;
  }>();

  const [ticket, setTicket] = useState<OrderTicket | null>(null);
  const [aggregate, setAggregate] = useState<AggregateOrderDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [uploadDocType, setUploadDocType] = useState<TicketDocType>("sales_order");
  const [uploadIsRevision, setUploadIsRevision] = useState(false);
  const [cancelModalOpen, setCancelModalOpen] = useState(false);
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [ackActor, setAckActor] = useState("");
  const [ackNote, setAckNote] = useState("");
  const detailAbortRef = useRef<AbortController | null>(null);
  const detailKey = `${mode}\0${ticketId ?? ""}\0${supplierKey ?? ""}`;
  const [prevDetailKey, setPrevDetailKey] = useState(detailKey);

  if (detailKey !== prevDetailKey) {
    setPrevDetailKey(detailKey);
    setLoading(true);
    setError(null);
  }

  const loadDetail = useCallback(
    async (silent = false) => {
      detailAbortRef.current?.abort();
      const controller = new AbortController();
      detailAbortRef.current = controller;

      if (!silent) {
        setLoading(true);
      }
      setError(null);
      try {
        if (mode === "ticket" && ticketId) {
          const res = await apiFetch(`/api/orders/${ticketId}`, {
            signal: controller.signal,
          });
          if (!res.ok) {
            throw await extractApiError(res, `Failed to load ticket (${res.status})`);
          }
          const json: OrderTicket = await res.json();
          if (controller.signal.aborted) return;
          setTicket(json);
          setAggregate(null);
        } else if (mode === "all") {
          const res = await apiFetch("/api/orders/aggregate/all", {
            signal: controller.signal,
          });
          if (!res.ok) {
            throw await extractApiError(res, "Failed to load all on-order items");
          }
          const json: AggregateOrderDetailResponse = await res.json();
          if (controller.signal.aborted) return;
          setAggregate(json);
          setTicket(null);
        } else if (mode === "supplier" && supplierKey) {
          const res = await apiFetch(
            `/api/orders/aggregate/supplier/${encodeURIComponent(supplierKey)}`,
            { signal: controller.signal }
          );
          if (!res.ok) {
            throw await extractApiError(res, "Failed to load supplier on-order items");
          }
          const json: AggregateOrderDetailResponse = await res.json();
          if (controller.signal.aborted) return;
          setAggregate(json);
          setTicket(null);
        }
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load details");
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    [mode, ticketId, supplierKey]
  );

  useEffect(() => {
    detailAbortRef.current?.abort();
    const controller = new AbortController();
    detailAbortRef.current = controller;

    const run = async () => {
      try {
        if (mode === "ticket" && ticketId) {
          const res = await apiFetch(`/api/orders/${ticketId}`, {
            signal: controller.signal,
          });
          if (!res.ok) {
            throw await extractApiError(res, `Failed to load ticket (${res.status})`);
          }
          const json: OrderTicket = await res.json();
          if (controller.signal.aborted) return;
          setTicket(json);
          setAggregate(null);
        } else if (mode === "all") {
          const res = await apiFetch("/api/orders/aggregate/all", {
            signal: controller.signal,
          });
          if (!res.ok) {
            throw await extractApiError(res, "Failed to load all on-order items");
          }
          const json: AggregateOrderDetailResponse = await res.json();
          if (controller.signal.aborted) return;
          setAggregate(json);
          setTicket(null);
        } else if (mode === "supplier" && supplierKey) {
          const res = await apiFetch(
            `/api/orders/aggregate/supplier/${encodeURIComponent(supplierKey)}`,
            { signal: controller.signal }
          );
          if (!res.ok) {
            throw await extractApiError(res, "Failed to load supplier on-order items");
          }
          const json: AggregateOrderDetailResponse = await res.json();
          if (controller.signal.aborted) return;
          setAggregate(json);
          setTicket(null);
        }
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load details");
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    };

    void run();
    return () => {
      controller.abort();
    };
  }, [mode, ticketId, supplierKey]);

  const initialOrdersRevisionRef = useRef(ordersRevision);
  useEffect(() => {
    if (ordersRevision === initialOrdersRevisionRef.current) return;
    initialOrdersRevisionRef.current = ordersRevision;
    void loadDetail(true);
  }, [ordersRevision, loadDetail]);

  if (loading) {
    return (
      <div className="flex items-center justify-center py-16">
        <Spinner size="xl" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="space-y-3">
        <Alert color="failure">{error}</Alert>
        <Link to="/orders" className="text-sm font-semibold text-blue-600 underline">
          ← Back to Orders
        </Link>
      </div>
    );
  }

  if (aggregate) {
    return (
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
          <div>
            <Link
              to="/orders"
              className="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
            >
              ← Back to Orders
            </Link>
            <h1 className="mt-1 text-lg font-bold text-gray-900 dark:text-neutral-100">
              {aggregate.scope === "all"
                ? "All Items On Order"
                : `All Items On Order — ${aggregate.supplierDisplay || aggregate.supplierKey}`}
            </h1>
            <p className="text-xs text-gray-500 dark:text-neutral-400">
              {aggregate.ticketCount} active ticket(s) · {aggregate.items.length} line(s) ·{" "}
              {aggregate.totalUnits} unit(s) ·{" "}
              <span className="font-mono font-semibold">{aggregate.totalCost.toFixed(2)}</span>
            </p>
          </div>
        </div>

        {viewMode === "cards" ? (
          <OrderItemsCardGrid items={aggregate.items} periodLabels={periodLabels} showTicketBadge />
        ) : (
          <OrderItemsTable items={aggregate.items} periodLabels={periodLabels} showTicketColumn />
        )}
      </div>
    );
  }

  if (!ticket) return null;

  const isStandard = ticket.ticketKind === "standard";
  const isCancelled = ticket.status === "cancelled";
  const isActionRequired = ticket.ticketKind === "action_required";

  const nextRecommendedDoc: TicketDocType =
    ticket.status === "pending_po"
      ? "po"
      : ticket.status === "po_created"
        ? "quote"
        : ticket.status === "quote_received"
          ? "sales_order"
          : ticket.status === "dispatched"
            ? "grv"
            : "po";

  const openUploadModal = (docType: TicketDocType, revision: boolean) => {
    setUploadDocType(docType);
    setUploadIsRevision(revision);
    setUploadModalOpen(true);
  };

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <Link
              to="/orders"
              className="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
            >
              ← Back to Orders
            </Link>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <h1 className="font-mono text-xl font-bold text-gray-900 dark:text-neutral-100">
                {ticket.ticketNumber}
              </h1>
              <Badge
                color={
                  isActionRequired
                    ? "failure"
                    : ticket.status === "booked_in"
                      ? "success"
                      : isCancelled
                        ? "failure"
                        : "info"
                }
              >
                {isActionRequired
                  ? ticket.resolved
                    ? "Action Resolved"
                    : "Action Required"
                  : STATUS_LABELS[ticket.status]}
              </Badge>
              {ticket.hasDuplicateSkus && (
                <Badge color="failure">Duplicate SKUs Across Orders</Badge>
              )}
              {ticket.hasLoweredQty && <Badge color="pink">Quote Lowered Qty</Badge>}
              {(ticket.newItemCount ?? 0) > 0 && (
                <Badge color="warning">{ticket.newItemCount} New SKU(s) — Stock Import</Badge>
              )}
              {(ticket.supplierLinkCount ?? 0) > 0 && (
                <Badge color="info">{ticket.supplierLinkCount} Link Supplier SKU(s)</Badge>
              )}
              {(ticket.unacknowledgedDiscrepancyCount ?? 0) > 0 ? (
                <Badge color="failure">
                  {ticket.unacknowledgedDiscrepancyCount} Unacknowledged Discrepancy(ies)
                </Badge>
              ) : ticket.hasDiscrepancies ? (
                <Badge color="gray">Discrepancies Reviewed</Badge>
              ) : null}
              {isStandard && (ticket.deliverySummary?.undeliveredItemCount ?? 0) > 0 && (
                <Badge color="warning">
                  {ticket.deliverySummary?.undeliveredItemCount} Undelivered (
                  {ticket.deliverySummary?.undeliveredUnitCount ?? 0} unit
                  {(ticket.deliverySummary?.undeliveredUnitCount ?? 0) === 1 ? "" : "s"})
                </Badge>
              )}
            </div>
            <div className="mt-1 text-sm font-semibold text-gray-700 dark:text-neutral-300">
              {ticket.supplierDisplay}
            </div>
            <div className="mt-0.5 text-xs text-gray-500 dark:text-neutral-400">
              {ticket.itemCount} item(s) · {ticket.totalUnits} unit(s) · Total:{" "}
              <span className="font-mono font-semibold text-gray-800 dark:text-neutral-200">
                {ticket.totalCost.toFixed(2)}
              </span>
              {ticket.parentTicketId && (
                <>
                  {" · "}
                  <Link
                    to={`/orders/${ticket.parentTicketId}`}
                    className="font-semibold text-blue-600 hover:underline dark:text-blue-400"
                  >
                    View Parent Order →
                  </Link>
                </>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {isStandard && (ticket.newItemCount ?? 0) > 0 && (
              <Button
                size="xs"
                color="warning"
                onClick={() =>
                  void downloadBlobEndpoint(
                    `/api/orders/${ticket.id}/export-stock-import`,
                    `StockImport-${ticket.supplierDisplay}-${ticket.ticketNumber}.csv`
                  ).catch((err) =>
                    setActionError(
                      err instanceof Error ? err.message : "Failed to download Stock Import CSV"
                    )
                  )
                }
              >
                Download Stock Import CSV
              </Button>
            )}
            {isStandard && (
              <Button
                size="xs"
                color="light"
                onClick={() =>
                  triggerFileDownload(
                    `/api/orders/${ticket.id}/export-po`,
                    `${ticket.supplierDisplay}-${ticket.ticketNumber}.csv`
                  )
                }
              >
                Re-download PO CSV
              </Button>
            )}

            {isStandard && !isCancelled && ticket.status !== "booked_in" && (
              <>
                {ticket.status === "pending_po" && (
                  <Button size="xs" color="blue" onClick={() => openUploadModal("po", false)}>
                    Upload PO PDF &amp; Set PO #
                  </Button>
                )}
                {ticket.status === "po_created" && (
                  <>
                    <Button
                      size="xs"
                      color="purple"
                      onClick={() => openUploadModal("quote", false)}
                    >
                      Upload Quote (Optional)
                    </Button>
                    <Button
                      size="xs"
                      color="blue"
                      onClick={() => openUploadModal("sales_order", false)}
                    >
                      Upload Sales Order
                    </Button>
                  </>
                )}
                {ticket.status === "quote_received" && (
                  <>
                    <Button
                      size="xs"
                      color="purple"
                      onClick={() => openUploadModal("quote", false)}
                    >
                      + Add Another Quote
                    </Button>
                    <Button
                      size="xs"
                      color="blue"
                      onClick={() => openUploadModal("sales_order", false)}
                    >
                      Upload Sales Order
                    </Button>
                  </>
                )}
                {ticket.status === "dispatched" && (
                  <>
                    <Button
                      size="xs"
                      color="blue"
                      onClick={() => openUploadModal("sales_order", false)}
                    >
                      + Add Sales Order
                    </Button>
                    <Button
                      size="xs"
                      color="purple"
                      onClick={() => openUploadModal("quote", false)}
                    >
                      + Add Quote
                    </Button>
                    <Button size="xs" color="success" onClick={() => openUploadModal("grv", false)}>
                      Upload GRV (Book In)
                    </Button>
                  </>
                )}
              </>
            )}

            {isStandard && !isCancelled && (
              <Button
                size="xs"
                color="light"
                onClick={() => openUploadModal(nextRecommendedDoc, true)}
              >
                Upload Revised Doc
              </Button>
            )}

            {isActionRequired && !ticket.resolved && (
              <>
                <Button
                  size="xs"
                  color="blue"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    setActionError(null);
                    void onReaddShortfall(ticket.id)
                      .then(() => loadDetail(true))
                      .catch((err) =>
                        setActionError(
                          err instanceof Error ? err.message : "Failed to re-add shortfall to cart"
                        )
                      )
                      .finally(() => setBusy(false));
                  }}
                >
                  Re-add Shortfall to Cart
                </Button>
                <Button
                  size="xs"
                  color="light"
                  disabled={busy}
                  onClick={() => {
                    setBusy(true);
                    setActionError(null);
                    void onResolveActionTicket(ticket.id)
                      .then(() => loadDetail(true))
                      .catch((err) =>
                        setActionError(
                          err instanceof Error ? err.message : "Failed to resolve ticket"
                        )
                      )
                      .finally(() => setBusy(false));
                  }}
                >
                  Mark Resolved
                </Button>
              </>
            )}

            {!isCancelled && (
              <Button
                size="xs"
                color="failure"
                disabled={busy}
                onClick={() => setCancelModalOpen(true)}
              >
                Cancel Ticket
              </Button>
            )}

            {isCancelled && (
              <Button size="xs" color="failure" onClick={() => setDeleteModalOpen(true)}>
                Delete Permanently
              </Button>
            )}
          </div>
        </div>

        {actionError && (
          <Alert color="failure" className="mt-3" onDismiss={() => setActionError(null)}>
            {actionError}
          </Alert>
        )}

        {isStandard && (ticket.newItemCount ?? 0) > 0 && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50/80 p-2.5 text-xs text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
            <div>
              <strong>Action before importing PO CSV:</strong> This order contains{" "}
              <strong>{ticket.newItemCount} new SKU(s)</strong> not yet in Fincon. 1) Import the{" "}
              <strong>Stock Import CSV</strong> first, 2) Import the <strong>PO CSV</strong>, 3)
              Upload the generated PO PDF.
            </div>
            {onOpenImportDefaults && (
              <Button size="xs" color="light" onClick={onOpenImportDefaults}>
                Configure Import Defaults
              </Button>
            )}
          </div>
        )}

        {isStandard && (ticket.supplierLinkCount ?? 0) > 0 && (
          <div className="mt-3 space-y-1.5 rounded-lg border border-blue-200 bg-blue-50/80 p-2.5 text-xs text-blue-950 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-200">
            <div>
              <strong>Link Supplier Item Number(s) in Fincon:</strong> The PO CSV already uses the
              existing Fincon <code>STOCKNO</code> for these same-brand items (excluded from Stock
              Import CSV). Add each supplier SKU under{" "}
              <strong>Inventory → Stock Maintenance → Item Numbers</strong>:
            </div>
            <div className="flex flex-wrap gap-2 font-mono text-[11px]">
              {(ticket.items ?? [])
                .filter((it) => it.isSameBrandDuplicate && it.currentQty > 0)
                .map((it) => (
                  <span
                    key={it.id}
                    className="rounded border border-blue-200 bg-white/70 px-2 py-0.5 dark:border-blue-800 dark:bg-neutral-900"
                  >
                    {it.exportItemNo || it.sourceItemNo} ← {ticket.supplierDisplay} · {it.sku}
                  </span>
                ))}
            </div>
          </div>
        )}

        {isStandard && ticket.status === "pending_po" && (
          <div className="mt-3 rounded-lg border border-blue-200 bg-blue-50/70 p-2.5 text-xs text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-200">
            Import the downloaded CSV into your inventory management software, then upload the
            generated PO PDF here to fill in the PO number and advance this ticket.
          </div>
        )}

        {/* Delivery & Sales Order Fulfillment Summary */}
        {isStandard &&
          ticket.deliverySummary &&
          (ticket.deliverySummary.onSoNotBookedInCount > 0 ||
            ticket.deliverySummary.dispatchedAwaitingCount > 0 ||
            ticket.deliverySummary.backorderedCount > 0 ||
            (ticket.deliverySummary.undeliveredItemCount ?? 0) > 0) && (
            <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg border border-blue-200 bg-blue-50/70 p-2.5 text-xs text-blue-950 dark:border-blue-900/60 dark:bg-blue-950/25 dark:text-blue-200">
              <span className="font-semibold">Sales Order &amp; Delivery Status:</span>
              {(ticket.deliverySummary.undeliveredItemCount ?? 0) > 0 && (
                <Badge color="warning" size="xs">
                  {ticket.deliverySummary.undeliveredItemCount} Undelivered (
                  {ticket.deliverySummary.undeliveredUnitCount ?? 0} unit
                  {(ticket.deliverySummary.undeliveredUnitCount ?? 0) === 1 ? "" : "s"})
                </Badge>
              )}
              {ticket.deliverySummary.bookedInCount > 0 && (
                <Badge color="success" size="xs">
                  {ticket.deliverySummary.bookedInCount} Booked In (GRV)
                </Badge>
              )}
              {ticket.deliverySummary.onSoNotBookedInCount > 0 && (
                <Badge color="indigo" size="xs">
                  {ticket.deliverySummary.onSoNotBookedInCount} On Sales Order — Not Booked into GRV
                  Yet
                </Badge>
              )}
              {ticket.deliverySummary.dispatchedAwaitingCount > 0 && (
                <Badge color="info" size="xs">
                  {ticket.deliverySummary.dispatchedAwaitingCount} Dispatched — Not Delivered Yet
                </Badge>
              )}
              {ticket.deliverySummary.backorderedCount > 0 && (
                <Badge color="warning" size="xs">
                  {ticket.deliverySummary.backorderedCount} Backordered on SO
                </Badge>
              )}
              {ticket.deliverySummary.missingFromSoCount > 0 && (
                <Badge color="failure" size="xs">
                  {ticket.deliverySummary.missingFromSoCount} Missing from All SOs
                </Badge>
              )}
            </div>
          )}

        {/* Discrepancy Summary Banner */}
        {isStandard && (ticket.discrepancies?.length ?? 0) > 0 && (
          <div
            className={`mt-3 space-y-2.5 rounded-lg border p-3 text-xs ${
              (ticket.unacknowledgedDiscrepancyCount ?? 0) > 0
                ? "border-rose-300 bg-rose-50/70 dark:border-rose-900/70 dark:bg-rose-950/25"
                : "border-gray-200 bg-gray-50/70 dark:border-neutral-800 dark:bg-neutral-900/50"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-bold text-gray-900 dark:text-neutral-100">
                  Document Discrepancies ({ticket.discrepancies?.length ?? 0})
                </span>
                {(ticket.unacknowledgedDiscrepancyCount ?? 0) > 0 ? (
                  <Badge color="failure" size="xs">
                    {ticket.unacknowledgedDiscrepancyCount} pending review
                  </Badge>
                ) : (
                  <Badge color="success" size="xs">
                    All acknowledged
                  </Badge>
                )}
              </div>

              {(ticket.unacknowledgedDiscrepancyCount ?? 0) > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  {signedInUsername ? (
                    <Badge color="gray" title="Signed-in reviewer">
                      Reviewer: {signedInUsername}
                    </Badge>
                  ) : (
                    <TextInput
                      sizing="sm"
                      aria-label="Reviewer name"
                      value={ackActor}
                      onChange={(e) => setAckActor(e.target.value)}
                      placeholder="Your name"
                      className="w-28"
                      disabled={busy}
                    />
                  )}
                  <TextInput
                    sizing="sm"
                    aria-label="Review note"
                    value={ackNote}
                    onChange={(e) => setAckNote(e.target.value)}
                    placeholder="Review note (optional)"
                    className="w-44"
                    disabled={busy}
                  />
                  {onAcknowledgeDiscrepancies && (
                    <Button
                      size="xs"
                      color="light"
                      disabled={busy}
                      onClick={() => {
                        setBusy(true);
                        void onAcknowledgeDiscrepancies(ticket.id, {
                          acknowledgeAll: true,
                          actorName: signedInUsername ?? (ackActor.trim() || undefined),
                          note: ackNote.trim() || undefined,
                        })
                          .then((updated) => setTicket(updated))
                          .catch((err) =>
                            setActionError(
                              err instanceof Error ? err.message : "Failed to acknowledge"
                            )
                          )
                          .finally(() => setBusy(false));
                      }}
                    >
                      Acknowledge All
                    </Button>
                  )}
                  {onEscalateDiscrepancies && (
                    <Button
                      size="xs"
                      color="failure"
                      disabled={busy}
                      onClick={() => {
                        setBusy(true);
                        void onEscalateDiscrepancies(ticket.id, {
                          actorName: signedInUsername ?? (ackActor.trim() || undefined),
                          note: ackNote.trim() || undefined,
                        })
                          .then((updated) => setTicket(updated))
                          .catch((err) =>
                            setActionError(
                              err instanceof Error ? err.message : "Failed to escalate"
                            )
                          )
                          .finally(() => setBusy(false));
                      }}
                    >
                      Create Action Required Ticket
                    </Button>
                  )}
                </div>
              )}
            </div>

            <div className="space-y-1.5">
              {(ticket.discrepancies ?? []).map((d) => (
                <div
                  key={d.id}
                  className={`flex flex-wrap items-center justify-between gap-2 rounded-md border px-2.5 py-1.5 ${
                    d.acknowledged
                      ? "border-gray-200 bg-white/70 opacity-75 dark:border-neutral-800 dark:bg-neutral-950/60"
                      : "border-rose-200 bg-white dark:border-rose-900/50 dark:bg-neutral-950"
                  }`}
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge color={d.docType === "quote" ? "purple" : "indigo"} size="xs">
                      {d.docType === "quote" ? "Quote" : "Sales Order"}
                    </Badge>
                    <Badge
                      color={
                        d.discrepancyType === "price_decrease"
                          ? "success"
                          : d.discrepancyType === "qty_overage"
                            ? "purple"
                            : "failure"
                      }
                      size="xs"
                    >
                      {formatDiscrepancyBadgeLabel(d)}
                    </Badge>
                    <span className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                      {d.rawSku || "—"}
                    </span>
                    <span className="max-w-[240px] truncate text-gray-600 dark:text-neutral-400">
                      {d.description}
                    </span>
                    <span className="font-mono text-gray-800 dark:text-neutral-200">
                      {formatDiscrepancyDetail(d)}
                    </span>
                  </div>
                  <div className="flex items-center gap-2">
                    {d.acknowledged ? (
                      <span className="text-[11px] text-emerald-700 dark:text-emerald-400">
                        Acknowledged{d.acknowledgedBy ? ` by ${d.acknowledgedBy}` : ""}
                        {d.acknowledgedNote ? ` — ${d.acknowledgedNote}` : ""}
                      </span>
                    ) : (
                      onAcknowledgeDiscrepancies && (
                        <Button
                          size="xs"
                          color="light"
                          disabled={busy}
                          onClick={() => {
                            setBusy(true);
                            void onAcknowledgeDiscrepancies(ticket.id, {
                              discrepancyId: d.id,
                              actorName: signedInUsername ?? (ackActor.trim() || undefined),
                              note: ackNote.trim() || undefined,
                            })
                              .then((updated) => setTicket(updated))
                              .catch((err) =>
                                setActionError(
                                  err instanceof Error ? err.message : "Failed to acknowledge"
                                )
                              )
                              .finally(() => setBusy(false));
                          }}
                        >
                          Acknowledge
                        </Button>
                      )
                    )}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Uploaded Documents Bar */}
        {ticket.documents.length > 0 &&
          (() => {
            const quoteCount = ticket.documents.filter(
              (d) => d.docType === "quote" && !d.isRevision
            ).length;
            const salesOrderCount = ticket.documents.filter(
              (d) => d.docType === "sales_order" && !d.isRevision
            ).length;
            return (
              <div className="mt-4 border-t border-gray-100 pt-3 dark:border-neutral-800">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400">
                    Supplier &amp; Order Documents ({ticket.documents.length})
                    {quoteCount > 1 && ` · ${quoteCount} Quotes`}
                    {salesOrderCount > 1 && ` · ${salesOrderCount} Sales Orders`}
                  </span>
                  {isStandard &&
                    onRescanDocuments &&
                    ticket.documents.some(
                      (d) =>
                        d.docType === "quote" || d.docType === "sales_order" || d.docType === "grv"
                    ) && (
                      <Button
                        size="xs"
                        color="light"
                        disabled={busy}
                        onClick={() => {
                          setBusy(true);
                          void onRescanDocuments(ticket.id)
                            .then((updated) => setTicket(updated))
                            .catch((err) =>
                              setActionError(
                                err instanceof Error ? err.message : "Failed to re-scan documents"
                              )
                            )
                            .finally(() => setBusy(false));
                        }}
                      >
                        {busy ? "Scanning..." : "Re-scan Docs"}
                      </Button>
                    )}
                </div>
                <div className="flex flex-wrap gap-2">
                  {ticket.documents.map((doc) => {
                    const badgeColor = doc.isRevision
                      ? "warning"
                      : doc.docType === "quote"
                        ? "purple"
                        : doc.docType === "sales_order"
                          ? "indigo"
                          : doc.docType === "grv"
                            ? "success"
                            : "info";
                    const badgeText = doc.isRevision
                      ? `${DOC_SHORT_LABELS[doc.docType]} v${doc.version} (Rev)`
                      : doc.docType === "quote" || doc.docType === "sales_order"
                        ? `${DOC_SHORT_LABELS[doc.docType]} #${doc.sequenceNumber ?? doc.version}`
                        : `${DOC_SHORT_LABELS[doc.docType]} v${doc.version}`;
                    const titleParts = [
                      doc.label ? `[${doc.label}]` : null,
                      doc.originalFilename,
                      doc.notes ? `— ${doc.notes}` : null,
                    ].filter(Boolean);
                    const safeDownloadHref = safeDocumentUrl(doc.downloadUrl);
                    if (!safeDownloadHref) {
                      return (
                        <span
                          key={doc.id}
                          title={titleParts.join(" ")}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-gray-50 px-2.5 py-1 text-xs font-medium text-gray-800 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200"
                        >
                          <Badge color={badgeColor} size="xs">
                            {badgeText}
                          </Badge>
                          {doc.label && (
                            <span className="rounded bg-gray-200/80 px-1.5 py-0.5 text-[10px] font-semibold text-gray-700 dark:bg-neutral-800 dark:text-neutral-300">
                              {doc.label}
                            </span>
                          )}
                          <span className="max-w-[180px] truncate">{doc.originalFilename}</span>
                        </span>
                      );
                    }
                    return (
                      <a
                        key={doc.id}
                        href={safeDownloadHref}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={titleParts.join(" ")}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-gray-200 bg-gray-50 px-2.5 py-1 text-xs font-medium text-gray-800 hover:bg-gray-100 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800"
                      >
                        <Badge color={badgeColor} size="xs">
                          {badgeText}
                        </Badge>
                        {doc.label && (
                          <span className="rounded bg-gray-200/80 px-1.5 py-0.5 text-[10px] font-semibold text-gray-700 dark:bg-neutral-800 dark:text-neutral-300">
                            {doc.label}
                          </span>
                        )}
                        <span className="max-w-[180px] truncate">{doc.originalFilename}</span>
                        <span>↗</span>
                      </a>
                    );
                  })}
                </div>
              </div>
            );
          })()}
      </div>

      {viewMode === "cards" ? (
        <OrderItemsCardGrid items={ticket.items ?? []} periodLabels={periodLabels} />
      ) : (
        <OrderItemsTable items={ticket.items ?? []} periodLabels={periodLabels} />
      )}

      {/* Unexpected / Extra Document Lines */}
      {isStandard && (ticket.unexpectedLines?.length ?? 0) > 0 && (
        <div className="rounded-xl border border-amber-200 bg-white p-4 shadow-sm dark:border-amber-900/60 dark:bg-neutral-950">
          <h2 className="mb-2 text-xs font-semibold uppercase text-amber-800 dark:text-amber-300">
            Unexpected / Extra Document Lines ({ticket.unexpectedLines?.length ?? 0})
          </h2>
          <div className="overflow-x-auto">
            <Table className="text-xs">
              <TableHead className="text-[11px]">
                <TableRow>
                  <TableHeadCell className="px-2 py-1.5">Doc</TableHeadCell>
                  <TableHeadCell className="px-2 py-1.5">SKU</TableHeadCell>
                  <TableHeadCell className="px-2 py-1.5">Description</TableHeadCell>
                  <TableHeadCell className="px-2 py-1.5 text-right">Qty</TableHeadCell>
                  <TableHeadCell className="px-2 py-1.5 text-right">Unit Price</TableHeadCell>
                  <TableHeadCell className="px-2 py-1.5 text-right">Line Total</TableHeadCell>
                </TableRow>
              </TableHead>
              <TableBody className="divide-y divide-gray-100 dark:divide-neutral-900">
                {(ticket.unexpectedLines ?? []).map((ul) => (
                  <TableRow key={ul.id}>
                    <TableCell className="px-2 py-1.5">
                      <Badge color={ul.docType === "quote" ? "purple" : "indigo"} size="xs">
                        {ul.docType === "quote" ? "Quote" : "Sales Order"}
                      </Badge>
                    </TableCell>
                    <TableCell className="whitespace-nowrap px-2 py-1.5 font-mono font-semibold">
                      {ul.rawSku}
                    </TableCell>
                    <TableCell className="px-2 py-1.5">{ul.description}</TableCell>
                    <TableCell className="whitespace-nowrap px-2 py-1.5 text-right font-mono">
                      {ul.qty}
                    </TableCell>
                    <TableCell className="whitespace-nowrap px-2 py-1.5 text-right font-mono">
                      {ul.unitPrice !== null ? ul.unitPrice.toFixed(2) : "—"}
                    </TableCell>
                    <TableCell className="whitespace-nowrap px-2 py-1.5 text-right font-mono">
                      {ul.lineTotal !== null ? ul.lineTotal.toFixed(2) : "—"}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </div>
      )}

      {/* Event Audit Log */}
      {ticket.events && ticket.events.length > 0 && (
        <div className="rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
          <h2 className="mb-2 text-xs font-semibold uppercase text-gray-500 dark:text-neutral-400">
            Ticket Activity Log
          </h2>
          <div className="space-y-1.5 text-xs">
            {ticket.events.map((ev) => (
              <div
                key={ev.id}
                className="flex flex-wrap items-center justify-between gap-2 border-b border-gray-100 pb-1 last:border-b-0 dark:border-neutral-900"
              >
                <span className="text-gray-800 dark:text-neutral-200">
                  {ev.summary}
                  {ev.actorName ? ` (by ${ev.actorName})` : ""}
                </span>
                <span className="text-[11px] text-gray-600 dark:text-neutral-400">
                  {ev.createdAt ? new Date(ev.createdAt).toLocaleString() : ""}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <UploadTicketDocModal
        open={uploadModalOpen}
        onClose={() => setUploadModalOpen(false)}
        ticket={ticket}
        initialDocType={uploadDocType}
        initialIsRevision={uploadIsRevision}
        onUpload={async (params) => {
          const updated = await onUploadDocument(ticket.id, params);
          setTicket(updated);
        }}
      />

      <CancelTicketModal
        open={cancelModalOpen}
        onClose={() => !busy && setCancelModalOpen(false)}
        onConfirm={(reason) => {
          setBusy(true);
          setActionError(null);
          void onCancelTicket(ticket.id, reason)
            .then(() => {
              setCancelModalOpen(false);
              return loadDetail(true);
            })
            .catch((err) => {
              setCancelModalOpen(false);
              setActionError(err instanceof Error ? err.message : "Failed to cancel ticket");
            })
            .finally(() => setBusy(false));
        }}
        ticketNumber={ticket.ticketNumber}
        supplierDisplay={ticket.supplierDisplay}
        busy={busy}
      />

      <DeleteTicketModal
        open={deleteModalOpen}
        onClose={() => !busy && setDeleteModalOpen(false)}
        onConfirm={() => {
          setBusy(true);
          setActionError(null);
          void onDeleteTicket(ticket.id)
            .then(() => navigate("/orders"))
            .catch((err) => {
              setDeleteModalOpen(false);
              setActionError(
                err instanceof Error ? err.message : "Failed to delete cancelled ticket"
              );
            })
            .finally(() => setBusy(false));
        }}
        ticketNumber={ticket.ticketNumber}
        supplierDisplay={ticket.supplierDisplay}
        busy={busy}
      />
    </div>
  );
}
