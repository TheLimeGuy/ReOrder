export type TicketStatus =
  "pending_po" | "po_created" | "quote_received" | "dispatched" | "booked_in" | "cancelled";

export type TicketKind = "standard" | "action_required";

export type TicketDocType = "po" | "quote" | "sales_order" | "grv";

export type QuoteReconciliationMode = "replace" | "accumulate" | "finalize";

export type DiscrepancyType =
  | "qty_shortfall"
  | "qty_overage"
  | "price_increase"
  | "price_decrease"
  | "missing_item"
  | "unexpected_item";

export type DeliveryStatus =
  | "booked_in"
  | "on_so_not_booked_in"
  | "dispatched_awaiting_delivery"
  | "backordered"
  | "missing_from_so";

export interface SalesOrderSourceRef {
  documentId: number;
  sequenceNumber: number | null;
  label: string | null;
  filename: string;
  qty: number;
  backorderNote: string | null;
}

export interface TicketDeliverySummary {
  bookedInCount: number;
  onSoNotBookedInCount: number;
  dispatchedAwaitingCount: number;
  backorderedCount: number;
  missingFromSoCount: number;
  undeliveredItemCount?: number;
  undeliveredUnitCount?: number;
}

export interface TicketDiscrepancy {
  id: number;
  ticketId: number;
  ticketItemId: number | null;
  documentId: number | null;
  docType: "quote" | "sales_order";
  discrepancyType: DiscrepancyType;
  rawSku: string | null;
  description: string | null;
  expectedQty: number | null;
  actualQty: number | null;
  expectedUnitPrice: number | null;
  actualUnitPrice: number | null;
  priceDiff: number | null;
  priceDiffPct: number | null;
  note: string | null;
  acknowledged: boolean;
  acknowledgedBy: string | null;
  acknowledgedNote: string | null;
  acknowledgedAt: string | null;
  createdAt: string | null;
  updatedAt: string | null;
}

export interface TicketDocumentLine {
  id: number;
  ticketId: number;
  documentId: number;
  ticketItemId: number | null;
  docType: "quote" | "sales_order";
  rawSku: string;
  description: string;
  qty: number;
  unitPrice: number | null;
  lineTotal: number | null;
  isUnexpected: boolean;
  matchMethod: string;
  parseConfidence: number | null;
  createdAt: string | null;
}

export interface ParsedFileSummary {
  filename: string;
  parseStatus: "parsed" | "unparseable";
  detectedLayout: string;
  lineCount: number;
  warnings: string[];
}

export interface PreviewDiscrepancyItem {
  discrepancyType: DiscrepancyType;
  expectedQty: number | null;
  actualQty: number | null;
  expectedUnitPrice: number | null;
  actualUnitPrice: number | null;
  priceDiff: number | null;
  priceDiffPct: number | null;
}

export interface ParsedMatchedItem {
  itemId: number;
  sku: string;
  description: string;
  poQty: number;
  currentQty: number;
  priorDocQty: number;
  poUnitPrice: number;
  parsedQty: number | null;
  parsedUnitPrice: number | null;
  sourceFilenames: string[];
  discrepancies: PreviewDiscrepancyItem[];
}

export interface ParsedUnmatchedLine {
  rawSku: string;
  description: string;
  qty: number;
  unitPrice: number | null;
  lineTotal: number | null;
  sourceFilename: string;
  parseConfidence: number | null;
  isFreight?: boolean;
  suggestedItemId?: number | null;
  suggestedSku?: string | null;
  matchScore?: number | null;
}

export interface ParsePreviewResponse {
  ticketId: number;
  docType: "quote" | "sales_order";
  reconciliationMode: QuoteReconciliationMode;
  files: ParsedFileSummary[];
  matchedItems: ParsedMatchedItem[];
  unmatchedLines: ParsedUnmatchedLine[];
  summary: {
    qtyShortfall: number;
    qtyOverage: number;
    priceIncrease: number;
    priceDecrease: number;
    missingItem: number;
    unexpectedItem: number;
    totalDiscrepancies: number;
  };
}

export interface UnexpectedLineInput {
  rawSku: string;
  description: string;
  qty: number;
  unitPrice?: number | null;
  lineTotal?: number | null;
  sourceFilename?: string;
  parseConfidence?: number | null;
}

export interface CartStatusLine {
  cartItemId: number;
  sku: string;
  itemNo: string;
  supplierKey: string;
  supplierDisplay: string;
  qty: number;
}

export interface OnOrderTicketRef {
  ticketId: number;
  ticketNumber: string;
  supplierKey: string;
  supplierDisplay: string;
  status: TicketStatus;
  sku: string;
  qty: number;
}

