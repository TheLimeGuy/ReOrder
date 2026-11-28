import { Fragment, ReactNode, useMemo } from "react";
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
  GroupPlacement,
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
  groupPlacement: GroupPlacement;
  expandedGroups: Set<string>;
  onToggleGroupExpand: (groupId: string) => void;
  selectedItemNos: string[];
  onToggleSelect: (itemNo: string) => void;
  onSplitItem: (itemNo: string, groupMemberNos: string[]) => void;
}

type TableEntry =
  | { kind: "single"; item: StockRowItem }
  | {
      kind: "group";
      groupId: string;
      label: string;
      primary: StockRowItem;
      members: StockRowItem[];
      totalRecommended: number;
      totalStock: number;
      totalAvg: number;
    };

function pickPrimaryMember(members: StockRowItem[]): StockRowItem {
  let top = members[0];
  let topMonthlySum = top.monthlySales.reduce((a, b) => a + b, 0);
  for (let i = 1; i < members.length; i++) {
    const cand = members[i];
    const candSum = cand.monthlySales.reduce((a, b) => a + b, 0);
    if (
      cand.averageSales > top.averageSales ||
      (cand.averageSales === top.averageSales && candSum > topMonthlySum)
    ) {
      top = cand;
      topMonthlySum = candSum;
    }
  }
  return top;
}

