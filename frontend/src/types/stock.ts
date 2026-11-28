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
}

export interface DictionaryConfig {
  synonyms: Record<string, string>;
  typos: Record<string, string>;
  phraseReplacements: Record<string, string>;
  ignoredForGrouping: string[];
  sizePattern: string;
  exclusiveTypes: string[][];
  neverGroup: string[][];
  alwaysGroup: string[][];
}

export interface AnalyzeResponse {
  items: StockItem[];
  totalCount: number;
  reorderCount: number;
  suppliers: string[];
  categories: string[];
  dictionary: DictionaryConfig;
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
