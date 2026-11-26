import { useCallback, useEffect, useMemo, useState } from "react";
import { Alert, Badge, Spinner } from "flowbite-react";
import { FilterBar } from "./components/FilterBar";
import { StockTable } from "./components/StockTable";
import {
  AnalyzeResponse,
  SortDirection,
  SortKey,
  StockItem,
} from "./types/stock";

const PAGE_SIZE = 50;

export default function App() {
  const [data, setData] = useState<AnalyzeResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);

  const [search, setSearch] = useState("");
  const [supplier, setSupplier] = useState("");
  const [category, setCategory] = useState("");
  const [needsOrderOnly, setNeedsOrderOnly] = useState(true);
  const [coverMonths, setCoverMonths] = useState(1);

  const [sortKey, setSortKey] = useState<SortKey>("averageSales");
  const [sortDir, setSortDir] = useState<SortDirection>("desc");
  const [page, setPage] = useState(1);

  const fetchStockData = useCallback(
    async (file: File | null, orderOnly: boolean, cover: number) => {
      setLoading(true);
      setError(null);
      try {
        const params = new URLSearchParams({
          needs_order_only: String(orderOnly),
          cover_months: String(cover),
        });

        let response: Response;
        if (file) {
          const formData = new FormData();
          formData.append("file", file);
          response = await fetch(`/api/analyze?${params.toString()}`, {
            method: "POST",
            body: formData,
          });
        } else {
          response = await fetch(`/api/default?${params.toString()}`);
        }

        if (!response.ok) {
          const detail = await response.text();
          throw new Error(detail || `Request failed (${response.status})`);
        }

        const json: AnalyzeResponse = await response.json();
        setData(json);
        setPage(1);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load stock data");
      } finally {
        setLoading(false);
      }
    },
    []
  );

  useEffect(() => {
    void fetchStockData(uploadedFile, needsOrderOnly, coverMonths);
  }, [fetchStockData, uploadedFile, needsOrderOnly, coverMonths]);

  const filteredAndSortedItems = useMemo(() => {
    if (!data) return [];
    const q = search.trim().toLowerCase();

    const filtered = data.items.filter((item) => {
      if (supplier && item.supplier !== supplier) return false;
      if (category && item.cat !== category) return false;
      if (q) {
        const matchesCode = item.itemNo.toLowerCase().includes(q);
        const matchesDesc = item.description.toLowerCase().includes(q);
        if (!matchesCode && !matchesDesc) return false;
      }
      return true;
    });

    return [...filtered].sort((a: StockItem, b: StockItem) => {
      const valA = a[sortKey];
      const valB = b[sortKey];

      let cmp = 0;
      if (typeof valA === "number" && typeof valB === "number") {
        cmp = valA - valB;
      } else {
        cmp = String(valA).localeCompare(String(valB));
      }
      return sortDir === "asc" ? cmp : -cmp;
    });
  }, [data, search, supplier, category, sortKey, sortDir]);

  const handleSort = (key: SortKey) => {
    if (key === sortKey) {
      setSortDir((prev) => (prev === "asc" ? "desc" : "asc"));
    } else {
      setSortKey(key);
      setSortDir(key === "itemNo" || key === "description" ? "asc" : "desc");
    }
  };

  const handleExportCsv = async () => {
    if (filteredAndSortedItems.length === 0) return;
    try {
      const response = await fetch("/api/export", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: filteredAndSortedItems }),
      });
      if (!response.ok) throw new Error("Failed to export CSV");
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "reorder-list.csv";
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Export failed");
    }
  };

  return (
    <div className="mx-auto max-w-[1600px] px-4 py-6">
      <header className="mb-6 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-gray-900">
            ReOrder — Stock Replenishment
          </h1>
          <p className="text-sm text-gray-600">
            Outlier-adjusted monthly sales average (1.5× IQR) vs. current stock
          </p>
        </div>
        {data && (
          <div className="flex flex-wrap gap-2">
            <Badge color="gray" size="sm">
              Total Items: {data.totalCount}
            </Badge>
            <Badge color="failure" size="sm">
              Needs Order: {data.reorderCount}
            </Badge>
            <Badge color="info" size="sm">
              Showing: {filteredAndSortedItems.length}
            </Badge>
          </div>
        )}
      </header>

      <FilterBar
        search={search}
        onSearchChange={(v) => {
          setSearch(v);
          setPage(1);
        }}
        supplier={supplier}
        onSupplierChange={(v) => {
          setSupplier(v);
          setPage(1);
        }}
        suppliers={data?.suppliers ?? []}
        category={category}
        onCategoryChange={(v) => {
          setCategory(v);
          setPage(1);
        }}
        categories={data?.categories ?? []}
        needsOrderOnly={needsOrderOnly}
        onNeedsOrderOnlyChange={setNeedsOrderOnly}
        coverMonths={coverMonths}
        onCoverMonthsChange={setCoverMonths}
        onFileUpload={(file) => setUploadedFile(file)}
        onLoadDefault={() => {
          setUploadedFile(null);
          void fetchStockData(null, needsOrderOnly, coverMonths);
        }}
        onExportCsv={handleExportCsv}
        loading={loading}
        exportDisabled={filteredAndSortedItems.length === 0}
      />

      {error && (
        <Alert color="failure" className="mb-4" onDismiss={() => setError(null)}>
          {error}
        </Alert>
      )}

      {loading && !data ? (
        <div className="flex items-center justify-center py-16">
          <Spinner size="xl" />
        </div>
      ) : (
        <StockTable
          items={filteredAndSortedItems}
          page={page}
          pageSize={PAGE_SIZE}
          onPageChange={setPage}
          sortKey={sortKey}
          sortDir={sortDir}
          onSort={handleSort}
        />
      )}
    </div>
  );
}
