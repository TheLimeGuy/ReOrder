import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Alert, Button, Spinner, ThemeProvider } from "flowbite-react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppHeader } from "./components/AppHeader";
import type { DoubleOrderPreviewItem } from "./components/DoubleOrderConfirmModal";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { OptionsDrawer } from "./components/OptionsDrawer";
import { StockCardGrid } from "./components/StockCardGrid";
import { buildSupplierTags, StockRowItem, StockTable } from "./components/StockTable";
import { UndoToast } from "./components/UndoToast";
import { AuthProvider, AuthUser, useAuth } from "./hooks/useAuth";
import { useDeviceSession } from "./hooks/useDeviceSession";
import { useSharedCartAndOrders } from "./hooks/useSharedCartAndOrders";
import { useSupplierDeliveryMinimums } from "./hooks/useSupplierDeliveryMinimums";
import { useTheme } from "./hooks/useTheme";
import { useViewMode } from "./hooks/useViewMode";
import { apiFetch } from "./lib/apiClient";
import { ApiError, extractApiError } from "./lib/apiError";
import { getSafeRedirectTarget, LoginPage } from "./pages/LoginPage";
import { parseDate } from "./lib/dateUtils";
import { fuzzyMatchScore, prepareSearchQuery } from "./lib/fuzzySearch";
import {
  clearQtyOverrides,
  loadQtyOverrides,
  pruneStaleQtyOverrides,
  saveQtyOverrides,
} from "./lib/qtyOverridesStorage";
import { computeRecommendedQty, pickPrimaryMember } from "./lib/stockViewHelpers";
import { amoledTheme } from "./theme/amoledTheme";

const CheckoutPage = lazy(() =>
  import("./pages/CheckoutPage").then((m) => ({ default: m.CheckoutPage }))
);
const OrdersPage = lazy(() =>
  import("./pages/OrdersPage").then((m) => ({ default: m.OrdersPage }))
);
const OrderDetailPage = lazy(() =>
  import("./pages/OrderDetailPage").then((m) => ({ default: m.OrderDetailPage }))
);
const PricingPage = lazy(() =>
  import("./pages/PricingPage").then((m) => ({ default: m.PricingPage }))
);
const ConfirmDatasetResetModal = lazy(() =>
  import("./components/ConfirmDatasetResetModal").then((m) => ({
    default: m.ConfirmDatasetResetModal,
  }))
);
const DoubleOrderConfirmModal = lazy(() =>
  import("./components/DoubleOrderConfirmModal").then((m) => ({
    default: m.DoubleOrderConfirmModal,
  }))
);
const FeedbackModal = lazy(() =>
  import("./components/FeedbackModal").then((m) => ({
    default: m.FeedbackModal,
  }))
);
const ImportSupplierProductsModal = lazy(() =>
  import("./components/ImportSupplierProductsModal").then((m) => ({
    default: m.ImportSupplierProductsModal,
  }))
);
const ResetQuantitiesModal = lazy(() =>
  import("./components/ResetQuantitiesModal").then((m) => ({
    default: m.ResetQuantitiesModal,
  }))
);
const StockImportDefaultsModal = lazy(() =>
  import("./components/StockImportDefaultsModal").then((m) => ({
    default: m.StockImportDefaultsModal,
  }))
);
import { AddToCartItemInput, DoubleOrderConfirmPayload } from "./types/orders";
import {
  AnalyzeResponse,
  GroupPlacement,
  NewSupplierItem,
  PageSizeOption,
  SortDirection,
  SortKey,
  StockItem,
  SupplierMatch,
  XmlSearchResponse,
} from "./types/stock";

