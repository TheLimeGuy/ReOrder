import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Badge, Button, Flowbite, Spinner } from "flowbite-react";
import { FilterBar } from "./components/FilterBar";
import { ImportSupplierProductsModal } from "./components/ImportSupplierProductsModal";
import { ResetQuantitiesModal } from "./components/ResetQuantitiesModal";
import {
  buildSupplierTags,
  getAltOverrideKey,
  isAsbisMatch,
  StockRowItem,
  StockTable,
} from "./components/StockTable";
import { useTheme } from "./hooks/useTheme";
import { parseDate } from "./lib/dateUtils";
import { fuzzyMatchScore } from "./lib/fuzzySearch";
import {
  clearQtyOverrides,
  loadQtyOverrides,
  pruneStaleQtyOverrides,
  saveQtyOverrides,
} from "./lib/qtyOverridesStorage";
import { amoledTheme } from "./theme/amoledTheme";
import {
  AnalyzeResponse,
  GroupPlacement,
  PageSizeOption,
  SortDirection,
  SortKey,
  SupplierMatch,
} from "./types/stock";

function normalizeSupplierKey(rawSupplier: string): string {
  const cleaned = rawSupplier
    .trim()
    .replace(
      /(?:\(\s*pty\s*\)\s*ltd\.?|\b(?:pty|ptd)\s*ltd\.?|\bconsignment\s+account\b|\bconsignment\b|\brage\s+stock\b|\bdistribution\b|\blimited\b|\bcc\b)/gi,
      " "
    )
    .replace(/\s+/g, " ")
    .trim()
    .replace(/^(.{4,}?)\s+\b(?:africa|micro)\b(.*)$/i, "$1 $2");
  return cleaned.toLowerCase().replace(/[^a-z0-9]+/g, "");
}

function isPrimarySupplierMatch(
  itemSupplier: string,
  feedSupplier: string
): boolean {
  const a = itemSupplier.trim().toLowerCase();
  const b = feedSupplier.trim().toLowerCase();
  if (!a || !b) return false;
  return b.includes(a) || a.includes(b);
}

function applySupplierOverrideToMatches(
  matches: SupplierMatch[] | undefined,
  effectiveSupplier: string
): SupplierMatch[] | undefined {
  if (!matches || matches.length === 0) return matches;
  const matchTypeRank = (t: SupplierMatch["matchType"]) =>
    t === "exact" ? 0 : t === "fuzzy" ? 1 : 2;

  return matches
    .map((m) => ({
      ...m,
      isPrimarySupplier: isPrimarySupplierMatch(effectiveSupplier, m.supplierName),
    }))
    .sort((a, b) => {
      const typeDiff = matchTypeRank(a.matchType) - matchTypeRank(b.matchType);
      if (typeDiff !== 0) return typeDiff;
      const stockA = a.stockQty !== null && a.stockQty > 0 ? 0 : 1;
      const stockB = b.stockQty !== null && b.stockQty > 0 ? 0 : 1;
      if (stockA !== stockB) return stockA - stockB;
      const primA = a.isPrimarySupplier ? 0 : 1;
      const primB = b.isPrimarySupplier ? 0 : 1;
      if (primA !== primB) return primA - primB;
      const priceA = a.price ?? Number.POSITIVE_INFINITY;
      const priceB = b.price ?? Number.POSITIVE_INFINITY;
      if (priceA !== priceB) return priceA - priceB;
      return b.matchScore - a.matchScore;
    });
}

function getMainDistributorPrice(
  matches: SupplierMatch[] | undefined
): number | null {
  if (!matches || matches.length === 0) return null;
  const priced = matches.filter(
    (m) => m.matchType !== "alternative" && m.price !== null && m.price > 0
  );
  if (priced.length === 0) return null;
  const rank = (m: SupplierMatch) =>
    (m.matchType === "exact" ? 4 : 0) +
    (m.isPrimarySupplier ? 2 : 0) +
    (m.stockQty !== null && m.stockQty > 0 ? 1 : 0);
  priced.sort((a, b) => rank(b) - rank(a));
  return priced[0].price;
}

