import { AddToCartItemInput, ItemPendingStatus } from "../types/orders";
import { StockItem, SupplierMatch } from "../types/stock";
import { resolveDistributorPriceForRow } from "./stockViewHelpers";

export const MAX_FREE_DELIVERY_MIN = 100_000_000;

const SUPPLIER_SUFFIX_RE =
  /(?:\(\s*pty\s*\)\s*ltd\.?|\b(?:pty|ptd)\s*ltd\.?|\bconsignment\s+account\b|\bconsignment\b|\brage\s+stock\b|\bdistribution\b|\blimited\b|\bcc\b)/gi;
const SUPPLIER_QUALIFIER_RE = /^(.{4,}?)\s+\b(?:africa|micro)\b(.*)$/i;

function stripEdgePunctuation(value: string): string {
  return value.replace(/^[\s,.-]+|[\s,.-]+$/g, "");
}

/**
 * Normalize a raw supplier string into `{ supplierKey, supplierDisplay }`,
 * matching backend `_normalize_supplier_for_export` in `backend/app/reorder.py`.
 */
export function normalizeSupplierKeyAndDisplay(rawSupplier: string): {
  supplierKey: string;
  supplierDisplay: string;
} {
  const cleaned = rawSupplier.trim();
  if (!cleaned || cleaned === "—") {
    return { supplierKey: "unknownsupplier", supplierDisplay: "Unknown Supplier" };
  }

  let name = stripEdgePunctuation(cleaned.replace(SUPPLIER_SUFFIX_RE, " ").replace(/\s+/g, " "));

  while (true) {
    const match = SUPPLIER_QUALIFIER_RE.exec(name);
    if (!match) break;
    name = stripEdgePunctuation(`${match[1]} ${match[2]}`.replace(/\s+/g, " "));
  }

  const display = name || cleaned;
  const key = display.toLowerCase().replace(/[^a-z0-9]+/g, "") || "unknownsupplier";
  return { supplierKey: key, supplierDisplay: display };
}

export interface FreeDeliveryStatus {
  hasMinimum: boolean;
  minimum: number | null;
  currentTotal: number;
  remaining: number;
  progressPct: number;
  isMet: boolean;
}

export function computeFreeDeliveryStatus(
  currentTotal: number,
  minimum: number | null | undefined
): FreeDeliveryStatus {
  const safeTotal = Number.isFinite(currentTotal) && currentTotal > 0 ? currentTotal : 0;
  if (minimum === null || minimum === undefined || !Number.isFinite(minimum) || minimum < 0) {
    return {
      hasMinimum: false,
      minimum: null,
      currentTotal: safeTotal,
      remaining: 0,
      progressPct: 0,
      isMet: false,
    };
  }
  const safeMin = Math.round(minimum * 100) / 100;
  if (safeMin === 0) {
    return {
      hasMinimum: true,
      minimum: 0,
      currentTotal: safeTotal,
      remaining: 0,
      progressPct: 100,
      isMet: true,
    };
  }
  const remaining = Math.max(0, Math.round((safeMin - safeTotal) * 100) / 100);
  const isMet = remaining <= 0;
  const progressPct = isMet ? 100 : Math.min(99, Math.max(0, (safeTotal / safeMin) * 100));
  return {
    hasMinimum: true,
    minimum: safeMin,
    currentTotal: safeTotal,
    remaining,
    progressPct,
    isMet,
  };
}

export function validateFreeDeliveryMinInput(
  raw: string
): { valid: true; value: number } | { valid: false; error: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { valid: false, error: "Enter a non-negative amount or use Clear." };
  }
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) {
    return { valid: false, error: "Amount must be a finite number." };
  }
  if (parsed < 0) {
    return { valid: false, error: "Minimum cannot be negative." };
  }
  if (parsed > MAX_FREE_DELIVERY_MIN) {
    return { valid: false, error: `Minimum cannot exceed ${MAX_FREE_DELIVERY_MIN}.` };
  }
  return { valid: true, value: Math.round(parsed * 100) / 100 };
}