function isPrimarySupplierMatch(itemSupplier: string, feedSupplier: string): boolean {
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

function loadHidePendingSetting(): boolean {
  try {
    const raw = localStorage.getItem("reorder-hide-pending");
    if (raw === null) return true;
    return raw === "true";
  } catch {
    return true;
  }
}

function AuthLoadingScreen() {
  return (
    <div
      role="status"
      aria-label="Checking authentication"
      className="flex min-h-screen items-center justify-center bg-gray-50 dark:bg-black"
    >
      <Spinner size="xl" />
    </div>
  );
}

interface AuthenticatedWorkspaceProps {
  user: AuthUser;
  onLogout: () => void;
  loggingOut: boolean;
  isDark: boolean;
  onToggleTheme: () => void;
}

function AuthenticatedWorkspace({
  user,
  onLogout,
  loggingOut,
  isDark,
  onToggleTheme,
}: AuthenticatedWorkspaceProps) {
  const location = useLocation();
  const { viewMode, setViewMode, isMobile } = useViewMode();
  const stockFileInputRef = useRef<HTMLInputElement>(null);
  const [data, setData] = useState<AnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [missingStockFile, setMissingStockFile] = useState(false);
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const [pendingStockFile, setPendingStockFile] = useState<File | null>(null);
  const [uploadingStock, setUploadingStock] = useState(false);
  const [splitBusy, setSplitBusy] = useState(false);

  const [search, setSearch] = useState("");
  const [selectedSuppliers, setSelectedSuppliers] = useState<string[]>([]);
  const [selectedCategories, setSelectedCategories] = useState<string[]>([]);
  const [inStockAtSupplierOnly, setInStockAtSupplierOnly] = useState(false);
  const [needsOrderOnly, setNeedsOrderOnly] = useState(true);
  const [hidePendingItems, setHidePendingItems] = useState<boolean>(loadHidePendingSetting);
  const [groupSimilar, setGroupSimilar] = useState(true);
  const [groupPlacement, setGroupPlacement] = useState<GroupPlacement>("natural");
  const [expandedGroups, setExpandedGroups] = useState<Set<string>>(() => new Set());
  const [expandedSupplierItems, setExpandedSupplierItems] = useState<Set<string>>(() => new Set());
  const [coverMonths, setCoverMonths] = useState(1);

  const [pendingDoubleOrder, setPendingDoubleOrder] = useState<{
    items: AddToCartItemInput[];
    conflicts: DoubleOrderPreviewItem[];
  } | null>(null);

  const [initialQtyOverrides] = useState(loadQtyOverrides);
  const [recommendedQtyOverrides, setRecommendedQtyOverrides] = useState<Record<string, number>>(
    () => initialQtyOverrides.recommended
  );
  const recommendedQtyOverridesRef = useRef(recommendedQtyOverrides);
  const [altQtyOverrides, setAltQtyOverrides] = useState<Record<string, number>>(
    () => initialQtyOverrides.alt
  );
  const altQtyOverridesRef = useRef(altQtyOverrides);
  const [newItemQtyOverrides, setNewItemQtyOverrides] = useState<Record<string, number>>(
    () => initialQtyOverrides.newItem
  );
  const newItemQtyOverridesRef = useRef(newItemQtyOverrides);

  useEffect(() => {
    recommendedQtyOverridesRef.current = recommendedQtyOverrides;
    altQtyOverridesRef.current = altQtyOverrides;
    newItemQtyOverridesRef.current = newItemQtyOverrides;
  }, [recommendedQtyOverrides, altQtyOverrides, newItemQtyOverrides]);
  const [newSupplierItems, setNewSupplierItems] = useState<NewSupplierItem[]>([]);
  const [newSupplierTotal, setNewSupplierTotal] = useState(0);
  const [newSupplierTruncated, setNewSupplierTruncated] = useState(false);
  const [searchingNewItems, setSearchingNewItems] = useState(false);
  const [newSupplierError, setNewSupplierError] = useState<string | null>(null);
  const [ordersRevision, setOrdersRevision] = useState(0);
  const [supplierOverrides, setSupplierOverrides] = useState<Record<string, string>>({});
  const [importModalOpen, setImportModalOpen] = useState(false);
  const [stockImportDefaultsOpen, setStockImportDefaultsOpen] = useState(false);
  const [resetModalOpen, setResetModalOpen] = useState(false);
  const [feedbackModalOpen, setFeedbackModalOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [resetVersion, setResetVersion] = useState(0);
  const [resetToken, setResetToken] = useState(0);
  const [showScrollTop, setShowScrollTop] = useState(false);
  const [fullCatalogSnapshot, setFullCatalogSnapshot] = useState<{
    key: string;
    items: StockItem[];
  } | null>(null);

  const [sortKey, setSortKey] = useState<SortKey>("averageSales");
  const [sortDir, setSortDir] = useState<SortDirection>("desc");
  const [hasExplicitSort, setHasExplicitSort] = useState(false);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<PageSizeOption>(50);

  const [sortQtySnapshot, setSortQtySnapshot] = useState<Record<string, number>>(
    () => initialQtyOverrides.recommended
  );

  const resetAllQuantitiesAndView = useCallback((scrollWindowTop = true) => {
    recommendedQtyOverridesRef.current = {};
    altQtyOverridesRef.current = {};
    newItemQtyOverridesRef.current = {};
    setRecommendedQtyOverrides({});
    setAltQtyOverrides({});
    setNewItemQtyOverrides({});
    setSortQtySnapshot({});
    clearQtyOverrides();
    setResetVersion((v) => v + 1);
    setPage(1);
    setResetToken((t) => t + 1);
    if (scrollWindowTop && typeof window !== "undefined") {
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  }, []);

  const needsOrderOnlyRef = useRef(needsOrderOnly);
  const coverMonthsRef = useRef(coverMonths);
  const stockAbortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    needsOrderOnlyRef.current = needsOrderOnly;
    coverMonthsRef.current = coverMonths;
  }, [needsOrderOnly, coverMonths]);

  const fetchStockData = useCallback(
    async (
      orderOnly: boolean,
      cover: number,
      onEpoch?: (epoch?: number, stockName?: string | null) => void
    ) => {
      stockAbortRef.current?.abort();
      const controller = new AbortController();
      stockAbortRef.current = controller;

      setLoading(true);
      setError(null);
      setMissingStockFile(false);
      try {
        const params = new URLSearchParams({
          needs_order_only: String(orderOnly),
          cover_months: String(cover),
        });

        const response = await apiFetch(`/api/default?${params.toString()}`, {
          signal: controller.signal,
        });

        if (!response.ok) {
          throw await extractApiError(response, `Request failed (${response.status})`);
        }

        const json: AnalyzeResponse = await response.json();
        if (controller.signal.aborted) return;
        setData(json);
        setMissingStockFile(false);
        setPage(1);
        onEpoch?.(json.datasetEpoch, json.activeStockName);
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        if (err instanceof ApiError && err.status === 404) {
          setMissingStockFile(true);
          setError(null);
        } else {
          setError(err instanceof Error ? err.message : "Failed to load stock data");
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    },
    []
  );

  const handleRemoteDatasetReset = useCallback(
    (_epoch: number, _reason: string | null, options?: { skipRefetch?: boolean }) => {
      resetAllQuantitiesAndView(true);
      setUploadedFile(null);
      if (!options?.skipRefetch) {
        void fetchStockData(needsOrderOnlyRef.current, coverMonthsRef.current);
      }
    },
    [fetchStockData, resetAllQuantitiesAndView]
  );

  const shared = useSharedCartAndOrders();
  const {
    cart,
    orders,
    cartLoading,
    cartError,
    ordersLoading,
    ordersError,
    activeOrderCount,
    actionRequiredCount,
    busy: cartBusy,
    undoState,
    refreshCart,
    refreshOrders,
    getPendingStatus,
    addToCart,
    undoLastAdd,
    dismissUndo,
    updateCartQty,
    removeCartItem,
    clearCart,
    checkoutSupplier,
    addCartToOrder,
    uploadTicketDocument,
    cancelTicket,
    deleteTicket,
    resolveActionTicket,
    readdShortfallToCart,
    acknowledgeDiscrepancies,
    escalateDiscrepancies,
    rescanTicketDocuments,
  } = shared;

  const isCheckoutRoute = location.pathname === "/checkout";
  const {
    minimums: deliveryMinimums,
    refreshMinimums: refreshDeliveryMinimums,
    saveDeliveryMinimum,
  } = useSupplierDeliveryMinimums(isCheckoutRoute);

  const {
    datasetEpoch,
    savedPosition,
    activeStockName,
    resetNotice,
    sseStatus,
    dismissResetNotice,
    syncEpochFromResponse,
    acknowledgeLocalReset,
    reportPosition,
  } = useDeviceSession({
    enabled: Boolean(user),
    onRemoteDatasetReset: handleRemoteDatasetReset,
    onCartUpdated: () => void refreshCart(),
    onOrdersUpdated: () => {
      void refreshOrders();
      setOrdersRevision((r) => r + 1);
    },
    onSupplierSettingsUpdated: () => {
      if (isCheckoutRoute) {
        void refreshDeliveryMinimums();
      }
    },
  });

  const checkoutCatalogKey = useMemo(() => {
    if (!data) return "";
    const feedsSig = (data.loadedFeeds ?? []).map((f) => f.feedId).join(",");
    return `${data.datasetEpoch ?? 1}::${coverMonths}::${feedsSig}`;
  }, [data, coverMonths]);

  useEffect(() => {
    if (!isCheckoutRoute || !needsOrderOnly || !data || !checkoutCatalogKey) {
      return;
    }
    if (fullCatalogSnapshot?.key === checkoutCatalogKey) {
      return;
    }
    const controller = new AbortController();
    const params = new URLSearchParams({
      needs_order_only: "false",
      cover_months: String(coverMonths),
    });
    void apiFetch(`/api/default?${params.toString()}`, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) return;
        const json: AnalyzeResponse = await res.json();
        if (controller.signal.aborted) return;
        setFullCatalogSnapshot({ key: checkoutCatalogKey, items: json.items });
      })
      .catch(() => {
        // Ignore; CheckoutPage falls back gracefully to loaded data.items
      });
    return () => controller.abort();
  }, [isCheckoutRoute, needsOrderOnly, data, coverMonths, checkoutCatalogKey, fullCatalogSnapshot]);

  const checkoutStockItems = useMemo(() => {
    const base =
      needsOrderOnly && fullCatalogSnapshot?.key === checkoutCatalogKey
        ? fullCatalogSnapshot.items
        : (data?.items ?? []);
    if (Object.keys(supplierOverrides).length === 0) return base;
    return base.map((item) => {
      const override = supplierOverrides[item.itemNo];
      return override !== undefined
        ? {
            ...item,
            supplier: override,
            supplierMatches: applySupplierOverrideToMatches(item.supplierMatches, override),
          }
        : item;
    });
  }, [needsOrderOnly, fullCatalogSnapshot, checkoutCatalogKey, data?.items, supplierOverrides]);

  useEffect(() => {
    try {
      localStorage.setItem("reorder-hide-pending", String(hidePendingItems));
    } catch {
      // Ignore storage errors
    }
  }, [hidePendingItems]);

  const [prevFetchParams, setPrevFetchParams] = useState({ needsOrderOnly, coverMonths });
  if (
    prevFetchParams.needsOrderOnly !== needsOrderOnly ||
    prevFetchParams.coverMonths !== coverMonths
  ) {
    setPrevFetchParams({ needsOrderOnly, coverMonths });
    setLoading(true);
    setError(null);
    setMissingStockFile(false);
  }

  useEffect(() => {
    stockAbortRef.current?.abort();
    const controller = new AbortController();
    stockAbortRef.current = controller;
    const params = new URLSearchParams({
      needs_order_only: String(needsOrderOnly),
      cover_months: String(coverMonths),
    });

    apiFetch(`/api/default?${params.toString()}`, {
      signal: controller.signal,
    })
      .then(async (response) => {
        if (!response.ok) {
          throw await extractApiError(response, `Request failed (${response.status})`);
        }
        return (await response.json()) as AnalyzeResponse;
      })
      .then((json) => {
        if (controller.signal.aborted) return;
        setData(json);
        setMissingStockFile(false);
        setPage(1);
        syncEpochFromResponse(json.datasetEpoch, json.activeStockName);
      })
      .catch((err) => {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        if (err instanceof ApiError && err.status === 404) {
          setMissingStockFile(true);
          setError(null);
        } else {
          setError(err instanceof Error ? err.message : "Failed to load stock data");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [needsOrderOnly, coverMonths, syncEpochFromResponse]);

  useEffect(() => {
    saveQtyOverrides(recommendedQtyOverrides, altQtyOverrides, newItemQtyOverrides);
  }, [recommendedQtyOverrides, altQtyOverrides, newItemQtyOverrides]);

  const canSearchNewItems =
    search.trim().length >= 2 &&
    (data?.loadedFeeds?.length ?? 0) > 0 &&
    selectedCategories.length === 0;
  const supplierSearchPausedByCategory =
    search.trim().length >= 2 &&
    (data?.loadedFeeds?.length ?? 0) > 0 &&
    selectedCategories.length > 0;
  const newItemsQueryKey = canSearchNewItems
    ? `${search.trim()}\0${String(inStockAtSupplierOnly)}\0${String(hasExplicitSort)}\0${sortKey}\0${sortDir}\0${selectedSuppliers.join("\x1f")}\0${data?.datasetEpoch ?? 0}\0${(data?.loadedFeeds ?? []).map((f) => f.feedId).join(",")}`
    : null;
  const [prevNewItemsQueryKey, setPrevNewItemsQueryKey] = useState<string | null>(newItemsQueryKey);

  if (newItemsQueryKey !== prevNewItemsQueryKey) {
    setPrevNewItemsQueryKey(newItemsQueryKey);
    if (newItemsQueryKey === null) {
      setNewSupplierItems([]);
      setNewSupplierTotal(0);
      setNewSupplierTruncated(false);
      setSearchingNewItems(false);
      setNewSupplierError(null);
    } else {
      setSearchingNewItems(true);
      setNewSupplierError(null);
    }
  }

  useEffect(() => {
    const trimmed = search.trim();
    if (!canSearchNewItems) {
      return;
    }

    const backendSortKey =
      hasExplicitSort &&
      ["cost", "inStock", "itemNo", "description", "supplier", "cat"].includes(sortKey)
        ? sortKey
        : null;

    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({
        q: trimmed,
        limit: "50",
      });
      if (inStockAtSupplierOnly) {
        params.set("in_stock_only", "true");
      }
      if (backendSortKey) {
        params.set("sort_key", backendSortKey);
        params.set("sort_dir", sortDir);
      }
      for (const sup of selectedSuppliers) {
        if (sup.trim()) {
          params.append("suppliers", sup);
        }
      }
      apiFetch(`/api/xml/search?${params.toString()}`, {
        signal: controller.signal,
      })
        .then(async (res) => {
          if (!res.ok) {
            throw await extractApiError(res, `Search failed (${res.status})`);
          }
          const json: XmlSearchResponse = await res.json();
          if (controller.signal.aborted) return;
          setNewSupplierItems(json.items);
          setNewSupplierTotal(json.totalMatches);
          setNewSupplierTruncated(json.truncated);
          setNewSupplierError(null);
        })
        .catch((err) => {
          if (
            controller.signal.aborted ||
            (err instanceof DOMException && err.name === "AbortError")
          ) {
            return;
          }
          setNewSupplierItems([]);
          setNewSupplierTotal(0);
          setNewSupplierTruncated(false);
          setNewSupplierError(
            err instanceof Error ? err.message : "Failed to search supplier feeds"
          );
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setSearchingNewItems(false);
          }
        });
    }, 200);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [
    canSearchNewItems,
    search,
    selectedSuppliers,
    selectedCategories,
    inStockAtSupplierOnly,
    data?.loadedFeeds,
    data?.datasetEpoch,
    hasExplicitSort,
    sortKey,
    sortDir,
  ]);

  useEffect(() => {
    if (uploadedFile || !data) return;
    const validItemNos =
      data.allItemNos && data.allItemNos.length > 0
        ? new Set(data.allItemNos)
        : !needsOrderOnly
          ? new Set(data.items.map((it) => it.itemNo))
          : null;
    if (!validItemNos || validItemNos.size === 0) return;

    const validFeedSuppliers = new Set((data.loadedFeeds ?? []).map((f) => f.supplierName));
    const pruned = pruneStaleQtyOverrides(
      recommendedQtyOverridesRef.current,
      altQtyOverridesRef.current,
      validItemNos,
      newItemQtyOverridesRef.current,
      validFeedSuppliers
    );
    if (pruned.changed) {
      recommendedQtyOverridesRef.current = pruned.recommended;
      altQtyOverridesRef.current = pruned.alt;
      newItemQtyOverridesRef.current = pruned.newItem;
      setRecommendedQtyOverrides(pruned.recommended);
      setAltQtyOverrides(pruned.alt);
      setNewItemQtyOverrides(pruned.newItem);
      setSortQtySnapshot(pruned.recommended);
    }
  }, [data, uploadedFile, needsOrderOnly]);

  const [prevSortDeps, setPrevSortDeps] = useState({
    data,
    search,
    selectedSuppliers,
    selectedCategories,
    inStockAtSupplierOnly,
    groupSimilar,
    coverMonths,
    supplierOverrides,
    sortKey,
    sortDir,
    hasExplicitSort,
    resetVersion,
  });

  if (
    prevSortDeps.data !== data ||
    prevSortDeps.search !== search ||
    prevSortDeps.selectedSuppliers !== selectedSuppliers ||
    prevSortDeps.selectedCategories !== selectedCategories ||
    prevSortDeps.inStockAtSupplierOnly !== inStockAtSupplierOnly ||
    prevSortDeps.groupSimilar !== groupSimilar ||
    prevSortDeps.coverMonths !== coverMonths ||
    prevSortDeps.supplierOverrides !== supplierOverrides ||
    prevSortDeps.sortKey !== sortKey ||
    prevSortDeps.sortDir !== sortDir ||
    prevSortDeps.hasExplicitSort !== hasExplicitSort ||
    prevSortDeps.resetVersion !== resetVersion
  ) {
    setPrevSortDeps({
      data,
      search,
      selectedSuppliers,
      selectedCategories,
      inStockAtSupplierOnly,
      groupSimilar,
      coverMonths,
      supplierOverrides,
      sortKey,
      sortDir,
      hasExplicitSort,
      resetVersion,
    });
    setSortQtySnapshot(recommendedQtyOverrides);
  }

  // Filter, compute defaults, and sort using the captured sortQtySnapshot
  // so editing a Recommended Qty spinbox never reorders rows mid-interaction.
  const sortedBaseRows = useMemo((): StockRowItem[] => {
    if (!data) return [];
    const q = search.trim();
    const preparedQuery = q ? prepareSearchQuery(q, data.dictionary) : undefined;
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
      if (
        inStockAtSupplierOnly &&
        !(item.supplierMatches ?? []).some((m) => m.stockQty !== null && m.stockQty > 0)
      ) {
        return false;
      }
      if (q) {
        const s = fuzzyMatchScore(
          q,
          item.itemNo,
          item.normalizedDescription,
          item.description,
          data.dictionary,
          preparedQuery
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
        directMatches.map((it) => it.groupId).filter((gid): gid is string => Boolean(gid))
      );
      if (matchedGroupIds.size > 0) {
        const directIds = new Set(directMatches.map((it) => it.itemNo));
        const extraGroupMembers = data.items.filter(
          (it) =>
            !directIds.has(it.itemNo) && it.groupId !== null && matchedGroupIds.has(it.groupId)
        );
        visibleItems = [...directMatches, ...extraGroupMembers];
      }
    }

    const preparedItems = visibleItems.map((item) => {
      const overriddenSupplier = supplierOverrides[item.itemNo];
      const effectiveSupplier = overriddenSupplier ?? item.supplier;
      const effectiveMatches =
        overriddenSupplier !== undefined
          ? applySupplierOverrideToMatches(item.supplierMatches, effectiveSupplier)
          : item.supplierMatches;
      return {
        ...item,
        supplier: effectiveSupplier,
        originalSupplier: item.supplier,
        supplierMatches: effectiveMatches,
      };
    });

    // Compute group-level Recommended Qty: assign total needed to the primary available
    // (not OOS at primary supplier) highest-selling member, 0 to the rest (#57)
    const groupAutoQty = new Map<string, number>();
    if (groupSimilar) {
      const byGroup = new Map<string, typeof preparedItems>();
      for (const item of preparedItems) {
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
        const totalRec = computeRecommendedQty(totalAvg, totalStock, coverMonths);
        const topMember = pickPrimaryMember(members);

        for (const m of members) {
          groupAutoQty.set(m.itemNo, m.itemNo === topMember.itemNo ? totalRec : 0);
        }
      }
    }

    const rows: StockRowItem[] = preparedItems.map((item) => {
      const defaultQty = groupAutoQty.has(item.itemNo)
        ? (groupAutoQty.get(item.itemNo) ?? 0)
        : computeRecommendedQty(item.averageSales, item.inStock, coverMonths);
      return {
        ...item,
        recommendedQty: defaultQty,
        calculatedRecommendedQty: defaultQty,
      };
    });

    const qtyOverrides = sortQtySnapshot;
    return rows.sort((a, b) => {
      if (q && !hasExplicitSort) {
        const sA = scoreMap.get(a.itemNo) ?? 0;
        const sB = scoreMap.get(b.itemNo) ?? 0;
        if (sB !== sA) return sB - sA;
      }
      const valA =
        sortKey === "recommendedQty" ? (qtyOverrides[a.itemNo] ?? a.recommendedQty) : a[sortKey];
      const valB =
        sortKey === "recommendedQty" ? (qtyOverrides[b.itemNo] ?? b.recommendedQty) : b[sortKey];

      if (sortKey === "lastPurchased" || sortKey === "lastSold") {
        const timeA = parseDate(String(valA ?? ""))?.getTime() ?? null;
        const timeB = parseDate(String(valB ?? ""))?.getTime() ?? null;
        if (timeA === null && timeB === null) {
          if (q && hasExplicitSort) {
            return (scoreMap.get(b.itemNo) ?? 0) - (scoreMap.get(a.itemNo) ?? 0);
          }
          return 0;
        }
        // Keep empty/missing/unparseable dates at the end regardless of sort direction
        if (timeA === null) return 1;
        if (timeB === null) return -1;
        const cmp = timeA - timeB;
        if (cmp !== 0) return sortDir === "asc" ? cmp : -cmp;
        if (q && hasExplicitSort) {
          return (scoreMap.get(b.itemNo) ?? 0) - (scoreMap.get(a.itemNo) ?? 0);
        }
        return 0;
      }

      let cmp = 0;
      if (typeof valA === "number" && typeof valB === "number") {
        cmp = valA - valB;
      } else {
        cmp = String(valA).localeCompare(String(valB));
      }
      if (cmp !== 0) return sortDir === "asc" ? cmp : -cmp;
      if (q && hasExplicitSort) {
        return (scoreMap.get(b.itemNo) ?? 0) - (scoreMap.get(a.itemNo) ?? 0);
      }
      return 0;
    });
  }, [
    data,
    search,
    selectedSuppliers,
    selectedCategories,
    inStockAtSupplierOnly,
    groupSimilar,
    coverMonths,
    supplierOverrides,
    sortKey,
    sortDir,
    hasExplicitSort,
    sortQtySnapshot,
  ]);

  const filteredAndSortedItems = useMemo((): StockRowItem[] => {
    const withOverrides =
      Object.keys(recommendedQtyOverrides).length === 0
        ? sortedBaseRows
        : sortedBaseRows.map((item) => {
            const override = recommendedQtyOverrides[item.itemNo];
            return override !== undefined ? { ...item, recommendedQty: override } : item;
          });

    // Hide In-Cart & On-Order items when toggle is ON and no search query is active
    if (!hidePendingItems || search.trim().length > 0) {
      return withOverrides;
    }

    return withOverrides.filter((item) => {
      const st = getPendingStatus(item.itemNo, item.itemNo);
      if (st.isPending) return false;
      // Also hide if an alternative for this item is in cart / on order
      if (item.supplierMatches) {
        for (const m of item.supplierMatches) {
          if (getPendingStatus(item.itemNo, m.sku).isPending) {
            return false;
          }
        }
      }
      return true;
    });
  }, [sortedBaseRows, recommendedQtyOverrides, hidePendingItems, search, getPendingStatus]);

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

  const totalExpandableCount = visibleGroupIds.length + visibleSupplierExpandKeys.length;

  const allGroupsExpanded =
    totalExpandableCount > 0 &&
    visibleGroupIds.every((gid) => expandedGroups.has(gid)) &&
    visibleSupplierExpandKeys.every((k) => expandedSupplierItems.has(k));

  const toggleSetKey = (setter: React.Dispatch<React.SetStateAction<Set<string>>>, key: string) => {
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

  const handleToggleGroupExpand = (groupId: string) => toggleSetKey(setExpandedGroups, groupId);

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
    setHasExplicitSort(true);
    setPage(1);
    if (key === sortKey) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "itemNo" || key === "description" ? "asc" : "desc");
    }
  };

  const handleRecommendedQtyChange = (itemNo: string, qty: number, calculatedQty?: number) => {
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

  const handleAltRecommendedQtyChange = (altKey: string, qty: number, autoAltQty?: number) => {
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
    newItemQtyOverridesRef.current = {};
    setRecommendedQtyOverrides({});
    setAltQtyOverrides({});
    setNewItemQtyOverrides({});
    setSortQtySnapshot({});
    clearQtyOverrides();
    setResetVersion((v) => v + 1);
    setResetModalOpen(false);
  };

  const handleNewItemQtyChange = (newItemKey: string, qty: number) => {
    setNewItemQtyOverrides((prev) => {
      if (qty <= 0) {
        if (!(newItemKey in prev)) return prev;
        const next = { ...prev };
        delete next[newItemKey];
        return next;
      }
      return { ...prev, [newItemKey]: qty };
    });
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

  const handleConfirmStockUpload = async () => {
    if (!pendingStockFile) return;
    setUploadingStock(true);
    setError(null);
    try {
      const params = new URLSearchParams({
        needs_order_only: String(needsOrderOnly),
        cover_months: String(coverMonths),
      });
      const formData = new FormData();
      formData.append("file", pendingStockFile);
      const response = await apiFetch(`/api/analyze?${params.toString()}`, {
        method: "POST",
        body: formData,
      });
      if (!response.ok) {
        throw await extractApiError(response, `Upload failed (${response.status})`);
      }
      const json: AnalyzeResponse = await response.json();
      resetAllQuantitiesAndView(true);
      setUploadedFile(pendingStockFile);
      setMissingStockFile(false);
      setData(json);
      acknowledgeLocalReset(json.datasetEpoch, `New stock file uploaded: ${pendingStockFile.name}`);
      setPendingStockFile(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload stock file");
      setPendingStockFile(null);
    } finally {
      setUploadingStock(false);
    }
  };

  const handleSplitItem = async (itemNo: string, otherItemNos: string[]) => {
    if (splitBusy) return;
    setSplitBusy(true);
    setError(null);
    try {
      const res = await apiFetch("/api/grouping/never-group", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ itemNo, otherItemNos }),
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to split item from group");
      }
      await fetchStockData(needsOrderOnly, coverMonths, syncEpochFromResponse);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Split failed");
    } finally {
      setSplitBusy(false);
    }
  };

  const handleRequestAddToCart = useCallback(
    (itemsToAdd: AddToCartItemInput[]) => {
      if (cartBusy) return;
      const valid = itemsToAdd.filter((it) => it.orderedQty > 0);
      if (valid.length === 0) return;

      const conflicts: DoubleOrderPreviewItem[] = [];
      for (const it of valid) {
        const pending = getPendingStatus(it.itemNo, it.sku);
        if (pending.isPending) {
          conflicts.push({ item: it, pending });
        }
      }

      if (conflicts.length > 0) {
        setPendingDoubleOrder({ items: valid, conflicts });
        return;
      }

      void addToCart(valid).catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to add to cart");
      });
    },
    [cartBusy, getPendingStatus, addToCart]
  );

  const handleConfirmDoubleOrder = useCallback(
    (payload: DoubleOrderConfirmPayload) => {
      if (!pendingDoubleOrder) return;
      const itemsToAdd = pendingDoubleOrder.items;
      void addToCart(itemsToAdd, payload)
        .then(() => {
          setPendingDoubleOrder(null);
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : "Failed to add to cart");
        });
    },
    [pendingDoubleOrder, addToCart]
  );

  const itemOverrideCount = Object.keys(recommendedQtyOverrides).length;
  const altOverrideCount = Object.keys(altQtyOverrides).length;
  const newItemOverrideCount = Object.keys(newItemQtyOverrides).length;
  const totalOverrideCount = itemOverrideCount + altOverrideCount + newItemOverrideCount;

  const visibleNewSupplierItems = useMemo(
    () =>
      inStockAtSupplierOnly
        ? newSupplierItems.filter((item) => item.stockQty !== null && item.stockQty > 0)
        : newSupplierItems,
    [newSupplierItems, inStockAtSupplierOnly]
  );

  const activeFilterCount =
    selectedSuppliers.length +
    selectedCategories.length +
    (inStockAtSupplierOnly ? 1 : 0) +
    (search.trim() ? 1 : 0);

  const isReorderRoute = location.pathname === "/";
  const isMobileFeedLayout = isReorderRoute && viewMode === "cards" && isMobile;

  useEffect(() => {
    if (isMobileFeedLayout) {
      return;
    }
    const handleWindowScroll = () => {
      setShowScrollTop(window.scrollY > 240);
    };
    handleWindowScroll();
    window.addEventListener("scroll", handleWindowScroll, { passive: true });
    return () => window.removeEventListener("scroll", handleWindowScroll);
  }, [isMobileFeedLayout]);

  return (
    <div
      className={
        isMobileFeedLayout
          ? "flex h-[100dvh] w-full flex-col overflow-hidden px-2.5 pt-2 pb-1"
          : "w-full px-2.5 py-2.5 sm:px-5 sm:py-4"
      }
    >
      {/* eslint-disable-next-line no-restricted-syntax -- Programmatically triggered hidden file input for Upload Stock action */}
      <input
        ref={stockFileInputRef}
        type="file"
        accept=".txt,.csv"
        className="hidden"
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) {
            setPendingStockFile(file);
          }
          e.target.value = "";
        }}
      />

      <AppHeader
        search={search}
        onSearchChange={(v) => {
          setSearch(v);
          setPage(1);
        }}
        viewMode={viewMode}
        onViewModeChange={setViewMode}
        activeFilterCount={activeFilterCount}
        selectedSuppliers={selectedSuppliers}
        selectedCategories={selectedCategories}
        inStockAtSupplierOnly={inStockAtSupplierOnly}
        onClearSuppliers={() => {
          setSelectedSuppliers([]);
          setPage(1);
        }}
        onClearCategories={() => {
          setSelectedCategories([]);
          setPage(1);
        }}
        onClearInStockAtSupplierOnly={() => {
          setInStockAtSupplierOnly(false);
          setPage(1);
        }}
        onClearAllFilters={() => {
          setSearch("");
          setSelectedSuppliers([]);
          setSelectedCategories([]);
          setInStockAtSupplierOnly(false);
          setPage(1);
        }}
        onOpenMenu={() => setDrawerOpen(true)}
        cartItemCount={cart.totalItems}
        cartUnitCount={cart.totalUnits}
        activeOrderCount={activeOrderCount}
        actionRequiredCount={actionRequiredCount}
        isDark={isDark}
        onToggleTheme={onToggleTheme}
        onOpenFeedback={() => setFeedbackModalOpen(true)}
        sseStatus={sseStatus}
        username={user.username}
        onLogout={onLogout}
        loggingOut={loggingOut}
      />

      <OptionsDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        sortKey={sortKey}
        sortDir={sortDir}
        onSort={handleSort}
        suppliers={filterSuppliers}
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
        inStockAtSupplierOnly={inStockAtSupplierOnly}
        onInStockAtSupplierOnlyChange={(v) => {
          setInStockAtSupplierOnly(v);
          setPage(1);
        }}
        activeFilterCount={activeFilterCount}
        onClearFilters={() => {
          setSearch("");
          setSelectedSuppliers([]);
          setSelectedCategories([]);
          setInStockAtSupplierOnly(false);
          setPage(1);
        }}
        viewMode={viewMode}
        onViewModeChange={setViewMode}
        needsOrderOnly={needsOrderOnly}
        onNeedsOrderOnlyChange={setNeedsOrderOnly}
        hidePendingItems={hidePendingItems}
        onHidePendingItemsChange={setHidePendingItems}
        coverMonths={coverMonths}
        onCoverMonthsChange={setCoverMonths}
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
        uploadedFileName={uploadedFile?.name ?? activeStockName}
        onUploadStockClick={() => stockFileInputRef.current?.click()}
        feedCount={data?.loadedFeeds?.length ?? 0}
        onOpenXmlModal={() => setImportModalOpen(true)}
        onOpenImportDefaults={() => setStockImportDefaultsOpen(true)}
        totalOverrideCount={totalOverrideCount}
        onOpenResetModal={() => setResetModalOpen(true)}
        cartItemCount={cart.totalItems}
        activeOrderCount={activeOrderCount}
        actionRequiredCount={actionRequiredCount}
        loading={loading}
        isDark={isDark}
        onToggleTheme={onToggleTheme}
        onOpenFeedback={() => setFeedbackModalOpen(true)}
      />

      {resetNotice && (
        <Alert color="info" className="mb-2" onDismiss={dismissResetNotice}>
          {resetNotice}
        </Alert>
      )}

      {error && (
        <Alert color="failure" className="mb-4" onDismiss={() => setError(null)}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>{error}</span>
            {location.pathname === "/" && !data && !loading && (
              <Button
                type="button"
                size="xs"
                color="light"
                onClick={() =>
                  void fetchStockData(needsOrderOnly, coverMonths, syncEpochFromResponse)
                }
              >
                Retry
              </Button>
            )}
          </div>
        </Alert>
      )}

      <main className={isMobileFeedLayout ? "flex min-h-0 flex-1 flex-col" : undefined}>
        <ErrorBoundary>
          <Suspense
            fallback={
              <div className="flex items-center justify-center py-16">
                <Spinner size="xl" />
              </div>
            }
          >
            <Routes>
              <Route
                path="/"
                element={
                  loading && !data ? (
                    <>
                      <h1 className="sr-only">Stock Reorder</h1>
                      <div className="flex items-center justify-center py-16">
                        <Spinner size="xl" />
                      </div>
                    </>
                  ) : missingStockFile && !data ? (
                    <div className="mx-auto my-8 max-w-xl rounded-xl border border-gray-200 bg-white p-6 text-center shadow-xs dark:border-neutral-800 dark:bg-neutral-950">
                      <h1 className="text-lg font-bold text-gray-900 dark:text-neutral-100">
                        No Stock File Loaded
                      </h1>
                      <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
                        Upload <code className="font-mono">STOCKLEVELINFO.TXT</code> to calculate
                        reorder quantities and match against supplier feeds.
                      </p>
                      <div className="mt-5 flex flex-wrap justify-center gap-2">
                        <Button
                          size="sm"
                          color="blue"
                          onClick={() => stockFileInputRef.current?.click()}
                        >
                          Upload STOCKLEVELINFO.TXT
                        </Button>
                        <Button size="sm" color="light" onClick={() => setImportModalOpen(true)}>
                          Supplier Feeds
                        </Button>
                        <Button
                          size="sm"
                          color="light"
                          onClick={() =>
                            void fetchStockData(needsOrderOnly, coverMonths, syncEpochFromResponse)
                          }
                        >
                          Retry
                        </Button>
                      </div>
                    </div>
                  ) : !data ? (
                    <div className="mx-auto my-8 max-w-xl rounded-xl border border-gray-200 bg-white p-6 text-center shadow-xs dark:border-neutral-800 dark:bg-neutral-950">
                      <h1 className="text-lg font-bold text-gray-900 dark:text-neutral-100">
                        Stock Reorder
                      </h1>
                      <p className="mt-2 text-sm text-gray-700 dark:text-neutral-300">
                        Unable to load stock data.
                      </p>
                      <div className="mt-4 flex justify-center gap-2">
                        <Button
                          size="sm"
                          color="blue"
                          onClick={() =>
                            void fetchStockData(needsOrderOnly, coverMonths, syncEpochFromResponse)
                          }
                        >
                          Retry
                        </Button>
                      </div>
                    </div>
                  ) : (
                    <>
                      <h1 className="sr-only">Stock Reorder</h1>
                      {supplierSearchPausedByCategory && (
                        <Alert color="info" className="mb-2 shrink-0 py-2 text-xs">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span>
                              Supplier feed search for new items is paused while a category filter
                              is active ({selectedCategories.join(", ")}). Clear the category filter
                              to search supplier feeds.
                            </span>
                            <Button
                              type="button"
                              size="xs"
                              color="light"
                              onClick={() => {
                                setSelectedCategories([]);
                                setPage(1);
                              }}
                            >
                              Clear category filter
                            </Button>
                          </div>
                        </Alert>
                      )}
                      {viewMode === "cards" ? (
                        <StockCardGrid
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
                          inStockAtSupplierOnly={inStockAtSupplierOnly}
                          onInStockAtSupplierOnlyChange={(v) => {
                            setInStockAtSupplierOnly(v);
                            setPage(1);
                          }}
                          groupCount={totalExpandableCount}
                          allGroupsExpanded={allGroupsExpanded}
                          onToggleExpandAll={handleToggleExpandAll}
                          isMobile={isMobile}
                          savedPosition={savedPosition}
                          resetToken={resetToken}
                          onActiveEntryChange={reportPosition}
                          getPendingStatus={getPendingStatus}
                          onAddToCart={handleRequestAddToCart}
                          cartBusy={cartBusy}
                          splitBusy={splitBusy}
                          newSupplierItems={visibleNewSupplierItems}
                          newSupplierTotal={newSupplierTotal}
                          newSupplierTruncated={newSupplierTruncated}
                          searchingNewItems={searchingNewItems}
                          newSupplierError={newSupplierError}
                          newItemQtyOverrides={newItemQtyOverrides}
                          onNewItemQtyChange={handleNewItemQtyChange}
                          hasExplicitSort={hasExplicitSort}
                          sortRevision={sortedBaseRows}
                        />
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
                          inStockAtSupplierOnly={inStockAtSupplierOnly}
                          onInStockAtSupplierOnlyChange={(v) => {
                            setInStockAtSupplierOnly(v);
                            setPage(1);
                          }}
                          groupCount={totalExpandableCount}
                          allGroupsExpanded={allGroupsExpanded}
                          onToggleExpandAll={handleToggleExpandAll}
                          getPendingStatus={getPendingStatus}
                          onAddToCart={handleRequestAddToCart}
                          cartBusy={cartBusy}
                          splitBusy={splitBusy}
                          newSupplierItems={visibleNewSupplierItems}
                          newSupplierTotal={newSupplierTotal}
                          newSupplierTruncated={newSupplierTruncated}
                          searchingNewItems={searchingNewItems}
                          newSupplierError={newSupplierError}
                          newItemQtyOverrides={newItemQtyOverrides}
                          onNewItemQtyChange={handleNewItemQtyChange}
                          hasExplicitSort={hasExplicitSort}
                          sortRevision={sortedBaseRows}
                        />
                      )}
                    </>
                  )
                }
              />
              <Route
                path="/checkout"
                element={
                  <CheckoutPage
                    cart={cart}
                    orders={orders}
                    stockItems={checkoutStockItems}
                    getPendingStatus={getPendingStatus}
                    onUpdateQty={updateCartQty}
                    onRemoveItem={removeCartItem}
                    onClearCart={clearCart}
                    onCheckoutSupplier={checkoutSupplier}
                    onAddToExistingOrder={addCartToOrder}
                    onOpenImportDefaults={() => setStockImportDefaultsOpen(true)}
                    deliveryMinimums={deliveryMinimums}
                    onSaveDeliveryMinimum={saveDeliveryMinimum}
                    onAddToCart={handleRequestAddToCart}
                    coverMonths={coverMonths}
                    busy={cartBusy}
                    cartLoading={cartLoading}
                    cartError={cartError}
                    onRetryCart={() => void refreshCart()}
                  />
                }
              />
              <Route
                path="/orders"
                element={
                  <OrdersPage
                    dashboard={orders}
                    onResolveActionTicket={resolveActionTicket}
                    onReaddShortfall={readdShortfallToCart}
                    onDeleteTicket={deleteTicket}
                    ordersLoading={ordersLoading}
                    ordersError={ordersError}
                    onRetryOrders={() => void refreshOrders()}
                  />
                }
              />
              <Route
                path="/orders/all"
                element={
                  <OrderDetailPage
                    mode="all"
                    viewMode={viewMode}
                    periodLabels={data?.periodLabels}
                    onUploadDocument={uploadTicketDocument}
                    onCancelTicket={cancelTicket}
                    onDeleteTicket={deleteTicket}
                    onResolveActionTicket={resolveActionTicket}
                    onReaddShortfall={readdShortfallToCart}
                    ordersRevision={ordersRevision}
                  />
                }
              />
              <Route
                path="/orders/supplier/:supplierKey"
                element={
                  <OrderDetailPage
                    mode="supplier"
                    viewMode={viewMode}
                    periodLabels={data?.periodLabels}
                    onUploadDocument={uploadTicketDocument}
                    onCancelTicket={cancelTicket}
                    onDeleteTicket={deleteTicket}
                    onResolveActionTicket={resolveActionTicket}
                    onReaddShortfall={readdShortfallToCart}
                    ordersRevision={ordersRevision}
                  />
                }
              />
              <Route
                path="/orders/:ticketId"
                element={
                  <OrderDetailPage
                    mode="ticket"
                    viewMode={viewMode}
                    periodLabels={data?.periodLabels}
                    onUploadDocument={uploadTicketDocument}
                    onCancelTicket={cancelTicket}
                    onDeleteTicket={deleteTicket}
                    onResolveActionTicket={resolveActionTicket}
                    onReaddShortfall={readdShortfallToCart}
                    onAcknowledgeDiscrepancies={acknowledgeDiscrepancies}
                    onEscalateDiscrepancies={escalateDiscrepancies}
                    onRescanDocuments={rescanTicketDocuments}
                    onOpenImportDefaults={() => setStockImportDefaultsOpen(true)}
                    ordersRevision={ordersRevision}
                  />
                }
              />
              <Route
                path="*"
                element={
                  <div className="mx-auto my-12 max-w-md rounded-xl border border-gray-200 bg-white p-6 text-center shadow-xs dark:border-neutral-800 dark:bg-neutral-950">
                    <h1 className="text-lg font-bold text-gray-900 dark:text-neutral-100">
                      Page Not Found
                    </h1>
                    <p className="mt-2 text-sm text-gray-600 dark:text-neutral-400">
                      The requested page does not exist.
                    </p>
                    <div className="mt-4">
                      <Link
                        to="/"
                        className="inline-flex items-center rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700"
                      >
                        Back to Reorder
                      </Link>
                    </div>
                  </div>
                }
              />
            </Routes>
          </Suspense>
        </ErrorBoundary>
      </main>

      <Suspense fallback={null}>
        {pendingDoubleOrder !== null && (
          <DoubleOrderConfirmModal
            open={pendingDoubleOrder !== null}
            onClose={() => !cartBusy && setPendingDoubleOrder(null)}
            onConfirm={handleConfirmDoubleOrder}
            conflicts={pendingDoubleOrder?.conflicts ?? []}
            busy={cartBusy}
          />
        )}

        {importModalOpen && (
          <ImportSupplierProductsModal
            open={importModalOpen}
            onClose={() => setImportModalOpen(false)}
            feeds={data?.loadedFeeds ?? []}
            totalOverrideCount={totalOverrideCount}
            currentEpoch={datasetEpoch}
            onDatasetResetConfirmed={(epoch, reason) => {
              resetAllQuantitiesAndView(true);
              acknowledgeLocalReset(epoch, reason ?? "Supplier feeds updated");
            }}
            onFeedsUpdated={() =>
              void fetchStockData(needsOrderOnly, coverMonths, syncEpochFromResponse)
            }
          />
        )}

        {pendingStockFile !== null && (
          <ConfirmDatasetResetModal
            open={pendingStockFile !== null}
            onClose={() => !uploadingStock && setPendingStockFile(null)}
            onConfirm={() => void handleConfirmStockUpload()}
            busy={uploadingStock}
            totalOverrideCount={totalOverrideCount}
            actionTitle="Upload New Stock File & Reset"
            actionDetail={
              pendingStockFile
                ? `Uploading "${pendingStockFile.name}" will replace the active stock list for all users.`
                : ""
            }
            confirmButtonLabel="Upload & Reset All"
          />
        )}

        {resetModalOpen && (
          <ResetQuantitiesModal
            open={resetModalOpen}
            onClose={() => setResetModalOpen(false)}
            onConfirm={handleConfirmResetQuantities}
            itemOverrideCount={itemOverrideCount}
            altOverrideCount={altOverrideCount}
            newItemOverrideCount={newItemOverrideCount}
          />
        )}

        {stockImportDefaultsOpen && (
          <StockImportDefaultsModal
            open={stockImportDefaultsOpen}
            onClose={() => setStockImportDefaultsOpen(false)}
            onSaved={() => {
              void refreshCart();
              void refreshOrders();
            }}
          />
        )}

        {feedbackModalOpen && (
          <FeedbackModal
            open={feedbackModalOpen}
            onClose={() => setFeedbackModalOpen(false)}
            context={{
              route: location.pathname,
              viewMode,
              datasetEpoch,
            }}
          />
        )}
      </Suspense>

      <UndoToast
        message={undoState?.label ?? null}
        onUndo={() =>
          void undoLastAdd().catch((err) =>
            setError(err instanceof Error ? err.message : "Failed to undo cart change")
          )
        }
        onDismiss={dismissUndo}
      />

      {!isMobileFeedLayout && showScrollTop && (
        <Button
          type="button"
          color="blue"
          pill
          size="sm"
          onClick={() => window.scrollTo({ top: 0, behavior: "smooth" })}
          aria-label="Go to top"
          title="Go to top"
          className="fixed bottom-5 right-5 z-30 h-10 w-10 shadow-lg p-0"
        >
          <svg
            aria-hidden="true"
            className="h-5 w-5"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2.5}
              d="M5 15l7-7 7 7"
            />
          </svg>
        </Button>
      )}
    </div>
  );
}

