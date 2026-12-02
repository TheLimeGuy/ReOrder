import { Fragment, ReactNode, useMemo, useState } from "react";
import {
  Badge,
  Button,
  Label,
  Pagination,
  Select,
  Table,
} from "flowbite-react";
import {
  GroupPlacement,
  PageSizeOption,
  SortDirection,
  SortKey,
  StockItem,
  SupplierMatch,
} from "../types/stock";
import { ColumnFilterPopover } from "./ColumnFilterPopover";
import { SalesComparisonChart } from "./SalesComparisonChart";

export interface StockRowItem extends StockItem {
  recommendedQty: number;
  originalSupplier?: string;
}

interface StockTableProps {
  items: StockRowItem[];
  page: number;
  pageSize: PageSizeOption;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: PageSizeOption) => void;
  onRecommendedQtyChange: (itemNo: string, qty: number) => void;
  sortKey: SortKey;
  sortDir: SortDirection;
  onSort: (key: SortKey) => void;
  groupSimilar: boolean;
  groupPlacement: GroupPlacement;
  expandedGroups: Set<string>;
  onToggleGroupExpand: (groupId: string) => void;
  expandedSupplierItems: Set<string>;
  onToggleSupplierExpand: (itemNo: string) => void;
  onSplitItem: (itemNo: string, groupMemberNos: string[]) => void;
  hasSupplierFeeds?: boolean;
  altQtyOverrides: Record<string, number>;
  onAltRecommendedQtyChange: (altKey: string, qty: number) => void;
  periodLabels?: string[];
  suppliers: string[];
  supplierOptions?: string[];
  onSupplierChange?: (itemNo: string, supplier: string | null) => void;
  selectedSuppliers: string[];
  onSelectedSuppliersChange: (value: string[]) => void;
  categories: string[];
  selectedCategories: string[];
  onSelectedCategoriesChange: (value: string[]) => void;
  groupCount: number;
  allGroupsExpanded: boolean;
  onToggleExpandAll: () => void;
}

type TableEntry =
  | { kind: "single"; item: StockRowItem }
  | {
      kind: "group";
      groupId: string;
      label: string;
      primary: StockRowItem;
      members: StockRowItem[];
      totalRecommended: number;
      totalStock: number;
      totalAvg: number;
    };

function pickPrimaryMember(members: StockRowItem[]): StockRowItem {
  let top = members[0];
  let topMonthlySum = top.monthlySales.reduce((a, b) => a + b, 0);
  for (let i = 1; i < members.length; i++) {
    const cand = members[i];
    const candSum = cand.monthlySales.reduce((a, b) => a + b, 0);
    if (
      cand.averageSales > top.averageSales ||
      (cand.averageSales === top.averageSales && candSum > topMonthlySum)
    ) {
      top = cand;
      topMonthlySum = candSum;
    }
  }
  return top;
}

function formatNumber(val: number): string {
  return Number.isInteger(val) ? String(val) : val.toFixed(2);
}

function getStockBadgeColor(stock: number): "failure" | "success" {
  return stock <= 0 ? "failure" : "success";
}

const STALE_SOLD_DAYS = 120;

function getDaysSinceDate(dateStr: string): number | null {
  const trimmed = dateStr.trim();
  if (!trimmed) return null;

  let year: number;
  let month: number;
  let day: number;

  const dmy = /^(\d{1,2})\/(\d{1,2})\/(\d{4})$/.exec(trimmed);
  if (dmy) {
    day = Number(dmy[1]);
    month = Number(dmy[2]);
    year = Number(dmy[3]);
  } else {
    const ymd = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(trimmed);
    if (!ymd) return null;
    year = Number(ymd[1]);
    month = Number(ymd[2]);
    day = Number(ymd[3]);
  }

  const parsed = new Date(year, month - 1, day);
  if (
    parsed.getFullYear() !== year ||
    parsed.getMonth() !== month - 1 ||
    parsed.getDate() !== day
  ) {
    return null;
  }

  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffMs = today.getTime() - parsed.getTime();
  return Math.floor(diffMs / (1000 * 60 * 60 * 24));
}

interface SupplierTag {
  key: "sup-oos" | "sup-price-increase" | "sup-alternatives";
  label: string;
  className: string;
  title: string;
  panelTitle: string;
  panelBorderClass: string;
  panelBgClass: string;
  panelHeaderBgClass: string;
  panelTitleClass: string;
  matches: SupplierMatch[];
}

interface SupplierTagResult {
  tags: SupplierTag[];
  isOutOfStockAtSupplier: boolean;
  sortedAlternatives: SupplierMatch[];
}

export function getAltOverrideKey(
  itemNo: string,
  match: SupplierMatch
): string {
  return `${itemNo}::${match.supplierName}::${match.sku}`;
}

