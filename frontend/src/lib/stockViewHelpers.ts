import { parseDate } from "./dateUtils";
import { AddToCartItemInput, ItemPendingStatus } from "../types/orders";
import {
  GroupPlacement,
  NewSupplierItem,
  PageSizeOption,
  SortDirection,
  SortKey,
  StockItem,
  SupplierMatch,
} from "../types/stock";

export interface StockRowItem extends StockItem {
  recommendedQty: number;
  calculatedRecommendedQty?: number;
  originalSupplier?: string;
}

export interface StockViewProps {
  items: StockRowItem[];
  page: number;
  pageSize: PageSizeOption;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: PageSizeOption) => void;
  onRecommendedQtyChange: (itemNo: string, qty: number, calculatedQty?: number) => void;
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
  onAltRecommendedQtyChange: (altKey: string, qty: number, autoAltQty?: number) => void;
  periodLabels?: string[];
  suppliers: string[];
  supplierOptions?: string[];
  onSupplierChange?: (itemNo: string, supplier: string | null) => void;
  selectedSuppliers: string[];
  onSelectedSuppliersChange: (value: string[]) => void;
  categories: string[];
  selectedCategories: string[];
  onSelectedCategoriesChange: (value: string[]) => void;
  inStockAtSupplierOnly: boolean;
  onInStockAtSupplierOnlyChange: (value: boolean) => void;
  groupCount: number;
  allGroupsExpanded: boolean;
  onToggleExpandAll: () => void;
  getPendingStatus?: (itemNo: string, sku?: string) => ItemPendingStatus;
  onAddToCart?: (items: AddToCartItemInput[]) => void;
  cartBusy?: boolean;
  splitBusy?: boolean;
  newSupplierItems?: NewSupplierItem[];
  newSupplierTotal?: number;
  newSupplierTruncated?: boolean;
  searchingNewItems?: boolean;
  newSupplierError?: string | null;
  newItemQtyOverrides?: Record<string, number>;
  onNewItemQtyChange?: (newItemKey: string, qty: number) => void;
  hasExplicitSort?: boolean;
  sortRevision?: unknown;
}

export type CatalogTableEntry =
  | { kind: "single"; item: StockRowItem }
  | {
      kind: "group";
      groupId: string;
      label: string;
      primary: StockRowItem;
      members: StockRowItem[];
      totalRecommended: number;
      totalCalculatedRecommended: number;
      totalStock: number;
      totalAvg: number;
    };

export type TableEntry =
  CatalogTableEntry | { kind: "new-item"; key: string; item: NewSupplierItem };

export function getNewItemKey(item: NewSupplierItem): string {
  return `${item.supplierName}::${item.sku}`;
}

export function buildNewSupplierEntries(newItems?: NewSupplierItem[]): TableEntry[] {
  if (!newItems || newItems.length === 0) return [];
  return newItems.map((item) => ({
    kind: "new-item" as const,
    key: `new::${getNewItemKey(item)}`,
    item,
  }));
}

export function getTableEntryKey(entry: TableEntry): string {
  if (entry.kind === "new-item") return entry.key;
  if (entry.kind === "group") return `group::${entry.groupId}`;
  return `single::${entry.item.itemNo}`;
}

/**
 * Reorder entries to match a previously computed key sequence while keeping
 * updated entry payloads. Any new entries not in `orderedKeys` are appended.
 */
export function reorderEntriesByKeys(entries: TableEntry[], orderedKeys: string[]): TableEntry[] {
  const byKey = new Map<string, TableEntry>();
  for (const entry of entries) {
    byKey.set(getTableEntryKey(entry), entry);
  }
  const result: TableEntry[] = [];
  for (const key of orderedKeys) {
    const entry = byKey.get(key);
    if (entry) {
      result.push(entry);
      byKey.delete(key);
    }
  }
  for (const remaining of byKey.values()) {
    result.push(remaining);
  }
  return result;
}

export function appendNewSupplierEntries(
  entries: CatalogTableEntry[],
  newItems?: NewSupplierItem[]
): TableEntry[] {
  const newEntries = buildNewSupplierEntries(newItems);
  if (newEntries.length === 0) return entries;
  return [...entries, ...newEntries];
}

