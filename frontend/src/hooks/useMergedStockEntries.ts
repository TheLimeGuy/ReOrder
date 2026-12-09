import { useMemo, useRef } from "react";
import {
  buildNewSupplierEntries,
  buildTableEntries,
  getTableEntryKey,
  mergeAndSortEntries,
  reorderEntriesByKeys,
  StockRowItem,
  TableEntry,
} from "../lib/stockViewHelpers";
import {
  GroupPlacement,
  NewSupplierItem,
  SortDirection,
  SortKey,
} from "../types/stock";

interface UseMergedStockEntriesParams {
  items: StockRowItem[];
  groupSimilar: boolean;
  groupPlacement: GroupPlacement;
  newSupplierItems: NewSupplierItem[];
  hasExplicitSort: boolean;
  sortKey: SortKey;
  sortDir: SortDirection;
  newItemQtyOverrides: Record<string, number>;
  sortRevision?: unknown;
}

interface SortOrderSnapshot {
  sortRevision: unknown;
  groupSimilar: boolean;
  groupPlacement: GroupPlacement;
  newSupplierItems: NewSupplierItem[];
  hasExplicitSort: boolean;
  sortKey: SortKey;
  sortDir: SortDirection;
  orderedKeys: string[];
}

/**
 * Build and merge catalog and new-supplier entries while keeping the sorted
 * row order stable when only live quantity overrides change.
 */
export function useMergedStockEntries({
  items,
  groupSimilar,
  groupPlacement,
  newSupplierItems,
  hasExplicitSort,
  sortKey,
  sortDir,
  newItemQtyOverrides,
  sortRevision,
}: UseMergedStockEntriesParams): TableEntry[] {
  const newItemQtyOverridesRef = useRef(newItemQtyOverrides);
  newItemQtyOverridesRef.current = newItemQtyOverrides;

  const snapshotRef = useRef<SortOrderSnapshot | null>(null);
  const effectiveRevision = sortRevision ?? items;

  return useMemo(() => {
    const base = buildTableEntries(items, groupSimilar, groupPlacement);

    if (!hasExplicitSort || newSupplierItems.length === 0) {
      snapshotRef.current = null;
      return mergeAndSortEntries(base, newSupplierItems, {
        hasExplicitSort,
        sortKey,
        sortDir,
        newItemQtyOverrides: newItemQtyOverridesRef.current,
      });
    }

    const prev = snapshotRef.current;
    const shouldResort =
      !prev ||
      prev.sortRevision !== effectiveRevision ||
      prev.groupSimilar !== groupSimilar ||
      prev.groupPlacement !== groupPlacement ||
      prev.newSupplierItems !== newSupplierItems ||
      prev.hasExplicitSort !== hasExplicitSort ||
      prev.sortKey !== sortKey ||
      prev.sortDir !== sortDir;

    if (shouldResort) {
      const merged = mergeAndSortEntries(base, newSupplierItems, {
        hasExplicitSort,
        sortKey,
        sortDir,
        newItemQtyOverrides: newItemQtyOverridesRef.current,
      });
      snapshotRef.current = {
        sortRevision: effectiveRevision,
        groupSimilar,
        groupPlacement,
        newSupplierItems,
        hasExplicitSort,
        sortKey,
        sortDir,
        orderedKeys: merged.map(getTableEntryKey),
      };
      return merged;
    }

    const combined: TableEntry[] = [
      ...base,
      ...buildNewSupplierEntries(newSupplierItems),
    ];
    return reorderEntriesByKeys(combined, prev.orderedKeys);
  }, [
    items,
    groupSimilar,
    groupPlacement,
    newSupplierItems,
    hasExplicitSort,
    sortKey,
    sortDir,
    effectiveRevision,
  ]);
}