function AppRoutes() {
  const { user, loading, loggingOut, logout } = useAuth();
  const { isDark, toggleTheme } = useTheme();
  const location = useLocation();

  return (
    <Routes>
      <Route
        path="/login"
        element={
          loading ? (
            <AuthLoadingScreen />
          ) : user ? (
            <Navigate to={getSafeRedirectTarget(location.state)} replace />
          ) : (
            <LoginPage />
          )
        }
      />
      <Route
        path="/pricing"
        element={
          <ErrorBoundary>
            <Suspense fallback={<AuthLoadingScreen />}>
              <PricingPage isDark={isDark} onToggleTheme={toggleTheme} />
            </Suspense>
          </ErrorBoundary>
        }
      />
      <Route
        path="*"
        element={
          loading ? (
            <AuthLoadingScreen />
          ) : !user ? (
            <Navigate
              to="/login"
              replace
              state={{ from: `${location.pathname}${location.search}` }}
            />
          ) : (
            <AuthenticatedWorkspace
              user={user}
              onLogout={() => void logout()}
              loggingOut={loggingOut}
              isDark={isDark}
              onToggleTheme={toggleTheme}
            />
          )
        }
      />
    </Routes>
  );
}

export default function App() {
  return (
    <ThemeProvider theme={amoledTheme}>
      <AuthProvider>
        <AppRoutes />
      </AuthProvider>
    </ThemeProvider>
  );
}
