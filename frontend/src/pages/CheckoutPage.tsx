import { useMemo, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Card,
  Select,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
} from "flowbite-react";
import { Link } from "react-router-dom";
import { ClearCartModal } from "../components/ClearCartModal";
import { PendingOrderBadges } from "../components/PendingOrderBadges";
import { QtyStepper } from "../components/QtyStepper";
import { SupplierDeliveryPanel } from "../components/SupplierDeliveryPanel";
import { downloadBlobEndpoint } from "../hooks/useSharedCartAndOrders";
import { computeRecommendedQty } from "../lib/stockViewHelpers";
import {
  AddToCartItemInput,
  AddToOrderResponse,
  CartItem,
  CartResponse,
  ItemPendingStatus,
  OrdersDashboardResponse,
  OrderTicket,
  SupplierDeliveryMinimum,
} from "../types/orders";
import { StockItem } from "../types/stock";

interface CheckoutPageProps {
  cart: CartResponse;
  orders: OrdersDashboardResponse;
  stockItems: StockItem[];
  getPendingStatus: (itemNo: string, sku?: string) => ItemPendingStatus;
  onUpdateQty: (itemId: number, qty: number) => Promise<unknown>;
  onRemoveItem: (itemId: number) => Promise<unknown>;
  onClearCart: () => Promise<unknown>;
  onCheckoutSupplier: (supplierKey: string) => Promise<OrderTicket>;
  onAddToExistingOrder: (supplierKey: string, ticketId: number) => Promise<AddToOrderResponse>;
  onOpenImportDefaults?: () => void;
  deliveryMinimums?: Record<string, SupplierDeliveryMinimum>;
  onSaveDeliveryMinimum?: (
    supplierKey: string,
    freeDeliveryMin: number | null,
    supplierDisplay?: string
  ) => Promise<void>;
  onAddToCart?: (items: AddToCartItemInput[]) => void;
  coverMonths?: number;
  busy?: boolean;
  cartLoading?: boolean;
  cartError?: string | null;
  onRetryCart?: () => void;
}

