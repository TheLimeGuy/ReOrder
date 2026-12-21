import { useEffect, useMemo, useRef, useState } from "react";
import {
  Accordion,
  AccordionContent,
  AccordionPanel,
  AccordionTitle,
  Badge,
  Button,
  Card,
} from "flowbite-react";
import { useHorizontalSwipe } from "../hooks/useHorizontalSwipe";
import { safeHttpUrl } from "../lib/safeHttpUrl";
import {
  buildCardDeck,
  buildCartItemFromAltMatch,
  buildCartItemFromStockRow,
  buildCartItemsFromDeck,
  computeItemOrderState,
  formatNumber,
  getAltOverrideKey,
  getDaysSinceDate,
  getStockBadgeColor,
  STALE_SOLD_DAYS,
  StockRowItem,
  CatalogTableEntry,
} from "../lib/stockViewHelpers";
import { AddToCartItemInput, ItemPendingStatus } from "../types/orders";
import { LightboxItem } from "./ImageLightbox";
import { OosAlternativesGrid } from "./OosAlternativesGrid";
import { PendingOrderBadges } from "./PendingOrderBadges";
import { ProductImage } from "./ProductImage";
import { QtyDeltaBadge } from "./QtyDeltaBadge";
import { QtyStepper } from "./QtyStepper";
import { SalesComparisonChart } from "./SalesComparisonChart";
import { SupplierAutocompleteInput } from "./SupplierAutocompleteInput";

interface StockDeckCardProps {
  entry: CatalogTableEntry;
  hasSupplierFeeds: boolean;
  altQtyOverrides: Record<string, number>;
  periodLabels?: string[];
  supplierOptions: string[];
  onRecommendedQtyChange: (itemNo: string, qty: number, calculatedQty?: number) => void;
  onAltRecommendedQtyChange: (altKey: string, qty: number, autoAltQty?: number) => void;
  onSupplierChange?: (itemNo: string, supplier: string | null) => void;
  onSplitItem: (itemNo: string, groupMemberNos: string[]) => void;
  onOpenLightbox: (item: LightboxItem) => void;
  getPendingStatus?: (itemNo: string, sku?: string) => ItemPendingStatus;
  onAddToCart?: (items: AddToCartItemInput[]) => void;
  cartBusy?: boolean;
  splitBusy?: boolean;
  compactForFeed?: boolean;
}

