import { Label, Pagination, Select } from "flowbite-react";
import { PageSizeOption } from "../types/stock";

interface PaginationBarProps {
  totalEntries: number;
  totalItems: number;
  groupSimilar: boolean;
  page: number;
  pageSize: PageSizeOption;
  totalPages: number;
  start: number;
  effectiveSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: PageSizeOption) => void;
}

export function PaginationBar({
  totalEntries,
  totalItems,
  groupSimilar,
  page,
  pageSize,
  totalPages,
  start,
  effectiveSize,
  onPageChange,
  onPageSizeChange,
}: PaginationBarProps) {
  return (
    <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
      <div className="flex flex-wrap items-center justify-center gap-3">
        <span className="text-sm text-gray-600 dark:text-neutral-400">
          {totalEntries === 0
            ? "Showing 0 entries"
            : `Showing ${start + 1}–${Math.min(
                start + effectiveSize,
                totalEntries
              )} of ${totalEntries} ${groupSimilar ? "entries" : "items"}${
                groupSimilar && totalEntries !== totalItems
                  ? ` (${totalItems} items)`
                  : ""
              }`}
        </span>
        <div className="flex items-center gap-2">
          <Label
            htmlFor="page-size-select"
            value="Per page:"
            className="text-xs text-gray-600 dark:text-neutral-400"
          />
          <Select
            id="page-size-select"
            sizing="sm"
            value={String(pageSize)}
            onChange={(e) => {
              const val = e.target.value;
              onPageSizeChange(val === "all" ? "all" : Number(val));
            }}
          >
            <option value="25">25</option>
            <option value="50">50</option>
            <option value="100">100</option>
            <option value="250">250</option>
            <option value="all">All ({totalEntries})</option>
          </Select>
        </div>
      </div>

      {totalPages > 1 && (
        <Pagination
          currentPage={page}
          totalPages={totalPages}
          onPageChange={onPageChange}
          showIcons
        />
      )}
    </div>
  );
}
