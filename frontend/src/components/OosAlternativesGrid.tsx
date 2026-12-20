import { Badge } from "flowbite-react";
import {
  computeItemOrderState,
  DeckSlide,
  formatNumber,
  getStockBadgeColor,
} from "../lib/stockViewHelpers";

interface OosAlternativesGridProps {
  altSlides: DeckSlide[];
  ourCost: number;
  altQtyOverrides: Record<string, number>;
  onSelectSlide: (deckIndex: number) => void;
  compact?: boolean;
}

/**
 * Replaces the main card image when an item is out of stock at its primary
 * supplier, displaying clickable summarized alternatives (cheapest first).
 */
export function OosAlternativesGrid({
  altSlides,
  ourCost,
  altQtyOverrides,
  onSelectSlide,
  compact = false,
}: OosAlternativesGridProps) {
  if (altSlides.length === 0) {
    if (compact) {
      return (
        <div className="border-b border-red-200 bg-red-50/70 px-3 py-2 text-xs font-semibold text-red-800 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300">
          Out of stock at main supplier — no alternatives available
        </div>
      );
    }
    return (
      <div className="flex h-40 shrink-0 flex-col items-center justify-center gap-1.5 border-b border-red-200/80 bg-red-50/50 px-3 text-center dark:border-red-900/50 dark:bg-red-950/20">
        <span className="inline-flex items-center rounded-full bg-red-100 px-2.5 py-0.5 text-[11px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
          Out of stock at supplier
        </span>
        <span className="text-xs text-red-700/80 dark:text-red-300/80">
          No alternatives available
        </span>
      </div>
    );
  }

  return (
    <div
      className={
        compact
          ? "border-b border-red-200/80 bg-red-50/40 p-2 dark:border-red-900/50 dark:bg-red-950/20"
          : "flex h-40 shrink-0 flex-col border-b border-red-200/80 bg-red-50/40 p-2.5 dark:border-red-900/50 dark:bg-red-950/20"
      }
    >
      <div className="mb-1.5 flex shrink-0 items-center justify-between gap-2">
        <span className="inline-flex items-center rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
          Out of stock at supplier
        </span>
        <span className="text-[11px] font-medium text-gray-600 dark:text-neutral-400">
          Tap to order ({altSlides.length})
        </span>
      </div>

      <div
        className={
          compact
            ? "grid max-h-40 grid-cols-2 gap-1.5 overflow-y-auto pr-0.5"
            : "grid min-h-0 flex-1 grid-cols-2 content-start gap-1.5 overflow-y-auto pr-0.5"
        }
      >
        {altSlides.map((slide) => {
          if (slide.kind === "original") return null;

          if (slide.kind === "variant") {
            const v = slide.item;
            const qty = v.recommendedQty;
            return (
              /* eslint-disable-next-line no-restricted-syntax -- Interactive multi-line tile card; Flowbite Button inner span breaks stacked badge/description grid */
              <button
                key={slide.key}
                type="button"
                onClick={() => onSelectSlide(slide.deckIndex)}
                className={`flex flex-col justify-between rounded-lg border p-2 text-left transition hover:border-blue-400 hover:bg-blue-50/60 dark:hover:border-blue-600 dark:hover:bg-blue-950/30 ${
                  qty > 0
                    ? "border-amber-400 bg-amber-50/70 dark:border-amber-600 dark:bg-amber-950/30"
                    : "border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-950"
                }`}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="truncate text-[10px] font-semibold text-blue-700 dark:text-blue-300">
                    Variant
                  </span>
                  <span className="font-mono text-[11px] font-semibold text-gray-900 dark:text-neutral-100">
                    {v.cost > 0 ? v.cost.toFixed(2) : "—"}
                  </span>
                </div>
                <div className="mt-0.5 line-clamp-2 text-[11px] leading-tight text-gray-700 dark:text-neutral-300">
                  {v.description}
                </div>
                <div className="mt-1.5 flex items-center justify-between gap-1">
                  <Badge
                    color={getStockBadgeColor(v.inStock)}
                    size="xs"
                    className="inline-flex px-1 py-0 text-[10px]"
                  >
                    {formatNumber(v.inStock)} stk
                  </Badge>
                  {qty > 0 && (
                    <span className="rounded bg-amber-100 px-1 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-900/70 dark:text-amber-200">
                      ×{qty}
                    </span>
                  )}
                </div>
              </button>
            );
          }

          const { parentItem, match } = slide;
          const parentState = computeItemOrderState(parentItem, altQtyOverrides);
          const qty = parentState.getEffectiveAltQty(match);
          const diff = match.price !== null && ourCost > 0 ? match.price - ourCost : null;

          return (
            /* eslint-disable-next-line no-restricted-syntax -- Interactive multi-line tile card; Flowbite Button inner span breaks stacked badge/description grid */
            <button
              key={slide.key}
              type="button"
              onClick={() => onSelectSlide(slide.deckIndex)}
              className={`flex flex-col justify-between rounded-lg border p-2 text-left transition hover:border-teal-400 hover:bg-teal-50/50 dark:hover:border-teal-600 dark:hover:bg-teal-950/30 ${
                qty > 0
                  ? "border-amber-400 bg-amber-50/70 dark:border-amber-600 dark:bg-amber-950/30"
                  : "border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-950"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="truncate text-[10px] font-semibold text-teal-700 dark:text-teal-300">
                  {match.supplierName}
                </span>
                <span className="font-mono text-[11px] font-semibold text-gray-900 dark:text-neutral-100">
                  {match.price !== null ? match.price.toFixed(2) : "—"}
                </span>
              </div>
              <div className="mt-0.5 line-clamp-2 text-[11px] leading-tight text-gray-700 dark:text-neutral-300">
                {match.description}
              </div>
              <div className="mt-1.5 flex items-center justify-between gap-1">
                {match.stockQty === null ? (
                  <Badge color="gray" size="xs" className="inline-flex px-1 py-0 text-[10px]">
                    N/A
                  </Badge>
                ) : (
                  <Badge
                    color={getStockBadgeColor(match.stockQty)}
                    size="xs"
                    className="inline-flex px-1 py-0 text-[10px]"
                  >
                    {match.stockQty} stk
                  </Badge>
                )}
                {qty > 0 ? (
                  <span className="rounded bg-amber-100 px-1 py-0.5 text-[10px] font-bold text-amber-800 dark:bg-amber-900/70 dark:text-amber-200">
                    ×{qty}
                  </span>
                ) : diff !== null && Math.abs(diff) >= 0.01 ? (
                  <span
                    className={`text-[10px] font-semibold ${
                      diff < 0
                        ? "text-emerald-700 dark:text-emerald-400"
                        : "text-amber-700 dark:text-amber-400"
                    }`}
                  >
                    {diff < 0 ? "" : "+"}
                    {diff.toFixed(0)}
                  </span>
                ) : null}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
