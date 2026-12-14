import { useEffect, useMemo, useRef, useState } from "react";
import { Badge, Button, Checkbox, Label, TextInput } from "flowbite-react";

interface MultiSelectProps {
  id: string;
  idPrefix: string;
  options: string[];
  selected: string[];
  onChange: (selected: string[]) => void;
  allLabel: string;
  pluralLabel: string;
  searchPlaceholder: string;
  emptyText: string;
}

/**
 * Searchable multi-select dropdown with "Select visible" and "Clear" actions.
 */
export function MultiSelect({
  id,
  idPrefix,
  options,
  selected,
  onChange,
  allLabel,
  pluralLabel,
  searchPlaceholder,
  emptyText,
}: MultiSelectProps) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (!open) return;
    const handleClickOutside = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    };
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", handleClickOutside);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handleClickOutside);
      document.removeEventListener("keydown", handleKeyDown);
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

  const buttonLabel =
    selected.length === 0
      ? allLabel
      : selected.length === 1
      ? selected[0]
      : `${selected.length} ${pluralLabel} selected`;

  return (
    <div ref={containerRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        id={id}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between rounded-lg border border-gray-300 bg-gray-50 px-3 py-2.5 text-left text-sm text-gray-900 focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 dark:border-neutral-800 dark:bg-black dark:text-neutral-100"
      >
        <span className="truncate">{buttonLabel}</span>
        <span className="ml-2 flex items-center gap-1.5 shrink-0">
          {selected.length > 0 && (
            <Badge color="info" size="xs">
              {selected.length}
            </Badge>
          )}
          <svg
            aria-hidden="true"
            className={`h-4 w-4 text-gray-600 dark:text-neutral-400 transition-transform ${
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
        <div
          role="dialog"
          aria-label={allLabel}
          className="absolute left-0 z-30 mt-1 w-72 rounded-lg border border-gray-200 bg-white p-3 shadow-lg dark:border-neutral-800 dark:bg-neutral-950"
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

          <div className="max-h-56 overflow-y-auto divide-y divide-gray-100 dark:divide-neutral-800">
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
                    className="flex cursor-pointer items-center gap-2 py-1.5 px-1 text-xs font-normal text-gray-800 hover:bg-gray-50 rounded dark:text-neutral-200 dark:hover:bg-neutral-900"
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
    </div>
  );
}
