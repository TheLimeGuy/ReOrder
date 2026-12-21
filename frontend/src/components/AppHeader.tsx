import { Badge, Button, ButtonGroup, Navbar, TextInput } from "flowbite-react";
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
  onOpenFeedback?: () => void;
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
  onOpenFeedback,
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
    (selectedSuppliers.length > 0 || selectedCategories.length > 0 || inStockAtSupplierOnly);

  const mobileBadgeParts: string[] = [];
  if (activeFilterCount > 0) mobileBadgeParts.push(`${activeFilterCount} filter(s)`);
  if (cartItemCount > 0) mobileBadgeParts.push(`${cartItemCount} in cart`);
  if (actionRequiredCount > 0) mobileBadgeParts.push(`${actionRequiredCount} action required`);

  return (
    <div className="sticky top-0 z-20 mb-3 space-y-1.5">
      <Navbar
        fluid
        rounded
        border
        className="shadow-sm"
        theme={{
          root: {
            inner: {
              base: "mx-auto flex w-full flex-wrap items-center justify-between gap-2 sm:flex-nowrap",
            },
          },
        }}
      >
        <Button
          type="button"
          size="xs"
          color="light"
          onClick={onOpenMenu}
          aria-label={
            mobileBadgeParts.length > 0
              ? `Open menu and options (${mobileBadgeParts.join(", ")})`
              : "Open menu and options"
          }
          title="Filters, sort, uploads & settings"
          className="relative order-1 h-9 w-9 shrink-0 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0"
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
        </Button>

        {isReorderPage ? (
          <div className="relative order-2 min-w-0 flex-1">
            <TextInput
              id="search-input"
              sizing="sm"
              aria-label="Search item number or description"
              placeholder="Search item no. or description..."
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
            />
            {search && (
              <Button
                type="button"
                size="xs"
                color="light"
                onClick={() => onSearchChange("")}
                aria-label="Clear search"
                title="Clear search"
                className="absolute right-1.5 top-1/2 -translate-y-1/2 border-0 bg-transparent dark:bg-transparent [&>span]:px-1.5 [&>span]:py-0.5 [&>span]:font-semibold"
              >
                ×
              </Button>
            )}
          </div>
        ) : (
          <div className="order-2 min-w-0 flex-1 truncate text-sm font-semibold text-gray-800 dark:text-neutral-100">
            {isCheckoutPage ? "Cart & Supplier Checkout" : "Orders & Tracking"}
          </div>
        )}

        <div className="order-3 flex shrink-0 items-center gap-1.5">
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
            <NavLink
              to="/pricing"
              className={({ isActive }) =>
                `rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  isActive
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 hover:text-gray-900 dark:text-neutral-400 dark:hover:text-neutral-200"
                }`
              }
            >
              Pricing
            </NavLink>
          </nav>

          {(isReorderPage || isOrderDetailPage) && (
            <ButtonGroup role="group" aria-label="View mode">
              <Button
                type="button"
                size="xs"
                color={viewMode === "table" ? "blue" : "light"}
                onClick={() => onViewModeChange("table")}
                aria-pressed={viewMode === "table"}
                aria-label="Table view"
                title="Switch to Table View"
                className="[&>span]:gap-1 [&>span]:px-2 [&>span]:py-1"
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
              </Button>
              <Button
                type="button"
                size="xs"
                color={viewMode === "cards" ? "blue" : "light"}
                onClick={() => onViewModeChange("cards")}
                aria-pressed={viewMode === "cards"}
                aria-label="Cards view"
                title="Switch to Card View"
                className="[&>span]:gap-1 [&>span]:px-2 [&>span]:py-1"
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
              </Button>
            </ButtonGroup>
          )}

          <div className="hidden md:flex md:items-center md:gap-1.5">
            {onOpenFeedback && (
              <Button
                type="button"
                size="xs"
                color="light"
                onClick={onOpenFeedback}
                aria-label="Send feedback"
                title="Report a bug or request a feature"
                className="h-8 w-8 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0"
              >
                <svg
                  aria-hidden="true"
                  className="h-3.5 w-3.5 text-gray-600 dark:text-neutral-300"
                  fill="none"
                  stroke="currentColor"
                  viewBox="0 0 24 24"
                >
                  <path
                    strokeLinecap="round"
                    strokeLinejoin="round"
                    strokeWidth={2}
                    d="M8 10h8M8 14h5m-9 6l2.5-2H18a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v14z"
                  />
                </svg>
              </Button>
            )}
            <Button
              type="button"
              size="xs"
              color="light"
              onClick={onToggleTheme}
              aria-label={isDark ? "Switch to light mode" : "Switch to AMOLED dark mode"}
              title={isDark ? "Switch to bright light colors" : "Switch to pure black dark colors"}
              className="h-8 w-8 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0"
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
          </div>
        </div>

        {username && (
          <div className="order-4 flex w-full shrink-0 items-center justify-between gap-2 border-t border-gray-100 pt-1.5 dark:border-neutral-800 sm:w-auto sm:justify-end sm:gap-1.5 sm:border-t-0 sm:pt-0">
            <Badge
              color="gray"
              className="max-w-[180px] truncate sm:max-w-[110px]"
              title={`Signed in as ${username}`}
            >
              {username}
            </Badge>
            {onLogout && (
              <Button size="xs" color="light" onClick={onLogout} disabled={loggingOut}>
                {loggingOut ? "Signing out..." : "Log out"}
              </Button>
            )}
          </div>
        )}
      </Navbar>

      {hasFilterChips && (
        <div className="flex flex-wrap items-center gap-1.5 px-1">
          {selectedSuppliers.length > 0 && (
            <Button
              type="button"
              size="xs"
              pill
              color="blue"
              outline
              onClick={onClearSuppliers}
              className="[&>span]:gap-1 [&>span]:px-2.5 [&>span]:py-0.5"
            >
              <span>Suppliers ({selectedSuppliers.length})</span>
              <span>×</span>
            </Button>
          )}
          {selectedCategories.length > 0 && (
            <Button
              type="button"
              size="xs"
              pill
              color="blue"
              outline
              onClick={onClearCategories}
              className="[&>span]:gap-1 [&>span]:px-2.5 [&>span]:py-0.5"
            >
              <span>Categories ({selectedCategories.length})</span>
              <span>×</span>
            </Button>
          )}
          {inStockAtSupplierOnly && (
            <Button
              type="button"
              size="xs"
              pill
              color="blue"
              outline
              onClick={onClearInStockAtSupplierOnly}
              className="[&>span]:gap-1 [&>span]:px-2.5 [&>span]:py-0.5"
            >
              <span>In stock at supplier</span>
              <span>×</span>
            </Button>
          )}
          <Button
            type="button"
            size="xs"
            pill
            color="light"
            onClick={onClearAllFilters}
            className="[&>span]:px-2.5 [&>span]:py-0.5"
          >
            <span>Clear all</span>
          </Button>
        </div>
      )}
    </div>
  );
}
