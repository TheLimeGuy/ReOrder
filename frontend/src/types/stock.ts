export interface StockItem {
  itemNo: string;
  description: string;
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

export interface AnalyzeResponse {
  items: StockItem[];
  totalCount: number;
  reorderCount: number;
  suppliers: string[];
  categories: string[];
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

export type PageSizeOption = number | "all";

export type SortDirection = "asc" | "desc";
