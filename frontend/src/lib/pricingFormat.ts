import { PricingAvailability, PricingRoundingMode } from "../types/pricing";

export const ROUNDING_MODE_OPTIONS: ReadonlyArray<{
  value: PricingRoundingMode;
  label: string;
}> = [
  { value: "exact", label: "Exact cents" },
  { value: "nearest_1", label: "Nearest R1" },
  { value: "nearest_5", label: "Nearest R5" },
  { value: "dot_99", label: "Ending in .99" },
];

export const AVAILABILITY_META: Record<
  PricingAvailability,
  { label: string; color: "success" | "info" | "failure" | "gray" }
> = {
  in_stock: { label: "In Stock", color: "success" },
  available_to_order: { label: "Available to Order", color: "info" },
  out_of_stock: { label: "Out of Stock", color: "failure" },
  on_request: { label: "On Request", color: "gray" },
};

/**
 * Deterministic ZAR formatter that avoids locale/ICU differences across browsers and tests.
 */
export function formatZarPrice(value: number | null): string {
  if (value === null || !Number.isFinite(value)) {
    return "Price on request";
  }
  const rounded = Math.round((value + Number.EPSILON) * 100) / 100;
  const fixed = rounded.toFixed(2);
  const [whole, cents] = fixed.split(".");
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `R${grouped}.${cents}`;
}

export function applyRoundingPreview(rawValue: number, mode: PricingRoundingMode): number {
  if (!Number.isFinite(rawValue) || rawValue <= 0) return 0;
  if (mode === "exact") {
    return Math.round((rawValue + Number.EPSILON) * 100) / 100;
  }
  if (mode === "nearest_1") {
    return Math.round(rawValue);
  }
  if (mode === "nearest_5") {
    return Math.round(rawValue / 5) * 5;
  }
  const cents = Math.round((rawValue + Number.EPSILON) * 100) / 100;
  if (cents <= 0) return 0;
  if (cents <= 1) return 0.99;
  const whole = Math.ceil(cents - 1e-9);
  return Math.round((whole - 0.01) * 100) / 100;
}

export function calculatePreviewPrice(
  baseExcl: number,
  marginPct: number,
  vatPct: number,
  mode: PricingRoundingMode
): number | null {
  if (
    !Number.isFinite(baseExcl) ||
    baseExcl <= 0 ||
    !Number.isFinite(marginPct) ||
    marginPct < 0 ||
    !Number.isFinite(vatPct) ||
    vatPct < 0
  ) {
    return null;
  }
  const withMargin = baseExcl * (1 + marginPct / 100);
  const inclVat = withMargin * (1 + vatPct / 100);
  return applyRoundingPreview(inclVat, mode);
}
