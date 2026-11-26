import {
  Button,
  Card,
  FileInput,
  Label,
  Select,
  TextInput,
  ToggleSwitch,
} from "flowbite-react";

interface FilterBarProps {
  search: string;
  onSearchChange: (value: string) => void;
  supplier: string;
  onSupplierChange: (value: string) => void;
  suppliers: string[];
  category: string;
  onCategoryChange: (value: string) => void;
  categories: string[];
  needsOrderOnly: boolean;
  onNeedsOrderOnlyChange: (value: boolean) => void;
  coverMonths: number;
  onCoverMonthsChange: (value: number) => void;
  onFileUpload: (file: File) => void;
  onLoadDefault: () => void;
  onExportCsv: () => void;
  loading: boolean;
  exportDisabled: boolean;
}

export function FilterBar({
  search,
  onSearchChange,
  supplier,
  onSupplierChange,
  suppliers,
  category,
  onCategoryChange,
  categories,
  needsOrderOnly,
  onNeedsOrderOnlyChange,
  coverMonths,
  onCoverMonthsChange,
  onFileUpload,
  onLoadDefault,
  onExportCsv,
  loading,
  exportDisabled,
}: FilterBarProps) {
  return (
    <Card className="mb-4">
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-6 items-end">
        <div className="lg:col-span-2">
          <Label htmlFor="stock-file" value="Upload STOCKLEVELINFO.TXT" className="mb-1 block" />
          <div className="flex gap-2">
            <FileInput
              id="stock-file"
              accept=".txt,.csv"
              disabled={loading}
              className="flex-1"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) onFileUpload(file);
              }}
            />
            <Button
              color="light"
              onClick={onLoadDefault}
              disabled={loading}
              title="Reload workspace STOCKLEVELINFO.TXT"
            >
              Reload
            </Button>
          </div>
        </div>

        <div>
          <Label htmlFor="search-input" value="Search Itemno / Desc" className="mb-1 block" />
          <TextInput
            id="search-input"
            placeholder="Filter by code or description..."
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
          />
        </div>

        <div>
          <Label htmlFor="supplier-select" value="Supplier" className="mb-1 block" />
          <Select
            id="supplier-select"
            value={supplier}
            onChange={(e) => onSupplierChange(e.target.value)}
          >
            <option value="">All Suppliers</option>
            {suppliers.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </Select>
        </div>

        <div>
          <Label htmlFor="cat-select" value="Cat" className="mb-1 block" />
          <Select
            id="cat-select"
            value={category}
            onChange={(e) => onCategoryChange(e.target.value)}
          >
            <option value="">All Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </Select>
        </div>

        <div className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <Select
              aria-label="Months of cover"
              sizing="sm"
              value={String(coverMonths)}
              onChange={(e) => onCoverMonthsChange(Number(e.target.value))}
            >
              <option value="1">1.0x Avg Cover</option>
              <option value="1.5">1.5x Avg Cover</option>
              <option value="2">2.0x Avg Cover</option>
            </Select>
            <Button
              color="blue"
              size="sm"
              onClick={onExportCsv}
              disabled={exportDisabled || loading}
            >
              Export CSV
            </Button>
          </div>
          <ToggleSwitch
            checked={needsOrderOnly}
            label="Needs Order Only"
            onChange={onNeedsOrderOnlyChange}
          />
        </div>
      </div>
    </Card>
  );
}
