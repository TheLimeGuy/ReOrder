import { Badge, Pagination, Table } from "flowbite-react";
import { SortDirection, SortKey, StockItem } from "../types/stock";
import { SalesComparisonChart } from "./SalesComparisonChart";

interface StockTableProps {
  items: StockItem[];
  page: number;
  pageSize: number;
  onPageChange: (page: number) => void;
  sortKey: SortKey;
  sortDir: SortDirection;
  onSort: (key: SortKey) => void;
}

const HEADERS: { label: string; key?: SortKey; align?: "right" | "left" }[] = [
  { label: "Itemno", key: "itemNo" },
  { label: "Desc", key: "description" },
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
  sortKey,
  sortDir,
  onSort,
}: StockTableProps) {
  const totalPages = Math.max(1, Math.ceil(items.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const start = (safePage - 1) * pageSize;
  const pageItems = items.slice(start, start + pageSize);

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
                <Table.Cell colSpan={11} className="py-8 text-center text-gray-500">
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

      {totalPages > 1 && (
        <div className="flex flex-col items-center justify-between gap-2 sm:flex-row">
          <span className="text-sm text-gray-600">
            Showing {start + 1}–{Math.min(start + pageSize, items.length)} of{" "}
            {items.length} items
          </span>
          <Pagination
            currentPage={safePage}
            totalPages={totalPages}
            onPageChange={onPageChange}
            showIcons
          />
        </div>
      )}
    </div>
  );
}