export interface DuplicateSkuRef {
  source: "cart" | "ticket";
  cartItemId?: number;
  ticketId?: number;
  ticketNumber?: string;
  supplierDisplay: string;
  status?: TicketStatus;
  qty: number;
}

export interface OrderStatusIndex {
  inCartByKey: Record<string, { totalQty: number; lines: CartStatusLine[] }>;
  onOrderByKey: Record<string, { totalQty: number; tickets: OnOrderTicketRef[] }>;
  duplicateSkus: Record<string, DuplicateSkuRef[]>;
}

export interface CartItem {
  id: number;
  itemNo: string;
  sku: string;
  sourceItemNo: string | null;
  isAlternative: boolean;
  isNewItem?: boolean;
  isSameBrandDuplicate?: boolean;
  exportItemNo?: string;
  needsStockImport?: boolean;
  skuTooLong?: boolean;
  finconCategory?: string;
  finconDescription?: string;
  groupId: string | null;
  description: string;
  supplierRaw: string;
  supplierKey: string;
  supplierDisplay: string;
  cat: string;
  unitPrice: number;
  inStock: number;
  averageSales: number;
  monthlySales: number[];
  outlierIndices: number[];
  margin: number;
  lastPurchased: string;
  lastSold: string;
  imageUrl?: string | null;
  orderedQty: number;
  calculatedRecommendedQty: number;
  isOverRecommended: boolean;
  doubleOrderConfirmed: boolean;
  confirmedBy: string | null;
  isSpecialOrder: boolean;
  confirmedAt: string | null;
  onOrderQty: number;
  onOrderTickets: OnOrderTicketRef[];
  duplicateRefs: DuplicateSkuRef[];
  createdAt: string | null;
  updatedAt: string | null;
}

export interface CartSupplierGroup {
  supplierKey: string;
  supplierDisplay: string;
  itemCount: number;
  totalUnits: number;
  totalCost: number;
  overRecommendedCount: number;
  onOrderConflictCount: number;
  newItemCount?: number;
  supplierLinkCount?: number;
  items: CartItem[];
}

export interface CartResponse {
  suppliers: CartSupplierGroup[];
  items: CartItem[];
  totalItems: number;
  totalUnits: number;
  totalCost: number;
  newItemCount?: number;
  supplierLinkCount?: number;
  onOrderConflicts: CartItem[];
  statusIndex: OrderStatusIndex;
}

export interface TicketDocument {
  id: number;
  ticketId: number;
  docType: TicketDocType;
  version: number;
  isRevision: boolean;
  label: string | null;
  sequenceNumber?: number | null;
  originalFilename: string;
  contentType: string;
  fileSize: number;
  notes: string | null;
  uploadedBy: string | null;
  uploadedAt: string | null;
  downloadUrl: string;
}

export interface TicketEvent {
  id: number;
  ticketId: number;
  eventType: string;
  fromStatus: string | null;
  toStatus: string | null;
  summary: string;
  actorName: string | null;
  createdAt: string | null;
}

export interface OrderTicketItem {
  id: number;
  ticketId: number;
  ticketNumber: string;
  ticketStatus: TicketStatus;
  supplierKey: string;
  supplierDisplay: string;
  itemNo: string;
  sku: string;
  sourceItemNo: string | null;
  isAlternative: boolean;
  isNewItem?: boolean;
  isSameBrandDuplicate?: boolean;
  exportItemNo?: string;
  needsStockImport?: boolean;
  skuTooLong?: boolean;
  finconCategory?: string;
  finconDescription?: string;
  groupId: string | null;
  description: string;
  supplierRaw: string;
  cat: string;
  unitPrice: number;
  inStock: number;
  averageSales: number;
  monthlySales: number[];
  outlierIndices: number[];
  margin: number;
  lastPurchased: string;
  lastSold: string;
  imageUrl?: string | null;
  originalOrderedQty: number;
  currentQty: number;
  quotedQty: number | null;
  salesOrderQty?: number | null;
  receivedQty: number | null;
  quotedUnitPrice?: number | null;
  salesOrderUnitPrice?: number | null;
  qtyLoweredByQuote: boolean;
  discrepancies?: TicketDiscrepancy[];
  salesOrderSources?: SalesOrderSourceRef[];
  grvQty?: number | null;
  pendingDeliveryQty?: number;
  deliveryStatus?: DeliveryStatus | null;
  calculatedRecommendedQty: number;
  isOverRecommended: boolean;
  doubleOrderConfirmed: boolean;
  confirmedBy: string | null;
  isSpecialOrder: boolean;
  confirmedAt: string | null;
  shortfallReason: string | null;
  shortfallQty: number;
  duplicateTickets: DuplicateSkuRef[];
}

