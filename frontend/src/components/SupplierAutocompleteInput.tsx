import { useEffect, useMemo, useRef, useState } from "react";

interface SupplierAutocompleteInputProps {
  itemNo: string;
  value: string;
  originalSupplier?: string;
  options: string[];
  onChange?: (itemNo: string, supplier: string | null) => void;
  fullWidth?: boolean;
}

const MAX_SUGGESTIONS = 8;

/**
 * Inline supplier text input that suggests matching suppliers only as the user
 * types, avoiding a full dropdown list while still allowing custom entries.
 */
export function SupplierAutocompleteInput({
  itemNo,
  value,
  originalSupplier,
  options,
  onChange,
  fullWidth = false,
}: SupplierAutocompleteInputProps) {
  const [draft, setDraft] = useState(value);
  const [isFocused, setIsFocused] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    setDraft(value);
  }, [value]);

  const isOverridden =
    originalSupplier !== undefined && value !== originalSupplier;

  const suggestions = useMemo(() => {
    const query = draft.trim().toLowerCase();
    if (!query) return [];

    const prefixMatches: string[] = [];
    const substringMatches: string[] = [];

    for (const opt of options) {
      const lower = opt.toLowerCase();
      if (lower.startsWith(query)) {
        prefixMatches.push(opt);
      } else if (lower.includes(query)) {
        substringMatches.push(opt);
      }
    }

    return [...prefixMatches, ...substringMatches].slice(0, MAX_SUGGESTIONS);
  }, [draft, options]);

  const showSuggestions =
    isFocused &&
    draft.trim().length > 0 &&
    suggestions.length > 0 &&
    !(suggestions.length === 1 && suggestions[0] === value && draft === value);

  useEffect(() => {
    setActiveIndex(0);
  }, [draft]);

  const commit = (nextValue: string) => {
    const trimmed = nextValue.trim();
    if (!trimmed) {
      setDraft(value);
      return;
    }
    setDraft(trimmed);
    if (trimmed !== value) {
      onChange?.(itemNo, trimmed);
    }
  };

  return (
    <div className="relative flex items-center gap-1">
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-expanded={showSuggestions}
        aria-autocomplete="list"
        aria-label={`Supplier for ${itemNo}`}
        placeholder="Type supplier..."
        title={
          isOverridden ? `Overridden from "${originalSupplier}"` : value
        }
        value={draft}
        onFocus={(e) => {
          setIsFocused(true);
          e.currentTarget.select();
        }}
        onBlur={() => {
          setIsFocused(false);
          commit(draft);
        }}
        onChange={(e) => {
          setDraft(e.target.value);
          setIsFocused(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && showSuggestions) {
            e.preventDefault();
            setActiveIndex((prev) => (prev + 1) % suggestions.length);
          } else if (e.key === "ArrowUp" && showSuggestions) {
            e.preventDefault();
            setActiveIndex(
              (prev) => (prev - 1 + suggestions.length) % suggestions.length
            );
          } else if (e.key === "Enter") {
            e.preventDefault();
            const chosen =
              showSuggestions && suggestions[activeIndex]
                ? suggestions[activeIndex]
                : draft;
            commit(chosen);
            setIsFocused(false);
            inputRef.current?.blur();
          } else if (e.key === "Escape") {
            e.preventDefault();
            setDraft(value);
            setIsFocused(false);
            inputRef.current?.blur();
          }
        }}
        className={`${
          fullWidth ? "w-full" : "w-[165px]"
        } truncate rounded-lg border px-2 py-1 text-xs focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 ${
          isOverridden
            ? "border-blue-400 bg-blue-50/50 font-medium text-blue-900 dark:border-blue-600 dark:bg-blue-950/30 dark:text-blue-200"
            : "border-gray-300 bg-gray-50 text-gray-800 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-200"
        }`}
      />
      {isOverridden && (
        <button
          type="button"
          onClick={() => onChange?.(itemNo, null)}
          className="rounded px-1.5 py-0.5 text-xs font-semibold text-blue-700 hover:bg-blue-100 dark:text-blue-300 dark:hover:bg-blue-950/70"
          title={`Reset supplier to "${originalSupplier}"`}
          aria-label={`Reset supplier for ${itemNo}`}
        >
          ↺
        </button>
      )}
      {showSuggestions && (
        <ul
          role="listbox"
          aria-label={`Supplier suggestions for ${itemNo}`}
          className={`absolute left-0 top-full z-30 mt-1 max-h-48 ${
            fullWidth ? "w-full" : "w-52"
          } overflow-y-auto rounded-lg border border-gray-200 bg-white py-1 shadow-lg dark:border-neutral-800 dark:bg-neutral-950`}
        >
          {suggestions.map((sup, idx) => (
            <li key={sup} role="option" aria-selected={idx === activeIndex}>
              <button
                type="button"
                onMouseDown={(e) => {
                  // Prevent input blur before selection commits
                  e.preventDefault();
                  commit(sup);
                  setIsFocused(false);
                  inputRef.current?.blur();
                }}
                onMouseEnter={() => setActiveIndex(idx)}
                className={`block w-full truncate px-2.5 py-1.5 text-left text-xs ${
                  idx === activeIndex
                    ? "bg-blue-50 font-medium text-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
                    : "text-gray-800 hover:bg-gray-100 dark:text-neutral-200 dark:hover:bg-neutral-900"
                }`}
                title={sup}
              >
                {sup}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
