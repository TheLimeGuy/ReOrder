export type PricingRoundingMode = "exact" | "nearest_1" | "nearest_5" | "dot_99";

export type PricingAvailability = "in_stock" | "available_to_order" | "out_of_stock" | "on_request";

export type PricingSortOption = "description" | "sku" | "category" | "price_asc" | "price_desc";

export interface PublicPricingItem {
  sku: string;
  description: string;
  category: string;
  imageUrl: string | null;
  availability: PricingAvailability;
  priceInclVat: number | null;
}

export interface PublicPricingResponse {
  items: PublicPricingItem[];
  categories: string[];
  totalItems: number;
  page: number;
  pageSize: number;
  totalPages: number;
  vatPct: number;
  currency: string;
}

export interface PricingSettings {
  vatPct: number;
  defaultMarginPct: number;
  categoryMargins: Record<string, number>;
  roundingMode: PricingRoundingMode;
}

export interface PricingSettingsResponse {
  settings: PricingSettings;
  categories: string[];
  roundingModes: PricingRoundingMode[];
}
