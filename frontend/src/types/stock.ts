export interface SupplierMatch {
  supplierName: string;
  sku: string;
  description: string;
  price: number | null;
  stockQty: number | null;
  stockBreakdown: string | null;
  eta: string | null;
  url: string | null;
  imageUrl?: string | null;
  matchType: "exact" | "fuzzy" | "alternative";
  matchScore: number;
  priceRelation: "cheaper" | "higher" | "equal" | "unknown";
  isPrimarySupplier: boolean;
}

export interface NewSupplierItem {
  supplierName: string;
  supplierKey: string;
  sku: string;
  vendorCode?: string | null;
  brand?: string | null;
  description: string;
  price: number | null;
  stockQty: number | null;
  stockBreakdown: string | null;
  eta: string | null;
  url: string | null;
  imageUrl?: string | null;
  category?: string | null;
  matchScore: number;
}

export interface XmlSearchResponse {
  items: NewSupplierItem[];
  totalMatches: number;
  truncated: boolean;
}

export type ConnectorAuthMode = "none" | "bearer" | "api_key_header" | "basic";

export interface SupplierConnectorSummary {
  id: string;
  name: string;
  supplierName: string;
  connectorType: "rest_json";
  enabled: boolean;
  endpointUrl: string;
  itemsPath: string;
  fieldMapping: Record<string, string>;
  authMode: ConnectorAuthMode;
  authEnvVar: string | null;
  authHeaderName: string | null;
  authConfigured: boolean;
  cacheTtlSeconds: number;
  status: "idle" | "ok" | "error";
  itemCount: number;
  hasCachedItems: boolean;
  lastRefreshAt: string | null;
  lastError: string | null;
  createdAt: string;
  updatedAt: string;
}

export interface XmlFeedSummary {
  feedId: string;
  name: string;
  supplierName: string;
  source: "local" | "upload" | "url" | "api";
  format?: "xml" | "csv" | "api";
  detectedColumns?: Record<string, string>;
  itemCount: number;
  hasStock: boolean;
  hasPrice: boolean;
  hasImages?: boolean;
  status?: "idle" | "ok" | "error";
  lastRefreshAt?: string | null;
  lastError?: string | null;
  authConfigured?: boolean;
  cacheTtlSeconds?: number;
}

export interface StockItem {
  itemNo: string;
  description: string;
  normalizedDescription: string;
  groupId: string | null;
  groupLabel: string | null;
  groupSize: number;
  inStock: number;
  averageSales: number;
  monthlySales: number[];
  outlierIndices: number[];
  supplier: string;
  cat: string;
  cost: number;
  margin: number;
  lastPurchased: string;
  lastSold: string;
  needsOrder: boolean;
  imageUrl?: string | null;
  supplierMatches?: SupplierMatch[];
}

export interface DictionaryConfig {
  synonyms: Record<string, string>;
  typos: Record<string, string>;
  phraseReplacements: Record<string, string>;
  ignoredForGrouping: string[];
  sizePattern: string;
  brandTokens?: string[];
  exclusiveTypes: string[][];
  neverGroup: string[][];
  alwaysGroup: string[][];
}

export interface AnalyzeResponse {
  items: StockItem[];
  allItemNos?: string[];
  totalCount: number;
  reorderCount: number;
  suppliers: string[];
  categories: string[];
  dictionary: DictionaryConfig;
  loadedFeeds?: XmlFeedSummary[];
  periodLabels?: string[];
  datasetEpoch?: number;
  activeStockName?: string | null;
}

export interface DevicePosition {
  entryKey: string;
  itemNo: string;
  epoch: number;
  updatedAt?: string;
}

export interface SessionStateResponse {
  deviceId: string;
  datasetEpoch: number;
  lastResetReason: string | null;
  activeStockName: string | null;
  position: DevicePosition | null;
}

export type SortKey =
  | "itemNo"
  | "description"
  | "recommendedQty"
  | "inStock"
  | "averageSales"
  | "supplier"
  | "cat"
  | "cost"
  | "margin"
  | "lastPurchased"
  | "lastSold";

export type SortDirection = "asc" | "desc";

export type PageSizeOption = number | "all";

export type GroupPlacement = "natural" | "groups-first";

export type ViewMode = "table" | "cards";
