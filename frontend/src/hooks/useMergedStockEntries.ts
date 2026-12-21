import { useMemo, useState } from "react";
import {
  buildNewSupplierEntries,
  buildTableEntries,
  getTableEntryKey,
  mergeAndSortEntries,
  reorderEntriesByKeys,
  StockRowItem,
  TableEntry,
} from "../lib/stockViewHelpers";
import { GroupPlacement, NewSupplierItem, SortDirection, SortKey } from "../types/stock";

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
  const [snapshot, setSnapshot] = useState<SortOrderSnapshot | null>(null);
  const effectiveRevision = sortRevision ?? items;
  const shouldUseSnapshot = hasExplicitSort && newSupplierItems.length > 0;
  const snapshotMatches =
    shouldUseSnapshot &&
    snapshot !== null &&
    snapshot.sortRevision === effectiveRevision &&
    snapshot.groupSimilar === groupSimilar &&
    snapshot.groupPlacement === groupPlacement &&
    snapshot.newSupplierItems === newSupplierItems &&
    snapshot.hasExplicitSort === hasExplicitSort &&
    snapshot.sortKey === sortKey &&
    snapshot.sortDir === sortDir;

  const base = useMemo(
    () => buildTableEntries(items, groupSimilar, groupPlacement),
    [items, groupSimilar, groupPlacement]
  );

  const entries = useMemo(() => {
    if (shouldUseSnapshot && snapshotMatches && snapshot) {
      const combined: TableEntry[] = [...base, ...buildNewSupplierEntries(newSupplierItems)];
      return reorderEntriesByKeys(combined, snapshot.orderedKeys);
    }
    return mergeAndSortEntries(base, newSupplierItems, {
      hasExplicitSort,
      sortKey,
      sortDir,
      newItemQtyOverrides,
    });
  }, [
    base,
    shouldUseSnapshot,
    snapshotMatches,
    snapshot,
    newSupplierItems,
    hasExplicitSort,
    sortKey,
    sortDir,
    newItemQtyOverrides,
  ]);

  if (!shouldUseSnapshot && snapshot !== null) {
    setSnapshot(null);
  } else if (shouldUseSnapshot && !snapshotMatches) {
    setSnapshot({
      sortRevision: effectiveRevision,
      groupSimilar,
      groupPlacement,
      newSupplierItems,
      hasExplicitSort,
      sortKey,
      sortDir,
      orderedKeys: entries.map(getTableEntryKey),
    });
  }

  return entries;
}