function formatNumber(val: number): string {
  return Number.isInteger(val) ? String(val) : val.toFixed(2);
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
  groupPlacement,
  expandedGroups,
  onToggleGroupExpand,
  selectedItemNos,
  onToggleSelect,
  onSplitItem,
}: StockTableProps) {
  const selectedSet = useMemo(() => new Set(selectedItemNos), [selectedItemNos]);

  // Build top-level table entries (multi-item groups + single items)
  const entries = useMemo<TableEntry[]>(() => {
    if (!groupSimilar) {
      return items.map((item) => ({ kind: "single", item }));
    }

    const groupedBuckets = new Map<string, StockRowItem[]>();
    for (const item of items) {
      if (item.groupId && item.groupSize > 1) {
        const list = groupedBuckets.get(item.groupId) ?? [];
        list.push(item);
        groupedBuckets.set(item.groupId, list);
      }
    }

    const naturalEntries: TableEntry[] = [];
    const seenGroups = new Set<string>();

    for (const item of items) {
      if (item.groupId && item.groupSize > 1) {
        if (seenGroups.has(item.groupId)) continue;
        seenGroups.add(item.groupId);
        const bucket = groupedBuckets.get(item.groupId) ?? [item];
        if (bucket.length < 2) {
          naturalEntries.push({ kind: "single", item: bucket[0] });
          continue;
        }
        const primary = pickPrimaryMember(bucket);
        const orderedMembers = [
          primary,
          ...bucket
            .filter((m) => m.itemNo !== primary.itemNo)
            .sort((a, b) => b.averageSales - a.averageSales),
        ];
        const totalRecommended = orderedMembers.reduce(
          (acc, m) => acc + m.recommendedQty,
          0
        );
        const totalStock = orderedMembers.reduce((acc, m) => acc + m.inStock, 0);
        const totalAvg = orderedMembers.reduce(
          (acc, m) => acc + m.averageSales,
          0
        );
        naturalEntries.push({
          kind: "group",
          groupId: item.groupId,
          label: item.groupLabel || item.normalizedDescription.toUpperCase(),
          primary,
          members: orderedMembers,
          totalRecommended,
          totalStock,
          totalAvg,
        });
      } else {
        naturalEntries.push({ kind: "single", item });
      }
    }

    if (groupPlacement === "groups-first") {
      const groups = naturalEntries.filter((e) => e.kind === "group");
      const singles = naturalEntries.filter((e) => e.kind === "single");
      return [...groups, ...singles];
    }

    return naturalEntries;
  }, [items, groupSimilar, groupPlacement]);

  const effectiveSize =
    pageSize === "all" ? Math.max(1, entries.length) : pageSize;
  const totalPages =
    pageSize === "all"
      ? 1
      : Math.max(1, Math.ceil(entries.length / effectiveSize));
  const safePage = Math.min(page, totalPages);
  const start = pageSize === "all" ? 0 : (safePage - 1) * effectiveSize;
  const pageEntries =
    pageSize === "all"
      ? entries
      : entries.slice(start, start + effectiveSize);

  const renderItemRow = (
    item: StockRowItem,
    opts: {
      rowClassName: string;
      displayStock?: number;
      stockTitle?: string;
      displayAvg?: number;
      avgTitle?: string;
      descAdornment?: ReactNode;
    }
  ) => {
    const stockVal = opts.displayStock ?? item.inStock;
    const avgVal = opts.displayAvg ?? item.averageSales;
    const needsOrderBadge = stockVal < avgVal;

    return (
      <Table.Row key={item.itemNo} className={opts.rowClassName}>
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
        <Table.Cell className="min-w-[260px] text-sm text-gray-800 whitespace-normal">
          <div>{item.description}</div>
          {opts.descAdornment && (
            <div className="mt-1 flex flex-wrap items-center gap-1.5">
              {opts.descAdornment}
            </div>
          )}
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
        <Table.Cell className="whitespace-nowrap text-right" title={opts.stockTitle}>
          <Badge
            color={needsOrderBadge ? "failure" : "success"}
            className="inline-flex"
          >
            {formatNumber(stockVal)}
          </Badge>
        </Table.Cell>
        <Table.Cell
          className="whitespace-nowrap text-right font-semibold text-gray-900"
          title={opts.avgTitle}
        >
          {formatNumber(avgVal)}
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
              item.margin < 0 ? "text-red-600 font-semibold" : "text-gray-800"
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
    );
  };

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
            {pageEntries.length === 0 ? (
              <Table.Row>
                <Table.Cell colSpan={13} className="py-8 text-center text-gray-500">
                  No stock items match the current filters.
                </Table.Cell>
              </Table.Row>
            ) : (
              pageEntries.map((entry) => {
                if (entry.kind === "single") {
                  return renderItemRow(entry.item, {
                    rowClassName: "bg-white",
                  });
                }

                const isExpanded = expandedGroups.has(entry.groupId);
                if (!isExpanded) {
                  return renderItemRow(entry.primary, {
                    rowClassName: "bg-blue-50/40 hover:bg-blue-50/70",
                    displayStock: entry.totalStock,
                    stockTitle: `Group total stock (${formatNumber(
                      entry.primary.inStock
                    )} for ${entry.primary.itemNo})`,
                    displayAvg: entry.totalAvg,
                    avgTitle: `Group total avg sales (${formatNumber(
                      entry.primary.averageSales
                    )} for ${entry.primary.itemNo})`,
                    descAdornment: (
                      <button
                        type="button"
                        onClick={() => onToggleGroupExpand(entry.groupId)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-full bg-blue-100 px-2 py-0.5 text-[11px] font-semibold text-blue-800 hover:bg-blue-200"
                        title={`Expand ${entry.members.length} grouped variants`}
                      >
                        <span>▸</span>
                        <span>{entry.members.length} variants</span>
                      </button>
                    ),
                  });
                }

                const memberNos = entry.members.map((m) => m.itemNo);
                return (
                  <Fragment key={entry.groupId}>
                    <Table.Row className="bg-blue-50/80 hover:bg-blue-50">
                      <Table.Cell colSpan={3} className="py-2 text-xs font-semibold text-blue-900">
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => onToggleGroupExpand(entry.groupId)}
                            className="inline-flex shrink-0 items-center gap-1 rounded-full bg-blue-200/80 px-2 py-0.5 text-[11px] font-semibold text-blue-900 hover:bg-blue-300/80"
                            title="Collapse group"
                          >
                            <span>▾</span>
                            <span>Group ({entry.members.length})</span>
                          </button>
                          <span className="max-w-md truncate" title={entry.label}>
                            {entry.label}
                          </span>
                        </div>
                      </Table.Cell>
                      <Table.Cell className="py-2 text-right font-semibold text-gray-900">
                        {entry.totalRecommended}
                      </Table.Cell>
                      <Table.Cell className="py-2 text-right">
                        <Badge
                          color={
                            entry.totalStock < entry.totalAvg
                              ? "failure"
                              : "success"
                          }
                          className="inline-flex"
                        >
                          {formatNumber(entry.totalStock)}
                        </Badge>
                      </Table.Cell>
                      <Table.Cell className="py-2 text-right font-semibold text-gray-900">
                        {formatNumber(entry.totalAvg)}
                      </Table.Cell>
                      <Table.Cell colSpan={7} className="py-2 text-xs text-blue-700">
                        Group totals (recommended quantity assigned to highest-selling item)
                      </Table.Cell>
                    </Table.Row>

                    {entry.members.map((member, idx) =>
                      renderItemRow(member, {
                        rowClassName:
                          "border-l-4 border-l-blue-400 bg-blue-50/20 hover:bg-blue-50/40",
                        descAdornment: (
                          <div className="flex shrink-0 items-center gap-1.5">
                            {idx === 0 && (
                              <Badge color="info" size="xs">
                                Top seller
                              </Badge>
                            )}
                            <Button
                              size="xs"
                              color="light"
                              className="px-1.5 py-0.5 text-[11px]"
                              onClick={() =>
                                onSplitItem(
                                  member.itemNo,
                                  memberNos.filter((m) => m !== member.itemNo)
                                )
                              }
                              title="Mark this item as not the same as the rest of this group"
                            >
                              Not the same
                            </Button>
                          </div>
                        ),
                      })
                    )}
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
            {entries.length === 0
              ? "Showing 0 entries"
              : `Showing ${start + 1}–${Math.min(
                  start + effectiveSize,
                  entries.length
                )} of ${entries.length} ${
                  groupSimilar ? "entries" : "items"
                }${
                  groupSimilar && entries.length !== items.length
                    ? ` (${items.length} items)`
                    : ""
                }`}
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
              <option value="all">All ({entries.length})</option>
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
