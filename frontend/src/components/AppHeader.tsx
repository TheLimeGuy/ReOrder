import { Badge, Button, Navbar, TextInput } from "flowbite-react";
import { NavLink, useLocation } from "react-router-dom";
import { SseConnectionStatus } from "../hooks/useDeviceSession";
import { ViewMode } from "../types/stock";

interface AppHeaderProps {
  search: string;
  onSearchChange: (value: string) => void;
  viewMode: ViewMode;
  onViewModeChange: (mode: ViewMode) => void;
  activeFilterCount: number;
  selectedSuppliers: string[];
  selectedCategories: string[];
  inStockAtSupplierOnly: boolean;
  onClearSuppliers: () => void;
  onClearCategories: () => void;
  onClearInStockAtSupplierOnly: () => void;
  onClearAllFilters: () => void;
  onOpenMenu: () => void;
  cartItemCount: number;
  cartUnitCount: number;
  activeOrderCount: number;
  actionRequiredCount: number;
  isDark: boolean;
  onToggleTheme: () => void;
  sseStatus?: SseConnectionStatus;
  username?: string | null;
  onLogout?: () => void;
  loggingOut?: boolean;
}

export function AppHeader({
  search,
  onSearchChange,
  viewMode,
  onViewModeChange,
  activeFilterCount,
  selectedSuppliers,
  selectedCategories,
  inStockAtSupplierOnly,
  onClearSuppliers,
  onClearCategories,
  onClearInStockAtSupplierOnly,
  onClearAllFilters,
  onOpenMenu,
  cartItemCount,
  cartUnitCount,
  activeOrderCount,
  actionRequiredCount,
  isDark,
  onToggleTheme,
  sseStatus = "connected",
  username,
  onLogout,
  loggingOut = false,
}: AppHeaderProps) {
  const location = useLocation();
  const path = location.pathname;
  const isReorderPage = path === "/";
  const isCheckoutPage = path === "/checkout";
  const isOrderDetailPage = path.startsWith("/orders/") && path !== "/orders";

  const hasFilterChips =
    isReorderPage &&
    (selectedSuppliers.length > 0 ||
      selectedCategories.length > 0 ||
      inStockAtSupplierOnly);

  const mobileBadgeParts: string[] = [];
  if (activeFilterCount > 0) mobileBadgeParts.push(`${activeFilterCount} filter(s)`);
  if (cartItemCount > 0) mobileBadgeParts.push(`${cartItemCount} in cart`);
  if (actionRequiredCount > 0) mobileBadgeParts.push(`${actionRequiredCount} action required`);

  return (
    <div className="sticky top-0 z-20 mb-3 space-y-1.5">
      <Navbar fluid rounded border className="shadow-sm">
        <button
          type="button"
          onClick={onOpenMenu}
          aria-label={
            mobileBadgeParts.length > 0
              ? `Open menu and options (${mobileBadgeParts.join(", ")})`
              : "Open menu and options"
          }
          title="Filters, sort, uploads & settings"
          className="relative inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-gray-200 bg-gray-50 text-gray-700 hover:bg-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-200 dark:hover:bg-neutral-900"
        >
          <svg
            aria-hidden="true"
            className="h-4 w-4"
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M4 6h16M4 12h16M4 18h16"
            />
          </svg>
          {activeFilterCount > 0 && (
            <span className="absolute -right-1 -top-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-blue-600 px-1 text-[10px] font-bold text-white">
              {activeFilterCount}
            </span>
          )}
          {actionRequiredCount > 0 ? (
            <span
              className="absolute -bottom-1 -right-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white sm:hidden"
              aria-hidden="true"
            >
              !{actionRequiredCount}
            </span>
          ) : (
            cartItemCount > 0 && (
              <span
                className="absolute -bottom-1 -right-1 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-emerald-600 px-1 text-[10px] font-bold text-white sm:hidden"
                aria-hidden="true"
              >
                {cartItemCount}
              </span>
            )
          )}
        </button>

        {isReorderPage ? (
          <div className="relative min-w-0 flex-1">
            <TextInput
              id="search-input"
              sizing="sm"
              aria-label="Search item number or description"
              placeholder="Search item no. or description..."
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
            />
            {search && (
              <button
                type="button"
                onClick={() => onSearchChange("")}
                aria-label="Clear search"
                title="Clear search"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-xs font-semibold text-gray-600 hover:bg-gray-100 hover:text-gray-800 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-neutral-200"
              >
                ×
              </button>
            )}
          </div>
        ) : (
          <div className="min-w-0 flex-1 truncate text-sm font-semibold text-gray-800 dark:text-neutral-100">
            {isCheckoutPage ? "Cart & Supplier Checkout" : "Orders & Tracking"}
          </div>
        )}

        <div className="flex shrink-0 items-center gap-1.5">
          {sseStatus === "reconnecting" && (
            <span
              role="status"
              aria-live="polite"
              title="Live sync disconnected — reconnecting automatically"
              className="inline-flex items-center gap-1 rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200"
            >
              <span
                aria-hidden="true"
                className="h-1.5 w-1.5 animate-pulse rounded-full bg-amber-500"
              />
              <span className="hidden md:inline">Reconnecting</span>
            </span>
          )}
          <nav
            aria-label="Primary pages"
            className="hidden sm:inline-flex items-center rounded-lg border border-gray-300 bg-gray-100 p-0.5 dark:border-neutral-800 dark:bg-black"
          >
            <NavLink
              to="/"
              end
              className={({ isActive }) =>
                `rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  isActive
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                }`
              }
            >
              Reorder
            </NavLink>
            <NavLink
              to="/checkout"
              className={({ isActive }) =>
                `inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  isActive
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                }`
              }
            >
              <span>Checkout</span>
              {cartItemCount > 0 && (
                <span
                  className="inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-blue-600 px-1 text-[10px] font-bold text-white"
                  title={`${cartItemCount} line(s), ${cartUnitCount} unit(s) in cart`}
                >
                  {cartItemCount}
                </span>
              )}
            </NavLink>
            <NavLink
              to="/orders"
              className={({ isActive }) =>
                `inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  isActive
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                }`
              }
            >
              <span>Orders</span>
              {activeOrderCount > 0 && (
                <span className="inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-amber-600 px-1 text-[10px] font-bold text-white">
                  {activeOrderCount}
                </span>
              )}
              {actionRequiredCount > 0 && (
                <span
                  className="inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-red-600 px-1 text-[10px] font-bold text-white"
                  title={`${actionRequiredCount} Action Required ticket(s)`}
                >
                  !{actionRequiredCount}
                </span>
              )}
            </NavLink>
          </nav>

          {(isReorderPage || isOrderDetailPage) && (
            <div
              role="group"
              aria-label="View mode"
              className="inline-flex rounded-lg border border-gray-300 bg-gray-100 p-0.5 dark:border-neutral-800 dark:bg-black"
            >
              <button
                type="button"
                onClick={() => onViewModeChange("table")}
                aria-pressed={viewMode === "table"}
                aria-label="Table view"
                title="Switch to Table View"
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition ${
                  viewMode === "table"
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                }`}
              >
                <svg
                  aria-hidden="true"
                  className="h-3.5 w-3.5"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M3 10h18M3 14h18M3 6h18M3 18h18"
                  />
                </svg>
                <span className="hidden md:inline">Table</span>
              </button>
              <button
                type="button"
                onClick={() => onViewModeChange("cards")}
                aria-pressed={viewMode === "cards"}
                aria-label="Cards view"
                title="Switch to Card View"
                className={`inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition ${
                  viewMode === "cards"
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                }`}
              >
                <svg
                  aria-hidden="true"
                  className="h-3.5 w-3.5"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M4 5a1 1 0 011-1h4a1 1 0 011 1v5a1 1 0 01-1 1H5a1 1 0 01-1-1V5zm10 0a1 1 0 011-1h4a1 1 0 011 1v5a1 1 0 01-1 1h-4a1 1 0 01-1-1V5zM4 15a1 1 0 011-1h4a1 1 0 011 1v4a1 1 0 01-1 1H5a1 1 0 01-1-1v-4zm10 0a1 1 0 011-1h4a1 1 0 011 1v4a1 1 0 01-1 1h-4a1 1 0 01-1-1v-4z"
                  />
                </svg>
                <span className="hidden md:inline">Cards</span>
              </button>
            </div>
          )}

          <div className="hidden md:flex md:items-center md:gap-1.5">
            <button
              type="button"
              onClick={onToggleTheme}
              aria-label={
                isDark ? "Switch to light mode" : "Switch to AMOLED dark mode"
              }
              title={
                isDark
                  ? "Switch to bright light colors"
                  : "Switch to pure black dark colors"
              }
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-gray-300 bg-white text-gray-700 hover:bg-gray-100 focus:outline-none focus:ring-2 focus:ring-blue-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-200 dark:hover:bg-neutral-900"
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
            </button>
          </div>

          {username && (
            <div className="flex items-center gap-1.5">
              <Badge
                color="gray"
                className="max-w-[110px] truncate"
                title={`Signed in as ${username}`}
              >
                {username}
              </Badge>
              {onLogout && (
                <Button
                  size="xs"
                  color="light"
                  onClick={onLogout}
                  disabled={loggingOut}
                >
                  {loggingOut ? "Signing out..." : "Log out"}
                </Button>
              )}
            </div>
          )}
        </div>
      </Navbar>

      {hasFilterChips && (
        <div className="flex flex-wrap items-center gap-1.5 px-1">
          {selectedSuppliers.length > 0 && (
            <button
              type="button"
              onClick={onClearSuppliers}
              className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-800 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
            >
              <span>Suppliers ({selectedSuppliers.length})</span>
              <span>×</span>
            </button>
          )}
          {selectedCategories.length > 0 && (
            <button
              type="button"
              onClick={onClearCategories}
              className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-800 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
            >
              <span>Categories ({selectedCategories.length})</span>
              <span>×</span>
            </button>
          )}
          {inStockAtSupplierOnly && (
            <button
              type="button"
              onClick={onClearInStockAtSupplierOnly}
              className="inline-flex items-center gap-1 rounded-full border border-blue-200 bg-blue-50 px-2.5 py-0.5 text-xs font-medium text-blue-800 hover:bg-blue-100 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
            >
              <span>In stock at supplier</span>
              <span>×</span>
            </button>
          )}
          <button
            type="button"
            onClick={onClearAllFilters}
            className="inline-flex items-center gap-1 rounded-full border border-gray-300 bg-white px-2.5 py-0.5 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-300 dark:hover:bg-neutral-900"
          >
            <span>Clear all</span>
          </button>
        </div>
      )}
    </div>
  );
}
