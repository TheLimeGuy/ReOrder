import { Button, Drawer, HR, Select, ToggleSwitch } from "flowbite-react";
import { useNavigate } from "react-router-dom";
import {
  GroupPlacement,
  SortDirection,
  SortKey,
  ViewMode,
} from "../types/stock";
import { ColumnFilterPopover } from "./ColumnFilterPopover";

interface OptionsDrawerProps {
  open: boolean;
  onClose: () => void;
  sortKey: SortKey;
  sortDir: SortDirection;
  onSort: (key: SortKey) => void;
  suppliers: string[];
  selectedSuppliers: string[];
  onSelectedSuppliersChange: (value: string[]) => void;
  categories: string[];
  selectedCategories: string[];
  onSelectedCategoriesChange: (value: string[]) => void;
  inStockAtSupplierOnly: boolean;
  onInStockAtSupplierOnlyChange: (value: boolean) => void;
  activeFilterCount: number;
  onClearFilters: () => void;
  viewMode: ViewMode;
  onViewModeChange: (mode: ViewMode) => void;
  needsOrderOnly: boolean;
  onNeedsOrderOnlyChange: (value: boolean) => void;
  hidePendingItems: boolean;
  onHidePendingItemsChange: (value: boolean) => void;
  coverMonths: number;
  onCoverMonthsChange: (value: number) => void;
  groupSimilar: boolean;
  onGroupSimilarChange: (value: boolean) => void;
  groupPlacement: GroupPlacement;
  onGroupPlacementChange: (value: GroupPlacement) => void;
  uploadedFileName?: string | null;
  onUploadStockClick: () => void;
  feedCount: number;
  onOpenXmlModal: () => void;
  onOpenImportDefaults: () => void;
  totalOverrideCount: number;
  onOpenResetModal: () => void;
  cartItemCount: number;
  activeOrderCount: number;
  actionRequiredCount: number;
  loading: boolean;
  isDark: boolean;
  onToggleTheme: () => void;
}

const SORT_OPTIONS: { value: SortKey; label: string }[] = [
  { value: "averageSales", label: "Average Sales" },
  { value: "recommendedQty", label: "Recommended Qty" },
  { value: "inStock", label: "In Stock" },
  { value: "itemNo", label: "Itemno" },
  { value: "description", label: "Description" },
  { value: "supplier", label: "Supplier" },
  { value: "cat", label: "Category" },
  { value: "cost", label: "Cost" },
  { value: "margin", label: "Margin" },
  { value: "lastPurchased", label: "Last Purchased" },
  { value: "lastSold", label: "Last Sold" },
];