export function isAsbisMatch(match: SupplierMatch): boolean {
  return match.supplierName.trim().toLowerCase() === "asbis";
}

export function buildSupplierTags(
  matches: SupplierMatch[] | undefined,
  ourCost: number
): SupplierTagResult {
  if (!matches || matches.length === 0) {
    return { tags: [], isOutOfStockAtSupplier: false, sortedAlternatives: [] };
  }
  const tags: SupplierTag[] = [];

  const exactOrPrimary = matches.filter(
    (m) => m.matchType === "exact" || m.isPrimarySupplier
  );
  const exactInStock = exactOrPrimary.filter(
    (m) => m.stockQty !== null && m.stockQty > 0
  );
  const exactOutOfStock = exactOrPrimary.filter((m) => m.stockQty === 0);
  const anyInStock = matches.some(
    (m) => m.stockQty !== null && m.stockQty > 0
  );
  const allOutOfStock = matches.filter((m) => m.stockQty === 0);
  const isOutOfStockAtSupplier =
    (exactInStock.length === 0 && exactOutOfStock.length > 0) ||
    (!anyInStock && allOutOfStock.length > 0);
  const oosMatches =
    exactOutOfStock.length > 0 ? exactOutOfStock : allOutOfStock;

  // Only show a pill when the supplier is out of stock (no "Supplier in stock" pill)
  if (isOutOfStockAtSupplier) {
    tags.push({
      key: "sup-oos",
      label: "Out of stock at supplier",
      className:
        "bg-red-100 text-red-800 hover:bg-red-200 dark:bg-red-950/70 dark:text-red-300 dark:hover:bg-red-900/70",
      title: "The supplier has 0 of this item. Click to see details.",
      panelTitle: "Out of Stock Supplier Matches",
      panelBorderClass:
        "border-l-red-400 border-red-200 dark:border-l-red-500 dark:border-red-900/60",
      panelBgClass: "bg-red-50/20 dark:bg-red-950/15",
      panelHeaderBgClass: "bg-red-50/70 dark:bg-red-950/40",
      panelTitleClass: "text-red-900 dark:text-red-300",
      matches: oosMatches,
    });
  }

  // Exact SKU matches with a higher supplier price get a "Price increase (+X%)" tag
  const exactHigher = matches.filter(
    (m) =>
      m.matchType === "exact" &&
      m.price !== null &&
      ourCost > 0 &&
      m.priceRelation === "higher"
  );
  if (exactHigher.length > 0) {
    const ref = exactHigher.find((m) => m.isPrimarySupplier) ?? exactHigher[0];
    const pct = (((ref.price as number) - ourCost) / ourCost) * 100;
    const pctLabel = pct >= 10 ? Math.round(pct).toString() : pct.toFixed(1);
    tags.push({
      key: "sup-price-increase",
      label: `Price increase (+${pctLabel}%)`,
      className:
        "bg-orange-100 text-orange-800 hover:bg-orange-200 dark:bg-orange-950/70 dark:text-orange-300 dark:hover:bg-orange-900/70",
      title: `The supplier now charges ${(ref.price as number).toFixed(2)}, which is more than our last cost of ${ourCost.toFixed(2)}. Click to see details.`,
      panelTitle: "Exact Matches with Price Increase",
      panelBorderClass:
        "border-l-orange-400 border-orange-200 dark:border-l-orange-500 dark:border-orange-900/60",
      panelBgClass: "bg-orange-50/20 dark:bg-orange-950/15",
      panelHeaderBgClass: "bg-orange-50/70 dark:bg-orange-950/40",
      panelTitleClass: "text-orange-900 dark:text-orange-300",
      matches: exactHigher,
    });
  }

  // Combine all available alternative matches into one pill, sorted lowest to highest price
  const sortedAlternatives = matches
    .filter(
      (m) => m.matchType !== "exact" && (m.stockQty === null || m.stockQty > 0)
    )
    .sort((a, b) => {
      const priceA = a.price ?? Number.POSITIVE_INFINITY;
      const priceB = b.price ?? Number.POSITIVE_INFINITY;
      if (priceA !== priceB) return priceA - priceB;
      return b.matchScore - a.matchScore;
    });

  if (sortedAlternatives.length > 0) {
    tags.push({
      key: "sup-alternatives",
      label: `Alternatives available (${sortedAlternatives.length})`,
      className:
        "bg-teal-100 text-teal-800 hover:bg-teal-200 dark:bg-teal-950/70 dark:text-teal-300 dark:hover:bg-teal-900/70",
      title:
        "Other similar items the supplier has in stock, cheapest first. Click to see them.",
      panelTitle: "Available Alternatives (Lowest to Highest Price)",
      panelBorderClass:
        "border-l-teal-400 border-teal-200 dark:border-l-teal-500 dark:border-teal-900/60",
      panelBgClass: "bg-teal-50/20 dark:bg-teal-950/15",
      panelHeaderBgClass: "bg-teal-50/70 dark:bg-teal-950/40",
      panelTitleClass: "text-teal-900 dark:text-teal-300",
      matches: sortedAlternatives,
    });
  }

  return { tags, isOutOfStockAtSupplier, sortedAlternatives };
}

