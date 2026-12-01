import {
  Button,
  Card,
  FileInput,
  Label,
  Select,
  TextInput,
  ToggleSwitch,
} from "flowbite-react";
import { MultiSelect } from "./MultiSelect";
import { GroupPlacement } from "../types/stock";

interface FilterBarProps {
  search: string;
  onSearchChange: (value: string) => void;
  selectedSuppliers: string[];
  onSelectedSuppliersChange: (value: string[]) => void;
  suppliers: string[];
  selectedCategories: string[];
  onSelectedCategoriesChange: (value: string[]) => void;
  categories: string[];
  needsOrderOnly: boolean;
  onNeedsOrderOnlyChange: (value: boolean) => void;
  groupSimilar: boolean;
  onGroupSimilarChange: (value: boolean) => void;
  groupPlacement: GroupPlacement;
  onGroupPlacementChange: (value: GroupPlacement) => void;
  groupCount: number;
  allGroupsExpanded: boolean;
  onToggleExpandAll: () => void;
  coverMonths: number;
  onCoverMonthsChange: (value: number) => void;
  onFileUpload: (file: File) => void;
  onLoadDefault: () => void;
  onExportCsv: () => void;
  onOpenDictionary: () => void;
  selectedCount: number;
  onGroupSelected: () => void;
  onClearSelected: () => void;
  loading: boolean;
  exportDisabled: boolean;
}

export function FilterBar({
  search,
  onSearchChange,
  selectedSuppliers,
  onSelectedSuppliersChange,
  suppliers,
  selectedCategories,
  onSelectedCategoriesChange,
  categories,
  needsOrderOnly,
  onNeedsOrderOnlyChange,
  groupSimilar,
  onGroupSimilarChange,
  groupPlacement,
  onGroupPlacementChange,
  groupCount,
  allGroupsExpanded,
  onToggleExpandAll,
  coverMonths,
  onCoverMonthsChange,
  onFileUpload,
  onLoadDefault,
  onExportCsv,
  onOpenDictionary,
  selectedCount,
  onGroupSelected,
  onClearSelected,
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
          <Label
            htmlFor="search-input"
            value="Fuzzy Search (Itemno / Desc)"
            className="mb-1 block"
          />
          <TextInput
            id="search-input"
            placeholder="e.g. logitec bk adaptor..."
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
          />
        </div>

        <div>
          <Label htmlFor="supplier-select" value="Supplier" className="mb-1 block" />
          <MultiSelect
            id="supplier-select"
            idPrefix="sup"
            options={suppliers}
            selected={selectedSuppliers}
            onChange={onSelectedSuppliersChange}
            allLabel="All Suppliers"
            pluralLabel="Suppliers"
            searchPlaceholder="Search suppliers..."
            emptyText="No matching suppliers"
          />
        </div>

        <div>
          <Label htmlFor="cat-select" value="Cat" className="mb-1 block" />
          <MultiSelect
            id="cat-select"
            idPrefix="cat"
            options={categories}
            selected={selectedCategories}
            onChange={onSelectedCategoriesChange}
            allLabel="All Categories"
            pluralLabel="Categories"
            searchPlaceholder="Search categories..."
            emptyText="No matching categories"
          />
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

      <div className="mt-3 flex flex-wrap items-center justify-between gap-3 border-t border-gray-100 pt-3">
        <div className="flex flex-wrap items-center gap-4">
          <ToggleSwitch
            checked={groupSimilar}
            label="Group Similar Items"
            onChange={onGroupSimilarChange}
          />
          {groupSimilar && (
            <>
              <Select
                aria-label="Group ordering"
                sizing="sm"
                value={groupPlacement}
                onChange={(e) =>
                  onGroupPlacementChange(e.target.value as GroupPlacement)
                }
              >
                <option value="natural">Natural order</option>
                <option value="groups-first">Groups first</option>
              </Select>
              {groupCount > 0 && (
                <Button size="xs" color="light" onClick={onToggleExpandAll}>
                  {allGroupsExpanded
                    ? "Collapse all"
                    : `Expand all (${groupCount})`}
                </Button>
              )}
            </>
          )}
          <Button size="xs" color="light" onClick={onOpenDictionary}>
            Dictionary & Rules
          </Button>
        </div>

        {selectedCount > 0 && (
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-gray-600">
              {selectedCount} selected
            </span>
            <Button
              size="xs"
              color="success"
              disabled={selectedCount < 2 || loading}
              onClick={onGroupSelected}
            >
              Group These ({selectedCount})
            </Button>
            <Button size="xs" color="light" onClick={onClearSelected}>
              Clear
            </Button>
          </div>
        )}
      </div>
    </Card>
  );
}
