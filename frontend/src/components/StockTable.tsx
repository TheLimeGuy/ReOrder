import { Badge, Label, Pagination, Select, Table } from "flowbite-react";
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
}: StockTableProps) {
  const effectiveSize = pageSize === "all" ? Math.max(1, items.length) : pageSize;
  const totalPages =
    pageSize === "all" ? 1 : Math.max(1, Math.ceil(items.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const start = pageSize === "all" ? 0 : (safePage - 1) * effectiveSize;
  const pageItems =
    pageSize === "all" ? items : items.slice(start, start + effectiveSize);

  return (
    <div className="space-y-4">
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white shadow-sm">
        <Table hoverable striped>
          <Table.Head>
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
                <Table.Cell colSpan={12} className="py-8 text-center text-gray-500">
                  No stock items match the current filters.
                </Table.Cell>
              </Table.Row>
            ) : (
              pageItems.map((item) => (
                <Table.Row key={item.itemNo} className="bg-white">
                  <Table.Cell className="whitespace-nowrap font-mono text-xs font-medium text-gray-900">
                    {item.itemNo}
                  </Table.Cell>
                  <Table.Cell className="max-w-xs truncate text-sm text-gray-800" title={item.description}>
                    {item.description}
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
                  <Table.Cell className="max-w-[180px] truncate text-sm text-gray-700" title={item.supplier}>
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
                    <span className={item.margin < 0 ? "text-red-600 font-semibold" : "text-gray-800"}>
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
              ))
            )}
          </Table.Body>
        </Table>
      </div>

      <div className="flex flex-col items-center justify-between gap-3 sm:flex-row">
        <div className="flex items-center gap-3">
          <span className="text-sm text-gray-600">
            {items.length === 0
              ? "Showing 0 items"
              : `Showing ${start + 1}–${Math.min(
                  start + effectiveSize,
                  items.length
                )} of ${items.length} items`}
          </span>
          <div className="flex items-center gap-2">
            <Label htmlFor="page-size-select" value="Per page:" className="text-xs text-gray-600" />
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
              <option value="all">All ({items.length})</option>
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
