import {
  CartResponse,
  OrdersDashboardResponse,
  OrderTicket,
} from "../types/orders";
import { AnalyzeResponse, DictionaryConfig, StockItem } from "../types/stock";

export const EMPTY_DICTIONARY: DictionaryConfig = {
  synonyms: {},
  typos: {},
  phraseReplacements: {},
  ignoredForGrouping: [],
  sizePattern: "\\b\\d+(?:gb|tb|m)\\b",
  brandTokens: ["sandisk", "kingston"],
  exclusiveTypes: [],
  neverGroup: [],
  alwaysGroup: [],
};

export function makeStockItem(overrides: Partial<StockItem> = {}): StockItem {
  return {
    itemNo: "ITEM-1",
    description: "SanDisk 64GB USB Flash Drive",
    normalizedDescription: "sandisk 64gb usb flash drive",
    groupId: null,
    groupLabel: null,
    groupSize: 1,
    inStock: 1,
    averageSales: 5,
    monthlySales: [5, 5, 5, 5, 5, 5],
    outlierIndices: [],
    supplier: "Supplier A",
    cat: "FD",
    cost: 100,
    margin: 25,
    lastPurchased: "2026-10-01",
    lastSold: "2026-11-01",
    needsOrder: true,
    imageUrl: null,
    supplierMatches: [],
    ...overrides,
  };
}

export function makeAnalyzeResponse(
  items: StockItem[] = [makeStockItem()]
): AnalyzeResponse {
  return {
    items,
    allItemNos: items.map((i) => i.itemNo),
    totalCount: items.length,
    reorderCount: items.filter((i) => i.needsOrder).length,
    suppliers: Array.from(new Set(items.map((i) => i.supplier))),
    categories: Array.from(new Set(items.map((i) => i.cat))),
    dictionary: EMPTY_DICTIONARY,
    loadedFeeds: [],
    periodLabels: ["P1", "P2", "P3", "P4", "P5", "P6"],
    datasetEpoch: 1,
    activeStockName: "STOCKLEVELINFO.TXT",
  };
}

export const EMPTY_CART_RESPONSE: CartResponse = {
  suppliers: [],
  items: [],
  totalItems: 0,
  totalUnits: 0,
  totalCost: 0,
  onOrderConflicts: [],
  statusIndex: {
    inCartByKey: {},
    onOrderByKey: {},
    duplicateSkus: {},
  },
};

export const EMPTY_ORDERS_RESPONSE: OrdersDashboardResponse = {
  actionRequired: [],
  activeByStage: {
    pending_po: [],
    po_created: [],
    quote_received: [],
    dispatched: [],
  },
  bookedIn: [],
  cancelled: [],
  allOnOrderSummary: {
    ticketCount: 0,
    itemCount: 0,
    totalUnits: 0,
    totalCost: 0,
  },
  supplierOnOrderSummaries: [],
  statusIndex: {
    inCartByKey: {},
    onOrderByKey: {},
    duplicateSkus: {},
  },
};

export function makeOrderTicket(overrides: Partial<OrderTicket> = {}): OrderTicket {
  return {
    id: 42,
    ticketNumber: "ORD-0042",
    ticketKind: "standard",
    supplierKey: "suppliera",
    supplierDisplay: "Supplier A",
    status: "po_created",
    poNumber: "PO-42",
    parentTicketId: null,
    actionReason: null,
    resolved: false,
    resolvedAt: null,
    resolvedNote: null,
    cancelledAt: null,
    totalShortfallUnits: 0,
    createdAt: "2026-12-01T10:00:00Z",
    updatedAt: "2026-12-01T10:00:00Z",
    itemCount: 1,
    totalUnits: 4,
    totalCost: 400,
    hasDuplicateSkus: false,
    hasLoweredQty: false,
    hasOverRecommended: false,
    documents: [],
    items: [
      {
        id: 1,
        ticketId: 42,
        ticketNumber: "ORD-0042",
        ticketStatus: "po_created",
        supplierKey: "suppliera",
        supplierDisplay: "Supplier A",
        itemNo: "ITEM-1",
        sku: "ITEM-1",
        exportItemNo: "ITEM-1",
        groupId: null,
        description: "SanDisk 64GB USB Flash Drive",
        supplierRaw: "Supplier A",
        cat: "FD",
        unitPrice: 100,
        inStock: 1,
        averageSales: 5,
        monthlySales: [5, 5, 5, 5, 5, 5],
        outlierIndices: [],
        margin: 25,
        lastPurchased: "2026-10-01",
        lastSold: "2026-11-01",
        calculatedRecommendedQty: 4,
        originalOrderedQty: 4,
        currentQty: 4,
        quotedQty: null,
        salesOrderQty: null,
        receivedQty: null,
        qtyLoweredByQuote: false,
        sourceItemNo: "ITEM-1",
        isAlternative: false,
        isNewItem: false,
        needsStockImport: false,
        isSameBrandDuplicate: false,
        skuTooLong: false,
        isOverRecommended: false,
        doubleOrderConfirmed: false,
        confirmedBy: null,
        isSpecialOrder: false,
        confirmedAt: null,
        shortfallReason: null,
        shortfallQty: 0,
        duplicateTickets: [],
      },
    ],
    discrepancies: [],
    events: [],
    ...overrides,
  };
}
