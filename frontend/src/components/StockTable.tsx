import { Fragment, useMemo } from "react";
import {
  Badge,
  Button,
  Checkbox,
  Label,
  Pagination,
  Select,
  Table,
} from "flowbite-react";
import {
  PageSizeOption,
  SortDirection,
  SortKey,
  StockItem,
} from "../types/stock";
import { SalesComparisonChart } from "./SalesComparisonChart";

export interface StockRowItem extends StockItem {
  recommendedQty: number;
}

interface StockTableProps {
  items: StockRowItem[];
  page: number;
  pageSize: PageSizeOption;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: PageSizeOption) => void;
  onRecommendedQtyChange: (itemNo: string, qty: number) => void;
  sortKey: SortKey;
  sortDir: SortDirection;
  onSort: (key: SortKey) => void;
  groupSimilar: boolean;
  selectedItemNos: string[];
  onToggleSelect: (itemNo: string) => void;
  onSplitItem: (itemNo: string, groupMemberNos: string[]) => void;
}

const HEADERS: { label: string; key?: SortKey; align?: "right" | "left" }[] = [
  { label: "Itemno", key: "itemNo" },
  { label: "Desc", key: "description" },
  { label: "Recommended Qty", key: "recommendedQty", align: "right" },
  { label: "In Stock", key: "inStock", align: "right" },
  { label: "Average Sales", key: "averageSales", align: "right" },
  { label: "Sales Graph" },
  { label: "Supplier", key: "supplier" },
  { label: "Cat", key: "cat" },
  { label: "Cost", key: "cost", align: "right" },
  { label: "Margin", key: "margin", align: "right" },
  { label: "Last Purchased", key: "lastPurchased" },
  { label: "Last Sold", key: "lastSold" },
];