export function OptionsDrawer({
  open,
  onClose,
  sortKey,
  sortDir,
  onSort,
  suppliers,
  selectedSuppliers,
  onSelectedSuppliersChange,
  categories,
  selectedCategories,
  onSelectedCategoriesChange,
  inStockAtSupplierOnly,
  onInStockAtSupplierOnlyChange,
  activeFilterCount,
  onClearFilters,
  viewMode,
  onViewModeChange,
  needsOrderOnly,
  onNeedsOrderOnlyChange,
  hidePendingItems,
  onHidePendingItemsChange,
  coverMonths,
  onCoverMonthsChange,
  groupSimilar,
  onGroupSimilarChange,
  groupPlacement,
  onGroupPlacementChange,
  uploadedFileName,
  onUploadStockClick,
  feedCount,
  onOpenXmlModal,
  onOpenImportDefaults,
  totalOverrideCount,
  onOpenResetModal,
  cartItemCount,
  activeOrderCount,
  actionRequiredCount,
  loading,
  isDark,
  onToggleTheme,
}: OptionsDrawerProps) {
  const navigate = useNavigate();

  return (
    <Drawer open={open} onClose={onClose} position="left">
      <Drawer.Header title="Menu & Options" />
      <Drawer.Items className="space-y-4">
        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
            Pages
          </div>
          <div className="grid grid-cols-3 gap-1.5">
            <Button
              size="xs"
              color="light"
              onClick={() => {
                navigate("/");
                onClose();
              }}
            >
              Reorder
            </Button>
            <Button
              size="xs"
              color="light"
              onClick={() => {
                navigate("/checkout");
                onClose();
              }}
            >
              Cart ({cartItemCount})
            </Button>
            <Button
              size="xs"
              color={actionRequiredCount > 0 ? "failure" : "light"}
              onClick={() => {
                navigate("/orders");
                onClose();
              }}
            >
              Orders ({activeOrderCount})
            </Button>
          </div>
        </div>

        <HR className="my-2 dark:border-neutral-800" />

        <div className="space-y-2.5">
          <div className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
            Sort &amp; Filter
          </div>

          <div className="flex items-center gap-2">
            <Select
              aria-label="Sort items by"
              sizing="sm"
              className="flex-1"
              value={sortKey}
              onChange={(e) => onSort(e.target.value as SortKey)}
            >
              {SORT_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </Select>
            <Button
              size="xs"
              color="light"
              onClick={() => onSort(sortKey)}
              title="Toggle sort direction"
            >
              {sortDir === "asc" ? "▲ Asc" : "▼ Desc"}
            </Button>
          </div>

          <div className="flex items-center justify-between rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs font-medium text-gray-700 dark:border-neutral-800 dark:bg-black dark:text-neutral-200">
            <span>
              Suppliers
              {selectedSuppliers.length > 0
                ? ` (${selectedSuppliers.length} selected)`
                : ""}
            </span>
            <ColumnFilterPopover
              idPrefix="drawer-sup"
              label="Supplier"
              options={suppliers}
              selected={selectedSuppliers}
              onChange={onSelectedSuppliersChange}
              searchPlaceholder="Search suppliers..."
              emptyText="No matching suppliers"
            />
          </div>

          <div className="flex items-center justify-between rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs font-medium text-gray-700 dark:border-neutral-800 dark:bg-black dark:text-neutral-200">
            <span>
              Categories
              {selectedCategories.length > 0
                ? ` (${selectedCategories.length} selected)`
                : ""}
            </span>
            <ColumnFilterPopover
              idPrefix="drawer-cat"
              label="Cat"
              options={categories}
              selected={selectedCategories}
              onChange={onSelectedCategoriesChange}
              searchPlaceholder="Search categories..."
              emptyText="No matching categories"
            />
          </div>

          <div className="flex items-center justify-between rounded-lg border border-gray-200 bg-gray-50 px-3 py-2 text-xs font-medium text-gray-700 dark:border-neutral-800 dark:bg-black dark:text-neutral-200">
            <span id="drawer-instock-label">In stock at supplier</span>
            <ToggleSwitch
              checked={inStockAtSupplierOnly}
              label=""
              aria-labelledby="drawer-instock-label"
              onChange={onInStockAtSupplierOnlyChange}
            />
          </div>

          {activeFilterCount > 0 && (
            <Button
              size="xs"
              color="light"
              className="w-full"
              onClick={onClearFilters}
            >
              Clear all filters ({activeFilterCount})
            </Button>
          )}
        </div>

        <HR className="my-2 dark:border-neutral-800" />

        <div className="space-y-3">
          <div className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
            Display &amp; Grouping
          </div>

          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-gray-700 dark:text-neutral-300">
              Layout
            </span>
            <div
              role="group"
              aria-label="Drawer view mode"
              className="inline-flex rounded-lg border border-gray-300 bg-gray-100 p-0.5 dark:border-neutral-800 dark:bg-black"
            >
              <button
                type="button"
                onClick={() => onViewModeChange("table")}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                  viewMode === "table"
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 dark:text-neutral-400"
                }`}
              >
                Table
              </button>
              <button
                type="button"
                onClick={() => onViewModeChange("cards")}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                  viewMode === "cards"
                    ? "bg-white text-gray-900 shadow-sm dark:bg-neutral-800 dark:text-white"
                    : "text-gray-600 dark:text-neutral-400"
                }`}
              >
                Cards
              </button>
            </div>
          </div>

          <ToggleSwitch
            checked={needsOrderOnly}
            label="Stock Needed Only"
            onChange={onNeedsOrderOnlyChange}
          />

          <ToggleSwitch
            checked={hidePendingItems}
            label="Hide In-Cart & On-Order Items"
            onChange={onHidePendingItemsChange}
          />

          <div>
            <label
              htmlFor="drawer-cover-select"
              className="mb-1 block text-xs font-medium text-gray-700 dark:text-neutral-300"
            >
              Stock Cover Threshold
            </label>
            <Select
              id="drawer-cover-select"
              sizing="sm"
              value={String(coverMonths)}
              onChange={(e) => onCoverMonthsChange(Number(e.target.value))}
            >
              <option value="0.25">1 Week Cover</option>
              <option value="0.5">2 Weeks Cover</option>
              <option value="0.75">3 Weeks Cover</option>
              <option value="1">1 Month Cover</option>
            </Select>
          </div>

          <ToggleSwitch
            checked={groupSimilar}
            label="Group Variants"
            onChange={onGroupSimilarChange}
          />

          {groupSimilar && (
            <Select
              aria-label="Group ordering"
              sizing="sm"
              value={groupPlacement}
              onChange={(e) =>
                onGroupPlacementChange(e.target.value as GroupPlacement)
              }
            >
              <option value="natural">Keep sort order</option>
              <option value="groups-first">Grouped rows first</option>
            </Select>
          )}
        </div>

        <HR className="my-2 dark:border-neutral-800" />

        <div className="space-y-2">
          <div className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
            Files &amp; Actions
          </div>

          <Button
            size="sm"
            color="light"
            className="w-full"
            disabled={loading}
            onClick={() => {
              onUploadStockClick();
              onClose();
            }}
          >
            {uploadedFileName
              ? `Stock: ${uploadedFileName}`
              : "Upload Stock File"}
          </Button>

          <Button
            size="sm"
            color="light"
            className="w-full"
            onClick={() => {
              onOpenXmlModal();
              onClose();
            }}
          >
            Supplier Feeds{feedCount > 0 ? ` (${feedCount})` : ""}
          </Button>

          <Button
            size="sm"
            color="light"
            className="w-full"
            onClick={() => {
              onOpenImportDefaults();
              onClose();
            }}
          >
            Stock Import Defaults
          </Button>

          <Button
            size="sm"
            color="light"
            className="w-full"
            disabled={totalOverrideCount === 0 || loading}
            onClick={() => {
              onOpenResetModal();
              onClose();
            }}
          >
            Reset to Recommended
            {totalOverrideCount > 0 ? ` (${totalOverrideCount})` : ""}
          </Button>

          <Button
            size="sm"
            color="light"
            className="w-full"
            onClick={onToggleTheme}
          >
            {isDark ? "Switch to Light Mode" : "Switch to AMOLED Dark Mode"}
          </Button>
        </div>
      </Drawer.Items>
    </Drawer>
  );
}
