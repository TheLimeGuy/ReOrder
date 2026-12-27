import { useEffect, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  ButtonGroup,
  Card,
  Label,
  Navbar,
  Pagination,
  Select,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
  TextInput,
  ToggleSwitch,
} from "flowbite-react";
import { Link } from "react-router-dom";
import { ImageLightbox, LightboxItem } from "../components/ImageLightbox";
import { PricingSettingsModal } from "../components/PricingSettingsModal";
import { ProductImage } from "../components/ProductImage";
import { useAuth } from "../hooks/useAuth";
import { extractApiError } from "../lib/apiError";
import { AVAILABILITY_META, formatZarPrice } from "../lib/pricingFormat";
import { safeHttpUrl } from "../lib/safeHttpUrl";
import { PricingSortOption, PublicPricingItem, PublicPricingResponse } from "../types/pricing";

interface PricingPageProps {
  isDark: boolean;
  onToggleTheme: () => void;
}

const PAGE_SIZE_OPTIONS = [12, 24, 48, 96] as const;

export function PricingPage({ isDark, onToggleTheme }: PricingPageProps) {
  const { user, logout, loggingOut } = useAuth();
  const [searchInput, setSearchInput] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [category, setCategory] = useState("");
  const [inStockOnly, setInStockOnly] = useState(false);
  const [sort, setSort] = useState<PricingSortOption>("description");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(24);
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [reloadNonce, setReloadNonce] = useState(0);
  const [lightboxItem, setLightboxItem] = useState<LightboxItem | null>(null);

  const [data, setData] = useState<PublicPricingResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedSearch(searchInput.trim());
    }, 180);
    return () => window.clearTimeout(timer);
  }, [searchInput]);

  const pricingQueryKey = `${debouncedSearch}\0${category}\0${String(inStockOnly)}\0${sort}\0${page}\0${pageSize}\0${reloadNonce}`;
  const [prevPricingQueryKey, setPrevPricingQueryKey] = useState(pricingQueryKey);

  if (pricingQueryKey !== prevPricingQueryKey) {
    setPrevPricingQueryKey(pricingQueryKey);
    setLoading(true);
    setError(null);
  }

  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({
      sort,
      page: String(page),
      page_size: String(pageSize),
    });
    if (debouncedSearch) {
      params.set("q", debouncedSearch);
    }
    if (category) {
      params.set("category", category);
    }
    if (inStockOnly) {
      params.set("in_stock_only", "true");
    }

    fetch(`/api/public/pricing/items?${params.toString()}`, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          throw await extractApiError(res, `Failed to load price list (${res.status})`);
        }
        return (await res.json()) as PublicPricingResponse;
      })
      .then((json) => {
        if (controller.signal.aborted) return;
        setData(json);
      })
      .catch((err) => {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load price list");
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [debouncedSearch, category, inStockOnly, sort, page, pageSize, reloadNonce]);

  const handleClearFilters = () => {
    setSearchInput("");
    setDebouncedSearch("");
    setCategory("");
    setInStockOnly(false);
    setSort("description");
    setPage(1);
  };

  const openLightbox = (item: PublicPricingItem) => {
    const safeSrc = safeHttpUrl(item.imageUrl);
    if (!safeSrc) return;
    setLightboxItem({
      src: safeSrc,
      sku: item.sku,
      description: item.description,
    });
  };

  const hasFilters = Boolean(searchInput.trim() || category || inStockOnly);
  const items = data?.items ?? [];
  const categories = data?.categories ?? [];
  const totalItems = data?.totalItems ?? 0;
  const totalPages = data?.totalPages ?? 1;
  const vatPct = data?.vatPct ?? 15;
  const startIdx = totalItems === 0 ? 0 : (page - 1) * pageSize + 1;
  const endIdx = Math.min(page * pageSize, totalItems);

  return (
    <div className="min-h-screen w-full bg-gray-50 px-2.5 py-2.5 text-gray-900 dark:bg-black dark:text-neutral-100 sm:px-5 sm:py-4">
      <div className="mx-auto max-w-7xl space-y-4">
        <Navbar fluid rounded border className="shadow-xs">
          <div className="flex min-w-0 items-center gap-2.5">
            <h1 className="truncate text-base font-bold text-gray-900 dark:text-neutral-100 sm:text-lg">
              Product Price List
            </h1>
            <Badge color="info" className="hidden shrink-0 sm:inline-flex">
              Incl. {vatPct}% VAT
            </Badge>
          </div>

          <div className="flex shrink-0 flex-wrap items-center gap-1.5">
            {user && (
              <nav
                aria-label="Staff navigation"
                className="hidden items-center gap-1 rounded-lg border border-gray-300 bg-gray-100 p-0.5 sm:inline-flex dark:border-neutral-800 dark:bg-black"
              >
                <Link
                  to="/"
                  className="rounded-md px-2.5 py-1 text-xs font-medium text-gray-600 transition hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                >
                  Reorder
                </Link>
                <Link
                  to="/checkout"
                  className="rounded-md px-2.5 py-1 text-xs font-medium text-gray-600 transition hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                >
                  Checkout
                </Link>
                <Link
                  to="/orders"
                  className="rounded-md px-2.5 py-1 text-xs font-medium text-gray-600 transition hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                >
                  Orders
                </Link>
              </nav>
            )}

            {user && (
              <Button type="button" size="xs" color="blue" onClick={() => setSettingsOpen(true)}>
                Pricing Settings
              </Button>
            )}

            <Button
              type="button"
              size="xs"
              color="light"
              onClick={onToggleTheme}
              aria-label={isDark ? "Switch to light mode" : "Switch to AMOLED dark mode"}
              title={isDark ? "Switch to light mode" : "Switch to AMOLED dark mode"}
              className="h-8 w-8 p-0"
            >
              {isDark ? (
                <svg
                  aria-hidden="true"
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
                  aria-hidden="true"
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
            </Button>

            {user ? (
              <div className="flex items-center gap-1.5">
                <Badge color="gray" className="hidden max-w-[110px] truncate md:inline-flex">
                  {user.username}
                </Badge>
                <Button size="xs" color="light" onClick={() => void logout()} disabled={loggingOut}>
                  {loggingOut ? "Signing out..." : "Log out"}
                </Button>
              </div>
            ) : (
              <Button as={Link} to="/login" size="xs" color="light">
                Staff Login
              </Button>
            )}
          </div>
        </Navbar>

        {user && (
          <nav
            aria-label="Mobile staff navigation"
            className="flex items-center justify-around gap-1 rounded-lg border border-gray-300 bg-gray-100 p-1 sm:hidden dark:border-neutral-800 dark:bg-black"
          >
            <Link
              to="/"
              className="flex-1 rounded-md px-2.5 py-1.5 text-center text-xs font-medium text-gray-700 transition hover:bg-white hover:text-gray-900 dark:text-neutral-300 dark:hover:bg-neutral-900 dark:hover:text-neutral-100"
            >
              Reorder
            </Link>
            <Link
              to="/checkout"
              className="flex-1 rounded-md px-2.5 py-1.5 text-center text-xs font-medium text-gray-700 transition hover:bg-white hover:text-gray-900 dark:text-neutral-300 dark:hover:bg-neutral-900 dark:hover:text-neutral-100"
            >
              Checkout
            </Link>
            <Link
              to="/orders"
              className="flex-1 rounded-md px-2.5 py-1.5 text-center text-xs font-medium text-gray-700 transition hover:bg-white hover:text-gray-900 dark:text-neutral-300 dark:hover:bg-neutral-900 dark:hover:text-neutral-100"
            >
              Orders
            </Link>
          </nav>
        )}

        <Card>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-12 md:items-end">
            <div className="md:col-span-4">
              <Label htmlFor="pricing-search" className="mb-1 block text-xs">
                Search Products
              </Label>
              <div className="relative">
                <TextInput
                  id="pricing-search"
                  sizing="sm"
                  placeholder="Search SKU or description..."
                  value={searchInput}
                  onChange={(e) => {
                    setSearchInput(e.target.value);
                    setPage(1);
                  }}
                />
                {searchInput && (
                  <Button
                    type="button"
                    size="xs"
                    color="light"
                    aria-label="Clear search"
                    onClick={() => {
                      setSearchInput("");
                      setDebouncedSearch("");
                      setPage(1);
                    }}
                    className="absolute right-1.5 top-1/2 -translate-y-1/2 border-0 bg-transparent dark:bg-transparent px-1.5 py-0.5"
                  >
                    ×
                  </Button>
                )}
              </div>
            </div>

            <div className="md:col-span-2">
              <Label htmlFor="pricing-category" className="mb-1 block text-xs">
                Category
              </Label>
              <Select
                id="pricing-category"
                sizing="sm"
                value={category}
                onChange={(e) => {
                  setCategory(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">All categories</option>
                {categories.map((cat) => (
                  <option key={cat} value={cat}>
                    {cat}
                  </option>
                ))}
              </Select>
            </div>

            <div className="md:col-span-2">
              <Label htmlFor="pricing-sort" className="mb-1 block text-xs">
                Sort By
              </Label>
              <Select
                id="pricing-sort"
                sizing="sm"
                value={sort}
                onChange={(e) => {
                  setSort(e.target.value as PricingSortOption);
                  setPage(1);
                }}
              >
                <option value="description">Description (A–Z)</option>
                <option value="sku">SKU (A–Z)</option>
                <option value="category">Category</option>
                <option value="price_asc">Price: Low to High</option>
                <option value="price_desc">Price: High to Low</option>
              </Select>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 md:col-span-4 md:justify-end">
              <ToggleSwitch
                checked={inStockOnly}
                label="In stock only"
                onChange={(checked) => {
                  setInStockOnly(checked);
                  setPage(1);
                }}
              />

              <ButtonGroup role="group" aria-label="Pricing view mode">
                <Button
                  type="button"
                  size="xs"
                  color={viewMode === "cards" ? "blue" : "light"}
                  aria-pressed={viewMode === "cards"}
                  onClick={() => setViewMode("cards")}
                >
                  Cards
                </Button>
                <Button
                  type="button"
                  size="xs"
                  color={viewMode === "table" ? "blue" : "light"}
                  aria-pressed={viewMode === "table"}
                  onClick={() => setViewMode("table")}
                >
                  Table
                </Button>
              </ButtonGroup>
            </div>
          </div>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 border-t border-gray-200 pt-2.5 text-xs text-gray-600 dark:border-neutral-800 dark:text-neutral-400">
            <div className="flex flex-wrap items-center gap-2">
              <span>
                {totalItems === 0
                  ? "Showing 0 products"
                  : `Showing ${startIdx}–${endIdx} of ${totalItems} products`}
              </span>
              <Badge color="info" className="sm:hidden">
                Incl. {vatPct}% VAT
              </Badge>
              {hasFilters && (
                <Button type="button" size="xs" color="light" onClick={handleClearFilters}>
                  Clear filters
                </Button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <Label htmlFor="pricing-page-size" className="text-xs">
                Per page:
              </Label>
              <Select
                id="pricing-page-size"
                sizing="sm"
                value={String(pageSize)}
                onChange={(e) => {
                  setPageSize(Number(e.target.value));
                  setPage(1);
                }}
              >
                {PAGE_SIZE_OPTIONS.map((size) => (
                  <option key={size} value={String(size)}>
                    {size}
                  </option>
                ))}
              </Select>
            </div>
          </div>
        </Card>

        {error && (
          <Alert color="failure" onDismiss={() => setError(null)}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>{error}</span>
              <Button
                type="button"
                size="xs"
                color="light"
                onClick={() => setReloadNonce((n) => n + 1)}
              >
                Retry
              </Button>
            </div>
          </Alert>
        )}

        <main aria-label="Product catalog">
          {loading && !data ? (
            <div
              role="status"
              aria-label="Loading products"
              className="flex items-center justify-center py-20"
            >
              <Spinner size="xl" />
            </div>
          ) : items.length === 0 ? (
            <Alert color="info">
              {hasFilters
                ? "No products match your current search or filters."
                : "No products are currently available in the price list."}
            </Alert>
          ) : viewMode === "cards" ? (
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {items.map((item) => {
                const avail = AVAILABILITY_META[item.availability] ?? AVAILABILITY_META.on_request;
                return (
                  <Card
                    key={item.sku}
                    className="overflow-hidden [&>div]:flex [&>div]:h-full [&>div]:flex-col [&>div]:justify-between [&>div]:gap-3 [&>div]:p-0"
                  >
                    <ProductImage
                      src={item.imageUrl}
                      alt={item.description}
                      showPlaceholder
                      onOpenLightbox={item.imageUrl ? () => openLightbox(item) : undefined}
                    />
                    <div className="flex flex-1 flex-col justify-between gap-3 p-4">
                      <div className="space-y-2">
                        <div className="flex flex-wrap items-center justify-between gap-1.5">
                          <Badge color="gray" className="font-mono text-[11px]">
                            {item.category}
                          </Badge>
                          <Badge color={avail.color} className="text-[11px]">
                            {avail.label}
                          </Badge>
                        </div>
                        <div className="font-mono text-xs text-gray-500 dark:text-neutral-400">
                          {item.sku}
                        </div>
                        <h2 className="line-clamp-2 text-sm font-semibold text-gray-900 dark:text-neutral-100">
                          {item.description}
                        </h2>
                      </div>

                      <div className="border-t border-gray-100 pt-2.5 dark:border-neutral-800">
                        <div className="text-lg font-bold text-gray-900 dark:text-white">
                          {formatZarPrice(item.priceInclVat)}
                        </div>
                        {item.priceInclVat !== null && (
                          <div className="text-[11px] text-gray-500 dark:text-neutral-400">
                            Incl. {vatPct}% VAT
                          </div>
                        )}
                      </div>
                    </div>
                  </Card>
                );
              })}
            </div>
          ) : (
            <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-800">
              <Table hoverable striped>
                <TableHead>
                  <TableRow>
                    <TableHeadCell>SKU</TableHeadCell>
                    <TableHeadCell>Description</TableHeadCell>
                    <TableHeadCell>Category</TableHeadCell>
                    <TableHeadCell>Availability</TableHeadCell>
                    <TableHeadCell className="text-right">Price (Incl. VAT)</TableHeadCell>
                  </TableRow>
                </TableHead>
                <TableBody className="divide-y divide-gray-200 dark:divide-neutral-800">
                  {items.map((item) => {
                    const avail =
                      AVAILABILITY_META[item.availability] ?? AVAILABILITY_META.on_request;
                    return (
                      <TableRow key={item.sku}>
                        <TableCell className="whitespace-nowrap font-mono text-xs text-gray-700 dark:text-neutral-300">
                          {item.sku}
                        </TableCell>
                        <TableCell className="min-w-[220px] font-medium text-gray-900 dark:text-neutral-100">
                          {item.description}
                        </TableCell>
                        <TableCell>
                          <Badge color="gray" className="w-fit font-mono">
                            {item.category}
                          </Badge>
                        </TableCell>
                        <TableCell>
                          <Badge color={avail.color} className="w-fit whitespace-nowrap">
                            {avail.label}
                          </Badge>
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-right font-bold text-gray-900 dark:text-white">
                          {formatZarPrice(item.priceInclVat)}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
        </main>

        {totalPages > 1 && (
          <div className="flex justify-center pt-2">
            <Pagination
              currentPage={page}
              totalPages={totalPages}
              onPageChange={(nextPage) => setPage(nextPage)}
              showIcons
            />
          </div>
        )}
      </div>

      {user && settingsOpen && (
        <PricingSettingsModal
          open={settingsOpen}
          onClose={() => setSettingsOpen(false)}
          onSaved={() => setReloadNonce((n) => n + 1)}
        />
      )}

      <ImageLightbox item={lightboxItem} onClose={() => setLightboxItem(null)} />
    </div>
  );
}
