import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Checkbox, Label, TextInput } from "flowbite-react";

interface SupplierMultiSelectProps {
  suppliers: string[];
  selected: string[];
  onChange: (selected: string[]) => void;
}

export function SupplierMultiSelect({
  suppliers,
  selected,
  onChange,
}: SupplierMultiSelectProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const filteredSuppliers = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return suppliers;
    return suppliers.filter((s) => s.toLowerCase().includes(q));
  }, [suppliers, query]);

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  const toggleSupplier = (name: string) => {
    if (selectedSet.has(name)) {
      onChange(selected.filter((s) => s !== name));
    } else {
      onChange([...selected, name]);
    }
  };

  const buttonLabel =
    selected.length === 0
      ? "All Suppliers"
      : selected.length === 1
      ? selected[0]
      : `${selected.length} Suppliers selected`;

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        id="supplier-select"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between rounded-lg border border-gray-300 bg-gray-50 px-3 py-2.5 text-left text-sm text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
      >
        <span className="truncate">{buttonLabel}</span>
        <span className="ml-2 flex items-center gap-1.5 shrink-0">
          {selected.length > 0 && (
            <Badge color="info" size="xs">
              {selected.length}
            </Badge>
          )}
          <svg
            className={`h-4 w-4 text-gray-500 transition-transform ${
              open ? "rotate-180" : ""
            }`}
            fill="none"
            stroke="currentColor"
            viewBox="0 0 24 24"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              strokeWidth={2}
              d="M19 9l-7 7-7-7"
            />
          </svg>
        </span>
      </button>

      {open && (
        <div className="absolute left-0 z-30 mt-1 w-72 rounded-lg border border-gray-200 bg-white p-3 shadow-lg">
          <TextInput
            sizing="sm"
            placeholder="Search suppliers..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            autoFocus
            className="mb-2"
          />

          <div className="mb-2 flex items-center justify-between gap-2 text-xs">
            <Button
              size="xs"
              color="light"
              onClick={() => onChange(filteredSuppliers)}
              disabled={filteredSuppliers.length === 0}
            >
              Select visible ({filteredSuppliers.length})
            </Button>
            <Button
              size="xs"
              color="light"
              onClick={() => onChange([])}
              disabled={selected.length === 0}
            >
              Clear
            </Button>
          </div>

          <div className="max-h-56 overflow-y-auto divide-y divide-gray-100">
            {filteredSuppliers.length === 0 ? (
              <div className="py-3 text-center text-xs text-gray-500">
                No matching suppliers
              </div>
            ) : (
              filteredSuppliers.map((sup) => {
                const id = `sup-${sup}`;
                return (
                  <Label
                    key={sup}
                    htmlFor={id}
                    className="flex cursor-pointer items-center gap-2 py-1.5 px-1 text-xs font-normal text-gray-800 hover:bg-gray-50 rounded"
                  >
                    <Checkbox
                      id={id}
                      checked={selectedSet.has(sup)}
                      onChange={() => toggleSupplier(sup)}
                    />
                    <span className="truncate" title={sup}>
                      {sup}
                    </span>
                  </Label>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