const HEADERS: { label: string; key?: SortKey; align?: "right" | "left" }[] = [
  { label: "Itemno", key: "itemNo" },
  { label: "Desc", key: "description" },
  { label: "Recommended Qty", key: "recommendedQty", align: "right" },
  { label: "In Stock", key: "inStock", align: "right" },
  { label: "Average Sales", key: "averageSales", align: "right" },
  { label: "Sales Graph" },
  { label: "Supplier", key: "supplier" },
  { label: "Cat", key: "cat" },
  { label: "Cost", key: "cost", align: "right" },
  { label: "Margin", key: "margin", align: "right" },
  { label: "Last Purchased", key: "lastPurchased" },
  { label: "Last Sold", key: "lastSold" },
];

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
  groupCount,
  allGroupsExpanded,
  onToggleExpandAll,
}: StockTableProps) {
  const [customSupplierItemNo, setCustomSupplierItemNo] = useState<string | null>(
    null
  );
  const [customSupplierDraft, setCustomSupplierDraft] = useState("");
  const baseSupplierOptions = supplierOptions ?? suppliers;

  const commitCustomSupplier = (itemNo: string) => {
    const trimmed = customSupplierDraft.trim();
    if (trimmed && onSupplierChange) {
      onSupplierChange(itemNo, trimmed);
    }
    setCustomSupplierItemNo(null);
    setCustomSupplierDraft("");
  };
  // Build top-level table entries (multi-item groups + single items)
  const entries = useMemo<TableEntry[]>(() => {
    if (!groupSimilar) {
      return items.map((item) => ({ kind: "single", item }));
    }

    const groupedBuckets = new Map<string, StockRowItem[]>();
    for (const item of items) {
      if (item.groupId && item.groupSize > 1) {
        const list = groupedBuckets.get(item.groupId) ?? [];
        list.push(item);
        groupedBuckets.set(item.groupId, list);
      }
    }

    const naturalEntries: TableEntry[] = [];
    const seenGroups = new Set<string>();

    for (const item of items) {
      if (item.groupId && item.groupSize > 1) {
        if (seenGroups.has(item.groupId)) continue;
        seenGroups.add(item.groupId);
        const bucket = groupedBuckets.get(item.groupId) ?? [item];
        if (bucket.length < 2) {
          naturalEntries.push({ kind: "single", item: bucket[0] });
          continue;
        }
        const primary = pickPrimaryMember(bucket);
        const orderedMembers = [
          primary,
          ...bucket
            .filter((m) => m.itemNo !== primary.itemNo)
            .sort((a, b) => b.averageSales - a.averageSales),
        ];
        const totalRecommended = orderedMembers.reduce(
          (acc, m) => acc + m.recommendedQty,
          0
        );
        const totalStock = orderedMembers.reduce((acc, m) => acc + m.inStock, 0);
        const totalAvg = orderedMembers.reduce(
          (acc, m) => acc + m.averageSales,
          0
        );
        naturalEntries.push({
          kind: "group",
          groupId: item.groupId,
          label: item.groupLabel || item.normalizedDescription.toUpperCase(),
          primary,
          members: orderedMembers,
          totalRecommended,
          totalStock,
          totalAvg,
        });
      } else {
        naturalEntries.push({ kind: "single", item });
      }
    }

    if (groupPlacement === "groups-first") {
      const groups = naturalEntries.filter((e) => e.kind === "group");
      const singles = naturalEntries.filter((e) => e.kind === "single");
      return [...groups, ...singles];
    }

    return naturalEntries;
  }, [items, groupSimilar, groupPlacement]);

  const effectiveSize =
    pageSize === "all" ? Math.max(1, entries.length) : pageSize;
  const totalPages =
    pageSize === "all"
      ? 1
      : Math.max(1, Math.ceil(entries.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const start = pageSize === "all" ? 0 : (safePage - 1) * effectiveSize;
  const pageEntries =
    pageSize === "all"
      ? entries
      : entries.slice(start, start + effectiveSize);

  const renderItemRow = (
    item: StockRowItem,
    opts: {
      rowClassName: string;
      displayStock?: number;
      stockTitle?: string;
      displayAvg?: number;
      avgTitle?: string;
      descAdornment?: ReactNode;
    }
  ) => {
    const stockVal = opts.displayStock ?? item.inStock;
    const avgVal = opts.displayAvg ?? item.averageSales;
    const supplierMatches = item.supplierMatches ?? [];
    const {
      tags: supplierTags,
      isOutOfStockAtSupplier,
      sortedAlternatives,
    } = buildSupplierTags(supplierMatches, item.cost);
    const bestAlternative =
      isOutOfStockAtSupplier && sortedAlternatives.length > 0
        ? sortedAlternatives.find(
            (m) => m.stockQty !== null && m.stockQty > 0
          ) ??
          sortedAlternatives.find((m) => isAsbisMatch(m)) ??
          null
        : null;
    const hasAutoAlternativeOrder = Boolean(
      bestAlternative && item.recommendedQty > 0
    );
    const hasAsbisExactOrFuzzy = supplierMatches.some(
      (m) =>
        isAsbisMatch(m) &&
        (m.matchType === "exact" || m.matchType === "fuzzy") &&
        m.stockQty === null
    );
    const hasNonAsbisInStockExact = supplierMatches.some(
      (m) =>
        (m.matchType === "exact" || m.isPrimarySupplier) &&
        m.stockQty !== null &&
        m.stockQty > 0
    );
    const showMainAsbisNotice =
      !isOutOfStockAtSupplier &&
      hasAsbisExactOrFuzzy &&
      !hasNonAsbisInStockExact;
    const effectiveRowClassName = hasAutoAlternativeOrder
      ? `${opts.rowClassName} outline outline-2 -outline-offset-2 outline-amber-500 bg-amber-50/30 dark:bg-amber-950/20 dark:outline-amber-500/80`
      : opts.rowClassName;
    const expandedTags = supplierTags.filter((tag) =>
      expandedSupplierItems.has(`${item.itemNo}::${tag.key}`)
    );

    const showNoSupplierMatchPill =
      hasSupplierFeeds && supplierMatches.length === 0;

    return (
      <Fragment key={item.itemNo}>
        <Table.Row className={effectiveRowClassName}>
          <Table.Cell className="whitespace-nowrap font-mono text-xs font-medium text-gray-900 dark:text-neutral-100">
            {item.itemNo}
          </Table.Cell>
          <Table.Cell className="min-w-[220px] text-sm text-gray-800 dark:text-neutral-200 whitespace-normal">
            <div>{item.description}</div>
            {(opts.descAdornment ||
              supplierTags.length > 0 ||
              showNoSupplierMatchPill) && (
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                {opts.descAdornment}
                {showNoSupplierMatchPill && (
                  <span
                    className="inline-flex shrink-0 items-center rounded-full bg-gray-100 px-2 py-0.5 text-[11px] font-semibold text-gray-600 dark:bg-neutral-900 dark:text-neutral-400"
                    title="We could not find this item in any of the supplier files."
                  >
                    No supplier match
                  </span>
                )}
                {supplierTags.map((tag) => {
                  const expandKey = `${item.itemNo}::${tag.key}`;
                  const isTagExpanded = expandedSupplierItems.has(expandKey);
                  return (
                    <button
                      key={tag.key}
                      type="button"
                      onClick={() => onToggleSupplierExpand(expandKey)}
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${tag.className}`}
                      title={tag.title}
                    >
                      <span>{isTagExpanded ? "▾" : "▸"}</span>
                      <span>{tag.label}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-right">
          {isOutOfStockAtSupplier ? (
            <div className="flex flex-col items-end">
              <span
                className="inline-flex items-center rounded bg-red-50 px-2 py-0.5 text-xs font-semibold text-red-700 dark:bg-red-950/60 dark:text-red-300"
                title="The supplier has none of this item left. Order one of the other options instead."
              >
                No stock
              </span>
              {hasAutoAlternativeOrder && bestAlternative && (
                <div
                  className="mt-0.5 text-[10px] font-semibold text-amber-700 dark:text-amber-400"
                  title={`Out of stock at supplier — ${
                    altQtyOverrides[getAltOverrideKey(item.itemNo, bestAlternative)] ??
                    item.recommendedQty
                  } automatically recommended for alternative ${bestAlternative.sku}`}
                >
                  Alt: {bestAlternative.sku} (
                  {altQtyOverrides[getAltOverrideKey(item.itemNo, bestAlternative)] ??
                    item.recommendedQty}
                  )
                </div>
              )}
            </div>
          ) : (
            <>
              <input
                type="number"
                min={0}
                step={1}
                aria-label={`Recommended quantity for ${item.itemNo}`}
                value={item.recommendedQty}
                onChange={(e) => {
                  const parsed = parseInt(e.target.value, 10);
                  onRecommendedQtyChange(
                    item.itemNo,
                    Number.isNaN(parsed) ? 0 : Math.max(0, parsed)
                  );
                }}
                className="w-20 rounded-lg border border-gray-300 bg-gray-50 px-2 py-1 text-right text-sm font-medium text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-100"
              />
              {showMainAsbisNotice && (
                <div
                  className="mt-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-400"
                  title="We do not have live stock or prices for Asbis. Please check with Asbis before ordering."
                >
                  Check Asbis stock &amp; price
                </div>
              )}
            </>
          )}
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-right" title={opts.stockTitle}>
          <Badge
            color={getStockBadgeColor(stockVal)}
            className="inline-flex"
          >
            {formatNumber(stockVal)}
          </Badge>
        </Table.Cell>
        <Table.Cell
          className="whitespace-nowrap text-right font-semibold text-gray-900 dark:text-neutral-100"
          title={opts.avgTitle}
        >
          {formatNumber(avgVal)}
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap">
          <SalesComparisonChart
            monthlySales={item.monthlySales}
            averageSales={item.averageSales}
            outlierIndices={item.outlierIndices}
            periodLabels={periodLabels}
          />
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-sm text-gray-700 dark:text-neutral-300">
          {customSupplierItemNo === item.itemNo ? (
            <div className="flex items-center gap-1">
              <input
                type="text"
                autoFocus
                aria-label={`Custom supplier for ${item.itemNo}`}
                placeholder="Enter supplier..."
                value={customSupplierDraft}
                onChange={(e) => setCustomSupplierDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    commitCustomSupplier(item.itemNo);
                  } else if (e.key === "Escape") {
                    e.preventDefault();
                    setCustomSupplierItemNo(null);
                    setCustomSupplierDraft("");
                  }
                }}
                className="w-36 rounded-lg border border-blue-400 bg-white px-2 py-1 text-xs text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-blue-600 dark:bg-neutral-950 dark:text-neutral-100"
              />
              <button
                type="button"
                onClick={() => commitCustomSupplier(item.itemNo)}
                className="rounded px-1.5 py-1 text-xs font-semibold text-blue-700 hover:bg-blue-50 dark:text-blue-300 dark:hover:bg-blue-950/60"
                title="Apply custom supplier"
                aria-label={`Apply custom supplier for ${item.itemNo}`}
              >
                ✓
              </button>
              <button
                type="button"
                onClick={() => {
                  setCustomSupplierItemNo(null);
                  setCustomSupplierDraft("");
                }}
                className="rounded px-1.5 py-1 text-xs font-semibold text-gray-500 hover:bg-gray-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
                title="Cancel custom supplier"
                aria-label={`Cancel custom supplier for ${item.itemNo}`}
              >
                ✕
              </button>
            </div>
          ) : (
            (() => {
              const isOverridden =
                item.originalSupplier !== undefined &&
                item.supplier !== item.originalSupplier;
              const rowSupplierOptions = baseSupplierOptions.includes(
                item.supplier
              )
                ? baseSupplierOptions
                : item.supplier
                  ? [item.supplier, ...baseSupplierOptions]
                  : baseSupplierOptions;
              return (
                <div className="flex items-center gap-1">
                  <select
                    aria-label={`Supplier for ${item.itemNo}`}
                    value={item.supplier}
                    title={
                      isOverridden
                        ? `Overridden from "${item.originalSupplier}"`
                        : item.supplier
                    }
                    onChange={(e) => {
                      const val = e.target.value;
                      if (val === "__custom__") {
                        setCustomSupplierItemNo(item.itemNo);
                        setCustomSupplierDraft(item.supplier);
                      } else {
                        onSupplierChange?.(item.itemNo, val);
                      }
                    }}
                    className={`max-w-[165px] truncate rounded-lg border px-2 py-1 text-xs focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 ${
                      isOverridden
                        ? "border-blue-400 bg-blue-50/50 font-medium text-blue-900 dark:border-blue-600 dark:bg-blue-950/30 dark:text-blue-200"
                        : "border-gray-300 bg-gray-50 text-gray-800 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-200"
                    }`}
                  >
                    {!item.supplier && (
                      <option value="">— Select supplier —</option>
                    )}
                    {rowSupplierOptions.map((sup) => (
                      <option key={sup} value={sup}>
                        {sup}
                      </option>
                    ))}
                    <option value="__custom__">+ Custom supplier...</option>
                  </select>
                  {isOverridden && (
                    <button
                      type="button"
                      onClick={() => onSupplierChange?.(item.itemNo, null)}
                      className="rounded px-1.5 py-0.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 dark:text-blue-300 dark:hover:bg-blue-950/70"
                      title={`Reset supplier to "${item.originalSupplier}"`}
                      aria-label={`Reset supplier for ${item.itemNo}`}
                    >
                      ↺
                    </button>
                  )}
                </div>
              );
            })()
          )}
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap">
          <Badge color="gray" className="inline-flex">
            {item.cat}
          </Badge>
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-right font-mono text-xs text-gray-800 dark:text-neutral-200">
          {item.cost.toFixed(2)}
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-right font-mono text-xs">
          <span
            className={
              item.margin < 0
                ? "text-red-600 dark:text-red-400 font-semibold"
                : "text-gray-800 dark:text-neutral-200"
            }
          >
            {item.margin.toFixed(2)}%
          </span>
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-xs text-gray-600 dark:text-neutral-400">
          {item.lastPurchased || "—"}
        </Table.Cell>
        <Table.Cell className="whitespace-nowrap text-xs text-gray-600 dark:text-neutral-400">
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
        </Table.Cell>
      </Table.Row>
      {expandedTags.map((tag) => {
        const showAltQtyCol = tag.key === "sup-alternatives";
        const borderParts = tag.panelBorderClass.split(" ");
        const leftBorderClasses = borderParts.filter((c) => c.includes("border-l-")).join(" ");
        const boxBorderClasses = borderParts.filter((c) => !c.includes("border-l-")).join(" ");
        return (
          <Table.Row
            key={`${item.itemNo}-${tag.key}-panel`}
            className={`border-l-4 ${leftBorderClasses} ${tag.panelBgClass}`}
          >
            <Table.Cell colSpan={HEADERS.length} className="px-4 py-2.5">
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
                <table className="w-full text-left text-xs">
                  <thead
                    className={`${tag.panelHeaderBgClass} text-[11px] uppercase text-gray-600 dark:text-neutral-300`}
                  >
                    <tr>
                      <th className="px-2.5 py-1.5">Supplier</th>
                      <th className="px-2.5 py-1.5">SKU</th>
                      <th className="px-2.5 py-1.5">Description</th>
                      {showAltQtyCol && (
                        <th className="px-2.5 py-1.5 text-right">
                          Recommended Qty
                        </th>
                      )}
                      <th className="px-2.5 py-1.5 text-right">
                        Supplier Stock
                      </th>
                      <th className="px-2.5 py-1.5 text-right">Price</th>
                      <th className="px-2.5 py-1.5">Match</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
                    {tag.matches.map((m, idx) => {
                      const diff =
                        m.price !== null && item.cost > 0
                          ? m.price - item.cost
                          : null;
                      const altKey = getAltOverrideKey(item.itemNo, m);
                      const isBestAlt = Boolean(
                        showAltQtyCol &&
                          hasAutoAlternativeOrder &&
                          bestAlternative &&
                          m.supplierName === bestAlternative.supplierName &&
                          m.sku === bestAlternative.sku
                      );
                      const isAltInStock =
                        m.stockQty !== null && m.stockQty > 0;
                      const isAltAsbis = isAsbisMatch(m);
                      const canOrderAlt = isAltInStock || isAltAsbis;
                      const autoAltQty = isBestAlt ? item.recommendedQty : 0;
                      const altQty = canOrderAlt
                        ? altQtyOverrides[altKey] ?? autoAltQty
                        : 0;
                      return (
                        <tr
                          key={`${m.supplierName}-${m.sku}-${idx}`}
                          className={
                            isBestAlt
                              ? "bg-amber-50/50 hover:bg-amber-50 dark:bg-amber-950/25 dark:hover:bg-amber-950/40"
                              : "hover:bg-gray-50 dark:hover:bg-neutral-900"
                          }
                        >
                          <td className="whitespace-nowrap px-2.5 py-1.5 font-medium text-gray-900 dark:text-neutral-100">
                            {m.supplierName}
                            {m.isPrimarySupplier && (
                              <span className="ml-1 text-[10px] text-blue-600 dark:text-blue-400">
                                (Primary)
                              </span>
                            )}
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5 font-mono text-gray-800 dark:text-neutral-200">
                            {m.sku}
                          </td>
                          <td className="px-2.5 py-1.5 text-gray-800 dark:text-neutral-200">
                            {m.url ? (
                              <a
                                href={m.url}
                                target="_blank"
                                rel="noreferrer"
                                className="text-blue-600 hover:underline dark:text-blue-400"
                              >
                                {m.description}
                              </a>
                            ) : (
                              m.description
                            )}
                            {m.eta && (
                              <span className="ml-2 text-[11px] text-gray-500 dark:text-neutral-400">
                                ETA: {m.eta}
                              </span>
                            )}
                          </td>
                          {showAltQtyCol && (
                            <td className="whitespace-nowrap px-2.5 py-1.5 text-right">
                              {canOrderAlt ? (
                                <div className="flex flex-col items-end">
                                  <input
                                    type="number"
                                    min={0}
                                    step={1}
                                    aria-label={`Recommended quantity for alternative ${m.sku}`}
                                    value={altQty}
                                    onChange={(e) => {
                                      const parsed = parseInt(
                                        e.target.value,
                                        10
                                      );
                                      onAltRecommendedQtyChange(
                                        altKey,
                                        Number.isNaN(parsed)
                                          ? 0
                                          : Math.max(0, parsed)
                                      );
                                    }}
                                    className={`w-16 rounded border px-1.5 py-0.5 text-right text-xs font-medium focus:outline-none focus:ring-1 ${
                                      altQty > 0
                                        ? "border-amber-400 bg-amber-50 text-amber-900 focus:border-amber-500 focus:ring-amber-500 dark:border-amber-600 dark:bg-amber-950/60 dark:text-amber-200"
                                        : "border-gray-300 bg-gray-50 text-gray-800 focus:border-blue-500 focus:ring-blue-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-200"
                                    }`}
                                  />
                                  {isAltAsbis && !isAltInStock && (
                                    <span
                                      className="mt-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-400"
                                      title="We do not have live stock or prices for Asbis. Please check with Asbis before ordering."
                                    >
                                      Check stock &amp; price
                                    </span>
                                  )}
                                </div>
                              ) : (
                                <span
                                  className="text-xs text-gray-400 dark:text-neutral-600"
                                  title="No stock available at supplier"
                                >
                                  —
                                </span>
                              )}
                            </td>
                          )}
                          <td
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
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5 text-right font-mono">
                            {m.price === null ? (
                              <span className="text-gray-400 dark:text-neutral-600">—</span>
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
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5">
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
                            >
                              {m.matchType === "exact"
                                ? "Exact"
                                : m.matchType === "fuzzy"
                                ? `Fuzzy ${m.matchScore}%`
                                : "Alternative"}
                            </Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Table.Cell>
          </Table.Row>
        );
      })}
    </Fragment>
    );
  };

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm dark:border-neutral-800 dark:bg-black">
        <Table hoverable>
          <Table.Head>
            {HEADERS.map((col) => (
              <Table.HeadCell
                key={col.label}
                className={`whitespace-nowrap ${
                  col.align === "right" ? "text-right" : "text-left"
                } ${col.key ? "cursor-pointer select-none hover:bg-gray-100 dark:hover:bg-neutral-900" : ""}`}
                onClick={() => col.key && onSort(col.key)}
              >
                <div
                  className={`inline-flex items-center gap-1 ${
                    col.align === "right" ? "justify-end" : "justify-start"
                  }`}
                >
                  <span>{col.label}</span>
                  {col.key === sortKey && (
                    <span className="text-blue-600 dark:text-blue-400">
                      {sortDir === "asc" ? "▲" : "▼"}
                    </span>
                  )}
                  {col.key === "description" && groupCount > 0 && (
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onToggleExpandAll();
                      }}
                      className="ml-1.5 inline-flex items-center rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-semibold normal-case text-blue-800 hover:bg-blue-200 dark:bg-blue-950/80 dark:text-blue-300 dark:hover:bg-blue-900/80"
                      title={
                        allGroupsExpanded
                          ? "Close all open product and supplier lists"
                          : `Open all ${groupCount} extra product and supplier lists`
                      }
                    >
                      {allGroupsExpanded ? "Collapse all" : `Expand all (${groupCount})`}
                    </button>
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
                    />
                  )}
                </div>
              </Table.HeadCell>
            ))}
          </Table.Head>
          <Table.Body className="divide-y dark:divide-neutral-800">
            {pageEntries.length === 0 ? (
              <Table.Row>
                <Table.Cell colSpan={HEADERS.length} className="py-8 text-center text-gray-500 dark:text-neutral-400">
                  No stock items match the current filters.
                </Table.Cell>
              </Table.Row>
            ) : (
              pageEntries.map((entry) => {
                if (entry.kind === "single") {
                  return renderItemRow(entry.item, {
                    rowClassName: "bg-white dark:bg-black",
                  });
                }

                const isExpanded = expandedGroups.has(entry.groupId);
                if (!isExpanded) {
                  return renderItemRow(entry.primary, {
                    rowClassName:
                      "bg-blue-50/40 hover:bg-blue-50/70 dark:bg-blue-950/20 dark:hover:bg-blue-950/35",
                    displayStock: entry.totalStock,
                    stockTitle: `Group total stock (${formatNumber(
                      entry.primary.inStock
                    )} for ${entry.primary.itemNo})`,
                    displayAvg: entry.totalAvg,
                    avgTitle: `Group total avg sales (${formatNumber(
                      entry.primary.averageSales
                    )} for ${entry.primary.itemNo})`,
                    descAdornment: (
                      <button
                        type="button"
                        onClick={() => onToggleGroupExpand(entry.groupId)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-full bg-blue-100 px-2 py-0.5 text-[11px] font-semibold text-blue-800 hover:bg-blue-200 dark:bg-blue-950/80 dark:text-blue-300 dark:hover:bg-blue-900/80"
                        title={`Click to see all ${entry.members.length} similar items in this group`}
                      >
                        <span>▸</span>
                        <span>{entry.members.length} variants</span>
                      </button>
                    ),
                  });
                }

                const memberNos = entry.members.map((m) => m.itemNo);
                return (
                  <Fragment key={entry.groupId}>
                    <Table.Row className="bg-blue-50/80 hover:bg-blue-50 dark:bg-blue-950/35 dark:hover:bg-blue-950/50">
                      <Table.Cell colSpan={2} className="py-2 text-xs font-semibold text-blue-900 dark:text-blue-200">
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => onToggleGroupExpand(entry.groupId)}
                            className="inline-flex shrink-0 items-center gap-1 rounded-full bg-blue-200/80 px-2 py-0.5 text-[11px] font-semibold text-blue-900 hover:bg-blue-300/80 dark:bg-blue-900/70 dark:text-blue-200 dark:hover:bg-blue-800/80"
                            title="Click to hide the items in this group"
                          >
                            <span>▾</span>
                            <span>Group ({entry.members.length})</span>
                          </button>
                          <span className="max-w-md truncate" title={entry.label}>
                            {entry.label}
                          </span>
                        </div>
                      </Table.Cell>
                      <Table.Cell className="py-2 text-right font-semibold text-gray-900 dark:text-neutral-100">
                        {entry.totalRecommended}
                      </Table.Cell>
                      <Table.Cell className="py-2 text-right">
                        <Badge
                          color={getStockBadgeColor(entry.totalStock)}
                          className="inline-flex"
                        >
                          {formatNumber(entry.totalStock)}
                        </Badge>
                      </Table.Cell>
                      <Table.Cell className="py-2 text-right font-semibold text-gray-900 dark:text-neutral-100">
                        {formatNumber(entry.totalAvg)}
                      </Table.Cell>
                      <Table.Cell colSpan={7} className="py-2 text-xs text-blue-700 dark:text-blue-300">
                        Group totals (recommended quantity assigned to highest-selling item)
                      </Table.Cell>
                    </Table.Row>

                    {entry.members.map((member, idx) =>
                      renderItemRow(member, {
                        rowClassName:
                          "border-l-4 border-l-blue-400 bg-blue-50/20 hover:bg-blue-50/40 dark:border-l-blue-500 dark:bg-blue-950/15 dark:hover:bg-blue-950/30",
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
                              onClick={() =>
                                onSplitItem(
                                  member.itemNo,
                                  memberNos.filter((m) => m !== member.itemNo)
                                )
                              }
                              title="Click if this item is a different product and should not be grouped here"
                            >
                              Not the same
                            </Button>
                          </div>
                        ),
                      })
                    )}
                  </Fragment>
                );
              })
            )}
          </Table.Body>
        </Table>
      </div>

      <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-600 dark:text-neutral-400">
            {entries.length === 0
              ? "Showing 0 entries"
              : `Showing ${start + 1}–${Math.min(
                  start + effectiveSize,
                  entries.length
                )} of ${entries.length} ${
                  groupSimilar ? "entries" : "items"
                }${
                  groupSimilar && entries.length !== items.length
                    ? ` (${items.length} items)`
                    : ""
                }`}
          </span>
          <div className="flex items-center gap-2">
            <Label
              htmlFor="page-size-select"
              value="Per page:"
              className="text-xs text-gray-600 dark:text-neutral-400"
            />
            <Select
              id="page-size-select"
              sizing="sm"
              value={String(pageSize)}
              onChange={(e) => {
                const val = e.target.value;
                onPageSizeChange(val === "all" ? "all" : Number(val));
              }}
            >
              <option value="25">25</option>
              <option value="50">50</option>
              <option value="100">100</option>
              <option value="250">250</option>
              <option value="all">All ({entries.length})</option>
            </Select>
          </div>
        </div>

        {totalPages > 1 && (
          <Pagination
            currentPage={safePage}
            totalPages={totalPages}
            onPageChange={onPageChange}
            showIcons
          />
        )}
      </div>
    </div>
  );
}