export function CheckoutPage({
  cart,
  orders,
  stockItems,
  getPendingStatus,
  onUpdateQty,
  onRemoveItem,
  onClearCart,
  onCheckoutSupplier,
  onAddToExistingOrder,
  onOpenImportDefaults,
  deliveryMinimums = {},
  onSaveDeliveryMinimum,
  onAddToCart,
  coverMonths = 1,
  busy = false,
  cartLoading = false,
  cartError = null,
  onRetryCart,
}: CheckoutPageProps) {
  const [clearModalOpen, setClearModalOpen] = useState(false);
  const [checkingOutKey, setCheckingOutKey] = useState<string | null>(null);
  const [addingToOrderKey, setAddingToOrderKey] = useState<string | null>(null);
  const [mutatingItemIds, setMutatingItemIds] = useState<Set<number>>(() => new Set());
  const [clearingCart, setClearingCart] = useState(false);
  const [selectedTicketBySupplier, setSelectedTicketBySupplier] = useState<Record<string, number>>(
    {}
  );
  const [exportingAllZip, setExportingAllZip] = useState(false);
  const [exportingImportKey, setExportingImportKey] = useState<string | null>(null);
  const [recentTicket, setRecentTicket] = useState<OrderTicket | null>(null);
  const [recentAdd, setRecentAdd] = useState<AddToOrderResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showOmittedList, setShowOmittedList] = useState(false);

  const eligibleTicketsBySupplier = useMemo(() => {
    const map = new Map<string, OrderTicket[]>();
    for (const t of orders.activeByStage.pending_po) {
      if (t.ticketKind !== "standard" || t.documents.length > 0) continue;
      const list = map.get(t.supplierKey);
      if (list) {
        list.push(t);
      } else {
        map.set(t.supplierKey, [t]);
      }
    }
    return map;
  }, [orders.activeByStage.pending_po]);

  const discrepancies = useMemo(() => {
    const omitted: Array<{
      itemNo: string;
      description: string;
      supplier: string;
      recommendedQty: number;
      inCartQty: number;
      reason: "not_ordered" | "under_ordered";
    }> = [];

    for (const s of stockItems) {
      if (!s.needsOrder) continue;
      const rec = computeRecommendedQty(s.averageSales, s.inStock, coverMonths);
      if (rec <= 0) continue;
      const pending = getPendingStatus(s.itemNo, s.itemNo);
      const totalQueued = pending.inCartQty + pending.onOrderQty;
      if (totalQueued === 0) {
        omitted.push({
          itemNo: s.itemNo,
          description: s.description,
          supplier: s.supplier,
          recommendedQty: rec,
          inCartQty: 0,
          reason: "not_ordered",
        });
      } else if (totalQueued < rec) {
        omitted.push({
          itemNo: s.itemNo,
          description: s.description,
          supplier: s.supplier,
          recommendedQty: rec,
          inCartQty: totalQueued,
          reason: "under_ordered",
        });
      }
    }

    const overItems: CartItem[] = cart.items.filter(
      (it) => !it.isNewItem && it.orderedQty > it.calculatedRecommendedQty
    );

    return { omitted, overItems };
  }, [stockItems, cart.items, getPendingStatus, coverMonths]);

  const handleCheckout = async (supplierKey: string) => {
    setCheckingOutKey(supplierKey);
    setError(null);
    setRecentAdd(null);
    try {
      const ticket = await onCheckoutSupplier(supplierKey);
      setRecentTicket(ticket);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Checkout failed");
    } finally {
      setCheckingOutKey(null);
    }
  };

  const handleAddToExistingOrder = async (supplierKey: string, ticketId: number) => {
    setAddingToOrderKey(supplierKey);
    setError(null);
    setRecentTicket(null);
    try {
      const res = await onAddToExistingOrder(supplierKey, ticketId);
      setRecentAdd(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add items to existing order");
    } finally {
      setAddingToOrderKey(null);
    }
  };

  const handleExportAllZip = async () => {
    setExportingAllZip(true);
    setError(null);
    try {
      await downloadBlobEndpoint("/api/cart/export-all-po", "cart-all-po-csvs.zip");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export ZIP");
    } finally {
      setExportingAllZip(false);
    }
  };

  const handleDownloadStockImport = async (supplierKey?: string) => {
    const busyKey = supplierKey || "__all__";
    setExportingImportKey(busyKey);
    setError(null);
    try {
      const url = supplierKey
        ? `/api/cart/export-stock-import/${encodeURIComponent(supplierKey)}`
        : "/api/cart/export-stock-import";
      const fallback = supplierKey
        ? `StockImport-${supplierKey}-Cart.csv`
        : "StockImport-All-Cart.csv";
      await downloadBlobEndpoint(url, fallback);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to export Stock Import CSV");
    } finally {
      setExportingImportKey(null);
    }
  };

  const handleUpdateQty = async (itemId: number, nextQty: number) => {
    if (mutatingItemIds.size > 0) return;
    setMutatingItemIds((prev) => new Set(prev).add(itemId));
    setError(null);
    try {
      await onUpdateQty(itemId, nextQty);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update cart quantity");
    } finally {
      setMutatingItemIds((prev) => {
        const next = new Set(prev);
        next.delete(itemId);
        return next;
      });
    }
  };

  const handleRemoveItem = async (itemId: number) => {
    if (mutatingItemIds.size > 0) return;
    setMutatingItemIds((prev) => new Set(prev).add(itemId));
    setError(null);
    try {
      await onRemoveItem(itemId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove item from cart");
    } finally {
      setMutatingItemIds((prev) => {
        const next = new Set(prev);
        next.delete(itemId);
        return next;
      });
    }
  };

  const handleClearCart = async () => {
    if (clearingCart) return;
    setClearingCart(true);
    setError(null);
    try {
      await onClearCart();
      setClearModalOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to clear cart");
    } finally {
      setClearingCart(false);
    }
  };

  const totalNewSkus = cart.newItemCount ?? 0;
  const supplierLinkItems = cart.items.filter((it) => it.isSameBrandDuplicate);

  return (
    <div className="space-y-4">
      {cartError && (
        <Alert color="failure">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{cartError}</span>
            {onRetryCart && (
              <Button size="xs" color="light" onClick={onRetryCart} disabled={cartLoading}>
                {cartLoading ? "Retrying..." : "Retry"}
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

      {recentTicket && (
        <Alert color="success" onDismiss={() => setRecentTicket(null)}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              Created <strong>{recentTicket.ticketNumber}</strong> for{" "}
              <strong>{recentTicket.supplierDisplay}</strong> and started PO CSV download.{" "}
              {(recentTicket.newItemCount ?? 0) > 0 ? (
                <>
                  <strong>Import the Stock Import CSV into Fincon first</strong> (
                  {recentTicket.newItemCount} new SKU(s)), then import the PO CSV and upload the PO
                  PDF on the ticket.
                </>
              ) : (
                "Import the CSV into Fincon, then upload the PO PDF on the ticket."
              )}
            </span>
            <div className="flex flex-wrap items-center gap-2">
              {(recentTicket.newItemCount ?? 0) > 0 && (
                <Button
                  size="xs"
                  color="warning"
                  onClick={() =>
                    void downloadBlobEndpoint(
                      `/api/orders/${recentTicket.id}/export-stock-import`,
                      `StockImport-${recentTicket.supplierDisplay}-${recentTicket.ticketNumber}.csv`
                    ).catch((err) =>
                      setError(err instanceof Error ? err.message : "Stock Import download failed")
                    )
                  }
                >
                  Download Stock Import CSV
                </Button>
              )}
              <Link to={`/orders/${recentTicket.id}`} className="font-semibold underline">
                View Ticket &amp; Upload PO PDF →
              </Link>
            </div>
          </div>
        </Alert>
      )}

      {recentAdd && (
        <Alert color="success" onDismiss={() => setRecentAdd(null)}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              Added {recentAdd.addedLineCount} line(s) ({recentAdd.addedUnits} unit(s)
              {recentAdd.mergedLineCount > 0 ? `, ${recentAdd.mergedLineCount} merged` : ""}) to{" "}
              <strong>{recentAdd.ticket.ticketNumber}</strong> for{" "}
              <strong>{recentAdd.ticket.supplierDisplay}</strong> and re-downloaded the full PO CSV.
            </span>
            <div className="flex flex-wrap items-center gap-2">
              {(recentAdd.ticket.newItemCount ?? 0) > 0 && (
                <Button
                  size="xs"
                  color="warning"
                  onClick={() =>
                    void downloadBlobEndpoint(
                      `/api/orders/${recentAdd.ticket.id}/export-stock-import`,
                      `StockImport-${recentAdd.ticket.supplierDisplay}-${recentAdd.ticket.ticketNumber}.csv`
                    ).catch((err) =>
                      setError(err instanceof Error ? err.message : "Stock Import download failed")
                    )
                  }
                >
                  Download Stock Import CSV
                </Button>
              )}
              <Link to={`/orders/${recentAdd.ticket.id}`} className="font-semibold underline">
                View Ticket &amp; Upload PO PDF →
              </Link>
            </div>
          </div>
        </Alert>
      )}

      {totalNewSkus > 0 && (
        <Alert color="warning">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              <strong>{totalNewSkus} new SKU(s)</strong> in your cart are not yet in{" "}
              <code>STOCKLEVELINFO.TXT</code>. Download and import the{" "}
              <strong>Fincon Stock Import CSV</strong> first before importing any PO CSV.
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="xs"
                color="warning"
                disabled={exportingImportKey === "__all__"}
                onClick={() => void handleDownloadStockImport()}
              >
                {exportingImportKey === "__all__" ? "Exporting..." : "Download All Stock Import"}
              </Button>
              {onOpenImportDefaults && (
                <Button size="xs" color="light" onClick={onOpenImportDefaults}>
                  Import Defaults
                </Button>
              )}
            </div>
          </div>
        </Alert>
      )}

      {supplierLinkItems.length > 0 && (
        <Alert color="info">
          <div className="space-y-1.5 text-xs">
            <div>
              <strong>Link Supplier Item Number(s) in Fincon:</strong> {supplierLinkItems.length}{" "}
              same-brand duplicate item(s) will export using their existing Fincon{" "}
              <code>STOCKNO</code> in the PO CSV (not in the Stock Import CSV). Add each supplier
              SKU under <strong>Inventory → Stock Maintenance → Item Numbers</strong>:
            </div>
            <div className="flex flex-wrap gap-2 font-mono text-[11px]">
              {supplierLinkItems.map((it) => (
                <span
                  key={it.id}
                  className="rounded border border-blue-200 bg-white/70 px-2 py-0.5 dark:border-blue-800 dark:bg-neutral-900"
                >
                  {it.exportItemNo || it.sourceItemNo} ← {it.supplierDisplay} · {it.sku}
                </span>
              ))}
            </div>
          </div>
        </Alert>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-xs dark:border-neutral-800 dark:bg-neutral-950">
        <div>
          <h1 className="text-lg font-bold text-gray-900 dark:text-neutral-100">
            Shared Cart &amp; Supplier Checkout
          </h1>
          <p className="text-xs text-gray-500 dark:text-neutral-400">
            Synced live across all users. Checkout each supplier individually to create an Order
            Ticket and download its PO CSV.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="text-right text-xs mr-1">
            <div className="text-gray-500 dark:text-neutral-400">
              {cart.suppliers.length} supplier(s) · {cart.totalItems} line(s) · {cart.totalUnits}{" "}
              units
            </div>
            <div className="font-mono text-sm font-bold text-gray-900 dark:text-neutral-100">
              Total: {cart.totalCost.toFixed(2)}
            </div>
          </div>
          <Button
            size="xs"
            color="light"
            disabled={cart.totalItems === 0 || busy || exportingAllZip}
            onClick={() => void handleExportAllZip()}
            title="Download all supplier PO CSVs (and StockImport-NewItems.csv if needed) as a ZIP"
          >
            {exportingAllZip ? "Exporting..." : "Export All CSVs (ZIP)"}
          </Button>
          {onOpenImportDefaults && (
            <Button size="xs" color="light" onClick={onOpenImportDefaults}>
              Import Defaults
            </Button>
          )}
          <Button
            size="xs"
            color="failure"
            disabled={cart.totalItems === 0 || busy}
            onClick={() => setClearModalOpen(true)}
          >
            Clear Cart
          </Button>
        </div>
      </div>

      {/* Discrepancy Summary Panel */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-3 dark:border-amber-900/60 dark:bg-amber-950/20">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase text-amber-900 dark:text-amber-300">
              Omitted / Under-Ordered
            </span>
            <Badge color="warning" size="xs">
              {discrepancies.omitted.length}
            </Badge>
          </div>
          <p className="mt-1 text-xs text-amber-800 dark:text-amber-200/80">
            Items needing stock not yet queued or below recommended qty.
          </p>
          {discrepancies.omitted.length > 0 && (
            <Button
              type="button"
              size="xs"
              color="light"
              onClick={() => setShowOmittedList((v) => !v)}
              className="mt-2"
            >
              {showOmittedList ? "Hide items" : "Show items"}
            </Button>
          )}
        </div>

        <div className="rounded-xl border border-orange-200 bg-orange-50/60 p-3 dark:border-orange-900/60 dark:bg-orange-950/20">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase text-orange-900 dark:text-orange-300">
              Over-Recommended
            </span>
            <Badge color="warning" size="xs">
              {discrepancies.overItems.length}
            </Badge>
          </div>
          <p className="mt-1 text-xs text-orange-800 dark:text-orange-200/80">
            Cart lines exceeding calculated recommended qty.
          </p>
          {discrepancies.overItems.slice(0, 3).map((it) => (
            <div
              key={it.id}
              className="mt-1 truncate text-[11px] font-mono text-orange-900 dark:text-orange-200"
            >
              {it.sku}: {it.orderedQty} (Rec {it.calculatedRecommendedQty})
              {it.confirmedBy ? ` · ${it.confirmedBy}` : ""}
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-red-200 bg-red-50/60 p-3 dark:border-red-900/60 dark:bg-red-950/20">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase text-red-900 dark:text-red-300">
              On-Order Conflicts
            </span>
            <Badge color="failure" size="xs">
              {cart.onOrderConflicts.length}
            </Badge>
          </div>
          <p className="mt-1 text-xs text-red-800 dark:text-red-200/80">
            Cart items that are already on active Order Tickets.
          </p>
          {cart.onOrderConflicts.slice(0, 3).map((it) => (
            <div
              key={it.id}
              className="mt-1 truncate text-[11px] font-mono text-red-900 dark:text-red-200"
            >
              {it.sku}: {it.orderedQty} in cart + {it.onOrderQty} on order
            </div>
          ))}
        </div>
      </div>

      {showOmittedList && discrepancies.omitted.length > 0 && (
        <Card className="max-h-64 overflow-y-auto [&>div]:p-3">
          <div className="mb-2 text-xs font-semibold text-gray-700 dark:text-neutral-300">
            Omitted / Under-Ordered Stock Items ({discrepancies.omitted.length})
          </div>
          <Table className="text-xs">
            <TableHead className="text-[11px]">
              <TableRow>
                <TableHeadCell className="py-1 pl-0 pr-2">ItemNo</TableHeadCell>
                <TableHeadCell className="py-1 pl-0 pr-2">Description</TableHeadCell>
                <TableHeadCell className="py-1 pl-0 pr-2">Supplier</TableHeadCell>
                <TableHeadCell className="py-1 pl-0 pr-2 text-right">Rec</TableHeadCell>
                <TableHeadCell className="px-0 py-1 text-right">Queued</TableHeadCell>
              </TableRow>
            </TableHead>
            <TableBody className="divide-y divide-gray-100 dark:divide-neutral-800">
              {discrepancies.omitted.slice(0, 100).map((o) => (
                <TableRow key={o.itemNo}>
                  <TableCell className="py-1 pl-0 pr-2 font-mono">{o.itemNo}</TableCell>
                  <TableCell className="max-w-xs truncate py-1 pl-0 pr-2">
                    {o.description}
                  </TableCell>
                  <TableCell className="py-1 pl-0 pr-2">{o.supplier}</TableCell>
                  <TableCell className="py-1 pl-0 pr-2 text-right font-mono">
                    {o.recommendedQty}
                  </TableCell>
                  <TableCell className="px-0 py-1 text-right font-mono">{o.inCartQty}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </Card>
      )}

      {cart.suppliers.length === 0 ? (
        <Card className="text-center [&>div]:py-12">
          <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">
            The shared cart is empty.
          </p>
          <Link
            to="/"
            className="mt-2 inline-block text-sm font-semibold text-blue-600 hover:underline dark:text-blue-400"
          >
            ← Back to Reorder List
          </Link>
        </Card>
      ) : (
        <div className="grid grid-cols-1 gap-4">
          {cart.suppliers.map((group) => (
            <Card key={group.supplierKey} className="[&>div]:block [&>div]:p-0">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-gray-100 px-4 py-3 dark:border-neutral-800">
                <div>
                  <h2 className="text-base font-bold text-gray-900 dark:text-neutral-100">
                    {group.supplierDisplay}
                  </h2>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500 dark:text-neutral-400">
                    <span>{group.itemCount} line(s)</span>
                    <span>·</span>
                    <span>{group.totalUnits} unit(s)</span>
                    <span>·</span>
                    <span className="font-mono font-semibold text-gray-800 dark:text-neutral-200">
                      {group.totalCost.toFixed(2)}
                    </span>
                    {group.onOrderConflictCount > 0 && (
                      <Badge color="failure" size="xs">
                        {group.onOrderConflictCount} already on order
                      </Badge>
                    )}
                    {group.overRecommendedCount > 0 && (
                      <Badge color="warning" size="xs">
                        {group.overRecommendedCount} over rec
                      </Badge>
                    )}
                    {(group.newItemCount ?? 0) > 0 && (
                      <Badge color="warning" size="xs">
                        {group.newItemCount} new SKU(s)
                      </Badge>
                    )}
                    {(group.supplierLinkCount ?? 0) > 0 && (
                      <Badge color="info" size="xs">
                        {group.supplierLinkCount} link supplier SKU(s)
                      </Badge>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {(group.newItemCount ?? 0) > 0 && (
                    <Button
                      size="sm"
                      color="warning"
                      disabled={exportingImportKey === group.supplierKey || busy}
                      onClick={() => void handleDownloadStockImport(group.supplierKey)}
                    >
                      {exportingImportKey === group.supplierKey
                        ? "Exporting..."
                        : "Download Stock Import"}
                    </Button>
                  )}
                  {(() => {
                    const eligibleTickets = eligibleTicketsBySupplier.get(group.supplierKey) ?? [];
                    if (eligibleTickets.length === 0) return null;
                    const storedId = selectedTicketBySupplier[group.supplierKey];
                    const selectedId = eligibleTickets.some((t) => t.id === storedId)
                      ? storedId
                      : eligibleTickets[0].id;
                    const supplierBusy =
                      busy ||
                      checkingOutKey === group.supplierKey ||
                      addingToOrderKey === group.supplierKey;
                    return (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <Select
                          sizing="sm"
                          aria-label={`Existing pending PO ticket for ${group.supplierDisplay}`}
                          value={selectedId}
                          disabled={supplierBusy}
                          onChange={(e) =>
                            setSelectedTicketBySupplier((prev) => ({
                              ...prev,
                              [group.supplierKey]: Number(e.target.value),
                            }))
                          }
                        >
                          {eligibleTickets.map((t) => (
                            <option key={t.id} value={t.id}>
                              {t.ticketNumber} ({t.itemCount} line
                              {t.itemCount === 1 ? "" : "s"}, {t.totalUnits} u
                              {t.createdAt ? `, ${new Date(t.createdAt).toLocaleDateString()}` : ""}
                              )
                            </option>
                          ))}
                        </Select>
                        <Button
                          size="sm"
                          color="light"
                          disabled={supplierBusy}
                          onClick={() =>
                            void handleAddToExistingOrder(group.supplierKey, selectedId)
                          }
                        >
                          {addingToOrderKey === group.supplierKey
                            ? "Adding..."
                            : "Add to Existing Order"}
                        </Button>
                      </div>
                    );
                  })()}
                  <Button
                    size="sm"
                    color="blue"
                    disabled={
                      checkingOutKey === group.supplierKey ||
                      addingToOrderKey === group.supplierKey ||
                      busy
                    }
                    onClick={() => void handleCheckout(group.supplierKey)}
                  >
                    {checkingOutKey === group.supplierKey
                      ? "Checking out..."
                      : "Checkout & Download PO"}
                  </Button>
                </div>
              </div>

              <SupplierDeliveryPanel
                supplierKey={group.supplierKey}
                supplierDisplay={group.supplierDisplay}
                currentTotal={group.totalCost}
                freeDeliveryMin={deliveryMinimums[group.supplierKey]?.freeDeliveryMin}
                stockItems={stockItems}
                getPendingStatus={getPendingStatus}
                onSaveMinimum={onSaveDeliveryMinimum}
                onAddToCart={onAddToCart}
                coverMonths={coverMonths}
                busy={busy}
              />

              <div className="overflow-x-auto">
                <Table hoverable className="text-xs">
                  <TableHead className="text-[11px]">
                    <TableRow>
                      <TableHeadCell className="w-44 whitespace-nowrap px-4 py-2">
                        SKU
                      </TableHeadCell>
                      <TableHeadCell className="px-4 py-2">Description</TableHeadCell>
                      <TableHeadCell className="w-16 whitespace-nowrap px-4 py-2 text-right">
                        Rec
                      </TableHeadCell>
                      <TableHeadCell className="w-40 whitespace-nowrap px-4 py-2 text-right">
                        Qty
                      </TableHeadCell>
                      <TableHeadCell className="w-28 whitespace-nowrap px-4 py-2 text-right">
                        Unit Price
                      </TableHeadCell>
                      <TableHeadCell className="w-24 whitespace-nowrap px-4 py-2 text-right">
                        Subtotal
                      </TableHeadCell>
                      <TableHeadCell className="w-24 whitespace-nowrap px-4 py-2 text-right">
                        Action
                      </TableHeadCell>
                    </TableRow>
                  </TableHead>
                  <TableBody className="divide-y divide-gray-100 dark:divide-neutral-800">
                    {group.items.map((item) => (
                      <TableRow key={item.id}>
                        <TableCell className="whitespace-nowrap px-4 py-2 font-mono font-semibold text-gray-900 dark:text-neutral-100">
                          {item.sku}
                          {(item.needsStockImport || item.isNewItem) && (
                            <div className="mt-0.5 flex flex-wrap items-center gap-1">
                              <span className="inline-flex items-center rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                                New SKU · Stock Import
                              </span>
                              {item.skuTooLong && (
                                <span
                                  className="inline-flex items-center rounded-full bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300"
                                  title="SKU exceeds Fincon 25-character limit and will be truncated"
                                >
                                  &gt;25 chars
                                </span>
                              )}
                            </div>
                          )}
                          {item.isSameBrandDuplicate && (
                            <div className="mt-0.5">
                              <span className="inline-flex items-center rounded-full bg-blue-100 px-1.5 py-0.5 text-[10px] font-semibold text-blue-800 dark:bg-blue-950/70 dark:text-blue-300">
                                Same-brand · PO uses {item.exportItemNo}
                              </span>
                            </div>
                          )}
                          {item.isAlternative && (
                            <div className="text-[10px] font-normal text-teal-700 dark:text-teal-400">
                              Alt for {item.sourceItemNo}
                            </div>
                          )}
                        </TableCell>
                        <TableCell className="min-w-[220px] px-4 py-2 text-gray-800 dark:text-neutral-200">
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
                              pending={
                                item.onOrderQty > 0
                                  ? {
                                      inCartQty: 0,
                                      onOrderQty: item.onOrderQty,
                                      onOrderTickets: item.onOrderTickets,
                                      isPending: true,
                                    }
                                  : undefined
                              }
                              isOverRecommended={item.isOverRecommended}
                              confirmedBy={item.confirmedBy}
                              isSpecialOrder={item.isSpecialOrder}
                              duplicateTickets={item.duplicateRefs.filter(
                                (r) => r.source === "ticket"
                              )}
                              compact
                            />
                          </div>
                        </TableCell>
                        <TableCell className="whitespace-nowrap px-4 py-2 text-right font-mono text-gray-500">
                          {item.isNewItem ? "—" : item.calculatedRecommendedQty}
                        </TableCell>
                        <TableCell className="whitespace-nowrap px-4 py-2 text-right">
                          <div className="flex justify-end">
                            <QtyStepper
                              value={item.orderedQty}
                              min={1}
                              disabled={busy || mutatingItemIds.size > 0}
                              ariaLabel={`Cart quantity for ${item.sku}`}
                              onChange={(next) => void handleUpdateQty(item.id, next)}
                            />
                          </div>
                        </TableCell>
                        <TableCell className="whitespace-nowrap px-4 py-2 text-right font-mono">
                          {item.unitPrice.toFixed(2)}
                        </TableCell>
                        <TableCell className="whitespace-nowrap px-4 py-2 text-right font-mono font-semibold">
                          {(item.orderedQty * item.unitPrice).toFixed(2)}
                        </TableCell>
                        <TableCell className="whitespace-nowrap px-4 py-2 text-right">
                          <div className="flex justify-end">
                            <Button
                              size="xs"
                              color="light"
                              disabled={busy || mutatingItemIds.size > 0}
                              onClick={() => void handleRemoveItem(item.id)}
                            >
                              {mutatingItemIds.has(item.id) ? "Removing..." : "Remove"}
                            </Button>
                          </div>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </Card>
          ))}
        </div>
      )}

      <ClearCartModal
        open={clearModalOpen}
        onClose={() => !clearingCart && setClearModalOpen(false)}
        onConfirm={() => void handleClearCart()}
        totalItems={cart.totalItems}
        totalUnits={cart.totalUnits}
        busy={busy || clearingCart}
      />
    </div>
  );
}