function getEntrySortValue(
  entry: TableEntry,
  sortKey: SortKey,
  newItemQtyOverrides?: Record<string, number>
): string | number | null {
  if (entry.kind === "new-item") {
    const it = entry.item;
    switch (sortKey) {
      case "cost":
        return it.price;
      case "inStock":
        return it.stockQty;
      case "recommendedQty":
        return newItemQtyOverrides?.[getNewItemKey(it)] ?? 0;
      case "itemNo":
        return it.sku;
      case "description":
        return it.description;
      case "supplier":
        return it.supplierName;
      case "cat":
        return it.category && it.category.trim() ? it.category : null;
      default:
        return null;
    }
  }

  const item = entry.kind === "group" ? entry.primary : entry.item;
  switch (sortKey) {
    case "cost":
      return item.cost;
    case "inStock":
      return entry.kind === "group" ? entry.totalStock : item.inStock;
    case "recommendedQty":
      return entry.kind === "group" ? entry.totalRecommended : item.recommendedQty;
    case "averageSales":
      return entry.kind === "group" ? entry.totalAvg : item.averageSales;
    case "itemNo":
      return item.itemNo;
    case "description":
      return item.description;
    case "supplier":
      return item.supplier;
    case "cat":
      return item.cat === "—" ? null : item.cat;
    case "margin":
      return item.margin;
    case "lastPurchased":
      return parseDate(item.lastPurchased)?.getTime() ?? null;
    case "lastSold":
      return parseDate(item.lastSold)?.getTime() ?? null;
  }
}

export function mergeAndSortEntries(
  catalogEntries: CatalogTableEntry[],
  newItems: NewSupplierItem[] | undefined,
  opts: {
    hasExplicitSort: boolean;
    sortKey: SortKey;
    sortDir: SortDirection;
    newItemQtyOverrides?: Record<string, number>;
  }
): TableEntry[] {
  const newEntries = buildNewSupplierEntries(newItems);
  if (newEntries.length === 0) return catalogEntries;

  if (!opts.hasExplicitSort) {
    return [...catalogEntries, ...newEntries];
  }

  const combined: TableEntry[] = [...catalogEntries, ...newEntries];
  return combined.sort((a, b) => {
    const valA = getEntrySortValue(a, opts.sortKey, opts.newItemQtyOverrides);
    const valB = getEntrySortValue(b, opts.sortKey, opts.newItemQtyOverrides);
    if (valA === null && valB === null) return 0;
    if (valA === null) return 1;
    if (valB === null) return -1;

    let cmp = 0;
    if (typeof valA === "number" && typeof valB === "number") {
      cmp = valA - valB;
    } else {
      cmp = String(valA).localeCompare(String(valB));
    }
    return opts.sortDir === "asc" ? cmp : -cmp;
  });
}

export function pickPrimaryMember<
  T extends Pick<StockItem, "averageSales" | "monthlySales" | "cost" | "supplierMatches">,
>(members: T[]): T {
  let top = members[0];
  let topOos = buildSupplierTags(top.supplierMatches, top.cost).isOutOfStockAtSupplier;
  let topMonthlySum = top.monthlySales.reduce((a, b) => a + b, 0);
  for (let i = 1; i < members.length; i++) {
    const cand = members[i];
    const candOos = buildSupplierTags(cand.supplierMatches, cand.cost).isOutOfStockAtSupplier;
    const candSum = cand.monthlySales.reduce((a, b) => a + b, 0);
    const preferAvailability = topOos && !candOos;
    const sameAvailability = topOos === candOos;
    if (
      preferAvailability ||
      (sameAvailability &&
        (cand.averageSales > top.averageSales ||
          (cand.averageSales === top.averageSales && candSum > topMonthlySum)))
    ) {
      top = cand;
      topOos = candOos;
      topMonthlySum = candSum;
    }
  }
  return top;
}