export type SupplierFeedStockState = "in_stock" | "out_of_stock" | "unknown";

export interface TopUpSuggestionCandidate {
  item: StockItem;
  supplierKey: string;
  unitPrice: number;
  stockCoverMonths: number | null;
  supplierStockState: SupplierFeedStockState;
  supplierStockQty: number | null;
  suggestedQty: number;
  targetQty: number;
  inCartQty: number;
  onOrderQty: number;
  totalQueuedQty: number;
  isPartiallyOnOrder: boolean;
  isZeroStock: boolean;
  urgencyLabel: "Out of stock" | "Needs order" | "Low cover" | "Restock";
  urgencyColor: "failure" | "warning" | "info" | "gray";
  lineSubtotal: number;
}

function resolveSupplierStockState(
  matches: SupplierMatch[] | undefined,
  targetSupplierKey: string
): { state: SupplierFeedStockState; qty: number | null } {
  if (!matches || matches.length === 0) {
    return { state: "unknown", qty: null };
  }
  const relevant = matches.filter((m) => {
    if (m.matchType === "alternative") return false;
    const matchKey = normalizeSupplierKeyAndDisplay(m.supplierName).supplierKey;
    return matchKey === targetSupplierKey || m.isPrimarySupplier;
  });
  const withStock = relevant.filter((m) => m.stockQty !== null && Number.isFinite(m.stockQty));
  if (withStock.length === 0) {
    return { state: "unknown", qty: null };
  }
  const maxQty = Math.max(...withStock.map((m) => m.stockQty as number));
  if (maxQty > 0) {
    return { state: "in_stock", qty: maxQty };
  }
  return { state: "out_of_stock", qty: 0 };
}

function stockStateRank(state: SupplierFeedStockState): number {
  if (state === "in_stock") return 0;
  if (state === "unknown") return 1;
  return 2;
}

export interface RankTopUpOptions {
  coverMonths?: number;
  limit?: number;
}

/**
 * Rank urgent top-up candidates for a single normalized supplier cart.
 *
 * - Excludes items from other suppliers, dead items (0 avg sales and not needing order),
 *   items with no positive unit price, and items already fully queued in cart / on order.
 * - Prefers items confirmed in stock in supplier XML/CSV feeds over unknown or OOS items.
 * - Ranks by urgency: needsOrder, zero stock, lowest stock cover (`inStock / averageSales`),
 *   then highest monthly sales velocity.
 */
