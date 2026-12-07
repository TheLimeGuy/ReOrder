import { useMemo, useState } from "react";
import { Alert, Badge, Button } from "flowbite-react";
import { Link } from "react-router-dom";
import { ClearCartModal } from "../components/ClearCartModal";
import { PendingOrderBadges } from "../components/PendingOrderBadges";
import { QtyStepper } from "../components/QtyStepper";
import {
  CartItem,
  CartResponse,
  ItemPendingStatus,
  OrderTicket,
} from "../types/orders";
import { StockItem } from "../types/stock";

interface CheckoutPageProps {
  cart: CartResponse;
  stockItems: StockItem[];
  getPendingStatus: (itemNo: string, sku?: string) => ItemPendingStatus;
  onUpdateQty: (itemId: number, qty: number) => Promise<unknown>;
  onRemoveItem: (itemId: number) => Promise<unknown>;
  onClearCart: () => Promise<unknown>;
  onCheckoutSupplier: (supplierKey: string) => Promise<OrderTicket>;
  busy?: boolean;
}

export function CheckoutPage({
  cart,
  stockItems,
  getPendingStatus,
  onUpdateQty,
  onRemoveItem,
  onClearCart,
  onCheckoutSupplier,
  busy = false,
}: CheckoutPageProps) {
  const [clearModalOpen, setClearModalOpen] = useState(false);
  const [checkingOutKey, setCheckingOutKey] = useState<string | null>(null);
  const [recentTicket, setRecentTicket] = useState<OrderTicket | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showOmittedList, setShowOmittedList] = useState(false);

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
      const rec = Math.max(0, Math.round(s.averageSales - s.inStock));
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
  }, [stockItems, cart.items, getPendingStatus]);

  const handleCheckout = async (supplierKey: string) => {
    setCheckingOutKey(supplierKey);
    setError(null);
    try {
      const ticket = await onCheckoutSupplier(supplierKey);
      setRecentTicket(ticket);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Checkout failed");
    } finally {
      setCheckingOutKey(null);
    }
  };

  return (
    <div className="space-y-4">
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
              <strong>{recentTicket.supplierDisplay}</strong> and started CSV download. Import the CSV into your inventory software, then upload the PO PDF on the ticket.
            </span>
            <Link
              to={`/orders/${recentTicket.id}`}
              className="font-semibold underline"
            >
              View Ticket &amp; Upload PO PDF →
            </Link>
          </div>
        </Alert>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-gray-200 bg-white p-4 shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
        <div>
          <h1 className="text-lg font-bold text-gray-900 dark:text-neutral-100">
            Shared Cart &amp; Supplier Checkout
          </h1>
          <p className="text-xs text-gray-500 dark:text-neutral-400">
            Synced live across all users. Checkout each supplier individually to create an Order Ticket and download its PO CSV.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <div className="text-right text-xs">
            <div className="text-gray-500 dark:text-neutral-400">
              {cart.suppliers.length} supplier(s) · {cart.totalItems} line(s) · {cart.totalUnits} units
            </div>
            <div className="font-mono text-sm font-bold text-gray-900 dark:text-neutral-100">
              Total: {cart.totalCost.toFixed(2)}
            </div>
          </div>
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
            <button
              type="button"
              onClick={() => setShowOmittedList((v) => !v)}
              className="mt-2 text-xs font-semibold text-amber-900 underline dark:text-amber-300"
            >
              {showOmittedList ? "Hide items" : "Show items"}
            </button>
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
            <div key={it.id} className="mt-1 truncate text-[11px] font-mono text-orange-900 dark:text-orange-200">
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
            <div key={it.id} className="mt-1 truncate text-[11px] font-mono text-red-900 dark:text-red-200">
              {it.sku}: {it.orderedQty} in cart + {it.onOrderQty} on order
            </div>
          ))}
        </div>
      </div>

      {showOmittedList && discrepancies.omitted.length > 0 && (
        <div className="max-h-64 overflow-y-auto rounded-xl border border-gray-200 bg-white p-3 dark:border-neutral-800 dark:bg-neutral-950">
          <div className="mb-2 text-xs font-semibold text-gray-700 dark:text-neutral-300">
            Omitted / Under-Ordered Stock Items ({discrepancies.omitted.length})
          </div>
          <table className="w-full text-left text-xs">
            <thead className="border-b text-[11px] uppercase text-gray-500 dark:border-neutral-800">
              <tr>
                <th className="py-1 pr-2">ItemNo</th>
                <th className="py-1 pr-2">Description</th>
                <th className="py-1 pr-2">Supplier</th>
                <th className="py-1 pr-2 text-right">Rec</th>
                <th className="py-1 text-right">Queued</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
              {discrepancies.omitted.slice(0, 100).map((o) => (
                <tr key={o.itemNo}>
                  <td className="py-1 pr-2 font-mono">{o.itemNo}</td>
                  <td className="max-w-xs truncate py-1 pr-2">{o.description}</td>
                  <td className="py-1 pr-2">{o.supplier}</td>
                  <td className="py-1 pr-2 text-right font-mono">{o.recommendedQty}</td>
                  <td className="py-1 text-right font-mono">{o.inCartQty}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {cart.suppliers.length === 0 ? (
        <div className="rounded-xl border border-gray-200 bg-white py-12 text-center shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
          <p className="text-sm font-medium text-gray-600 dark:text-neutral-400">
            The shared cart is empty.
          </p>
          <Link
            to="/"
            className="mt-2 inline-block text-sm font-semibold text-blue-600 hover:underline dark:text-blue-400"
          >
            ← Back to Reorder List
          </Link>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4">
          {cart.suppliers.map((group) => (
            <div
              key={group.supplierKey}
              className="rounded-xl border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-neutral-950"
            >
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
                  </div>
                </div>

                <Button
                  size="sm"
                  color="blue"
                  disabled={checkingOutKey === group.supplierKey || busy}
                  onClick={() => void handleCheckout(group.supplierKey)}
                >
                  {checkingOutKey === group.supplierKey
                    ? "Checking out..."
                    : "Checkout & Download PO"}
                </Button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-gray-50 text-[11px] uppercase text-gray-600 dark:bg-neutral-900 dark:text-neutral-400">
                    <tr>
                      <th className="px-4 py-2">SKU</th>
                      <th className="px-4 py-2">Description</th>
                      <th className="px-4 py-2 text-right">Rec</th>
                      <th className="px-4 py-2 text-right">Qty</th>
                      <th className="px-4 py-2 text-right">Unit Price</th>
                      <th className="px-4 py-2 text-right">Subtotal</th>
                      <th className="px-4 py-2 text-right">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
                    {group.items.map((item) => (
                      <tr key={item.id} className="hover:bg-gray-50/70 dark:hover:bg-neutral-900/40">
                        <td className="whitespace-nowrap px-4 py-2 font-mono font-semibold text-gray-900 dark:text-neutral-100">
                          {item.sku}
                          {item.isNewItem && (
                            <div className="mt-0.5">
                              <span className="inline-flex items-center rounded-full bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300">
                                New item
                              </span>
                            </div>
                          )}
                          {item.isAlternative && (
                            <div className="text-[10px] font-normal text-teal-700 dark:text-teal-400">
                              Alt for {item.sourceItemNo}
                            </div>
                          )}
                        </td>
                        <td className="min-w-[220px] px-4 py-2 text-gray-800 dark:text-neutral-200">
                          <div>{item.description}</div>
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
                        </td>
                        <td className="whitespace-nowrap px-4 py-2 text-right font-mono text-gray-500">
                          {item.isNewItem ? "—" : item.calculatedRecommendedQty}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2 text-right">
                          <div className="inline-flex justify-end">
                            <QtyStepper
                              value={item.orderedQty}
                              min={1}
                              ariaLabel={`Cart quantity for ${item.sku}`}
                              onChange={(next) => void onUpdateQty(item.id, next)}
                            />
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-2 text-right font-mono">
                          {item.unitPrice.toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2 text-right font-mono font-semibold">
                          {(item.orderedQty * item.unitPrice).toFixed(2)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2 text-right">
                          <Button
                            size="xs"
                            color="light"
                            onClick={() => void onRemoveItem(item.id)}
                          >
                            Remove
                          </Button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          ))}
        </div>
      )}

      <ClearCartModal
        open={clearModalOpen}
        onClose={() => setClearModalOpen(false)}
        onConfirm={() => {
          void onClearCart().then(() => setClearModalOpen(false));
        }}
        totalItems={cart.totalItems}
        totalUnits={cart.totalUnits}
        busy={busy}
      />
    </div>
  );
}
