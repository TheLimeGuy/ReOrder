import { useEffect, useMemo, useRef, useState } from "react";
import { Button, Checkbox, Label, TextInput } from "flowbite-react";

interface ColumnFilterPopoverProps {
  idPrefix: string;
  label: string;
  options: string[];
  selected: string[];
  onChange: (selected: string[]) => void;
  searchPlaceholder: string;
  emptyText: string;
}

/**
 * Compact column-header filter button with a fixed-position searchable
 * multi-select popover so it is never clipped by overflow-x-auto tables.
 */
export function ColumnFilterPopover({
  idPrefix,
  label,
  options,
  selected,
  onChange,
  searchPlaceholder,
  emptyText,
}: ColumnFilterPopoverProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [coords, setCoords] = useState<{ top: number; left: number }>({
    top: 0,
    left: 0,
  });
  const buttonRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const updatePosition = () => {
      if (!buttonRef.current) return;
      const rect = buttonRef.current.getBoundingClientRect();
      const popoverWidth = 288;
      const left = Math.min(
        Math.max(8, rect.left),
        Math.max(8, window.innerWidth - popoverWidth - 8)
      );
      setCoords({ top: rect.bottom + 6, left });
    };
    updatePosition();

    const handleClickOutside = (e: MouseEvent) => {
      const target = e.target as Node;
      if (
        popoverRef.current &&
        !popoverRef.current.contains(target) &&
        buttonRef.current &&
        !buttonRef.current.contains(target)
      ) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };

    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [open]);

  const filteredOptions = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return options;
    return options.filter((opt) => opt.toLowerCase().includes(q));
  }, [options, query]);

  const selectedSet = useMemo(() => new Set(selected), [selected]);

  const toggleOption = (name: string) => {
    if (selectedSet.has(name)) {
      onChange(selected.filter((s) => s !== name));
    } else {
      onChange([...selected, name]);
    }
  };

  const isActive = selected.length > 0;

  return (
    <span
      className="inline-flex items-center"
      onClick={(e) => e.stopPropagation()}
    >
      <button
        ref={buttonRef}
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((prev) => !prev);
        }}
        aria-label={`Filter ${label}`}
        aria-expanded={open}
        aria-haspopup="dialog"
        title={
          isActive
            ? `Filter ${label} (${selected.length} selected)`
            : `Filter ${label}`
        }
        className={`ml-1.5 inline-flex items-center gap-1 rounded px-1 py-0.5 text-[11px] transition-colors ${
          isActive
            ? "bg-blue-100 text-blue-700 hover:bg-blue-200 dark:bg-blue-950 dark:text-blue-300 dark:hover:bg-blue-900"
            : "text-gray-600 hover:bg-gray-200 hover:text-gray-800 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-neutral-200"
        }`}
      >
        <svg
          aria-hidden="true"
          className="h-3.5 w-3.5"
          fill={isActive ? "currentColor" : "none"}
          stroke="currentColor"
          viewBox="0 0 24 24"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={2}
            d="M3 4a1 1 0 011-1h16a1 1 0 011 1v2.586a1 1 0 01-.293.707l-6.414 6.414a1 1 0 00-.293.707V17l-4 4v-6.586a1 1 0 00-.293-.707L3.293 7.293A1 1 0 013 6.586V4z"
          />
        </svg>
        {isActive && <span className="font-semibold">{selected.length}</span>}
      </button>

      {open && (
        <div
          ref={popoverRef}
          role="dialog"
          aria-label={`Filter ${label}`}
          style={{ top: coords.top, left: coords.left }}
          className="fixed z-50 w-72 rounded-lg border border-gray-200 bg-white p-3 text-left normal-case font-normal shadow-xl dark:border-neutral-800 dark:bg-neutral-950"
        >
          <TextInput
            sizing="sm"
            placeholder={searchPlaceholder}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            autoFocus
            className="mb-2"
          />

          <div className="mb-2 flex items-center justify-between gap-2 text-xs">
            <Button
              size="xs"
              color="light"
              onClick={() => onChange(filteredOptions)}
              disabled={filteredOptions.length === 0}
            >
              Select visible ({filteredOptions.length})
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

          <div className="max-h-56 divide-y divide-gray-100 overflow-y-auto dark:divide-neutral-800">
            {filteredOptions.length === 0 ? (
              <div className="py-3 text-center text-xs text-gray-500 dark:text-neutral-400">
                {emptyText}
              </div>
            ) : (
              filteredOptions.map((opt) => {
                const optId = `${idPrefix}-${opt}`;
                return (
                  <Label
                    key={opt}
                    htmlFor={optId}
                    className="flex cursor-pointer items-center gap-2 rounded px-1 py-1.5 text-xs font-normal text-gray-800 hover:bg-gray-50 dark:text-neutral-200 dark:hover:bg-neutral-900"
                  >
                    <Checkbox
                      id={optId}
                      checked={selectedSet.has(opt)}
                      onChange={() => toggleOption(opt)}
                    />
                    <span className="truncate" title={opt}>
                      {opt}
                    </span>
                  </Label>
                );
              })
            )}
          </div>
        </div>
      )}
    </span>
  );
}
