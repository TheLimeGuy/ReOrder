export const QTY_OVERRIDES_STORAGE_KEY = "reorder-qty-overrides";

export interface QtyOverridesPayload {
  recommended: Record<string, number>;
  alt: Record<string, number>;
  newItem: Record<string, number>;
}

const FORBIDDEN_KEYS = new Set(["__proto__", "constructor", "prototype"]);

function sanitizeQtyMap(raw: unknown): Record<string, number> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return {};
  }
  const clean: Record<string, number> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (
      typeof key === "string" &&
      key.length > 0 &&
      !FORBIDDEN_KEYS.has(key) &&
      typeof value === "number" &&
      Number.isFinite(value) &&
      value >= 0
    ) {
      clean[key] = Math.round(value);
    }
  }
  return clean;
}

/**
 * Load persisted Recommended Qty and alternative qty overrides from localStorage.
 * Falls back to empty maps on missing, malformed, or inaccessible storage.
 */
export function loadQtyOverrides(): QtyOverridesPayload {
  try {
    const raw = localStorage.getItem(QTY_OVERRIDES_STORAGE_KEY);
    if (!raw) return { recommended: {}, alt: {}, newItem: {} };
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { recommended: {}, alt: {}, newItem: {} };
    }
    const obj = parsed as Record<string, unknown>;
    return {
      recommended: sanitizeQtyMap(obj.recommended),
      alt: sanitizeQtyMap(obj.alt),
      newItem: sanitizeQtyMap(obj.newItem),
    };
  } catch {
    return { recommended: {}, alt: {}, newItem: {} };
  }
}

/**
 * Persist Recommended Qty, alternative qty, and new-item qty overrides to localStorage.
 * Removes the storage key when all maps are empty.
 */
export function saveQtyOverrides(
  recommended: Record<string, number>,
  alt: Record<string, number>,
  newItem: Record<string, number> = {}
): void {
  try {
    if (
      Object.keys(recommended).length === 0 &&
      Object.keys(alt).length === 0 &&
      Object.keys(newItem).length === 0
    ) {
      localStorage.removeItem(QTY_OVERRIDES_STORAGE_KEY);
      return;
    }
    localStorage.setItem(
      QTY_OVERRIDES_STORAGE_KEY,
      JSON.stringify({ recommended, alt, newItem })
    );
  } catch {
    // Ignore storage quota or access errors
  }
}

/**
 * Remove all persisted quantity overrides from localStorage.
 */
export function clearQtyOverrides(): void {
  try {
    localStorage.removeItem(QTY_OVERRIDES_STORAGE_KEY);
  } catch {
    // Ignore storage access errors
  }
}

/**
 * Drop overrides whose itemNo is no longer present in the catalog,
 * and prune newItem overrides whose supplier feed was removed or whose SKU
 * has since been added to the local catalog.
 * Preserves original object references when nothing changed.
 */
export function pruneStaleQtyOverrides(
  recommended: Record<string, number>,
  alt: Record<string, number>,
  validItemNos: Set<string>,
  newItem: Record<string, number> = {},
  validFeedSuppliers?: Set<string>
): {
  recommended: Record<string, number>;
  alt: Record<string, number>;
  newItem: Record<string, number>;
  changed: boolean;
} {
  let recChanged = false;
  const nextRecommended: Record<string, number> = {};
  for (const [itemNo, qty] of Object.entries(recommended)) {
    if (validItemNos.has(itemNo)) {
      nextRecommended[itemNo] = qty;
    } else {
      recChanged = true;
    }
  }

  let altChanged = false;
  const nextAlt: Record<string, number> = {};
  for (const [altKey, qty] of Object.entries(alt)) {
    const sepIdx = altKey.indexOf("::");
    const itemNo = sepIdx >= 0 ? altKey.slice(0, sepIdx) : altKey;
    if (validItemNos.has(itemNo)) {
      nextAlt[altKey] = qty;
    } else {
      altChanged = true;
    }
  }

  let newItemChanged = false;
  const nextNewItem: Record<string, number> = {};
  for (const [newKey, qty] of Object.entries(newItem)) {
    const sepIdx = newKey.indexOf("::");
    if (sepIdx < 0) {
      newItemChanged = true;
      continue;
    }
    const supplierName = newKey.slice(0, sepIdx);
    const sku = newKey.slice(sepIdx + 2);
    const supplierValid =
      validFeedSuppliers === undefined || validFeedSuppliers.has(supplierName);
    const alreadyInCatalog = validItemNos.has(sku);
    if (supplierValid && !alreadyInCatalog && sku.length > 0) {
      nextNewItem[newKey] = qty;
    } else {
      newItemChanged = true;
    }
  }

  return {
    recommended: recChanged ? nextRecommended : recommended,
    alt: altChanged ? nextAlt : alt,
    newItem: newItemChanged ? nextNewItem : newItem,
    changed: recChanged || altChanged || newItemChanged,
  };
}
