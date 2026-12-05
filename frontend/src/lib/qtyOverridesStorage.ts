export const QTY_OVERRIDES_STORAGE_KEY = "reorder-qty-overrides";

export interface QtyOverridesPayload {
  recommended: Record<string, number>;
  alt: Record<string, number>;
}

function sanitizeQtyMap(raw: unknown): Record<string, number> {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return {};
  }
  const clean: Record<string, number> = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (
      typeof key === "string" &&
      key.length > 0 &&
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
    if (!raw) return { recommended: {}, alt: {} };
    const parsed: unknown = JSON.parse(raw);
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      return { recommended: {}, alt: {} };
    }
    const obj = parsed as Record<string, unknown>;
    return {
      recommended: sanitizeQtyMap(obj.recommended),
      alt: sanitizeQtyMap(obj.alt),
    };
  } catch {
    return { recommended: {}, alt: {} };
  }
}

/**
 * Persist Recommended Qty and alternative qty overrides to localStorage.
 * Removes the storage key when both maps are empty.
 */
export function saveQtyOverrides(
  recommended: Record<string, number>,
  alt: Record<string, number>
): void {
  try {
    if (
      Object.keys(recommended).length === 0 &&
      Object.keys(alt).length === 0
    ) {
      localStorage.removeItem(QTY_OVERRIDES_STORAGE_KEY);
      return;
    }
    localStorage.setItem(
      QTY_OVERRIDES_STORAGE_KEY,
      JSON.stringify({ recommended, alt })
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
 * Drop overrides whose itemNo is no longer present in the catalog.
 * Preserves original object references when nothing changed.
 */
export function pruneStaleQtyOverrides(
  recommended: Record<string, number>,
  alt: Record<string, number>,
  validItemNos: Set<string>
): {
  recommended: Record<string, number>;
  alt: Record<string, number>;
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

  return {
    recommended: recChanged ? nextRecommended : recommended,
    alt: altChanged ? nextAlt : alt,
    changed: recChanged || altChanged,
  };
}
