import { useEffect, useState } from "react";
import { ClearQtyButton } from "./ClearQtyButton";

interface QtyStepperProps {
  value: number;
  onChange: (next: number) => void;
  ariaLabel: string;
  size?: "sm" | "md";
  min?: number;
  max?: number;
  disabled?: boolean;
  highlightAmber?: boolean;
  showClear?: boolean;
}

export function QtyStepper({
  value,
  onChange,
  ariaLabel,
  size = "md",
  min = 0,
  max,
  disabled = false,
  highlightAmber = false,
  showClear = false,
}: QtyStepperProps) {
  const [draft, setDraft] = useState(String(value));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) {
      setDraft(String(value));
    }
  }, [value, focused]);

  const clampInt = (n: number) => {
    const rounded = Math.round(n);
    const aboveMin = Math.max(min, rounded);
    return max !== undefined ? Math.min(max, aboveMin) : aboveMin;
  };

  const btnHeight = size === "sm" ? "h-8 w-8" : "h-9 w-9 sm:h-8 sm:w-8";
  const inputSize =
    size === "sm"
      ? "h-8 w-14 text-xs"
      : "h-9 w-16 text-sm sm:h-8";

  const borderClasses = highlightAmber
    ? "border-amber-400 bg-amber-50 text-amber-900 dark:border-amber-600 dark:bg-amber-950/60 dark:text-amber-200"
    : "border-gray-300 bg-gray-50 text-gray-900 dark:border-neutral-800 dark:bg-neutral-950 dark:text-neutral-100";

  return (
    <div className="inline-flex items-center gap-1">
      <div className="inline-flex items-center">
        <button
          type="button"
          onClick={() => onChange(clampInt(value - 1))}
          disabled={disabled || value <= min}
          aria-label={`Decrease ${ariaLabel}`}
          className={`${btnHeight} inline-flex items-center justify-center rounded-l-lg border border-r-0 border-gray-300 bg-white text-sm font-bold text-gray-700 hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-40 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800`}
        >
          −
        </button>
        <input
          type="number"
          inputMode="numeric"
          min={min}
          max={max}
          step={1}
          disabled={disabled}
          aria-label={ariaLabel}
          value={draft}
          onFocus={() => setFocused(true)}
          onChange={(e) => {
            const raw = e.target.value;
            if (raw === "") {
              setDraft("");
              return;
            }
            const parsed = Number(raw);
            if (!Number.isFinite(parsed) || parsed < 0) {
              return;
            }
            setDraft(raw);
            const next = clampInt(parsed);
            if (next !== value) {
              onChange(next);
            }
          }}
          onBlur={() => {
            setFocused(false);
            const parsed = Number(draft);
            const finalVal =
              draft.trim() !== "" && Number.isFinite(parsed)
                ? clampInt(parsed)
                : min;
            setDraft(String(finalVal));
            if (finalVal !== value) {
              onChange(finalVal);
            }
          }}
          className={`${inputSize} border px-1.5 text-center font-medium focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:cursor-not-allowed disabled:opacity-50 ${borderClasses}`}
        />
        <button
          type="button"
          onClick={() => onChange(clampInt(value + 1))}
          disabled={disabled || (max !== undefined && value >= max)}
          aria-label={`Increase ${ariaLabel}`}
          className={`${btnHeight} inline-flex items-center justify-center rounded-r-lg border border-l-0 border-gray-300 bg-white text-sm font-bold text-gray-700 hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-40 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800`}
        >
          +
        </button>
      </div>
      {showClear && (
        <ClearQtyButton
          qty={value}
          onClear={() => {
            setDraft(String(min));
            onChange(min);
          }}
          ariaLabel={`Clear ${ariaLabel} to ${min}`}
          size={size}
        />
      )}
    </div>
  );
}
