import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button } from "flowbite-react";

interface SupplierAutocompleteInputProps {
  itemNo: string;
  value: string;
  originalSupplier?: string;
  options: string[];
  onChange?: (itemNo: string, supplier: string | null) => void;
  fullWidth?: boolean;
  compact?: boolean;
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
  compact = false,
}: SupplierAutocompleteInputProps) {
  const [draft, setDraft] = useState(value);
  const [prevValue, setPrevValue] = useState(value);
  const [isFocused, setIsFocused] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [dropdownStyle, setDropdownStyle] = useState<{
    top?: number;
    bottom?: number;
    left: number;
    width: number;
  } | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listboxId = useId();
  // Prevent synchronous blur() after Enter/Escape/click selection from committing stale draft
  const skipNextBlurCommitRef = useRef(false);

  if (value !== prevValue) {
    setPrevValue(value);
    setDraft(value);
    setActiveIndex(0);
  }

  const isOverridden = originalSupplier !== undefined && value !== originalSupplier;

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

  const safeActiveIndex = activeIndex < suggestions.length ? activeIndex : 0;

  useLayoutEffect(() => {
    if (!showSuggestions) return;

    const updatePosition = () => {
      if (!inputRef.current) return;
      const rect = inputRef.current.getBoundingClientRect();
      const width = fullWidth ? rect.width : 208;
      const left = Math.min(Math.max(8, rect.left), Math.max(8, window.innerWidth - width - 8));
      const spaceBelow = window.innerHeight - rect.bottom;
      const spaceAbove = rect.top;
      const flipAbove = spaceBelow < 204 && spaceAbove > spaceBelow;

      setDropdownStyle(
        flipAbove
          ? { bottom: window.innerHeight - rect.top + 4, left, width }
          : { top: rect.bottom + 4, left, width }
      );
    };

    updatePosition();
    window.addEventListener("resize", updatePosition);
    window.addEventListener("scroll", updatePosition, true);
    return () => {
      window.removeEventListener("resize", updatePosition);
      window.removeEventListener("scroll", updatePosition, true);
    };
  }, [showSuggestions, fullWidth]);

  const commit = (nextValue: string) => {
    const trimmed = nextValue.trim();
    if (!trimmed) {
      setDraft(value);
      setActiveIndex(0);
      return;
    }
    setDraft(trimmed);
    setActiveIndex(0);
    if (trimmed !== value) {
      onChange?.(itemNo, trimmed);
    }
  };

  return (
    <div className="relative flex items-center gap-1">
      {/* eslint-disable-next-line no-restricted-syntax -- Custom ARIA combobox requiring direct ref/aria-activedescendant wiring without TextInput wrapper chrome */}
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-expanded={showSuggestions}
        aria-autocomplete="list"
        aria-controls={showSuggestions ? listboxId : undefined}
        aria-activedescendant={
          showSuggestions && suggestions[safeActiveIndex]
            ? `${listboxId}-opt-${safeActiveIndex}`
            : undefined
        }
        aria-label={`Supplier for ${itemNo}`}
        placeholder="Type supplier..."
        title={isOverridden ? `Overridden from "${originalSupplier}"` : value}
        value={draft}
        onFocus={(e) => {
          skipNextBlurCommitRef.current = false;
          setIsFocused(true);
          e.currentTarget.select();
        }}
        onBlur={() => {
          setIsFocused(false);
          if (skipNextBlurCommitRef.current) {
            skipNextBlurCommitRef.current = false;
            return;
          }
          commit(draft);
        }}
        onChange={(e) => {
          setDraft(e.target.value);
          setActiveIndex(0);
          setIsFocused(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" && showSuggestions) {
            e.preventDefault();
            setActiveIndex((prev) => (prev + 1) % suggestions.length);
          } else if (e.key === "ArrowUp" && showSuggestions) {
            e.preventDefault();
            setActiveIndex((prev) => (prev - 1 + suggestions.length) % suggestions.length);
          } else if (e.key === "Enter") {
            e.preventDefault();
            const chosen =
              showSuggestions && suggestions[safeActiveIndex]
                ? suggestions[safeActiveIndex]
                : draft;
            skipNextBlurCommitRef.current = true;
            commit(chosen);
            setIsFocused(false);
            inputRef.current?.blur();
          } else if (e.key === "Escape") {
            e.preventDefault();
            skipNextBlurCommitRef.current = true;
            setDraft(value);
            setActiveIndex(0);
            setIsFocused(false);
            inputRef.current?.blur();
          }
        }}
        className={`${
          fullWidth ? "w-full" : compact ? "w-[112px]" : "w-[165px]"
        } truncate rounded-lg border px-2 py-1 text-xs focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 ${
          isOverridden
            ? "border-blue-400 bg-blue-50/50 font-medium text-blue-900 dark:border-blue-600 dark:bg-blue-950/30 dark:text-blue-200"
            : "border-gray-300 bg-gray-50 text-gray-800 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-200"
        }`}
      />
      {isOverridden && (
        <Button
          type="button"
          size="xs"
          color="light"
          onClick={() => onChange?.(itemNo, null)}
          className="border-0 bg-transparent text-blue-700 hover:bg-blue-100 dark:bg-transparent dark:text-blue-300 dark:hover:bg-blue-950/70 [&>span]:px-1.5 [&>span]:py-0.5 [&>span]:font-semibold"
          title={`Reset supplier to "${originalSupplier}"`}
          aria-label={`Reset supplier for ${itemNo}`}
        >
          ↺
        </Button>
      )}
      {showSuggestions &&
        dropdownStyle &&
        createPortal(
          <ul
            id={listboxId}
            role="listbox"
            aria-label={`Supplier suggestions for ${itemNo}`}
            style={dropdownStyle}
            className="fixed z-50 max-h-48 overflow-y-auto rounded-lg border border-gray-200 bg-white py-1 shadow-lg dark:border-neutral-800 dark:bg-neutral-950"
          >
            {suggestions.map((sup, idx) => (
              <li
                key={sup}
                id={`${listboxId}-opt-${idx}`}
                role="option"
                aria-selected={idx === safeActiveIndex}
              >
                {/* eslint-disable-next-line no-restricted-syntax -- Full-width listbox option button requiring zero Flowbite Button chrome/focus ring conflicts */}
                <button
                  type="button"
                  onMouseDown={(e) => {
                    // Prevent input blur before selection commits
                    e.preventDefault();
                    if (document.activeElement === inputRef.current) {
                      skipNextBlurCommitRef.current = true;
                    }
                    commit(sup);
                    setIsFocused(false);
                    inputRef.current?.blur();
                  }}
                  onMouseEnter={() => setActiveIndex(idx)}
                  className={`block w-full truncate px-2.5 py-1.5 text-left text-xs ${
                    idx === safeActiveIndex
                      ? "bg-blue-50 font-medium text-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
                      : "text-gray-800 hover:bg-gray-100 dark:text-neutral-200 dark:hover:bg-neutral-900"
                  }`}
                  title={sup}
                >
                  {sup}
                </button>
              </li>
            ))}
          </ul>,
          document.body
        )}
    </div>
  );
}