export function StockDeckCard({
  entry,
  hasSupplierFeeds,
  altQtyOverrides,
  periodLabels,
  supplierOptions,
  onRecommendedQtyChange,
  onAltRecommendedQtyChange,
  onSupplierChange,
  onSplitItem,
  onOpenLightbox,
  getPendingStatus,
  onAddToCart,
  cartBusy = false,
  splitBusy = false,
  compactForFeed = false,
}: StockDeckCardProps) {
  const deck = useMemo(() => buildCardDeck(entry, altQtyOverrides), [entry, altQtyOverrides]);
  const { slides } = deck;
  const totalSlides = slides.length;

  const [activeIndex, setActiveIndex] = useState(0);
  const [hasHeroImage, setHasHeroImage] = useState(false);
  const [slideDirection, setSlideDirection] = useState<"next" | "prev" | null>(null);
  const [slideAnimNonce, setSlideAnimNonce] = useState(0);
  const [lockedHeightState, setLockedHeightState] = useState<{
    entryKey: string;
    height: number;
  } | null>(null);
  const [prevTotalSlides, setPrevTotalSlides] = useState(totalSlides);
  const slideContentRef = useRef<HTMLDivElement>(null);

  const entryKey = entry.kind === "group" ? entry.groupId : entry.item.itemNo;
  const lockedMinHeight =
    lockedHeightState?.entryKey === entryKey ? lockedHeightState.height : null;

  if (totalSlides !== prevTotalSlides) {
    setPrevTotalSlides(totalSlides);
    if (activeIndex >= totalSlides) {
      setActiveIndex(0);
    }
  }

  const safeIndex = activeIndex < totalSlides ? activeIndex : 0;

  const activeSlide = slides[safeIndex];
  const hasDeck = totalSlides > 1;
  const hasHeroBand = !compactForFeed || hasHeroImage;

  useEffect(() => {
    if (!hasDeck) return;
    const el = slideContentRef.current;
    if (!el) return;

    const measure = () => {
      const hasOpenAccordion = Boolean(
        el.querySelector('[data-testid="flowbite-accordion-content"]:not([hidden])')
      );
      if (hasOpenAccordion) return;
      const h = Math.ceil(el.getBoundingClientRect().height);
      if (h > 0) {
        setLockedHeightState((prev) =>
          prev === null || prev.entryKey !== entryKey || h > prev.height
            ? { entryKey, height: h }
            : prev
        );
      }
    };

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [hasDeck, entryKey, activeSlide.key, slideAnimNonce]);

  const goNext = () => {
    if (!hasDeck) return;
    setSlideDirection("next");
    setSlideAnimNonce((n) => n + 1);
    setActiveIndex((prev) => (prev + 1) % totalSlides);
  };

  const goPrev = () => {
    if (!hasDeck) return;
    setSlideDirection("prev");
    setSlideAnimNonce((n) => n + 1);
    setActiveIndex((prev) => (prev - 1 + totalSlides) % totalSlides);
  };

  const selectSlide = (idx: number) => {
    const clamped = Math.max(0, Math.min(totalSlides - 1, idx));
    if (clamped !== safeIndex) {
      setSlideDirection(clamped > safeIndex ? "next" : "prev");
      setSlideAnimNonce((n) => n + 1);
    }
    setActiveIndex(clamped);
  };

  const {
    handlers: swipeHandlers,
    dragOffset,
    isDragging,
  } = useHorizontalSwipe({
    enabled: hasDeck,
    onSwipeLeft: goNext,
    onSwipeRight: goPrev,
    minHorizontalRatio: compactForFeed ? 1.05 : 0.75,
  });

  const allGroupMemberNos = entry.kind === "group" ? entry.members.map((m) => m.itemNo) : [];

  const cardSurfaceClass = deck.hasAnyOrderedAlt
    ? "border-amber-500 ring-2 ring-inset ring-amber-500 bg-amber-50/20 dark:bg-amber-950/15"
    : deck.isGrouped
      ? "border-blue-300 bg-white dark:border-blue-800/80 dark:bg-neutral-950"
      : "border-gray-200 bg-white dark:border-neutral-800 dark:bg-neutral-950";

  const ordBadgeColor =
    deck.actualOrderedTotal === deck.recommendedTotal
      ? "text-gray-800 dark:text-neutral-200"
      : deck.actualOrderedTotal > deck.recommendedTotal
        ? "text-emerald-700 dark:text-emerald-400"
        : "text-amber-700 dark:text-amber-400";

  const renderSalesGraph = () => (
    <div
      className={`flex items-center justify-between gap-2 rounded-lg border border-gray-100 bg-gray-50/70 px-2.5 dark:border-neutral-800/80 dark:bg-black/60 ${
        compactForFeed ? "py-1" : "py-1.5"
      }`}
    >
      <span className="shrink-0 text-[11px] font-medium text-gray-500 dark:text-neutral-400">
        {deck.isGrouped ? "Group Sales" : "Sales"}
      </span>
      <SalesComparisonChart
        monthlySales={deck.salesSeries.monthlySales}
        averageSales={deck.salesSeries.averageSales}
        outlierIndices={deck.salesSeries.outlierIndices}
        periodLabels={periodLabels}
        tooltipTitle={
          deck.isGrouped ? "Group Monthly Sales vs. Group Avg" : "Monthly Sales vs. Avg"
        }
      />
    </div>
  );

  const renderCatalogSlide = (item: StockRowItem, isOriginalSlide: boolean) => {
    const orderState = computeItemOrderState(item, altQtyOverrides);
    const calcQty = item.calculatedRecommendedQty ?? item.recommendedQty;
    const showOosGrid = isOriginalSlide && orderState.isOutOfStockAtSupplier;
    const priceIncTag = orderState.tags.find((t) => t.key === "sup-price-increase");
    const showNoMatchPill = hasSupplierFeeds && (item.supplierMatches?.length ?? 0) === 0;
    const daysSinceSold = getDaysSinceDate(item.lastSold);
    const isStaleSold = daysSinceSold !== null && daysSinceSold > STALE_SOLD_DAYS;
    const pending = getPendingStatus?.(item.itemNo, item.itemNo);
    const canAddSlide = !orderState.isOutOfStockAtSupplier && item.recommendedQty > 0;
    const safeSlideImageUrl = safeHttpUrl(item.imageUrl);

    return (
      <>
        {showOosGrid ? (
          <OosAlternativesGrid
            altSlides={slides.slice(1)}
            ourCost={item.cost}
            altQtyOverrides={altQtyOverrides}
            onSelectSlide={selectSlide}
            compact={compactForFeed}
          />
        ) : (
          <ProductImage
            src={safeSlideImageUrl}
            alt={item.description}
            compact={compactForFeed}
            showPlaceholder={!compactForFeed}
            onAvailabilityChange={setHasHeroImage}
            onOpenLightbox={
              safeSlideImageUrl
                ? () =>
                    onOpenLightbox({
                      src: safeSlideImageUrl,
                      sku: item.itemNo,
                      description: item.description,
                    })
                : undefined
            }
            overlays={
              <>
                <div className="pointer-events-none absolute left-2 top-2 flex items-center gap-1">
                  <Badge color="gray" size="xs" className="shadow-sm">
                    {item.cat}
                  </Badge>
                  {hasDeck && (
                    <Badge
                      color={isOriginalSlide ? "info" : "purple"}
                      size="xs"
                      className="shadow-sm"
                    >
                      {isOriginalSlide ? "Original" : "Variant"}
                    </Badge>
                  )}
                </div>
                <div className="pointer-events-none absolute right-2 top-2">
                  <Badge color={getStockBadgeColor(item.inStock)} size="xs" className="shadow-sm">
                    Stock: {formatNumber(item.inStock)}
                  </Badge>
                </div>
              </>
            }
          />
        )}

        <div className={`flex flex-1 flex-col ${compactForFeed ? "gap-1.5 p-2.5" : "gap-2.5 p-3"}`}>
          <div>
            {!hasHeroBand || showOosGrid ? (
              <div
                className={`flex items-center justify-between gap-1.5 ${
                  compactForFeed ? "flex-wrap" : "min-h-[1.375rem] flex-nowrap"
                }`}
              >
                <div
                  className={`flex items-center gap-1 ${
                    compactForFeed ? "flex-wrap" : "min-w-0 flex-nowrap"
                  }`}
                >
                  <span className="min-w-0 truncate font-mono text-xs font-semibold text-gray-900 dark:text-neutral-100">
                    {item.itemNo}
                  </span>
                  {hasDeck && (
                    <Badge color={isOriginalSlide ? "info" : "purple"} size="xs">
                      {isOriginalSlide ? "Original" : "Variant"}
                    </Badge>
                  )}
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  <Badge color="gray" size="xs">
                    {item.cat}
                  </Badge>
                  <Badge color={getStockBadgeColor(item.inStock)} size="xs">
                    Stock: {formatNumber(item.inStock)}
                  </Badge>
                </div>
              </div>
            ) : (
              <div
                className={`flex items-center truncate font-mono text-xs font-semibold text-gray-500 dark:text-neutral-400 ${
                  !compactForFeed ? "min-h-[1.375rem]" : ""
                }`}
              >
                {item.itemNo}
              </div>
            )}
            <div
              title={item.description}
              className={`text-sm font-medium leading-snug text-gray-900 dark:text-neutral-100 ${
                compactForFeed ? "line-clamp-2" : "mt-0.5 line-clamp-2 min-h-[2.5rem]"
              }`}
            >
              {item.description}
            </div>
          </div>

          {(!compactForFeed ||
            showNoMatchPill ||
            priceIncTag ||
            isStaleSold ||
            pending?.isPending ||
            (!isOriginalSlide && orderState.isOutOfStockAtSupplier)) && (
            <div
              className={`flex flex-wrap items-center gap-1.5 ${
                !compactForFeed ? "min-h-[1.375rem]" : ""
              }`}
            >
              <PendingOrderBadges pending={pending} compact />
              {!isOriginalSlide && orderState.isOutOfStockAtSupplier && (
                <span className="inline-flex items-center rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                  Out of stock at supplier
                </span>
              )}
              {showNoMatchPill && (
                <span
                  className="inline-flex items-center rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600 dark:bg-neutral-900 dark:text-neutral-400"
                  title="We could not find this item in any of the supplier files."
                >
                  No supplier match
                </span>
              )}
              {priceIncTag && (
                <span
                  className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold ${priceIncTag.className}`}
                  title={priceIncTag.title}
                >
                  {priceIncTag.label}
                </span>
              )}
              {isStaleSold && (
                <span
                  className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
                  title={`Not sold for ${daysSinceSold} days (over ${STALE_SOLD_DAYS} days)`}
                >
                  Sold {item.lastSold}
                </span>
              )}
            </div>
          )}

          <div
            className={`grid grid-cols-3 gap-2 rounded-lg border border-gray-100 bg-gray-50/70 px-2.5 dark:border-neutral-800/80 dark:bg-black/60 text-xs ${
              compactForFeed ? "py-1" : "py-1.5"
            }`}
          >
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">Cost</div>
              <div className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                {item.cost.toFixed(2)}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">
                Margin
              </div>
              <div
                className={`font-mono font-semibold ${
                  item.margin < 0
                    ? "text-red-600 dark:text-red-400"
                    : "text-gray-900 dark:text-neutral-100"
                }`}
              >
                {item.margin.toFixed(2)}%
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">
                {deck.isGrouped ? "Group Avg" : "Avg/Mo"}
              </div>
              <div className="font-semibold text-gray-900 dark:text-neutral-100">
                {formatNumber(deck.groupTotalAvg)}
                {deck.isGrouped && (
                  <span className="ml-1 text-[10px] font-normal text-gray-500 dark:text-neutral-400">
                    (Stk {formatNumber(deck.groupTotalStock)})
                  </span>
                )}
              </div>
            </div>
          </div>

          {renderSalesGraph()}

          <div className="rounded-lg border border-gray-100 dark:border-neutral-800">
            <Accordion flush collapseAll>
              <AccordionPanel>
                <AccordionTitle>
                  <span className="truncate">Supplier: {item.supplier || "—"}</span>
                </AccordionTitle>
                <AccordionContent className="space-y-2">
                  <SupplierAutocompleteInput
                    itemNo={item.itemNo}
                    value={item.supplier}
                    originalSupplier={item.originalSupplier}
                    options={supplierOptions}
                    onChange={onSupplierChange}
                    fullWidth
                  />

                  <div className="flex items-center justify-between gap-2 text-[11px] text-gray-600 dark:text-neutral-400">
                    <span>
                      Purch:{" "}
                      <span className="font-medium text-gray-800 dark:text-neutral-200">
                        {item.lastPurchased || "—"}
                      </span>
                    </span>
                    <span>
                      Sold:{" "}
                      <span className="font-medium text-gray-800 dark:text-neutral-200">
                        {item.lastSold || "—"}
                      </span>
                    </span>
                  </div>

                  {priceIncTag && (
                    <div className="rounded border border-orange-200 bg-orange-50/60 p-1.5 text-[11px] dark:border-orange-900/60 dark:bg-orange-950/20">
                      {priceIncTag.matches.map((m, i) => (
                        <div
                          key={`${m.supplierName}-${m.sku}-${i}`}
                          className="flex items-center justify-between gap-2 py-0.5"
                        >
                          <span className="truncate font-medium text-orange-900 dark:text-orange-200">
                            {m.supplierName} ({m.sku})
                          </span>
                          <span className="font-mono font-semibold text-orange-800 dark:text-orange-300">
                            {m.price !== null ? m.price.toFixed(2) : "—"}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  {entry.kind === "group" && (
                    <Button
                      size="xs"
                      color="light"
                      className="w-full text-[11px]"
                      disabled={splitBusy}
                      onClick={() =>
                        onSplitItem(
                          item.itemNo,
                          allGroupMemberNos.filter((m) => m !== item.itemNo)
                        )
                      }
                      title="Split this item out if it is a different product, not a variant of this group"
                    >
                      {splitBusy ? "Splitting..." : "Not the same (split from group)"}
                    </Button>
                  )}
                </AccordionContent>
              </AccordionPanel>
            </Accordion>
          </div>

          <div
            className={`mt-auto flex flex-col gap-1.5 border-t border-gray-100 dark:border-neutral-800 ${
              compactForFeed ? "pt-1.5" : "pt-2.5"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-gray-700 dark:text-neutral-300">
                Order Qty
              </span>
              {orderState.isOutOfStockAtSupplier ? (
                <div className="flex flex-col items-end">
                  <span className="inline-flex items-center rounded bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-700 dark:bg-red-950/60 dark:text-red-300">
                    No stock
                  </span>
                  {orderState.orderedAlternatives.map(({ match, qty }) => (
                    <div
                      key={getAltOverrideKey(item.itemNo, match)}
                      className="mt-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-400"
                    >
                      Alt: {match.sku} ({qty})
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex flex-col items-end">
                  <QtyStepper
                    value={item.recommendedQty}
                    showClear
                    ariaLabel={`Recommended quantity for ${item.itemNo}`}
                    onChange={(nextQty) => onRecommendedQtyChange(item.itemNo, nextQty, calcQty)}
                  />
                  <QtyDeltaBadge current={item.recommendedQty} calculated={calcQty} />
                  {orderState.orderedAlternatives.map(({ match, qty }) => (
                    <div
                      key={getAltOverrideKey(item.itemNo, match)}
                      className="mt-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-400"
                    >
                      Alt: {match.sku} ({qty})
                    </div>
                  ))}
                </div>
              )}
            </div>
            {onAddToCart && (
              <div className="flex items-center gap-1.5">
                <Button
                  size="xs"
                  color="blue"
                  className="flex-1"
                  disabled={!canAddSlide || cartBusy}
                  title={
                    canAddSlide
                      ? `Add ${item.recommendedQty} unit(s) to cart`
                      : "Set quantity above 0 to add to cart"
                  }
                  onClick={() => onAddToCart([buildCartItemFromStockRow(item)])}
                >
                  {cartBusy ? "Adding..." : "Add to Cart"}
                </Button>
                {hasDeck && (
                  <Button
                    size="xs"
                    color="light"
                    disabled={deck.actualOrderedTotal === 0 || cartBusy}
                    onClick={() => {
                      const groupItems = buildCartItemsFromDeck(deck, altQtyOverrides);
                      if (groupItems.length > 0) onAddToCart(groupItems);
                    }}
                    title={`Add all slides in this group (${deck.actualOrderedTotal} units) to Cart`}
                  >
                    Add Group
                  </Button>
                )}
              </div>
            )}
          </div>
        </div>
      </>
    );
  };

  const renderSupplierAltSlide = (
    parentItem: StockRowItem,
    match: Extract<typeof activeSlide, { kind: "supplier-alt" }>["match"]
  ) => {
    const parentState = computeItemOrderState(parentItem, altQtyOverrides);
    const altKey = getAltOverrideKey(parentItem.itemNo, match);
    const autoAltQty = parentState.getAutoAltQty(match);
    const altQty = parentState.getEffectiveAltQty(match);
    const isAltInStock = match.stockQty !== null && match.stockQty > 0;
    const canOrderAlt = isAltInStock;
    const altPending = getPendingStatus?.(parentItem.itemNo, match.sku);
    const safeMatchImageUrl = safeHttpUrl(match.imageUrl);
    const safeMatchUrl = safeHttpUrl(match.url);
    const diff = match.price !== null && parentItem.cost > 0 ? match.price - parentItem.cost : null;

    return (
      <>
        <ProductImage
          src={safeMatchImageUrl}
          alt={match.description}
          compact={compactForFeed}
          showPlaceholder={!compactForFeed}
          onAvailabilityChange={setHasHeroImage}
          onOpenLightbox={
            safeMatchImageUrl
              ? () =>
                  onOpenLightbox({
                    src: safeMatchImageUrl,
                    sku: match.sku,
                    description: match.description,
                    url: safeMatchUrl,
                  })
              : undefined
          }
          overlays={
            <>
              <div className="pointer-events-none absolute left-2 top-2 flex items-center gap-1">
                <Badge color="teal" size="xs" className="shadow-sm">
                  Supplier Alt
                </Badge>
                <Badge color="gray" size="xs" className="shadow-sm">
                  {match.supplierName}
                </Badge>
              </div>
              <div className="pointer-events-none absolute right-2 top-2">
                {match.stockQty === null ? (
                  <Badge color="gray" size="xs" className="shadow-sm">
                    N/A
                  </Badge>
                ) : (
                  <Badge color={getStockBadgeColor(match.stockQty)} size="xs" className="shadow-sm">
                    Sup Stk: {match.stockQty}
                  </Badge>
                )}
              </div>
            </>
          }
        />

        <div className={`flex flex-1 flex-col ${compactForFeed ? "gap-1.5 p-2.5" : "gap-2.5 p-3"}`}>
          {!hasHeroBand && (
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex flex-wrap items-center gap-1">
                <Badge color="teal" size="xs">
                  Supplier Alt
                </Badge>
                <span className="text-xs font-semibold text-gray-900 dark:text-neutral-100">
                  {match.supplierName}
                </span>
                {match.isPrimarySupplier && (
                  <span className="text-[10px] font-semibold text-blue-600 dark:text-blue-400">
                    (Primary)
                  </span>
                )}
              </div>
              {match.stockQty === null ? (
                <Badge color="gray" size="xs">
                  N/A
                </Badge>
              ) : (
                <Badge color={getStockBadgeColor(match.stockQty)} size="xs">
                  Sup Stk: {match.stockQty}
                </Badge>
              )}
            </div>
          )}

          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold text-gray-600 dark:text-neutral-400">
                {match.sku}
              </span>
              <Badge
                color={
                  match.matchType === "exact"
                    ? "info"
                    : match.matchType === "fuzzy"
                      ? "purple"
                      : "teal"
                }
                size="xs"
              >
                {match.matchType === "exact"
                  ? "Exact"
                  : match.matchType === "fuzzy"
                    ? `Fuzzy ${match.matchScore}%`
                    : "Alternative"}
              </Badge>
            </div>
            <div
              title={match.description}
              className={`mt-0.5 text-sm font-medium leading-snug text-gray-900 dark:text-neutral-100 ${
                compactForFeed ? "line-clamp-2" : "line-clamp-2 min-h-[2.5rem]"
              }`}
            >
              {safeMatchUrl ? (
                <a
                  href={safeMatchUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-blue-600 hover:underline dark:text-blue-400"
                >
                  {match.description} ↗
                </a>
              ) : (
                match.description
              )}
            </div>
            {(match.stockBreakdown || match.eta) && (
              <div
                className={`mt-0.5 flex flex-wrap items-center gap-2 text-[11px] text-gray-500 dark:text-neutral-400 ${
                  compactForFeed ? "" : "line-clamp-1"
                }`}
              >
                {match.stockBreakdown && <span>{match.stockBreakdown}</span>}
                {match.eta && <span>ETA: {match.eta}</span>}
              </div>
            )}
          </div>

          <div
            className={`flex flex-wrap items-center justify-between gap-2 ${
              !compactForFeed ? "min-h-[1.375rem]" : ""
            }`}
          >
            <PendingOrderBadges pending={altPending} compact />
          </div>

          <div
            className={`grid grid-cols-2 gap-2 rounded-lg border border-gray-100 bg-gray-50/70 px-2.5 text-xs dark:border-neutral-800/80 dark:bg-black/60 ${
              compactForFeed ? "py-1" : "py-1.5"
            }`}
          >
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">
                Supplier Price
              </div>
              <div className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                {match.price !== null ? match.price.toFixed(2) : "—"}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">
                vs Our Cost ({parentItem.cost.toFixed(2)})
              </div>
              <div
                className={`font-mono font-semibold ${
                  diff === null || Math.abs(diff) < 0.01
                    ? "text-gray-600 dark:text-neutral-400"
                    : diff < 0
                      ? "text-emerald-700 dark:text-emerald-400"
                      : "text-amber-700 dark:text-amber-400"
                }`}
              >
                {diff === null ? "—" : `${diff < 0 ? "" : "+"}${diff.toFixed(2)}`}
              </div>
            </div>
          </div>

          {renderSalesGraph()}

          <div
            className={`mt-auto flex flex-col gap-1.5 border-t border-gray-100 dark:border-neutral-800 ${
              compactForFeed ? "pt-1.5" : "pt-2.5"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-gray-700 dark:text-neutral-300">
                Alt Order Qty
              </span>
              {canOrderAlt ? (
                <div className="flex flex-col items-end">
                  <QtyStepper
                    value={altQty}
                    highlightAmber={altQty > 0}
                    showClear
                    ariaLabel={`Recommended quantity for alternative ${match.sku}`}
                    onChange={(nextQty) => onAltRecommendedQtyChange(altKey, nextQty, autoAltQty)}
                  />
                  <QtyDeltaBadge current={altQty} calculated={autoAltQty} />
                </div>
              ) : (
                <span className="text-xs text-gray-600 dark:text-neutral-400">No stock</span>
              )}
            </div>
            {onAddToCart && (
              <div className="flex items-center gap-1.5">
                <Button
                  size="xs"
                  color="blue"
                  className="flex-1"
                  disabled={!canOrderAlt || altQty <= 0 || cartBusy}
                  title={
                    canOrderAlt && altQty > 0
                      ? `Add ${altQty} unit(s) of ${match.sku} to cart`
                      : "Set quantity above 0 to add to cart"
                  }
                  onClick={() =>
                    onAddToCart([buildCartItemFromAltMatch(parentItem, match, altQty, autoAltQty)])
                  }
                >
                  {cartBusy ? "Adding..." : "Add to Cart"}
                </Button>
                {hasDeck && (
                  <Button
                    size="xs"
                    color="light"
                    disabled={deck.actualOrderedTotal === 0 || cartBusy}
                    onClick={() => {
                      const groupItems = buildCartItemsFromDeck(deck, altQtyOverrides);
                      if (groupItems.length > 0) onAddToCart(groupItems);
                    }}
                    title={`Add all slides in this group (${deck.actualOrderedTotal} units) to Cart`}
                  >
                    Add Group
                  </Button>
                )}
              </div>
            )}
          </div>
        </div>
      </>
    );
  };

  return (
    <Card
      {...(hasDeck ? swipeHandlers : {})}
      className={`relative transition-shadow hover:shadow-md [&>div]:flex [&>div]:flex-1 [&>div]:flex-col [&>div]:gap-0 [&>div]:p-0 ${
        compactForFeed ? "max-h-full" : "h-full min-h-[596px] min-w-0"
      } ${hasDeck ? "touch-pan-y select-none sm:select-auto" : ""} ${cardSurfaceClass}`}
      onKeyDown={(e) => {
        if (!hasDeck) return;
        const tag = (e.target as HTMLElement | null)?.tagName;
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
        if (e.key === "ArrowRight") {
          e.preventDefault();
          goNext();
        } else if (e.key === "ArrowLeft") {
          e.preventDefault();
          goPrev();
        }
      }}
      tabIndex={hasDeck ? 0 : undefined}
    >
      {hasDeck && (
        <>
          <Button
            type="button"
            size="xs"
            pill
            color="light"
            onClick={goPrev}
            aria-label="Previous card in group"
            title="Previous (←)"
            className="absolute -left-[27px] top-28 z-10 hidden h-6 w-6 shadow-md sm:flex [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-sm [&>span]:font-bold"
          >
            ‹
          </Button>
          <Button
            type="button"
            size="xs"
            pill
            color="light"
            onClick={goNext}
            aria-label="Next card in group"
            title="Next (→)"
            className="absolute -right-[27px] top-28 z-10 hidden h-6 w-6 shadow-md sm:flex [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-sm [&>span]:font-bold"
          >
            ›
          </Button>
        </>
      )}

      {(!compactForFeed || hasDeck || deck.isGrouped) && (
        <div
          className={`flex h-8 shrink-0 items-center justify-between gap-2 rounded-t-xl border-b px-2.5 text-[11px] leading-none ${
            deck.isGrouped
              ? "border-blue-200 bg-blue-50/80 text-blue-950 dark:border-blue-900/60 dark:bg-blue-950/40 dark:text-blue-100"
              : "border-gray-200 bg-gray-50 text-gray-800 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200"
          }`}
        >
          <span className="min-w-0 truncate font-semibold" title={deck.headerLabel}>
            {deck.headerLabel}
          </span>
          <div className="flex shrink-0 items-center gap-2 font-mono">
            <span title="Recommended group total">
              Rec:{" "}
              <strong className="font-semibold text-gray-900 dark:text-white">
                {deck.recommendedTotal}
              </strong>
            </span>
            <span title="Actual ordered group total">
              Ord:{" "}
              <strong className={`font-semibold ${ordBadgeColor}`}>
                {deck.actualOrderedTotal}
              </strong>
            </span>
            {hasDeck && (
              <span className="rounded bg-black/5 px-1.5 py-0.5 text-[10px] font-semibold dark:bg-white/10">
                {safeIndex + 1}/{totalSlides}
              </span>
            )}
          </div>
        </div>
      )}

      <div
        style={
          !compactForFeed && hasDeck && lockedMinHeight
            ? { minHeight: `${lockedMinHeight}px` }
            : undefined
        }
        className={`flex flex-1 flex-col overflow-hidden ${
          compactForFeed && !hasDeck ? "rounded-b-xl" : ""
        } ${!compactForFeed && hasDeck ? "transition-[min-height] duration-200 ease-out" : ""}`}
      >
        <div
          ref={slideContentRef}
          key={`${activeSlide.key}-${slideAnimNonce}`}
          style={
            dragOffset !== 0
              ? {
                  transform: `translateX(${dragOffset}px)`,
                  opacity: Math.max(0.55, 1 - Math.abs(dragOffset) / 360),
                }
              : undefined
          }
          className={`flex flex-1 flex-col ${
            !isDragging ? "transition-transform duration-150" : ""
          } ${
            !isDragging && slideDirection === "next"
              ? "animate-slide-in-right"
              : !isDragging && slideDirection === "prev"
                ? "animate-slide-in-left"
                : ""
          }`}
        >
          {activeSlide.kind === "supplier-alt"
            ? renderSupplierAltSlide(activeSlide.parentItem, activeSlide.match)
            : renderCatalogSlide(activeSlide.item, activeSlide.kind === "original")}
        </div>
      </div>

      {hasDeck ? (
        <div className="flex h-9 shrink-0 items-center justify-between gap-2 rounded-b-xl border-t border-gray-100 px-3 dark:border-neutral-800">
          <Button
            type="button"
            size="xs"
            color="light"
            onClick={goPrev}
            aria-label="Previous slide"
            className="h-6 w-6 border-0 bg-transparent dark:bg-transparent [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-sm [&>span]:font-bold"
          >
            ‹
          </Button>

          <div className="flex flex-wrap items-center justify-center gap-1.5">
            {slides.length <= 10 ? (
              slides.map((s, idx) => {
                const isActive = idx === safeIndex;
                let hasQty = false;
                if (s.kind === "supplier-alt") {
                  hasQty =
                    computeItemOrderState(s.parentItem, altQtyOverrides).getEffectiveAltQty(
                      s.match
                    ) > 0;
                } else {
                  hasQty = s.item.recommendedQty > 0;
                }
                return (
                  /* eslint-disable-next-line no-restricted-syntax -- Compact 8px carousel dot indicator; Flowbite Button sizing obscures dot geometry */
                  <button
                    key={s.key}
                    type="button"
                    onClick={() => selectSlide(idx)}
                    aria-label={`Go to slide ${idx + 1} of ${slides.length}`}
                    className={`h-2 rounded-full transition-all ${
                      isActive
                        ? "w-4 bg-blue-600 dark:bg-blue-400"
                        : hasQty
                          ? "w-2 bg-amber-500 dark:bg-amber-400"
                          : "w-2 bg-gray-300 hover:bg-gray-400 dark:bg-neutral-700 dark:hover:bg-neutral-600"
                    }`}
                  />
                );
              })
            ) : (
              <span className="text-[11px] font-medium text-gray-500 dark:text-neutral-400">
                Slide {safeIndex + 1} of {slides.length}
              </span>
            )}
          </div>

          <Button
            type="button"
            size="xs"
            color="light"
            onClick={goNext}
            aria-label="Next slide"
            className="h-6 w-6 border-0 bg-transparent dark:bg-transparent [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-sm [&>span]:font-bold"
          >
            ›
          </Button>
        </div>
      ) : !compactForFeed ? (
        <div className="flex h-9 shrink-0 items-center justify-center rounded-b-xl border-t border-gray-100 px-3 text-[11px] text-gray-600 dark:border-neutral-800 dark:text-neutral-400">
          Single item
        </div>
      ) : null}
    </Card>
  );
}
