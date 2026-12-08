export type TicketStatus =
  | "pending_po"
  | "po_created"
  | "quote_received"
  | "dispatched"
  | "booked_in"
  | "cancelled";

export type TicketKind = "standard" | "action_required";

export type TicketDocType = "po" | "quote" | "sales_order" | "grv";

export type QuoteReconciliationMode = "replace" | "accumulate" | "finalize";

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
  receivedQty: number | null;
  qtyLoweredByQuote: boolean;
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
  documents: TicketDocument[];
  createdAt: string | null;
  updatedAt: string | null;
  cancelledAt: string | null;
  items?: OrderTicketItem[];
  events?: TicketEvent[];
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
