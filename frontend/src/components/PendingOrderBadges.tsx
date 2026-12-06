import { ItemPendingStatus } from "../types/orders";

interface PendingOrderBadgesProps {
  pending?: ItemPendingStatus;
  isOverRecommended?: boolean;
  confirmedBy?: string | null;
  isSpecialOrder?: boolean;
  qtyLoweredByQuote?: boolean;
  duplicateTickets?: Array<{ ticketNumber?: string; supplierDisplay?: string }>;
  compact?: boolean;
}

export function PendingOrderBadges({
  pending,
  isOverRecommended,
  confirmedBy,
  isSpecialOrder,
  qtyLoweredByQuote,
  duplicateTickets,
  compact = false,
}: PendingOrderBadgesProps) {
  const hasInCart = (pending?.inCartQty ?? 0) > 0;
  const hasOnOrder = (pending?.onOrderQty ?? 0) > 0;
  const hasDup = (duplicateTickets?.length ?? 0) > 0;

  if (
    !hasInCart &&
    !hasOnOrder &&
    !isOverRecommended &&
    !confirmedBy &&
    !isSpecialOrder &&
    !qtyLoweredByQuote &&
    !hasDup
  ) {
    return null;
  }

  const sizeCls = compact ? "px-1.5 py-0.5 text-[10px]" : "px-2 py-0.5 text-[11px]";
  const ticketTooltip = pending?.onOrderTickets
    .map((t) => `${t.ticketNumber} (${t.qty})`)
    .join(", ");

  return (
    <div className="flex flex-wrap items-center gap-1">
      {hasInCart && (
        <span
          className={`inline-flex items-center rounded-full bg-indigo-100 font-semibold text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300 ${sizeCls}`}
          title={`${pending!.inCartQty} unit(s) currently in shared cart`}
        >
          In Cart ({pending!.inCartQty})
        </span>
      )}
      {hasOnOrder && (
        <span
          className={`inline-flex items-center rounded-full bg-amber-100 font-semibold text-amber-900 dark:bg-amber-950/70 dark:text-amber-300 ${sizeCls}`}
          title={
            ticketTooltip
              ? `On active order ticket(s): ${ticketTooltip}`
              : `${pending!.onOrderQty} unit(s) on order`
          }
        >
          On Order ({pending!.onOrderQty})
        </span>
      )}
      {isOverRecommended && (
        <span
          className={`inline-flex items-center rounded-full bg-orange-100 font-semibold text-orange-800 dark:bg-orange-950/70 dark:text-orange-300 ${sizeCls}`}
          title="Ordered quantity exceeds calculated recommended quantity"
        >
          Over Rec
        </span>
      )}
      {confirmedBy && (
        <span
          className={`inline-flex items-center rounded-full bg-purple-100 font-semibold text-purple-800 dark:bg-purple-950/70 dark:text-purple-300 ${sizeCls}`}
          title={`Double-order confirmed by ${confirmedBy}`}
        >
          Confirmed: {confirmedBy}
        </span>
      )}
      {isSpecialOrder && (
        <span
          className={`inline-flex items-center rounded-full bg-teal-100 font-semibold text-teal-800 dark:bg-teal-950/70 dark:text-teal-300 ${sizeCls}`}
        >
          Special Order
        </span>
      )}
      {qtyLoweredByQuote && (
        <span
          className={`inline-flex items-center rounded-full bg-rose-100 font-semibold text-rose-800 dark:bg-rose-950/70 dark:text-rose-300 ${sizeCls}`}
          title="Quantity was lowered based on supplier quote"
        >
          Quote Lowered
        </span>
      )}
      {hasDup && (
        <span
          className={`inline-flex items-center rounded-full bg-red-100 font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300 ${sizeCls}`}
          title={`Duplicate SKU on: ${duplicateTickets!
            .map((d) => d.ticketNumber || d.supplierDisplay || "other ticket")
            .join(", ")}`}
        >
          Duplicate ({duplicateTickets!.length})
        </span>
      )}
    </div>
  );
}
