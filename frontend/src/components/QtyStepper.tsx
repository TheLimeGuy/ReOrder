import { ClearQtyButton } from "./ClearQtyButton";

interface QtyStepperProps {
  value: number;
  onChange: (next: number) => void;
  ariaLabel: string;
  size?: "sm" | "md";
  min?: number;
  highlightAmber?: boolean;
  showClear?: boolean;
}

export function QtyStepper({
  value,
  onChange,
  ariaLabel,
  size = "md",
  min = 0,
  highlightAmber = false,
  showClear = false,
}: QtyStepperProps) {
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
          onClick={() => onChange(Math.max(min, value - 1))}
          disabled={value <= min}
          aria-label={`Decrease ${ariaLabel}`}
          className={`${btnHeight} inline-flex items-center justify-center rounded-l-lg border border-r-0 border-gray-300 bg-white text-sm font-bold text-gray-700 hover:bg-gray-100 disabled:cursor-not-allowed disabled:opacity-40 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800`}
        >
          −
        </button>
        <input
          type="number"
          inputMode="numeric"
          min={min}
          step={1}
          aria-label={ariaLabel}
          value={value}
          onChange={(e) => {
            const parsed = parseInt(e.target.value, 10);
            onChange(Number.isNaN(parsed) ? min : Math.max(min, parsed));
          }}
          className={`${inputSize} border px-1.5 text-center font-medium focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 ${borderClasses}`}
        />
        <button
          type="button"
          onClick={() => onChange(value + 1)}
          aria-label={`Increase ${ariaLabel}`}
          className={`${btnHeight} inline-flex items-center justify-center rounded-r-lg border border-l-0 border-gray-300 bg-white text-sm font-bold text-gray-700 hover:bg-gray-100 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-200 dark:hover:bg-neutral-800`}
        >
          +
        </button>
      </div>
      {showClear && (
        <ClearQtyButton
          qty={value}
          onClear={() => onChange(min)}
          ariaLabel={`Clear ${ariaLabel} to ${min}`}
          size={size}
        />
      )}
    </div>
  );
}
