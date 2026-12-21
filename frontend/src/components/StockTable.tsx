import { Fragment, ReactNode } from "react";
import {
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
import { NewSupplierItem, SortKey } from "../types/stock";
import { useMergedStockEntries } from "../hooks/useMergedStockEntries";
import { safeHttpUrl } from "../lib/safeHttpUrl";
import {
  buildCartItemFromAltMatch,
  buildCartItemFromNewSupplierItem,
  buildCartItemFromStockRow,
  buildSupplierTags,
  computeGroupSalesSeries,
  computeItemOrderState,
  formatNumber,
  getAltOverrideKey,
  getDaysSinceDate,
  getNewItemKey,
  getStockBadgeColor,
  STALE_SOLD_DAYS,
  StockRowItem,
  StockViewProps,
} from "../lib/stockViewHelpers";
import { AddToCartItemInput } from "../types/orders";
import { ColumnFilterPopover } from "./ColumnFilterPopover";
import { ClearQtyButton } from "./ClearQtyButton";
import { InStockFilterPopover } from "./InStockFilterPopover";
import { PaginationBar } from "./PaginationBar";
import { PendingOrderBadges } from "./PendingOrderBadges";
import { QtyDeltaBadge } from "./QtyDeltaBadge";
import { SalesComparisonChart } from "./SalesComparisonChart";
import { SupplierAutocompleteInput } from "./SupplierAutocompleteInput";

export type { StockRowItem };
export { buildSupplierTags, getAltOverrideKey };

const HEADERS: { label: string; key?: SortKey; align?: "right" | "left"; wrap?: boolean }[] = [
  { label: "Itemno", key: "itemNo" },
  { label: "Desc", key: "description" },
  { label: "Recommended Qty", key: "recommendedQty", align: "right", wrap: true },
  { label: "In Stock", key: "inStock", align: "right", wrap: true },
  { label: "Average Sales", key: "averageSales", align: "right", wrap: true },
  { label: "Sales Graph", wrap: true },
  { label: "Supplier", key: "supplier" },
  { label: "Cat", key: "cat" },
  { label: "Cost", key: "cost", align: "right" },
  { label: "Margin", key: "margin", align: "right" },
  { label: "Last Purchased", key: "lastPurchased", wrap: true },
  { label: "Last Sold", key: "lastSold", wrap: true },
  { label: "Cart" },
];

function CartActionButton({
  label,
  title,
  disabled,
  onClick,
}: {
  label: string;
  title: string;
  disabled: boolean;
  onClick: () => void;
}) {
  return (
    <Button
      type="button"
      size="xs"
      color="blue"
      disabled={disabled}
      onClick={onClick}
      title={title}
      className="h-7 w-[96px] shrink-0 whitespace-nowrap [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:gap-1 [&>span]:px-1.5 [&>span]:py-0 [&>span]:text-[11px]"
    >
      <svg
        aria-hidden="true"
        className="h-3.5 w-3.5 shrink-0"
        fill="none"
        stroke="currentColor"
        viewBox="0 0 24 24"
      >
        <path
          strokeLinecap="round"
          strokeLinejoin="round"
          strokeWidth={2}
          d="M3 3h2l.4 2M7 13h10l4-8H5.4M7 13L5.4 5M7 13l-2.293 2.293c-.63.63-.184 1.707.707 1.707H17m0 0a2 2 0 100 4 2 2 0 000-4zm-8 2a2 2 0 11-4 0 2 2 0 014 0z"
        />
      </svg>
      <span>{label}</span>
    </Button>
  );
}

export function StockTable({
  items,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  onRecommendedQtyChange,
  sortKey,
  sortDir,
  onSort,
  groupSimilar,
  groupPlacement,
  expandedGroups,
  onToggleGroupExpand,
  expandedSupplierItems,
  onToggleSupplierExpand,
  onSplitItem,
  hasSupplierFeeds = false,
  altQtyOverrides,
  onAltRecommendedQtyChange,
  periodLabels,
  suppliers,
  supplierOptions,
  onSupplierChange,
  selectedSuppliers,
  onSelectedSuppliersChange,
  categories,
  selectedCategories,
  onSelectedCategoriesChange,
  inStockAtSupplierOnly,
  onInStockAtSupplierOnlyChange,
  groupCount,
  allGroupsExpanded,
  onToggleExpandAll,
  getPendingStatus,
  onAddToCart,
  cartBusy = false,
  splitBusy = false,
  newSupplierItems = [],
  newSupplierTotal = 0,
  newSupplierTruncated = false,
  searchingNewItems = false,
  newSupplierError = null,
  newItemQtyOverrides = {},
  onNewItemQtyChange,
  hasExplicitSort = false,
  sortRevision,
}: StockViewProps) {
  const baseSupplierOptions = supplierOptions ?? suppliers;
  const entries = useMergedStockEntries({
    items,
    groupSimilar,
    groupPlacement,
    newSupplierItems,
    hasExplicitSort,
    sortKey,
    sortDir,
    newItemQtyOverrides,
    sortRevision,
  });

  const effectiveSize = pageSize === "all" ? Math.max(1, entries.length) : pageSize;
  const totalPages =
    pageSize === "all" ? 1 : Math.max(1, Math.ceil(entries.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const start = pageSize === "all" ? 0 : (safePage - 1) * effectiveSize;
  const pageEntries = pageSize === "all" ? entries : entries.slice(start, start + effectiveSize);

  const renderItemRow = (
    item: StockRowItem,
    opts: {
      rowClassName: string;
      stickyBgClass: string;
      stickyLeftBorderClass?: string;
      displayStock?: number;
      stockTitle?: string;
      displayAvg?: number;
      avgTitle?: string;
      descAdornment?: ReactNode;
      hideSupplierTags?: boolean;
      groupCartItems?: AddToCartItemInput[];
      groupTotalQty?: number;
      salesOverride?: {
        monthlySales: number[];
        averageSales: number;
        outlierIndices: number[];
        tooltipTitle?: string;
      };
    }
  ) => {
    const stockVal = opts.displayStock ?? item.inStock;
    const avgVal = opts.displayAvg ?? item.averageSales;
    const supplierMatches = item.supplierMatches ?? [];
    const {
      tags: supplierTags,
      isOutOfStockAtSupplier,
      getAutoAltQty,
      getEffectiveAltQty,
      orderedAlternatives,
      hasOrderedAlternative,
    } = computeItemOrderState(item, altQtyOverrides);
    const calcQty = item.calculatedRecommendedQty ?? item.recommendedQty;
    const effectiveRowClassName = hasOrderedAlternative
      ? "outline outline-2 -outline-offset-2 outline-amber-500 bg-amber-50 hover:bg-amber-100 dark:bg-amber-950 dark:hover:bg-amber-950 dark:outline-amber-500/80"
      : opts.rowClassName;
    const stickyBg = hasOrderedAlternative
      ? "bg-amber-50 group-hover/row:bg-amber-100 dark:bg-amber-950 dark:group-hover/row:bg-amber-950"
      : opts.stickyBgClass;
    const stickyLeftAccent = hasOrderedAlternative
      ? "shadow-[inset_2px_0_0_0_rgb(245,158,11),inset_0_2px_0_0_rgb(245,158,11),inset_0_-2px_0_0_rgb(245,158,11)]"
      : (opts.stickyLeftBorderClass ?? "");
    const stickyRightAccent = hasOrderedAlternative
      ? "shadow-[inset_-2px_0_0_0_rgb(245,158,11),inset_0_2px_0_0_rgb(245,158,11),inset_0_-2px_0_0_rgb(245,158,11)]"
      : "";
    const visibleSupplierTags = opts.hideSupplierTags ? [] : supplierTags;
    const expandedTags = opts.hideSupplierTags
      ? []
      : supplierTags.filter((tag) => expandedSupplierItems.has(`${item.itemNo}::${tag.key}`));

    const showNoSupplierMatchPill =
      !opts.hideSupplierTags && hasSupplierFeeds && supplierMatches.length === 0;
    const pending = getPendingStatus?.(item.itemNo, item.itemNo);
    const canAddRow = !isOutOfStockAtSupplier && item.recommendedQty > 0;

    return (
      <Fragment key={item.itemNo}>
        <TableRow className={effectiveRowClassName}>
          <TableCell
            className={`sticky left-0 z-10 whitespace-nowrap border-r border-gray-100 py-2 pl-2 pr-1.5 font-mono text-xs font-medium text-gray-900 dark:border-neutral-800/80 dark:text-neutral-100 ${stickyBg} ${stickyLeftAccent}`}
          >
            {item.itemNo}
          </TableCell>
          <TableCell className="min-w-[150px] max-w-[260px] whitespace-normal px-1.5 py-2 text-sm text-gray-800 dark:text-neutral-200">
            <div>{item.description}</div>
            {(opts.descAdornment ||
              pending?.isPending ||
              visibleSupplierTags.length > 0 ||
              showNoSupplierMatchPill) && (
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                {opts.descAdornment}
                <PendingOrderBadges pending={pending} compact />
                {showNoSupplierMatchPill && (
                  <span
                    className="inline-flex shrink-0 items-center rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600 dark:bg-neutral-900 dark:text-neutral-400"
                    title="We could not find this item in any of the supplier files."
                  >
                    No supplier match
                  </span>
                )}
                {visibleSupplierTags.map((tag) => {
                  const expandKey = `${item.itemNo}::${tag.key}`;
                  const isTagExpanded = expandedSupplierItems.has(expandKey);
                  return (
                    <Button
                      key={tag.key}
                      type="button"
                      size="xs"
                      pill
                      color="light"
                      onClick={() => onToggleSupplierExpand(expandKey)}
                      className={`shrink-0 border-0 [&>span]:gap-1 [&>span]:px-2 [&>span]:py-0.5 [&>span]:text-[11px] [&>span]:font-semibold ${tag.className}`}
                      title={tag.title}
                    >
                      <span>{isTagExpanded ? "▾" : "▸"}</span>
                      <span>{tag.label}</span>
                    </Button>
                  );
                })}
              </div>
            )}
          </TableCell>
          <TableCell className="min-w-[6rem] whitespace-nowrap px-1.5 py-2 text-right">
            {isOutOfStockAtSupplier ? (
              <div className="flex flex-col items-end">
                <span
                  className="inline-flex items-center rounded bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-700 dark:bg-red-950/60 dark:text-red-300"
                  title="The supplier has none of this item left. Order one of the other options instead."
                >
                  No stock
                </span>
                {orderedAlternatives.length > 0 ? (
                  orderedAlternatives.map(({ match, qty }) => (
                    <div
                      key={getAltOverrideKey(item.itemNo, match)}
                      className="mt-0.5 flex h-3.5 items-center text-[10px] font-semibold leading-none text-amber-700 dark:text-amber-400"
                      title={`Out of stock at supplier — ${qty} recommended for alternative ${match.sku}`}
                    >
                      Alt: {match.sku} ({qty})
                    </div>
                  ))
                ) : supplierTags.length > 0 ? (
                  <div
                    aria-hidden="true"
                    className="mt-0.5 h-3.5 select-none text-[10px] leading-none invisible"
                  >
                    &nbsp;
                  </div>
                ) : null}
              </div>
            ) : (
              <div className="flex flex-col items-end">
                <div className="inline-flex items-center gap-1">
                  <TextInput
                    sizing="sm"
                    type="number"
                    min={0}
                    step={1}
                    aria-label={`Recommended quantity for ${item.itemNo}`}
                    value={item.recommendedQty}
                    onChange={(e) => {
                      const parsed = parseInt(e.target.value, 10);
                      onRecommendedQtyChange(
                        item.itemNo,
                        Number.isNaN(parsed) ? 0 : Math.max(0, parsed),
                        calcQty
                      );
                    }}
                    className="w-14 [&_input]:px-1.5 [&_input]:py-1 [&_input]:text-right [&_input]:text-sm [&_input]:font-medium"
                  />
                  <ClearQtyButton
                    qty={item.recommendedQty}
                    onClear={() => onRecommendedQtyChange(item.itemNo, 0, calcQty)}
                    ariaLabel={`Clear recommended quantity for ${item.itemNo} to 0`}
                  />
                </div>
                <QtyDeltaBadge current={item.recommendedQty} calculated={calcQty} />
                {orderedAlternatives.length > 0 ? (
                  orderedAlternatives.map(({ match, qty }) => (
                    <div
                      key={getAltOverrideKey(item.itemNo, match)}
                      className="mt-0.5 flex h-3.5 items-center text-[10px] font-semibold leading-none text-amber-700 dark:text-amber-400"
                      title={`${qty} recommended for alternative ${match.sku}`}
                    >
                      Alt: {match.sku} ({qty})
                    </div>
                  ))
                ) : supplierTags.length > 0 ? (
                  <div
                    aria-hidden="true"
                    className="mt-0.5 h-3.5 select-none text-[10px] leading-none invisible"
                  >
                    &nbsp;
                  </div>
                ) : null}
              </div>
            )}
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2 text-right" title={opts.stockTitle}>
            <Badge color={getStockBadgeColor(stockVal)} className="inline-flex">
              {formatNumber(stockVal)}
            </Badge>
          </TableCell>
          <TableCell
            className="whitespace-nowrap px-1.5 py-2 text-right font-semibold text-gray-900 dark:text-neutral-100"
            title={opts.avgTitle}
          >
            {formatNumber(avgVal)}
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2">
            <SalesComparisonChart
              monthlySales={opts.salesOverride?.monthlySales ?? item.monthlySales}
              averageSales={opts.salesOverride?.averageSales ?? item.averageSales}
              outlierIndices={opts.salesOverride?.outlierIndices ?? item.outlierIndices}
              periodLabels={periodLabels}
              tooltipTitle={opts.salesOverride?.tooltipTitle}
              compact
            />
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2 text-sm text-gray-700 dark:text-neutral-300">
            <SupplierAutocompleteInput
              itemNo={item.itemNo}
              value={item.supplier}
              originalSupplier={item.originalSupplier}
              options={baseSupplierOptions}
              onChange={onSupplierChange}
              compact
            />
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2">
            <Badge color="gray" className="inline-flex">
              {item.cat}
            </Badge>
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2 text-right font-mono text-[11px] text-gray-800 dark:text-neutral-200">
            {item.cost.toFixed(2)}
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2 text-right font-mono text-[11px]">
            <span
              className={
                item.margin < 0
                  ? "text-red-600 dark:text-red-400 font-semibold"
                  : "text-gray-800 dark:text-neutral-200"
              }
            >
              {item.margin.toFixed(2)}%
            </span>
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2 text-[11px] text-gray-600 dark:text-neutral-400">
            {item.lastPurchased || "—"}
          </TableCell>
          <TableCell className="whitespace-nowrap px-1.5 py-2 text-[11px] text-gray-600 dark:text-neutral-400">
            {(() => {
              const daysSince = getDaysSinceDate(item.lastSold);
              const isStale = daysSince !== null && daysSince > STALE_SOLD_DAYS;
              if (!item.lastSold) return "—";
              if (!isStale) return item.lastSold;
              return (
                <span
                  className="inline-flex items-center rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
                  title={`Not sold for ${daysSince} days (over ${STALE_SOLD_DAYS} days)`}
                >
                  {item.lastSold}
                </span>
              );
            })()}
          </TableCell>
          <TableCell
            className={`sticky right-0 z-10 whitespace-nowrap border-l border-gray-100 py-2 pl-1.5 pr-2 align-middle dark:border-neutral-800/80 ${stickyBg} ${stickyRightAccent}`}
          >
            {onAddToCart && (
              <div className="flex items-center justify-start">
                {opts.groupCartItems ? (
                  <CartActionButton
                    label="Add Group"
                    title={
                      (opts.groupTotalQty ?? 0) > 0
                        ? `Add group (${opts.groupTotalQty} units) to cart`
                        : "No items with quantity > 0 in group"
                    }
                    disabled={(opts.groupTotalQty ?? 0) <= 0 || cartBusy}
                    onClick={() => {
                      if (opts.groupCartItems && opts.groupCartItems.length > 0) {
                        onAddToCart(opts.groupCartItems);
                      }
                    }}
                  />
                ) : (
                  <CartActionButton
                    label="Add to Cart"
                    title={
                      canAddRow
                        ? `Add ${item.recommendedQty} unit(s) to cart`
                        : "Set quantity above 0 to add to cart"
                    }
                    disabled={!canAddRow || cartBusy}
                    onClick={() => onAddToCart([buildCartItemFromStockRow(item)])}
                  />
                )}
              </div>
            )}
          </TableCell>
        </TableRow>
        {expandedTags.map((tag) => {
          const showAltQtyCol = tag.key === "sup-alternatives";
          const borderParts = tag.panelBorderClass.split(" ");
          const leftBorderClasses = borderParts.filter((c) => c.includes("border-l-")).join(" ");
          const boxBorderClasses = borderParts.filter((c) => !c.includes("border-l-")).join(" ");
          return (
            <TableRow
              key={`${item.itemNo}-${tag.key}-panel`}
              className={`border-l-4 ${leftBorderClasses} ${tag.panelBgClass}`}
            >
              <TableCell colSpan={HEADERS.length} className="px-4 py-2.5">
                <div
                  className={`mb-1.5 flex items-center justify-between text-xs font-semibold ${tag.panelTitleClass}`}
                >
                  <span>
                    {tag.panelTitle} for {item.itemNo} ({tag.matches.length})
                  </span>
                  <span className="font-normal text-gray-600 dark:text-neutral-400">
                    Our cost: {item.cost.toFixed(2)}
                  </span>
                </div>
                <div
                  className={`overflow-x-auto rounded border ${boxBorderClasses} bg-white dark:bg-neutral-950`}
                >
                  <Table className="text-xs">
                    <TableHead className={`${tag.panelHeaderBgClass} text-[11px]`}>
                      <TableRow>
                        <TableHeadCell className="px-2.5 py-1.5">Supplier</TableHeadCell>
                        <TableHeadCell className="px-2.5 py-1.5">SKU</TableHeadCell>
                        <TableHeadCell className="px-2.5 py-1.5">Description</TableHeadCell>
                        {showAltQtyCol && (
                          <TableHeadCell className="w-36 min-w-[9rem] whitespace-nowrap px-2.5 py-1.5 text-right">
                            Recommended Qty
                          </TableHeadCell>
                        )}
                        <TableHeadCell className="px-2.5 py-1.5 text-right">
                          Supplier Stock
                        </TableHeadCell>
                        <TableHeadCell className="px-2.5 py-1.5 text-right">Price</TableHeadCell>
                        <TableHeadCell className="px-2.5 py-1.5">Match</TableHeadCell>
                        {showAltQtyCol && onAddToCart && (
                          <TableHeadCell className="px-2.5 py-1.5">Cart</TableHeadCell>
                        )}
                      </TableRow>
                    </TableHead>
                    <TableBody className="divide-y divide-gray-100 dark:divide-neutral-800">
                      {tag.matches.map((m, idx) => {
                        const diff = m.price !== null && item.cost > 0 ? m.price - item.cost : null;
                        const altKey = getAltOverrideKey(item.itemNo, m);
                        const isAltInStock = m.stockQty !== null && m.stockQty > 0;
                        const canOrderAlt = isAltInStock;
                        const autoAltQty = showAltQtyCol ? getAutoAltQty(m) : 0;
                        const altQty = showAltQtyCol ? getEffectiveAltQty(m) : 0;
                        return (
                          <TableRow
                            key={`${m.supplierName}-${m.sku}-${idx}`}
                            className={
                              altQty > 0
                                ? "bg-amber-50/50 hover:bg-amber-50 dark:bg-amber-950/25 dark:hover:bg-amber-950/40"
                                : "hover:bg-gray-50 dark:hover:bg-neutral-900"
                            }
                          >
                            <TableCell className="whitespace-nowrap px-2.5 py-1.5 font-medium text-gray-900 dark:text-neutral-100">
                              {m.supplierName}
                              {m.isPrimarySupplier && (
                                <span className="ml-1 text-[10px] text-blue-600 dark:text-blue-400">
                                  (Primary)
                                </span>
                              )}
                            </TableCell>
                            <TableCell className="whitespace-nowrap px-2.5 py-1.5 font-mono text-gray-800 dark:text-neutral-200">
                              {m.sku}
                            </TableCell>
                            <TableCell className="px-2.5 py-1.5 text-gray-800 dark:text-neutral-200">
                              {(() => {
                                const safeMatchUrl = safeHttpUrl(m.url);
                                return safeMatchUrl ? (
                                  <a
                                    href={safeMatchUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="text-blue-600 hover:underline dark:text-blue-400"
                                  >
                                    {m.description}
                                  </a>
                                ) : (
                                  m.description
                                );
                              })()}
                              {m.eta && (
                                <span className="ml-2 text-[11px] text-gray-500 dark:text-neutral-400">
                                  ETA: {m.eta}
                                </span>
                              )}
                            </TableCell>
                            {showAltQtyCol && (
                              <TableCell className="w-36 min-w-[9rem] whitespace-nowrap px-2.5 py-1.5 text-right">
                                {canOrderAlt ? (
                                  <div className="flex flex-col items-end">
                                    <div className="inline-flex items-center gap-1">
                                      <TextInput
                                        sizing="sm"
                                        color={altQty > 0 ? "warning" : "gray"}
                                        type="number"
                                        min={0}
                                        step={1}
                                        aria-label={`Recommended quantity for alternative ${m.sku}`}
                                        value={altQty}
                                        onChange={(e) => {
                                          const parsed = parseInt(e.target.value, 10);
                                          onAltRecommendedQtyChange(
                                            altKey,
                                            Number.isNaN(parsed) ? 0 : Math.max(0, parsed),
                                            autoAltQty
                                          );
                                        }}
                                        className="w-16 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-right [&_input]:text-xs [&_input]:font-medium"
                                      />
                                      <ClearQtyButton
                                        qty={altQty}
                                        size="sm"
                                        onClear={() =>
                                          onAltRecommendedQtyChange(altKey, 0, autoAltQty)
                                        }
                                        ariaLabel={`Clear recommended quantity for alternative ${m.sku} to 0`}
                                      />
                                    </div>
                                    <div className="flex min-w-[7.5rem] justify-end">
                                      <QtyDeltaBadge current={altQty} calculated={autoAltQty} />
                                    </div>
                                  </div>
                                ) : (
                                  <span
                                    className="text-xs text-gray-600 dark:text-neutral-400"
                                    title="No stock available at supplier"
                                  >
                                    —
                                  </span>
                                )}
                              </TableCell>
                            )}
                            <TableCell
                              className="whitespace-nowrap px-2.5 py-1.5 text-right"
                              title={m.stockBreakdown ?? undefined}
                            >
                              {m.stockQty === null ? (
                                <Badge color="gray" className="inline-flex">
                                  N/A
                                </Badge>
                              ) : (
                                <Badge
                                  color={getStockBadgeColor(m.stockQty)}
                                  className="inline-flex"
                                >
                                  {m.stockQty}
                                </Badge>
                              )}
                              {m.stockBreakdown && (
                                <div className="mt-0.5 text-[10px] text-gray-500 dark:text-neutral-400">
                                  {m.stockBreakdown}
                                </div>
                              )}
                            </TableCell>
                            <TableCell className="whitespace-nowrap px-2.5 py-1.5 text-right font-mono">
                              {m.price === null ? (
                                <span className="text-gray-600 dark:text-neutral-400">—</span>
                              ) : (
                                <div>
                                  <span className="text-gray-900 dark:text-neutral-100">
                                    {m.price.toFixed(2)}
                                  </span>
                                  {diff !== null && Math.abs(diff) >= 0.01 && (
                                    <span
                                      className={`ml-1 text-[10px] font-semibold ${
                                        diff < 0
                                          ? "text-emerald-700 dark:text-emerald-400"
                                          : "text-amber-700 dark:text-amber-400"
                                      }`}
                                    >
                                      ({diff < 0 ? "" : "+"}
                                      {diff.toFixed(2)})
                                    </span>
                                  )}
                                </div>
                              )}
                            </TableCell>
                            <TableCell className="whitespace-nowrap px-2.5 py-1.5">
                              <Badge
                                color={
                                  m.matchType === "exact"
                                    ? "info"
                                    : m.matchType === "fuzzy"
                                      ? "purple"
                                      : "teal"
                                }
                                size="xs"
                                className="inline-flex"
                                title={
                                  m.matchType === "exact"
                                    ? "Exact SKU or vendor code match in supplier XML"
                                    : m.matchType === "fuzzy"
                                      ? `Close description match (${m.matchScore}%) in supplier XML`
                                      : "Cross-brand or substitute match in supplier XML"
                                }
                              >
                                {m.matchType === "exact"
                                  ? "Exact"
                                  : m.matchType === "fuzzy"
                                    ? `Fuzzy ${m.matchScore}%`
                                    : "Alternative"}
                              </Badge>
                            </TableCell>
                            {showAltQtyCol && onAddToCart && (
                              <TableCell className="whitespace-nowrap px-2.5 py-1.5 align-middle">
                                <div className="flex items-center justify-start">
                                  <CartActionButton
                                    label="Add to Cart"
                                    title={
                                      canOrderAlt && altQty > 0
                                        ? `Add ${altQty} unit(s) of ${m.sku} to cart`
                                        : "Set quantity above 0 to add to cart"
                                    }
                                    disabled={!canOrderAlt || altQty <= 0 || cartBusy}
                                    onClick={() =>
                                      onAddToCart([
                                        buildCartItemFromAltMatch(item, m, altQty, autoAltQty),
                                      ])
                                    }
                                  />
                                </div>
                              </TableCell>
                            )}
                          </TableRow>
                        );
                      })}
                    </TableBody>
                  </Table>
                </div>
              </TableCell>
            </TableRow>
          );
        })}
      </Fragment>
    );
  };

  const renderNewItemRow = (item: NewSupplierItem, key: string) => {
    const newItemKey = getNewItemKey(item);
    const qty = newItemQtyOverrides[newItemKey] ?? 0;
    const isOutOfStock = item.stockQty === 0;
    const pending = getPendingStatus?.(item.sku, item.sku);

    return (
      <TableRow
        key={key}
        className="border-l-4 border-l-emerald-500 bg-emerald-50 hover:bg-emerald-100 dark:border-l-emerald-500 dark:bg-emerald-950 dark:hover:bg-emerald-950"
      >
        <TableCell className="sticky left-0 z-10 whitespace-nowrap border-l-4 border-r border-l-emerald-500 border-r-gray-100 bg-emerald-50 py-2 pl-2 pr-1.5 font-mono text-xs font-medium text-gray-900 group-hover/row:bg-emerald-100 dark:border-r-neutral-800/80 dark:bg-emerald-950 dark:text-neutral-100 dark:group-hover/row:bg-emerald-950">
          {item.sku}
        </TableCell>
        <TableCell className="min-w-[150px] max-w-[260px] whitespace-normal px-1.5 py-2 text-sm text-gray-800 dark:text-neutral-200">
          <div>
            {(() => {
              const safeItemUrl = safeHttpUrl(item.url);
              return safeItemUrl ? (
                <a
                  href={safeItemUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-blue-600 hover:underline dark:text-blue-400"
                >
                  {item.description} ↗
                </a>
              ) : (
                item.description
              );
            })()}
          </div>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className="inline-flex shrink-0 items-center rounded-full bg-emerald-100 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300">
              New item
            </span>
            <PendingOrderBadges pending={pending} compact />
            {isOutOfStock && (
              <span className="inline-flex shrink-0 items-center rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                Out of stock at supplier
              </span>
            )}
            {item.eta && (
              <span className="inline-flex shrink-0 items-center rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-medium text-gray-700 dark:bg-neutral-900 dark:text-neutral-300">
                ETA: {item.eta}
              </span>
            )}
          </div>
        </TableCell>
        <TableCell className="min-w-[6rem] whitespace-nowrap px-1.5 py-2 text-right">
          <div className="flex flex-col items-end">
            <div className="inline-flex items-center gap-1">
              <TextInput
                sizing="sm"
                type="number"
                min={0}
                step={1}
                aria-label={`Order quantity for new item ${item.sku}`}
                value={qty}
                onChange={(e) => {
                  const parsed = parseInt(e.target.value, 10);
                  onNewItemQtyChange?.(newItemKey, Number.isNaN(parsed) ? 0 : Math.max(0, parsed));
                }}
                className="w-14 [&_input]:px-1.5 [&_input]:py-1 [&_input]:text-right [&_input]:text-sm [&_input]:font-medium"
              />
              <ClearQtyButton
                qty={qty}
                onClear={() => onNewItemQtyChange?.(newItemKey, 0)}
                ariaLabel={`Clear order quantity for new item ${item.sku} to 0`}
              />
            </div>
          </div>
        </TableCell>
        <TableCell
          className="whitespace-nowrap px-1.5 py-2 text-right"
          title={item.stockBreakdown ?? undefined}
        >
          {item.stockQty === null ? (
            <Badge color="gray" className="inline-flex">
              N/A
            </Badge>
          ) : (
            <Badge color={getStockBadgeColor(item.stockQty)} className="inline-flex">
              Sup: {formatNumber(item.stockQty)}
            </Badge>
          )}
          {item.stockBreakdown && (
            <div className="mt-0.5 text-[10px] text-gray-500 dark:text-neutral-400">
              {item.stockBreakdown}
            </div>
          )}
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-right text-xs text-gray-600 dark:text-neutral-400">
          —
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-xs text-gray-600 dark:text-neutral-400">
          —
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-sm font-medium text-gray-800 dark:text-neutral-200">
          {item.supplierName}
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2">
          {item.category ? (
            <Badge
              color="gray"
              className="inline-flex max-w-[140px] truncate"
              title={item.category}
            >
              <span className="truncate">{item.category}</span>
            </Badge>
          ) : (
            <span className="text-xs text-gray-600 dark:text-neutral-400">—</span>
          )}
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-right font-mono text-[11px] text-gray-800 dark:text-neutral-200">
          {item.price !== null ? item.price.toFixed(2) : "—"}
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-right font-mono text-[11px] text-gray-600 dark:text-neutral-400">
          —
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-[11px] text-gray-600 dark:text-neutral-400">
          —
        </TableCell>
        <TableCell className="whitespace-nowrap px-1.5 py-2 text-[11px] text-gray-600 dark:text-neutral-400">
          —
        </TableCell>
        <TableCell className="sticky right-0 z-10 whitespace-nowrap border-l border-gray-100 bg-emerald-50 py-2 pl-1.5 pr-2 align-middle group-hover/row:bg-emerald-100 dark:border-neutral-800/80 dark:bg-emerald-950 dark:group-hover/row:bg-emerald-950">
          {onAddToCart && (
            <div className="flex items-center justify-start">
              <CartActionButton
                label="Add to Cart"
                title={
                  qty > 0
                    ? `Add ${qty} unit(s) of ${item.sku} to cart`
                    : "Set quantity above 0 to add to cart"
                }
                disabled={qty <= 0 || cartBusy}
                onClick={() => onAddToCart([buildCartItemFromNewSupplierItem(item, qty)])}
              />
            </div>
          )}
        </TableCell>
      </TableRow>
    );
  };

  return (
    <div className="space-y-4">
      {(searchingNewItems || newSupplierError || newSupplierItems.length > 0) && (
        <div
          className={`flex flex-wrap items-center justify-between gap-2 rounded-lg border px-3 py-1.5 text-xs ${
            newSupplierError
              ? "border-red-200 bg-red-50/70 text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200"
              : "border-emerald-200 bg-emerald-50/70 text-emerald-900 dark:border-emerald-900/60 dark:bg-emerald-950/30 dark:text-emerald-200"
          }`}
        >
          <div className="flex items-center gap-2">
            {searchingNewItems ? (
              <>
                <Spinner size="xs" />
                <span>Searching supplier XML feeds for new items...</span>
              </>
            ) : newSupplierError ? (
              <span>Supplier feed search error: {newSupplierError}</span>
            ) : (
              <span>
                Including <strong>{newSupplierItems.length}</strong> new supplier{" "}
                {newSupplierItems.length === 1 ? "item" : "items"} not in local stock file
                {newSupplierTruncated
                  ? ` (showing top ${newSupplierItems.length} of ${newSupplierTotal} — refine search to narrow)`
                  : ""}
              </span>
            )}
          </div>
        </div>
      )}
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-black">
        <Table hoverable>
          <TableHead>
            <TableRow>
              {HEADERS.map((col) => {
                const ariaSort = col.key
                  ? col.key === sortKey
                    ? sortDir === "asc"
                      ? "ascending"
                      : "descending"
                    : "none"
                  : undefined;
                return (
                  <TableHeadCell
                    key={col.label}
                    aria-sort={ariaSort}
                    className={`py-2.5 leading-tight ${
                      col.wrap ? "whitespace-normal" : "whitespace-nowrap"
                    } ${col.align === "right" ? "text-right" : "text-left"} ${
                      col.key === "itemNo"
                        ? "sticky left-0 z-20 border-r border-gray-200 bg-gray-50 pl-2 pr-1.5 dark:border-neutral-800 dark:bg-neutral-950"
                        : col.label === "Cart"
                          ? "sticky right-0 z-20 border-l border-gray-200 bg-gray-50 pl-1.5 pr-2 dark:border-neutral-800 dark:bg-neutral-950"
                          : "px-1.5"
                    }`}
                  >
                    <div
                      className={`inline-flex items-center gap-0.5 ${
                        col.align === "right" ? "justify-end" : "justify-start"
                      }`}
                    >
                      {col.key ? (
                        <Button
                          type="button"
                          size="xs"
                          color="light"
                          onClick={() => onSort(col.key as SortKey)}
                          className="border-0 bg-transparent hover:bg-gray-100 dark:bg-transparent dark:hover:bg-neutral-900 [&>span]:gap-0.5 [&>span]:px-0.5 [&>span]:py-0.5 [&>span]:text-[11px] [&>span]:font-bold [&>span]:uppercase [&>span]:leading-tight"
                        >
                          <span className={col.align === "right" ? "text-right" : "text-left"}>
                            {col.label}
                          </span>
                          {col.key === sortKey && (
                            <span aria-hidden="true" className="text-blue-600 dark:text-blue-400">
                              {sortDir === "asc" ? "▲" : "▼"}
                            </span>
                          )}
                        </Button>
                      ) : (
                        <span className="text-[11px] font-bold uppercase leading-tight">
                          {col.label}
                        </span>
                      )}
                      {col.key === "description" && groupCount > 0 && (
                        <Button
                          type="button"
                          size="xs"
                          pill
                          color="blue"
                          outline
                          onClick={onToggleExpandAll}
                          className="ml-1.5 [&>span]:px-2 [&>span]:py-0.5 [&>span]:text-[10px] [&>span]:font-semibold [&>span]:normal-case"
                          title={
                            allGroupsExpanded
                              ? "Collapse all expanded catalog variant groups and supplier lists"
                              : `Expand all ${groupCount} catalog variant groups and supplier match lists`
                          }
                        >
                          {allGroupsExpanded ? "Collapse all" : `Expand all (${groupCount})`}
                        </Button>
                      )}
                      {col.key === "inStock" && (
                        <InStockFilterPopover
                          idPrefix="table-instock"
                          checked={inStockAtSupplierOnly}
                          onChange={onInStockAtSupplierOnlyChange}
                          portal
                        />
                      )}
                      {col.key === "supplier" && (
                        <ColumnFilterPopover
                          idPrefix="sup"
                          label="Supplier"
                          options={suppliers}
                          selected={selectedSuppliers}
                          onChange={onSelectedSuppliersChange}
                          searchPlaceholder="Search suppliers..."
                          emptyText="No matching suppliers"
                          portal
                        />
                      )}
                      {col.key === "cat" && (
                        <ColumnFilterPopover
                          idPrefix="cat"
                          label="Cat"
                          options={categories}
                          selected={selectedCategories}
                          onChange={onSelectedCategoriesChange}
                          searchPlaceholder="Search categories..."
                          emptyText="No matching categories"
                          portal
                        />
                      )}
                    </div>
                  </TableHeadCell>
                );
              })}
            </TableRow>
          </TableHead>
          <TableBody className="divide-y dark:divide-neutral-800">
            {pageEntries.length === 0 ? (
              <TableRow>
                <TableCell
                  colSpan={HEADERS.length}
                  className="py-8 text-center text-gray-500 dark:text-neutral-400"
                >
                  {searchingNewItems
                    ? "Searching supplier XML feeds..."
                    : "No stock items match the current filters."}
                </TableCell>
              </TableRow>
            ) : (
              pageEntries.map((entry) => {
                if (entry.kind === "new-item") {
                  return renderNewItemRow(entry.item, entry.key);
                }
                if (entry.kind === "single") {
                  return renderItemRow(entry.item, {
                    rowClassName: "bg-white dark:bg-black",
                    stickyBgClass:
                      "bg-white group-hover/row:bg-gray-50 dark:bg-black dark:group-hover/row:bg-neutral-950",
                  });
                }

                const isExpanded = expandedGroups.has(entry.groupId);
                const groupCartItems: AddToCartItemInput[] = [];
                for (const m of entry.members) {
                  const st = computeItemOrderState(m, altQtyOverrides);
                  if (!st.isOutOfStockAtSupplier && m.recommendedQty > 0) {
                    groupCartItems.push(buildCartItemFromStockRow(m));
                  }
                  for (const ordered of st.orderedAlternatives) {
                    groupCartItems.push(
                      buildCartItemFromAltMatch(
                        m,
                        ordered.match,
                        ordered.qty,
                        st.getAutoAltQty(ordered.match)
                      )
                    );
                  }
                }
                const groupTotalQty = groupCartItems.reduce((acc, g) => acc + g.orderedQty, 0);

                if (!isExpanded) {
                  const groupSeries = computeGroupSalesSeries(entry.members);
                  return renderItemRow(entry.primary, {
                    rowClassName:
                      "bg-blue-50 hover:bg-blue-100 dark:bg-blue-950 dark:hover:bg-blue-950",
                    stickyBgClass:
                      "bg-blue-50 group-hover/row:bg-blue-100 dark:bg-blue-950 dark:group-hover/row:bg-blue-950",
                    displayStock: entry.totalStock,
                    stockTitle: `Group total stock (${formatNumber(
                      entry.primary.inStock
                    )} for ${entry.primary.itemNo})`,
                    displayAvg: entry.totalAvg,
                    avgTitle: `Group total avg sales (${formatNumber(
                      entry.primary.averageSales
                    )} for ${entry.primary.itemNo})`,
                    hideSupplierTags: true,
                    groupCartItems,
                    groupTotalQty,
                    salesOverride: {
                      ...groupSeries,
                      tooltipTitle: "Group Monthly Sales vs. Group Avg",
                    },
                    descAdornment: (
                      <Button
                        type="button"
                        size="xs"
                        pill
                        color="blue"
                        outline
                        onClick={() => onToggleGroupExpand(entry.groupId)}
                        className="shrink-0 [&>span]:gap-1 [&>span]:px-2 [&>span]:py-0.5 [&>span]:text-[11px] [&>span]:font-semibold"
                        title={`Your catalog items grouped together (e.g. colors/finishes). Click to see all ${entry.members.length} variants.`}
                      >
                        <span>▸</span>
                        <span>{entry.members.length} catalog variants</span>
                      </Button>
                    ),
                  });
                }

                const memberNos = entry.members.map((m) => m.itemNo);
                return (
                  <Fragment key={entry.groupId}>
                    <TableRow className="bg-blue-50 hover:bg-blue-100 dark:bg-blue-950 dark:hover:bg-blue-950">
                      <TableCell
                        colSpan={2}
                        className="sticky left-0 z-10 border-r border-blue-100 bg-blue-50 py-2 pl-2 pr-1.5 text-xs font-semibold text-blue-900 dark:border-blue-900/50 dark:bg-blue-950 dark:text-blue-200"
                      >
                        <div className="flex items-center gap-2">
                          <Button
                            type="button"
                            size="xs"
                            pill
                            color="blue"
                            outline
                            onClick={() => onToggleGroupExpand(entry.groupId)}
                            className="shrink-0 [&>span]:gap-1 [&>span]:px-2 [&>span]:py-0.5 [&>span]:text-[11px] [&>span]:font-semibold"
                            title="Click to hide the catalog variants in this group"
                          >
                            <span>▾</span>
                            <span>Catalog variants ({entry.members.length})</span>
                          </Button>
                          <span className="max-w-md truncate" title={entry.label}>
                            {entry.label}
                          </span>
                        </div>
                      </TableCell>
                      <TableCell className="whitespace-nowrap px-1.5 py-2 text-right font-semibold text-gray-900 dark:text-neutral-100">
                        <div className="flex items-center justify-end gap-1.5">
                          <QtyDeltaBadge
                            current={entry.totalRecommended}
                            calculated={entry.totalCalculatedRecommended}
                            inline
                          />
                          <span>{entry.totalRecommended}</span>
                        </div>
                      </TableCell>
                      <TableCell className="px-1.5 py-2 text-right">
                        <Badge color={getStockBadgeColor(entry.totalStock)} className="inline-flex">
                          {formatNumber(entry.totalStock)}
                        </Badge>
                      </TableCell>
                      <TableCell className="px-1.5 py-2 text-right font-semibold text-gray-900 dark:text-neutral-100">
                        {formatNumber(entry.totalAvg)}
                      </TableCell>
                      <TableCell
                        colSpan={7}
                        className="px-1.5 py-2 text-xs text-blue-700 dark:text-blue-300"
                      >
                        Catalog group totals (recommended quantity assigned to highest-selling
                        variant)
                      </TableCell>
                      <TableCell className="sticky right-0 z-10 whitespace-nowrap border-l border-blue-100 bg-blue-50 py-2 pl-1.5 pr-2 align-middle dark:border-blue-900/50 dark:bg-blue-950">
                        {onAddToCart && (
                          <div className="flex items-center justify-start">
                            <CartActionButton
                              label="Add Group"
                              title={
                                groupTotalQty > 0
                                  ? `Add group (${groupTotalQty} units) to cart`
                                  : "No items with quantity > 0 in group"
                              }
                              disabled={groupTotalQty <= 0 || cartBusy}
                              onClick={() => {
                                if (groupCartItems.length > 0) {
                                  onAddToCart(groupCartItems);
                                }
                              }}
                            />
                          </div>
                        )}
                      </TableCell>
                    </TableRow>

                    {entry.members.map((member, idx) =>
                      renderItemRow(member, {
                        rowClassName:
                          "border-l-4 border-l-blue-400 bg-blue-50 hover:bg-blue-100 dark:border-l-blue-500 dark:bg-blue-950 dark:hover:bg-blue-950",
                        stickyBgClass:
                          "bg-blue-50 group-hover/row:bg-blue-100 dark:bg-blue-950 dark:group-hover/row:bg-blue-950",
                        stickyLeftBorderClass:
                          "border-l-4 border-l-blue-400 dark:border-l-blue-500",
                        descAdornment: (
                          <div className="flex shrink-0 items-center gap-1.5">
                            {idx === 0 && (
                              <Badge color="info" size="xs">
                                Top seller
                              </Badge>
                            )}
                            <Button
                              size="xs"
                              color="light"
                              className="px-1.5 py-0.5 text-[11px]"
                              disabled={splitBusy}
                              onClick={() =>
                                onSplitItem(
                                  member.itemNo,
                                  memberNos.filter((m) => m !== member.itemNo)
                                )
                              }
                              title="Split this item out if it is a different product, not a variant of this group"
                            >
                              {splitBusy ? "Splitting..." : "Not the same"}
                            </Button>
                          </div>
                        ),
                      })
                    )}
                  </Fragment>
                );
              })
            )}
          </TableBody>
        </Table>
      </div>

      <PaginationBar
        totalEntries={entries.length}
        totalItems={items.length + newSupplierItems.length}
        groupSimilar={groupSimilar}
        page={safePage}
        pageSize={pageSize}
        totalPages={totalPages}
        start={start}
        effectiveSize={effectiveSize}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />
    </div>
  );
}