export default function App() {
  const { isDark, toggleTheme } = useTheme();
  const stockFileInputRef = useRef<HTMLInputElement>(null);
  const [data, setData] = useState<AnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);

  const [search, setSearch] = useState("");
  const [selectedSuppliers, setSelectedSuppliers] = useState<string[]>([]);
  const [selectedCategories, setSelectedCategories] = useState<string[]>([]);
  const [needsOrderOnly, setNeedsOrderOnly] = useState(true);
  const [groupSimilar, setGroupSimilar] = useState(true);
  const [groupPlacement, setGroupPlacement] = useState<GroupPlacement>("natural");
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => new Set());
  const [expandedSupplierItems, setExpandedSupplierItems] = useState<Set<string>>(
    () => new Set()
  );
  const [coverMonths, setCoverMonths] = useState(1);

  const [initialQtyOverrides] = useState(loadQtyOverrides);
  const [recommendedQtyOverrides, setRecommendedQtyOverrides] = useState<
    Record<string, number>
  >(() => initialQtyOverrides.recommended);
  const recommendedQtyOverridesRef = useRef(recommendedQtyOverrides);
  recommendedQtyOverridesRef.current = recommendedQtyOverrides;
  const [altQtyOverrides, setAltQtyOverrides] = useState<
    Record<string, number>
  >(() => initialQtyOverrides.alt);
  const altQtyOverridesRef = useRef(altQtyOverrides);
  altQtyOverridesRef.current = altQtyOverrides;
  const [supplierOverrides, setSupplierOverrides] = useState<
    Record<string, string>
  >({});
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [resetVersion, setResetVersion] = useState(0);

  const [sortKey, setSortKey] = useState<SortKey>("averageSales");
  const [sortDir, setSortDir] = useState<SortDirection>("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<PageSizeOption>(50);

  const fetchStockData = useCallback(
    async (file: File | null, orderOnly: boolean, cover: number) => {
      setLoading(true);
      setError(null);
      try {
        const params = new URLSearchParams({
          needs_order_only: String(orderOnly),
          cover_months: String(cover),
        });

        let response: Response;
        if (file) {
          const formData = new FormData();
          formData.append("file", file);
          response = await fetch(`/api/analyze?${params.toString()}`, {
            method: "POST",
            body: formData,
          });
        } else {
          response = await fetch(`/api/default?${params.toString()}`);
        }

        if (!response.ok) {
          const detail = await response.text();
          throw new Error(detail || `Request failed (${response.status})`);
        }

        const json: AnalyzeResponse = await response.json();
        setData(json);
        setPage(1);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load stock data");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    void fetchStockData(uploadedFile, needsOrderOnly, coverMonths);
  }, [fetchStockData, uploadedFile, needsOrderOnly, coverMonths]);

  useEffect(() => {
    saveQtyOverrides(recommendedQtyOverrides, altQtyOverrides);
  }, [recommendedQtyOverrides, altQtyOverrides]);

  useEffect(() => {
    if (uploadedFile || !data) return;
    const validItemNos =
      data.allItemNos && data.allItemNos.length > 0
        ? new Set(data.allItemNos)
        : !needsOrderOnly
        ? new Set(data.items.map((it) => it.itemNo))
        : null;
    if (!validItemNos || validItemNos.size === 0) return;

    const pruned = pruneStaleQtyOverrides(
      recommendedQtyOverridesRef.current,
      altQtyOverridesRef.current,
      validItemNos
    );
    if (pruned.changed) {
      recommendedQtyOverridesRef.current = pruned.recommended;
      altQtyOverridesRef.current = pruned.alt;
      setRecommendedQtyOverrides(pruned.recommended);
      setAltQtyOverrides(pruned.alt);
    }
  }, [data, uploadedFile, needsOrderOnly]);

  // Filter, compute defaults, and sort without depending on live recommendedQtyOverrides
  // so editing a Recommended Qty spinbox never reorders rows mid-interaction.
  const sortedBaseRows = useMemo((): StockRowItem[] => {
    if (!data) return [];
    const q = search.trim();
    const supplierSet = new Set(selectedSuppliers);
    const categorySet = new Set(selectedCategories);

    const scoreMap = new Map<string, number>();
    const directMatches = data.items.filter((item) => {
      const effectiveSupplier = supplierOverrides[item.itemNo] ?? item.supplier;
      if (supplierSet.size > 0 && !supplierSet.has(effectiveSupplier)) {
        return false;
      }
      if (categorySet.size > 0 && !categorySet.has(item.cat)) {
        return false;
      }
      if (q) {
        const s = fuzzyMatchScore(
          q,
          item.itemNo,
          item.normalizedDescription,
          item.description,
          data.dictionary
        );
        scoreMap.set(item.itemNo, s);
        if (s < 60) return false;
      } else {
        scoreMap.set(item.itemNo, 100);
      }
      return true;
    });

    let visibleItems = directMatches;
    if (groupSimilar) {
      const matchedGroupIds = new Set(
        directMatches
          .map((it) => it.groupId)
          .filter((gid): gid is string => Boolean(gid))
      );
      if (matchedGroupIds.size > 0) {
        const directIds = new Set(directMatches.map((it) => it.itemNo));
        const extraGroupMembers = data.items.filter(
          (it) =>
            !directIds.has(it.itemNo) &&
            it.groupId !== null &&
            matchedGroupIds.has(it.groupId)
        );
        visibleItems = [...directMatches, ...extraGroupMembers];
      }
    }

    // Compute group-level Recommended Qty: assign total needed to the most-sold item, 0 to the rest
    const groupAutoQty = new Map<string, number>();
    if (groupSimilar) {
      const byGroup = new Map<string, typeof visibleItems>();
      for (const item of visibleItems) {
        if (item.groupId && item.groupSize > 1) {
          const arr = byGroup.get(item.groupId) ?? [];
          arr.push(item);
          byGroup.set(item.groupId, arr);
        }
      }
      for (const members of byGroup.values()) {
        if (members.length < 2) continue;
        const totalAvg = members.reduce((acc, m) => acc + m.averageSales, 0);
        const totalStock = members.reduce((acc, m) => acc + m.inStock, 0);
        const totalRec = Math.max(0, Math.round(totalAvg - totalStock));

        let topMember = members[0];
        let topMonthlySum = topMember.monthlySales.reduce((a, b) => a + b, 0);
        for (let idx = 1; idx < members.length; idx++) {
          const candidate = members[idx];
          const candMonthlySum = candidate.monthlySales.reduce((a, b) => a + b, 0);
          if (
            candidate.averageSales > topMember.averageSales ||
            (candidate.averageSales === topMember.averageSales &&
              candMonthlySum > topMonthlySum)
          ) {
            topMember = candidate;
            topMonthlySum = candMonthlySum;
          }
        }

        for (const m of members) {
          groupAutoQty.set(m.itemNo, m.itemNo === topMember.itemNo ? totalRec : 0);
        }
      }
    }

    const rows: StockRowItem[] = visibleItems.map((item) => {
      const overriddenSupplier = supplierOverrides[item.itemNo];
      const effectiveSupplier = overriddenSupplier ?? item.supplier;
      const effectiveMatches =
        overriddenSupplier !== undefined
          ? applySupplierOverrideToMatches(item.supplierMatches, effectiveSupplier)
          : item.supplierMatches;
      const defaultQty = groupAutoQty.has(item.itemNo)
        ? (groupAutoQty.get(item.itemNo) ?? 0)
        : Math.max(0, Math.round(item.averageSales - item.inStock));
      return {
        ...item,
        supplier: effectiveSupplier,
        originalSupplier: item.supplier,
        supplierMatches: effectiveMatches,
        recommendedQty: defaultQty,
        calculatedRecommendedQty: defaultQty,
      };
    });

    const qtyOverrides = recommendedQtyOverridesRef.current;
    return rows.sort((a, b) => {
      if (q) {
        const sA = scoreMap.get(a.itemNo) ?? 0;
        const sB = scoreMap.get(b.itemNo) ?? 0;
        if (sB !== sA) return sB - sA;
      }
      const valA =
        sortKey === "recommendedQty"
          ? (qtyOverrides[a.itemNo] ?? a.recommendedQty)
          : a[sortKey];
      const valB =
        sortKey === "recommendedQty"
          ? (qtyOverrides[b.itemNo] ?? b.recommendedQty)
          : b[sortKey];

      if (sortKey === "lastPurchased" || sortKey === "lastSold") {
        const timeA = parseDate(String(valA ?? ""))?.getTime() ?? null;
        const timeB = parseDate(String(valB ?? ""))?.getTime() ?? null;
        if (timeA === null && timeB === null) return 0;
        // Keep empty/missing/unparseable dates at the end regardless of sort direction
        if (timeA === null) return 1;
        if (timeB === null) return -1;
        const cmp = timeA - timeB;
        return sortDir === "asc" ? cmp : -cmp;
      }

      let cmp = 0;
      if (typeof valA === "number" && typeof valB === "number") {
        cmp = valA - valB;
      } else {
        cmp = String(valA).localeCompare(String(valB));
      }
      return sortDir === "asc" ? cmp : -cmp;
    });
  }, [
    data,
    search,
    selectedSuppliers,
    selectedCategories,
    groupSimilar,
    supplierOverrides,
    sortKey,
    sortDir,
    resetVersion,
  ]);

  const filteredAndSortedItems = useMemo((): StockRowItem[] => {
    if (Object.keys(recommendedQtyOverrides).length === 0) {
      return sortedBaseRows;
    }
    return sortedBaseRows.map((item) => {
      const override = recommendedQtyOverrides[item.itemNo];
      return override !== undefined
        ? { ...item, recommendedQty: override }
        : item;
    });
  }, [sortedBaseRows, recommendedQtyOverrides]);

  const filterSuppliers = useMemo(() => {
    const set = new Set(data?.suppliers ?? []);
    for (const s of Object.values(supplierOverrides)) {
      if (s.trim()) set.add(s);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [data?.suppliers, supplierOverrides]);

  const supplierOptions = useMemo(() => {
    const set = new Set(filterSuppliers);
    for (const feed of data?.loadedFeeds ?? []) {
      if (feed.supplierName.trim()) set.add(feed.supplierName);
    }
    return Array.from(set).sort((a, b) => a.localeCompare(b));
  }, [filterSuppliers, data?.loadedFeeds]);

  const visibleGroupIds = useMemo(() => {
    if (!groupSimilar) return [];
    const counts = new Map<string, number>();
    for (const item of filteredAndSortedItems) {
      if (item.groupId && item.groupSize > 1) {
        counts.set(item.groupId, (counts.get(item.groupId) ?? 0) + 1);
      }
    }
    return Array.from(counts.entries())
      .filter(([, count]) => count > 1)
      .map(([gid]) => gid);
  }, [filteredAndSortedItems, groupSimilar]);

  const visibleSupplierExpandKeys = useMemo(() => {
    const keys: string[] = [];
    for (const item of filteredAndSortedItems) {
      const { tags } = buildSupplierTags(item.supplierMatches, item.cost);
      for (const tag of tags) {
        keys.push(`${item.itemNo}::${tag.key}`);
      }
    }
    return keys;
  }, [filteredAndSortedItems]);

  const totalExpandableCount =
    visibleGroupIds.length + visibleSupplierExpandKeys.length;

  const allGroupsExpanded =
    totalExpandableCount > 0 &&
    visibleGroupIds.every((gid) => expandedGroups.has(gid)) &&
    visibleSupplierExpandKeys.every((k) => expandedSupplierItems.has(k));

  const toggleSetKey = (
    setter: React.Dispatch<React.SetStateAction<Set<string>>>,
    key: string
  ) => {
    setter((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  };

  const handleToggleGroupExpand = (groupId: string) =>
    toggleSetKey(setExpandedGroups, groupId);

  const handleToggleSupplierExpand = (itemNo: string) =>
    toggleSetKey(setExpandedSupplierItems, itemNo);

  const handleToggleExpandAll = () => {
    if (allGroupsExpanded) {
      setExpandedGroups(new Set());
      setExpandedSupplierItems(new Set());
    } else {
      setExpandedGroups(new Set(visibleGroupIds));
      setExpandedSupplierItems(new Set(visibleSupplierExpandKeys));
    }
  };

  const handleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "itemNo" || key === "description" ? "asc" : "desc");
    }
  };

  const handleRecommendedQtyChange = (
    itemNo: string,
    qty: number,
    calculatedQty?: number
  ) => {
    setRecommendedQtyOverrides((prev) => {
      if (calculatedQty !== undefined && qty === calculatedQty) {
        if (!(itemNo in prev)) return prev;
        const next = { ...prev };
        delete next[itemNo];
        return next;
      }
      return { ...prev, [itemNo]: qty };
    });
  };

  const handleAltRecommendedQtyChange = (
    altKey: string,
    qty: number,
    autoAltQty?: number
  ) => {
    setAltQtyOverrides((prev) => {
      if (autoAltQty !== undefined && qty === autoAltQty) {
        if (!(altKey in prev)) return prev;
        const next = { ...prev };
        delete next[altKey];
        return next;
      }
      return { ...prev, [altKey]: qty };
    });
  };

  const handleConfirmResetQuantities = () => {
    recommendedQtyOverridesRef.current = {};
    altQtyOverridesRef.current = {};
    setRecommendedQtyOverrides({});
    setAltQtyOverrides({});
    clearQtyOverrides();
    setResetVersion((v) => v + 1);
    setResetModalOpen(false);
  };

  const handleSupplierChange = (itemNo: string, supplier: string | null) => {
    setSupplierOverrides((prev) => {
      const next = { ...prev };
      if (supplier === null) {
        delete next[itemNo];
        return next;
      }
      const trimmed = supplier.trim();
      const original = data?.items.find((it) => it.itemNo === itemNo)?.supplier;
      if (!trimmed || (original !== undefined && trimmed === original)) {
        delete next[itemNo];
      } else {
        next[itemNo] = trimmed;
      }
      return next;
    });
  };

  const handleSplitItem = async (itemNo: string, otherItemNos: string[]) => {
    try {
      const res = await fetch("/api/grouping/never-group", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ itemNo, otherItemNos }),
      });
      if (!res.ok) throw new Error("Failed to split item from group");
      await fetchStockData(uploadedFile, needsOrderOnly, coverMonths);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Split failed");
    }
  };

  const handleExportCsv = async () => {
    if (filteredAndSortedItems.length === 0) return;
    try {
      const supplierSet = new Set(selectedSuppliers);
      const selectedSupplierKeys = new Set(
        selectedSuppliers.map(normalizeSupplierKey)
      );
      const isSupplierAllowed = (supplierName: string) =>
        supplierSet.size === 0 ||
        supplierSet.has(supplierName) ||
        selectedSupplierKeys.has(normalizeSupplierKey(supplierName));

      const exportItems: StockRowItem[] = [];
      for (const item of filteredAndSortedItems) {
        const { isOutOfStockAtSupplier, sortedAlternatives } = buildSupplierTags(
          item.supplierMatches,
          item.cost
        );
        const bestAlternative =
          isOutOfStockAtSupplier && sortedAlternatives.length > 0
            ? sortedAlternatives.find(
                (m) => m.stockQty !== null && m.stockQty > 0
              ) ??
              sortedAlternatives.find((m) => isAsbisMatch(m)) ??
              null
            : null;

        if (isSupplierAllowed(item.supplier)) {
          const distributorPrice = getMainDistributorPrice(item.supplierMatches);
          exportItems.push(
            isOutOfStockAtSupplier
              ? { ...item, recommendedQty: 0 }
              : { ...item, cost: distributorPrice ?? item.cost }
          );
        }

        for (const alt of sortedAlternatives) {
          if (!isSupplierAllowed(alt.supplierName)) continue;
          const isInStock = alt.stockQty !== null && alt.stockQty > 0;
          if (!isInStock && !isAsbisMatch(alt)) continue;
          const isBest = Boolean(
            isOutOfStockAtSupplier &&
              bestAlternative &&
              alt.supplierName === bestAlternative.supplierName &&
              alt.sku === bestAlternative.sku &&
              item.recommendedQty > 0
          );
          const autoQty = isBest ? item.recommendedQty : 0;
          const altQty =
            altQtyOverrides[getAltOverrideKey(item.itemNo, alt)] ?? autoQty;
          if (altQty > 0) {
            exportItems.push({
              ...item,
              itemNo: alt.sku,
              description: alt.description,
              recommendedQty: altQty,
              inStock: 0,
              supplier: alt.supplierName,
              cost: alt.price ?? 0,
              lastPurchased: "",
              lastSold: "",
            });
          }
        }
      }

      const response = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: exportItems }),
      });
      if (!response.ok) throw new Error("Failed to export CSV");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "reorder-export.zip";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Export failed");
    }
  };

  const itemOverrideCount = Object.keys(recommendedQtyOverrides).length;
  const altOverrideCount = Object.keys(altQtyOverrides).length;
  const totalOverrideCount = itemOverrideCount + altOverrideCount;

  const activeFilterCount =
    selectedSuppliers.length +
    selectedCategories.length +
    (search.trim() ? 1 : 0);

  return (
    <Flowbite theme={{ theme: amoledTheme }}>
      <div className="w-full px-3 sm:px-5 py-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {data && (
              <>
                <Badge color="gray" size="sm">
                  Total: {data.totalCount}
                </Badge>
                <Badge color="failure" size="sm">
                  Stock Needed: {data.reorderCount}
                </Badge>
                <Badge color="info" size="sm">
                  Showing: {filteredAndSortedItems.length}
                </Badge>
              </>
            )}
            {activeFilterCount > 0 && (
              <button
                type="button"
                onClick={() => {
                  setSearch("");
                  setSelectedSuppliers([]);
                  setSelectedCategories([]);
                  setPage(1);
                }}
                className="inline-flex items-center gap-1 rounded-full border border-gray-300 bg-white px-2.5 py-0.5 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-300 dark:hover:bg-neutral-900"
              >
                <span>Clear filters</span>
                <span className="text-gray-400">×</span>
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={stockFileInputRef}
              type="file"
              accept=".txt,.csv"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) {
                  setUploadedFile(file);
                }
                e.target.value = "";
              }}
            />
            <Button
              size="xs"
              color="light"
              disabled={loading}
              onClick={() => stockFileInputRef.current?.click()}
              title="Pick a stock report file (STOCKLEVELINFO.TXT) from your computer."
            >
              {uploadedFile ? `Stock: ${uploadedFile.name}` : "Upload Stock File"}
            </Button>
            <Button
              size="xs"
              color="light"
              onClick={() => setImportModalOpen(true)}
              title="Add or view supplier price and stock files."
            >
              Supplier XML{(data?.loadedFeeds?.length ?? 0) > 0 ? ` (${data?.loadedFeeds?.length})` : ""}
            </Button>
            <Button
              size="xs"
              color="light"
              disabled={totalOverrideCount === 0 || loading}
              onClick={() => setResetModalOpen(true)}
              title={
                totalOverrideCount === 0
                  ? "No manual quantity overrides to reset."
                  : `Revert ${totalOverrideCount} manually edited ${totalOverrideCount === 1 ? "quantity" : "quantities"} back to system-calculated defaults.`
              }
            >
              Reset to Recommended{totalOverrideCount > 0 ? ` (${totalOverrideCount})` : ""}
            </Button>
            <Button
              size="xs"
              color="blue"
              onClick={handleExportCsv}
              disabled={filteredAndSortedItems.length === 0 || loading}
              title="Download a zip folder with one order file per supplier."
            >
              Download Purchase Orders
            </Button>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={isDark ? "Switch to light mode" : "Switch to AMOLED dark mode"}
              title={isDark ? "Switch to bright light colors" : "Switch to pure black dark colors"}
              className="inline-flex items-center gap-1.5 rounded-lg border border-gray-300 bg-white px-2.5 py-1 text-xs font-medium text-gray-700 hover:bg-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-200 dark:hover:bg-neutral-900"
            >
              {isDark ? (
                <svg
                  className="h-3.5 w-3.5 text-amber-400"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M12 3v1m0 16v1m9-9h-1M4 12H3m15.364 6.364l-.707-.707M6.343 6.343l-.707-.707m12.728 0l-.707.707M6.343 17.657l-.707.707M16 12a4 4 0 11-8 0 4 4 0 018 0z"
                  />
                </svg>
              ) : (
                <svg
                  className="h-3.5 w-3.5 text-gray-600"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M20.354 15.354A9 9 0 018.646 3.646 9.003 9.003 0 0012 21a9.003 9.003 0 008.354-5.646z"
                  />
                </svg>
              )}
              <span>{isDark ? "Light" : "Dark"}</span>
            </button>
          </div>
        </div>

        <FilterBar
          search={search}
          onSearchChange={(v) => {
            setSearch(v);
            setPage(1);
          }}
          needsOrderOnly={needsOrderOnly}
          onNeedsOrderOnlyChange={setNeedsOrderOnly}
          groupSimilar={groupSimilar}
          onGroupSimilarChange={(v) => {
            setGroupSimilar(v);
            setPage(1);
          }}
          groupPlacement={groupPlacement}
          onGroupPlacementChange={(v) => {
            setGroupPlacement(v);
            setPage(1);
          }}
          coverMonths={coverMonths}
          onCoverMonthsChange={setCoverMonths}
        />

      {error && (
        <Alert color="failure" className="mb-4" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}

      {loading && !data ? (
        <div className="flex items-center justify-center py-16">
          <Spinner size="xl" />
        </div>
      ) : (
        <StockTable
          items={filteredAndSortedItems}
          page={page}
          pageSize={pageSize}
          onPageChange={setPage}
          onPageSizeChange={(size) => {
            setPageSize(size);
            setPage(1);
          }}
          onRecommendedQtyChange={handleRecommendedQtyChange}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={handleSort}
          groupSimilar={groupSimilar}
          groupPlacement={groupPlacement}
          expandedGroups={expandedGroups}
          onToggleGroupExpand={handleToggleGroupExpand}
          expandedSupplierItems={expandedSupplierItems}
          onToggleSupplierExpand={handleToggleSupplierExpand}
          onSplitItem={handleSplitItem}
          hasSupplierFeeds={(data?.loadedFeeds?.length ?? 0) > 0}
          altQtyOverrides={altQtyOverrides}
          onAltRecommendedQtyChange={handleAltRecommendedQtyChange}
          periodLabels={data?.periodLabels}
          suppliers={filterSuppliers}
          supplierOptions={supplierOptions}
          onSupplierChange={handleSupplierChange}
          selectedSuppliers={selectedSuppliers}
          onSelectedSuppliersChange={(v) => {
            setSelectedSuppliers(v);
            setPage(1);
          }}
          categories={data?.categories ?? []}
          selectedCategories={selectedCategories}
          onSelectedCategoriesChange={(v) => {
            setSelectedCategories(v);
            setPage(1);
          }}
          groupCount={totalExpandableCount}
          allGroupsExpanded={allGroupsExpanded}
          onToggleExpandAll={handleToggleExpandAll}
        />
      )}

      <ImportSupplierProductsModal
        open={importModalOpen}
        onClose={() => setImportModalOpen(false)}
        feeds={data?.loadedFeeds ?? []}
        onFeedsUpdated={() =>
          void fetchStockData(uploadedFile, needsOrderOnly, coverMonths)
        }
      />
      <ResetQuantitiesModal
        open={resetModalOpen}
        onClose={() => setResetModalOpen(false)}
        onConfirm={handleConfirmResetQuantities}
        itemOverrideCount={itemOverrideCount}
        altOverrideCount={altOverrideCount}
      />
      </div>
    </Flowbite>
  );
}