export function rankTopUpSuggestions(
  stockItems: StockItem[],
  targetSupplierKey: string,
  getPendingStatus: (itemNo: string, sku?: string) => ItemPendingStatus,
  options: RankTopUpOptions = {}
): TopUpSuggestionCandidate[] {
  const coverMonths =
    options.coverMonths !== undefined &&
    Number.isFinite(options.coverMonths) &&
    options.coverMonths > 0
      ? options.coverMonths
      : 1;

  const candidates: TopUpSuggestionCandidate[] = [];

  for (const item of stockItems) {
    const { supplierKey } = normalizeSupplierKeyAndDisplay(item.supplier);
    if (supplierKey !== targetSupplierKey) continue;

    const inStock = Number.isFinite(item.inStock) ? item.inStock : 0;
    const averageSales = Number.isFinite(item.averageSales) ? item.averageSales : 0;
    const needsOrder = Boolean(item.needsOrder);

    if (!needsOrder && averageSales <= 0) continue;

    const unitPrice = resolveDistributorPriceForRow(item);
    if (!Number.isFinite(unitPrice) || unitPrice <= 0) continue;

    let targetQty: number;
    if (needsOrder) {
      targetQty = Math.max(1, Math.round(averageSales * coverMonths - inStock));
    } else {
      const nextBuffer = Math.round(averageSales * (coverMonths + 1) - inStock);
      targetQty = nextBuffer > 0 ? nextBuffer : Math.max(1, Math.round(averageSales));
    }

    const pending = getPendingStatus(item.itemNo, item.itemNo);
    const inCartQty = Math.max(0, pending.inCartQty);
    const onOrderQty = Math.max(0, pending.onOrderQty);
    const totalQueuedQty = inCartQty + onOrderQty;

    if (totalQueuedQty >= targetQty) continue;

    const suggestedQty = targetQty - totalQueuedQty;
    const stockCoverMonths = averageSales > 0 ? Math.max(0, inStock) / averageSales : null;
    const isZeroStock = inStock <= 0;
    const { state: supplierStockState, qty: supplierStockQty } = resolveSupplierStockState(
      item.supplierMatches,
      targetSupplierKey
    );

    let urgencyLabel: TopUpSuggestionCandidate["urgencyLabel"];
    let urgencyColor: TopUpSuggestionCandidate["urgencyColor"];
    if (isZeroStock) {
      urgencyLabel = "Out of stock";
      urgencyColor = "failure";
    } else if (needsOrder) {
      urgencyLabel = "Needs order";
      urgencyColor = "warning";
    } else if (stockCoverMonths !== null && stockCoverMonths <= coverMonths + 1) {
      urgencyLabel = "Low cover";
      urgencyColor = "info";
    } else {
      urgencyLabel = "Restock";
      urgencyColor = "gray";
    }

    candidates.push({
      item,
      supplierKey,
      unitPrice,
      stockCoverMonths,
      supplierStockState,
      supplierStockQty,
      suggestedQty,
      targetQty,
      inCartQty,
      onOrderQty,
      totalQueuedQty,
      isPartiallyOnOrder: onOrderQty > 0,
      isZeroStock,
      urgencyLabel,
      urgencyColor,
      lineSubtotal: Math.round(suggestedQty * unitPrice * 100) / 100,
    });
  }

  candidates.sort((a, b) => {
    const stockDiff = stockStateRank(a.supplierStockState) - stockStateRank(b.supplierStockState);
    if (stockDiff !== 0) return stockDiff;

    const needsDiff = (a.item.needsOrder ? 0 : 1) - (b.item.needsOrder ? 0 : 1);
    if (needsDiff !== 0) return needsDiff;

    const zeroDiff = (a.isZeroStock ? 0 : 1) - (b.isZeroStock ? 0 : 1);
    if (zeroDiff !== 0) return zeroDiff;

    const coverA = a.stockCoverMonths ?? Number.POSITIVE_INFINITY;
    const coverB = b.stockCoverMonths ?? Number.POSITIVE_INFINITY;
    if (coverA !== coverB) return coverA - coverB;

    const avgDiff = (b.item.averageSales || 0) - (a.item.averageSales || 0);
    if (avgDiff !== 0) return avgDiff;

    return a.item.itemNo.localeCompare(b.item.itemNo);
  });

  if (options.limit !== undefined && options.limit >= 0) {
    return candidates.slice(0, options.limit);
  }
  return candidates;
}

export function buildTopUpCartItem(
  candidate: TopUpSuggestionCandidate,
  orderedQty: number,
  coverMonths = 1
): AddToCartItemInput {
  const safeQty = Math.max(1, Math.round(orderedQty));
  const safeCover = Number.isFinite(coverMonths) && coverMonths > 0 ? coverMonths : 1;
  const calculatedRecommendedQty = Math.max(
    0,
    Math.round(candidate.item.averageSales * safeCover - candidate.item.inStock)
  );
  return {
    itemNo: candidate.item.itemNo,
    sku: candidate.item.itemNo,
    sourceItemNo: null,
    isAlternative: false,
    groupId: candidate.item.groupId,
    description: candidate.item.description,
    supplierRaw: candidate.item.supplier,
    cat: candidate.item.cat,
    unitPrice: candidate.unitPrice,
    inStock: candidate.item.inStock,
    averageSales: candidate.item.averageSales,
    monthlySales: candidate.item.monthlySales,
    outlierIndices: candidate.item.outlierIndices,
    margin: candidate.item.margin,
    lastPurchased: candidate.item.lastPurchased,
    lastSold: candidate.item.lastSold,
    imageUrl: candidate.item.imageUrl ?? null,
    orderedQty: safeQty,
    calculatedRecommendedQty,
  };
}
