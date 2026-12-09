import { Select } from "flowbite-react";
import { SortDirection, SortKey } from "../types/stock";
import { ColumnFilterPopover } from "./ColumnFilterPopover";
import { InStockFilterPopover } from "./InStockFilterPopover";

interface CardToolbarProps {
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

export function CardToolbar({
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
}: CardToolbarProps) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-gray-200 bg-white px-3 py-2 shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
          Sort:
        </span>
        <Select
          aria-label="Sort cards by"
          sizing="sm"
          value={sortKey}
          onChange={(e) => onSort(e.target.value as SortKey)}
        >
          {SORT_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </Select>
        <button
          type="button"
          onClick={() => onSort(sortKey)}
          aria-label={`Toggle sort direction (currently ${sortDir})`}
          title={
            sortDir === "asc"
              ? "Sorted ascending — click to sort descending"
              : "Sorted descending — click to sort ascending"
          }
          className="inline-flex items-center gap-1 rounded-lg border border-gray-300 bg-gray-50 px-2.5 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-100 dark:border-neutral-800 dark:bg-black dark:text-neutral-200 dark:hover:bg-neutral-900"
        >
          <span>{sortDir === "asc" ? "▲ Asc" : "▼ Desc"}</span>
        </button>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex items-center rounded-lg border border-gray-200 bg-gray-50 px-2 py-1 text-xs font-medium text-gray-700 dark:border-neutral-800 dark:bg-black dark:text-neutral-200">
          <span>In Stock</span>
          <InStockFilterPopover
            idPrefix="card-instock"
            checked={inStockAtSupplierOnly}
            onChange={onInStockAtSupplierOnlyChange}
          />
        </div>
        <div className="inline-flex items-center rounded-lg border border-gray-200 bg-gray-50 px-2 py-1 text-xs font-medium text-gray-700 dark:border-neutral-800 dark:bg-black dark:text-neutral-200">
          <span>Supplier</span>
          <ColumnFilterPopover
            idPrefix="card-sup"
            label="Supplier"
            options={suppliers}
            selected={selectedSuppliers}
            onChange={onSelectedSuppliersChange}
            searchPlaceholder="Search suppliers..."
            emptyText="No matching suppliers"
          />
        </div>
        <div className="inline-flex items-center rounded-lg border border-gray-200 bg-gray-50 px-2 py-1 text-xs font-medium text-gray-700 dark:border-neutral-800 dark:bg-black dark:text-neutral-200">
          <span>Cat</span>
          <ColumnFilterPopover
            idPrefix="card-cat"
            label="Cat"
            options={categories}
            selected={selectedCategories}
            onChange={onSelectedCategoriesChange}
            searchPlaceholder="Search categories..."
            emptyText="No matching categories"
          />
        </div>
      </div>
    </div>
  );
}