export function StockTable({
  items,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
  onRecommendedQtyChange,
  sortKey,
  sortDir,
  onSort,
  groupSimilar,
  selectedItemNos,
  onToggleSelect,
  onSplitItem,
}: StockTableProps) {
  const selectedSet = useMemo(() => new Set(selectedItemNos), [selectedItemNos]);

  // Group items when groupSimilar is enabled, preserving sorted order of first appearance
  const orderedItems = useMemo(() => {
    if (!groupSimilar) return items;
    const groupedBuckets = new Map<string, StockRowItem[]>();
    const result: StockRowItem[] = [];
    const seenGroups = new Set<string>();

    for (const item of items) {
      if (item.groupId && item.groupSize > 1) {
        const list = groupedBuckets.get(item.groupId) ?? [];
        list.push(item);
        groupedBuckets.set(item.groupId, list);
      }
    }

    for (const item of items) {
      if (item.groupId && item.groupSize > 1) {
        if (!seenGroups.has(item.groupId)) {
          seenGroups.add(item.groupId);
          result.push(...(groupedBuckets.get(item.groupId) ?? [item]));
        }
      } else {
        result.push(item);
      }
    }
    return result;
  }, [items, groupSimilar]);

  const effectiveSize =
    pageSize === "all" ? Math.max(1, orderedItems.length) : pageSize;
  const totalPages =
    pageSize === "all"
      ? 1
      : Math.max(1, Math.ceil(orderedItems.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const start = pageSize === "all" ? 0 : (safePage - 1) * effectiveSize;
  const pageItems =
    pageSize === "all"
      ? orderedItems
      : orderedItems.slice(start, start + effectiveSize);

  // Compute group summaries for visible page items
  const groupSummaryMap = useMemo(() => {
    const map = new Map<
      string,
      {
        label: string;
        count: number;
        totalRecommended: number;
        totalStock: number;
        totalAvg: number;
        memberNos: string[];
      }
    >();
    if (!groupSimilar) return map;
    for (const item of orderedItems) {
      if (!item.groupId || item.groupSize <= 1) continue;
      const existing = map.get(item.groupId);
      if (existing) {
        existing.count += 1;
        existing.totalRecommended += item.recommendedQty;
        existing.totalStock += item.inStock;
        existing.totalAvg += item.averageSales;
        existing.memberNos.push(item.itemNo);
      } else {
        map.set(item.groupId, {
          label: item.groupLabel || item.normalizedDescription.toUpperCase(),
          count: 1,
          totalRecommended: item.recommendedQty,
          totalStock: item.inStock,
          totalAvg: item.averageSales,
          memberNos: [item.itemNo],
        });
      }
    }
    return map;
  }, [orderedItems, groupSimilar]);

  const renderedGroupHeaders = new Set<string>();

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <Table hoverable>
          <Table.Head>
            <Table.HeadCell className="w-10 px-3">
              <span className="sr-only">Select</span>
            </Table.HeadCell>
            {HEADERS.map((col) => (
              <Table.HeadCell
                key={col.label}
                className={`whitespace-nowrap ${
                  col.align === "right" ? "text-right" : "text-left"
                } ${col.key ? "cursor-pointer select-none hover:bg-gray-100" : ""}`}
                onClick={() => col.key && onSort(col.key)}
              >
                {col.label}
                {col.key === sortKey && (
                  <span className="ml-1 text-blue-600">
                    {sortDir === "asc" ? "▲" : "▼"}
                  </span>
                )}
              </Table.HeadCell>
            ))}
          </Table.Head>
          <Table.Body className="divide-y">
            {pageItems.length === 0 ? (
              <Table.Row>
                <Table.Cell colSpan={13} className="py-8 text-center text-gray-500">
                  No stock items match the current filters.
                </Table.Cell>
              </Table.Row>
            ) : (
              pageItems.map((item) => {
                const gid = groupSimilar && item.groupId && item.groupSize > 1 ? item.groupId : null;
                const summary = gid ? groupSummaryMap.get(gid) : undefined;
                const showGroupHeader =
                  gid !== null &&
                  summary !== undefined &&
                  summary.count > 1 &&
                  !renderedGroupHeaders.has(gid);
                if (gid && showGroupHeader) {
                  renderedGroupHeaders.add(gid);
                }

                return (
                  <Fragment key={item.itemNo}>
                    {showGroupHeader && summary && (
                      <Table.Row className="bg-blue-50/80 hover:bg-blue-50">
                        <Table.Cell colSpan={3} className="py-2 font-semibold text-blue-900 text-xs">
                          <div className="flex items-center gap-2">
                            <Badge color="info" size="xs">
                              Group ({summary.count})
                            </Badge>
                            <span className="truncate max-w-md" title={summary.label}>
                              {summary.label}
                            </span>
                          </div>
                        </Table.Cell>
                        <Table.Cell className="py-2 text-right font-semibold text-gray-900">
                          {summary.totalRecommended}
                        </Table.Cell>
                        <Table.Cell className="py-2 text-right">
                          <Badge
                            color={
                              summary.totalStock < summary.totalAvg
                                ? "failure"
                                : "success"
                            }
                            className="inline-flex"
                          >
                            {Number.isInteger(summary.totalStock)
                              ? summary.totalStock
                              : summary.totalStock.toFixed(2)}
                          </Badge>
                        </Table.Cell>
                        <Table.Cell className="py-2 text-right font-semibold text-gray-900">
                          {summary.totalAvg}
                        </Table.Cell>
                        <Table.Cell colSpan={7} className="py-2 text-xs text-blue-700">
                          Group totals (recommended quantity assigned to highest-selling item)
                        </Table.Cell>
                      </Table.Row>
                    )}

                    <Table.Row
                      className={
                        gid ? "bg-blue-50/20 hover:bg-blue-50/40" : "bg-white"
                      }
                    >
                      <Table.Cell className="px-3">
                        <Checkbox
                          checked={selectedSet.has(item.itemNo)}
                          onChange={() => onToggleSelect(item.itemNo)}
                          aria-label={`Select ${item.itemNo}`}
                        />
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap font-mono text-xs font-medium text-gray-900">
                        {item.itemNo}
                      </Table.Cell>
                      <Table.Cell className="max-w-xs text-sm text-gray-800">
                        <div className="flex items-center gap-2">
                          <span className="truncate" title={item.description}>
                            {item.description}
                          </span>
                          {gid && summary && (
                            <Button
                              size="xs"
                              color="light"
                              className="shrink-0 px-1.5 py-0.5 text-[11px]"
                              onClick={() =>
                                onSplitItem(
                                  item.itemNo,
                                  summary.memberNos.filter((m) => m !== item.itemNo)
                                )
                              }
                              title="Mark this item as not the same as the rest of this group"
                            >
                              Not the same
                            </Button>
                          )}
                        </div>
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-right">
                        <input
                          type="number"
                          min={0}
                          step={1}
                          aria-label={`Recommended quantity for ${item.itemNo}`}
                          value={item.recommendedQty}
                          onChange={(e) => {
                            const parsed = parseInt(e.target.value, 10);
                            onRecommendedQtyChange(
                              item.itemNo,
                              Number.isNaN(parsed) ? 0 : Math.max(0, parsed)
                            );
                          }}
                          className="w-20 rounded-lg border border-gray-300 bg-gray-50 px-2 py-1 text-right text-sm font-medium text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
                        />
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-right">
                        <Badge
                          color={item.needsOrder ? "failure" : "success"}
                          className="inline-flex"
                        >
                          {item.inStock}
                        </Badge>
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-right font-semibold text-gray-900">
                        {item.averageSales}
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap">
                        <SalesComparisonChart
                          monthlySales={item.monthlySales}
                          averageSales={item.averageSales}
                          outlierIndices={item.outlierIndices}
                        />
                      </Table.Cell>
                      <Table.Cell
                        className="max-w-[180px] truncate text-sm text-gray-700"
                        title={item.supplier}
                      >
                        {item.supplier}
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap">
                        <Badge color="gray" className="inline-flex">
                          {item.cat}
                        </Badge>
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-right font-mono text-xs text-gray-800">
                        {item.cost.toFixed(2)}
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-right font-mono text-xs">
                        <span
                          className={
                            item.margin < 0
                              ? "text-red-600 font-semibold"
                              : "text-gray-800"
                          }
                        >
                          {item.margin.toFixed(2)}%
                        </span>
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-xs text-gray-600">
                        {item.lastPurchased || "—"}
                      </Table.Cell>
                      <Table.Cell className="whitespace-nowrap text-xs text-gray-600">
                        {item.lastSold || "—"}
                      </Table.Cell>
                    </Table.Row>
                  </Fragment>
                );
              })
            )}
          </Table.Body>
        </Table>
      </div>

      <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-600">
            {orderedItems.length === 0
              ? "Showing 0 items"
              : `Showing ${start + 1}–${Math.min(
                  start + effectiveSize,
                  orderedItems.length
                )} of ${orderedItems.length} items`}
          </span>
          <div className="flex items-center gap-2">
            <Label
              htmlFor="page-size-select"
              value="Per page:"
              className="text-xs text-gray-600"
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
              <option value="all">All ({orderedItems.length})</option>
            </Select>
          </div>
        </div>

        {totalPages > 1 && (
          <Pagination
            currentPage={safePage}
            totalPages={totalPages}
            onPageChange={onPageChange}
            showIcons
          />
        )}
      </div>
    </div>
  );
}