export interface OrderTicket {
  id: number;
  ticketNumber: string;
  poNumber: string | null;
  supplierKey: string;
  supplierDisplay: string;
  status: TicketStatus;
  ticketKind: TicketKind;
  parentTicketId: number | null;
  actionReason: string | null;
  resolved: boolean;
  resolvedNote: string | null;
  resolvedAt: string | null;
  itemCount: number;
  totalUnits: number;
  totalCost: number;
  totalShortfallUnits: number;
  hasDuplicateSkus: boolean;
  hasLoweredQty: boolean;
  hasOverRecommended: boolean;
  newItemCount?: number;
  hasNewItems?: boolean;
  supplierLinkCount?: number;
  hasDiscrepancies?: boolean;
  unacknowledgedDiscrepancyCount?: number;
  deliverySummary?: TicketDeliverySummary;
  documents: TicketDocument[];
  createdAt: string | null;
  updatedAt: string | null;
  cancelledAt: string | null;
  items?: OrderTicketItem[];
  events?: TicketEvent[];
  discrepancies?: TicketDiscrepancy[];
  unexpectedLines?: TicketDocumentLine[];
  createdActionTicketId?: number;
}

export interface SupplierOnOrderSummary {
  supplierKey: string;
  supplierDisplay: string;
  ticketCount: number;
  itemCount: number;
  totalUnits: number;
  totalCost: number;
  hasDuplicateSkus: boolean;
}

export interface OrdersDashboardResponse {
  actionRequired: OrderTicket[];
  activeByStage: {
    pending_po: OrderTicket[];
    po_created: OrderTicket[];
    quote_received: OrderTicket[];
    dispatched: OrderTicket[];
  };
  bookedIn: OrderTicket[];
  cancelled: OrderTicket[];
  allOnOrderSummary: {
    ticketCount: number;
    itemCount: number;
    totalUnits: number;
    totalCost: number;
  };
  supplierOnOrderSummaries: SupplierOnOrderSummary[];
  statusIndex: OrderStatusIndex;
}

export interface AggregateOrderDetailResponse {
  scope: "all" | "supplier";
  supplierKey: string | null;
  supplierDisplay: string | null;
  ticketCount: number;
  totalUnits: number;
  totalCost: number;
  items: OrderTicketItem[];
}

export interface AddToOrderResponse {
  ticket: OrderTicket;
  cart: CartResponse;
  addedLineCount: number;
  mergedLineCount: number;
  addedUnits: number;
}

export interface ItemPendingStatus {
  inCartQty: number;
  onOrderQty: number;
  onOrderTickets: OnOrderTicketRef[];
  isPending: boolean;
}

export interface AddToCartItemInput {
  itemNo: string;
  sku: string;
  sourceItemNo?: string | null;
  isAlternative?: boolean;
  isNewItem?: boolean;
  groupId?: string | null;
  description: string;
  supplierRaw: string;
  cat: string;
  unitPrice: number;
  inStock: number;
  averageSales: number;
  monthlySales: number[];
  outlierIndices: number[];
  margin: number;
  lastPurchased: string;
  lastSold: string;
  imageUrl?: string | null;
  orderedQty: number;
  calculatedRecommendedQty: number;
}

export interface DoubleOrderConfirmPayload {
  confirmedBy: string;
  isSpecialOrder: boolean;
}

export interface UndoDelta {
  cartItemId: number;
  addedQty: number;
  wasCreated: boolean;
}

export interface SupplierCodeMapping {
  supplierDisplay: string;
  suppCode: string;
}

export interface StockImportDefaults {
  includeHeaderRow: boolean;
  unit: string;
  group: string;
  defaultCategory: string;
  salacc: string;
  cstacc: string;
  binloc: string;
  warant: number | null;
  minmargin: number | null;
  retailMarkupPct: number | null;
  taxcode: number;
  pstruc: number;
  serialno: "Y" | "N";
  itemtype: "0" | "1" | "2" | "3" | "4" | "5";
  negative: "Y" | "N";
  pricelist: "Y" | "N";
  seclevel: string;
  weblist: "Y" | "N";
  multiples: "Y" | "N";
  pomultiple: "Y" | "N";
  levytype: "A" | "P";
  supplierCodes: Record<string, SupplierCodeMapping>;
}

export interface StockImportDefaultsResponse {
  defaults: StockImportDefaults;
  categories: string[];
  knownSuppliers: Array<{ supplierKey: string; supplierDisplay: string }>;
}

export interface SupplierDeliveryMinimum {
  supplierKey: string;
  supplierDisplay: string;
  freeDeliveryMin: number;
  updatedAt: string | null;
}

export interface SupplierDeliveryMinimumsResponse {
  minimums: Record<string, SupplierDeliveryMinimum>;
}

export interface SupplierDeliveryMinimumMutationResponse {
  supplierKey: string;
  setting: SupplierDeliveryMinimum | null;
  minimums: Record<string, SupplierDeliveryMinimum>;
}
