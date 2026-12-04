import { Select, TextInput, ToggleSwitch } from "flowbite-react";
import { GroupPlacement } from "../types/stock";

interface FilterBarProps {
  search: string;
  onSearchChange: (value: string) => void;
  needsOrderOnly: boolean;
  onNeedsOrderOnlyChange: (value: boolean) => void;
  groupSimilar: boolean;
  onGroupSimilarChange: (value: boolean) => void;
  groupPlacement: GroupPlacement;
  onGroupPlacementChange: (value: GroupPlacement) => void;
  coverMonths: number;
  onCoverMonthsChange: (value: number) => void;
}

/**
 * Compact, search-first table toolbar with order threshold and variant grouping controls.
 */
export function FilterBar({
  search,
  onSearchChange,
  needsOrderOnly,
  onNeedsOrderOnlyChange,
  groupSimilar,
  onGroupSimilarChange,
  groupPlacement,
  onGroupPlacementChange,
  coverMonths,
  onCoverMonthsChange,
}: FilterBarProps) {
  return (
    <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-gray-200 bg-white px-3 py-2.5 shadow-sm dark:border-neutral-800 dark:bg-neutral-950">
      <div className="relative min-w-[240px] flex-1 max-w-md">
        <TextInput
          id="search-input"
          sizing="sm"
          aria-label="Search item number or description"
          placeholder="Search item no. or description (e.g. logitec bk adaptor)..."
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
        />
        {search && (
          <button
            type="button"
            onClick={() => onSearchChange("")}
            aria-label="Clear search"
            title="Clear search"
            className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-1.5 py-0.5 text-xs font-semibold text-gray-400 hover:bg-gray-100 hover:text-gray-700 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-neutral-200"
          >
            ×
          </button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-4">
        <div title="Only show items we do not have enough of right now.">
          <ToggleSwitch
            checked={needsOrderOnly}
            label="Stock Needed Only"
            onChange={onNeedsOrderOnlyChange}
          />
        </div>

        <div
          className="flex items-center gap-1.5"
          title="How long you want your current stock to last. If we have less than this amount, the item shows up as needing more stock."
        >
          <Select
            aria-label="Stock cover threshold"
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

        <div className="flex items-center gap-2 border-l border-gray-200 pl-4 dark:border-neutral-800">
          <div title="Group similar items from your catalog (e.g. different colors or finishes) into a single row.">
            <ToggleSwitch
              checked={groupSimilar}
              label="Group Variants"
              onChange={onGroupSimilarChange}
            />
          </div>
          {groupSimilar && (
            <Select
              aria-label="Group ordering"
              title="Choose whether grouped catalog variants stay in sort order or appear at the top."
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
      </div>
    </div>
  );
}