export function buildTableEntries(
  items: StockRowItem[],
  groupSimilar: boolean,
  groupPlacement: GroupPlacement
): CatalogTableEntry[] {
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

  const naturalEntries: CatalogTableEntry[] = [];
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
      const totalRecommended = orderedMembers.reduce((acc, m) => acc + m.recommendedQty, 0);
      const totalCalculatedRecommended = orderedMembers.reduce(
        (acc, m) => acc + (m.calculatedRecommendedQty ?? m.recommendedQty),
        0
      );
      const totalStock = orderedMembers.reduce((acc, m) => acc + m.inStock, 0);
      const totalAvg = orderedMembers.reduce((acc, m) => acc + m.averageSales, 0);
      naturalEntries.push({
        kind: "group",
        groupId: item.groupId,
        label: item.groupLabel || item.normalizedDescription.toUpperCase(),
        primary,
        members: orderedMembers,
        totalRecommended,
        totalCalculatedRecommended,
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
}

export function computeRecommendedQty(
  averageSales: number,
  inStock: number,
  coverMonths = 1
): number {
  const safeCover = Number.isFinite(coverMonths) && coverMonths > 0 ? coverMonths : 1;
  const safeAvg = Number.isFinite(averageSales) ? averageSales : 0;
  const safeStock = Number.isFinite(inStock) ? inStock : 0;
  return Math.max(0, Math.round(safeAvg * safeCover - safeStock));
}

export function formatNumber(val: number): string {
  return Number.isInteger(val) ? String(val) : val.toFixed(2);
}

export function getStockBadgeColor(stock: number): "failure" | "success" {
  return stock <= 0 ? "failure" : "success";
}

export const STALE_SOLD_DAYS = 120;

export function getDaysSinceDate(dateStr: string): number | null {
  const parsed = parseDate(dateStr);
  if (!parsed) return null;

  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diffMs = today.getTime() - parsed.getTime();
  return Math.floor(diffMs / (1000 * 60 * 60 * 24));
}

export interface SupplierTag {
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

export interface SupplierTagResult {
  tags: SupplierTag[];
  isOutOfStockAtSupplier: boolean;
  sortedAlternatives: SupplierMatch[];
}

export function getAltOverrideKey(itemNo: string, match: SupplierMatch): string {
  return `${itemNo}::${match.supplierName}::${match.sku}`;
}

export function buildSupplierTags(
  matches: SupplierMatch[] | undefined,
  ourCost: number
): SupplierTagResult {
  if (!matches || matches.length === 0) {
    return { tags: [], isOutOfStockAtSupplier: false, sortedAlternatives: [] };
  }
  const tags: SupplierTag[] = [];

  const primaryMatches = matches.filter(
    (m) => m.isPrimarySupplier && m.matchType !== "alternative"
  );
  // Prefer authoritative exact SKU matches over fuzzy sibling matches from the same supplier
  const primaryExact = primaryMatches.filter((m) => m.matchType === "exact");
  const authoritativePrimary = primaryExact.length > 0 ? primaryExact : primaryMatches;
  const primaryInStock = authoritativePrimary.filter((m) => m.stockQty !== null && m.stockQty > 0);
  const primaryOutOfStock = authoritativePrimary.filter(
    (m) => m.stockQty !== null && m.stockQty <= 0
  );
  const isOutOfStockAtSupplier = primaryInStock.length === 0 && primaryOutOfStock.length > 0;
  const oosMatches = primaryOutOfStock;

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

  const exactHigher = matches.filter(
    (m) =>
      m.matchType === "exact" && m.price !== null && ourCost > 0 && m.priceRelation === "higher"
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

  const sortedAlternatives = matches
    .filter((m) => m.matchType !== "exact" && (m.stockQty === null || m.stockQty > 0))
    .sort((a, b) => {
      const priceA = a.price ?? Number.POSITIVE_INFINITY;
      const priceB = b.price ?? Number.POSITIVE_INFINITY;
      if (priceA !== priceB) return priceA - priceB;
      return b.matchScore - a.matchScore;
    });

  if (sortedAlternatives.length > 0) {
    tags.push({
      key: "sup-alternatives",
      label: `Supplier alternatives (${sortedAlternatives.length})`,
      className:
        "bg-teal-100 text-teal-800 hover:bg-teal-200 dark:bg-teal-950/70 dark:text-teal-300 dark:hover:bg-teal-900/70",
      title:
        "In-stock cross-brand or substitute items from supplier XML feeds (cheapest first). Click to view or order.",
      panelTitle: "Supplier Alternatives — Cross-Brand / Substitute Matches (Cheapest First)",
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

export interface ItemOrderState {
  tags: SupplierTag[];
  isOutOfStockAtSupplier: boolean;
  sortedAlternatives: SupplierMatch[];
  bestAlternative: SupplierMatch | null;
  hasAutoAlternativeOrder: boolean;
  getAutoAltQty: (m: SupplierMatch) => number;
  getEffectiveAltQty: (m: SupplierMatch) => number;
  orderedAlternatives: { match: SupplierMatch; qty: number }[];
  hasOrderedAlternative: boolean;
}

export function computeItemOrderState(
  item: StockRowItem,
  altQtyOverrides: Record<string, number>
): ItemOrderState {
  const supplierMatches = item.supplierMatches ?? [];
  const { tags, isOutOfStockAtSupplier, sortedAlternatives } = buildSupplierTags(
    supplierMatches,
    item.cost
  );
  const bestAlternative =
    isOutOfStockAtSupplier && sortedAlternatives.length > 0
      ? (sortedAlternatives.find((m) => m.stockQty !== null && m.stockQty > 0) ?? null)
      : null;
  const hasAutoAlternativeOrder = Boolean(bestAlternative && item.recommendedQty > 0);
  const getAutoAltQty = (m: SupplierMatch): number => {
    const canOrder = m.stockQty !== null && m.stockQty > 0;
    if (!canOrder) return 0;
    const isBest = Boolean(
      hasAutoAlternativeOrder &&
      bestAlternative &&
      m.supplierName === bestAlternative.supplierName &&
      m.sku === bestAlternative.sku
    );
    return isBest ? item.recommendedQty : 0;
  };
  const getEffectiveAltQty = (m: SupplierMatch): number => {
    const canOrder = m.stockQty !== null && m.stockQty > 0;
    if (!canOrder) return 0;
    const autoQty = getAutoAltQty(m);
    return altQtyOverrides[getAltOverrideKey(item.itemNo, m)] ?? autoQty;
  };
  const orderedAlternatives = sortedAlternatives
    .map((m) => ({ match: m, qty: getEffectiveAltQty(m) }))
    .filter((entry) => entry.qty > 0);
  const hasOrderedAlternative = orderedAlternatives.length > 0;

  return {
    tags,
    isOutOfStockAtSupplier,
    sortedAlternatives,
    bestAlternative,
    hasAutoAlternativeOrder,
    getAutoAltQty,
    getEffectiveAltQty,
    orderedAlternatives,
    hasOrderedAlternative,
  };
}

export interface GroupSalesSeries {
  monthlySales: number[];
  averageSales: number;
  outlierIndices: number[];
}

/**
 * Sum monthly sales across all members of a catalog group so every slide
 * in the deck displays the combined group demand trend.
 */
export function computeGroupSalesSeries(members: StockRowItem[]): GroupSalesSeries {
  if (members.length === 0) {
    return { monthlySales: [], averageSales: 0, outlierIndices: [] };
  }
  const periodCount = Math.max(0, ...members.map((m) => m.monthlySales.length));
  const monthlySales = Array.from({ length: periodCount }, (_, idx) => {
    const sum = members.reduce((acc, m) => acc + (m.monthlySales[idx] ?? 0), 0);
    return Math.round(sum * 100) / 100;
  });
  const averageSales = members.reduce((acc, m) => acc + m.averageSales, 0);
  return { monthlySales, averageSales, outlierIndices: [] };
}

export type DeckSlide =
  | {
      kind: "original";
      key: string;
      item: StockRowItem;
      effectivePrice: number;
      deckIndex: number;
    }
  | {
      kind: "variant";
      key: string;
      item: StockRowItem;
      effectivePrice: number;
      deckIndex: number;
    }
  | {
      kind: "supplier-alt";
      key: string;
      parentItem: StockRowItem;
      match: SupplierMatch;
      effectivePrice: number;
      deckIndex: number;
    };

export interface CardDeckModel {
  isGrouped: boolean;
  headerLabel: string;
  slides: DeckSlide[];
  recommendedTotal: number;
  actualOrderedTotal: number;
  hasAnyOrderedAlt: boolean;
  groupTotalStock: number;
  groupTotalAvg: number;
  salesSeries: GroupSalesSeries;
}

export function buildCardDeck(
  entry: CatalogTableEntry,
  altQtyOverrides: Record<string, number>
): CardDeckModel {
  const isGrouped = entry.kind === "group";
  const members = isGrouped ? entry.members : [entry.item];
  const primary = members[0];
  const headerLabel = isGrouped ? entry.label : primary.itemNo;

  const originalSlide: DeckSlide = {
    kind: "original",
    key: `orig::${primary.itemNo}`,
    item: primary,
    effectivePrice: primary.cost > 0 ? primary.cost : Number.POSITIVE_INFINITY,
    deckIndex: 0,
  };

  const altSlides: DeckSlide[] = [];

  // Remaining catalog variants in the group
  for (let i = 1; i < members.length; i++) {
    const v = members[i];
    altSlides.push({
      kind: "variant",
      key: `var::${v.itemNo}`,
      item: v,
      effectivePrice: v.cost > 0 ? v.cost : Number.POSITIVE_INFINITY,
      deckIndex: 0,
    });
  }

  // Deduplicated supplier alternatives across all members of this entry
  const memberStates = new Map<string, ItemOrderState>();
  const altByDedupeKey = new Map<
    string,
    {
      parentItem: StockRowItem;
      match: SupplierMatch;
      qty: number;
      isOosParent: boolean;
    }
  >();

  for (const m of members) {
    const state = computeItemOrderState(m, altQtyOverrides);
    memberStates.set(m.itemNo, state);
    for (const alt of state.sortedAlternatives) {
      const dedupeKey = `${alt.supplierName.trim().toLowerCase()}::${alt.sku.trim().toUpperCase()}`;
      const qty = state.getEffectiveAltQty(alt);
      const existing = altByDedupeKey.get(dedupeKey);
      if (
        !existing ||
        (qty > 0 && existing.qty === 0) ||
        (state.isOutOfStockAtSupplier && !existing.isOosParent)
      ) {
        altByDedupeKey.set(dedupeKey, {
          parentItem: m,
          match: alt,
          qty,
          isOosParent: state.isOutOfStockAtSupplier,
        });
      }
    }
  }

  for (const { parentItem, match } of altByDedupeKey.values()) {
    altSlides.push({
      kind: "supplier-alt",
      key: `alt::${parentItem.itemNo}::${match.supplierName}::${match.sku}`,
      parentItem,
      match,
      effectivePrice:
        match.price !== null && match.price > 0 ? match.price : Number.POSITIVE_INFINITY,
      deckIndex: 0,
    });
  }

  // Sort all alternatives strictly cheapest -> most expensive
  altSlides.sort((a, b) => {
    if (a.effectivePrice !== b.effectivePrice) {
      return a.effectivePrice - b.effectivePrice;
    }
    if (a.kind !== b.kind) {
      return a.kind === "variant" ? -1 : 1;
    }
    return a.key.localeCompare(b.key);
  });

  const slides: DeckSlide[] = [originalSlide, ...altSlides].map((s, idx) => ({
    ...s,
    deckIndex: idx,
  }));

  const recommendedTotal = isGrouped
    ? entry.totalCalculatedRecommended
    : (primary.calculatedRecommendedQty ?? primary.recommendedQty);

  let actualOrderedTotal = 0;
  let hasAnyOrderedAlt = false;
  for (const m of members) {
    const state = memberStates.get(m.itemNo)!;
    if (!state.isOutOfStockAtSupplier) {
      actualOrderedTotal += m.recommendedQty;
    }
    for (const ordered of state.orderedAlternatives) {
      actualOrderedTotal += ordered.qty;
      hasAnyOrderedAlt = true;
    }
  }

  const groupTotalStock = isGrouped ? entry.totalStock : primary.inStock;
  const groupTotalAvg = isGrouped ? entry.totalAvg : primary.averageSales;
  const salesSeries = isGrouped
    ? computeGroupSalesSeries(members)
    : {
        monthlySales: primary.monthlySales,
        averageSales: primary.averageSales,
        outlierIndices: primary.outlierIndices,
      };

  return {
    isGrouped,
    headerLabel,
    slides,
    recommendedTotal,
    actualOrderedTotal,
    hasAnyOrderedAlt,
    groupTotalStock,
    groupTotalAvg,
    salesSeries,
  };
}

export function resolveDistributorPriceForRow(
  item: Pick<StockItem, "cost" | "supplierMatches">
): number {
  const matches = item.supplierMatches;
  if (!matches || matches.length === 0) return item.cost;
  const priced = matches.filter(
    (m) => m.matchType !== "alternative" && m.price !== null && m.price > 0
  );
  if (priced.length === 0) return item.cost;
  const rank = (m: SupplierMatch) =>
    (m.matchType === "exact" ? 4 : 0) +
    (m.isPrimarySupplier ? 2 : 0) +
    (m.stockQty !== null && m.stockQty > 0 ? 1 : 0);
  priced.sort((a, b) => rank(b) - rank(a));
  return priced[0].price ?? item.cost;
}

export function buildCartItemFromStockRow(
  item: StockRowItem,
  qtyOverride?: number
): AddToCartItemInput {
  const orderedQty = qtyOverride ?? item.recommendedQty;
  return {
    itemNo: item.itemNo,
    sku: item.itemNo,
    sourceItemNo: null,
    isAlternative: false,
    groupId: item.groupId,
    description: item.description,
    supplierRaw: item.supplier,
    cat: item.cat,
    unitPrice: resolveDistributorPriceForRow(item),
    inStock: item.inStock,
    averageSales: item.averageSales,
    monthlySales: item.monthlySales,
    outlierIndices: item.outlierIndices,
    margin: item.margin,
    lastPurchased: item.lastPurchased,
    lastSold: item.lastSold,
    imageUrl: item.imageUrl ?? null,
    orderedQty,
    calculatedRecommendedQty: item.calculatedRecommendedQty ?? item.recommendedQty,
  };
}

export function buildCartItemFromAltMatch(
  parentItem: StockRowItem,
  match: SupplierMatch,
  orderedQty: number,
  autoAltQty: number
): AddToCartItemInput {
  return {
    itemNo: match.sku,
    sku: match.sku,
    sourceItemNo: parentItem.itemNo,
    isAlternative: true,
    groupId: parentItem.groupId,
    description: match.description,
    supplierRaw: match.supplierName,
    cat: parentItem.cat,
    unitPrice: match.price ?? 0,
    inStock: 0,
    averageSales: parentItem.averageSales,
    monthlySales: parentItem.monthlySales,
    outlierIndices: parentItem.outlierIndices,
    margin: parentItem.margin,
    lastPurchased: "",
    lastSold: "",
    imageUrl: match.imageUrl ?? null,
    orderedQty,
    calculatedRecommendedQty: autoAltQty,
  };
}

export function buildCartItemFromNewSupplierItem(
  item: NewSupplierItem,
  orderedQty: number
): AddToCartItemInput {
  return {
    itemNo: item.sku,
    sku: item.sku,
    sourceItemNo: null,
    isAlternative: false,
    isNewItem: true,
    groupId: null,
    description: item.description,
    supplierRaw: item.supplierName,
    cat: item.category || "—",
    unitPrice: item.price ?? 0,
    inStock: 0,
    averageSales: 0,
    monthlySales: [],
    outlierIndices: [],
    margin: 0,
    lastPurchased: "",
    lastSold: "",
    imageUrl: item.imageUrl ?? null,
    orderedQty,
    calculatedRecommendedQty: 0,
  };
}

export function buildCartItemsFromDeck(
  deck: CardDeckModel,
  altQtyOverrides: Record<string, number>
): AddToCartItemInput[] {
  const result: AddToCartItemInput[] = [];
  for (const slide of deck.slides) {
    if (slide.kind === "supplier-alt") {
      const state = computeItemOrderState(slide.parentItem, altQtyOverrides);
      const qty = state.getEffectiveAltQty(slide.match);
      if (qty > 0) {
        result.push(
          buildCartItemFromAltMatch(
            slide.parentItem,
            slide.match,
            qty,
            state.getAutoAltQty(slide.match)
          )
        );
      }
    } else {
      const state = computeItemOrderState(slide.item, altQtyOverrides);
      if (!state.isOutOfStockAtSupplier && slide.item.recommendedQty > 0) {
        result.push(buildCartItemFromStockRow(slide.item));
      }
    }
  }
  return result;
}
