import { useState } from "react";
import { Button, ButtonGroup, TextInput } from "flowbite-react";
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
  const displayValue = focused ? draft : String(value);

  const clampInt = (n: number) => {
    const rounded = Math.round(n);
    const aboveMin = Math.max(min, rounded);
    return max !== undefined ? Math.min(max, aboveMin) : aboveMin;
  };

  const btnHeight = size === "sm" ? "h-8 w-8" : "h-9 w-9 sm:h-8 sm:w-8";
  const inputSize = size === "sm" ? "h-8 w-14 text-xs" : "h-9 w-16 text-sm sm:h-8";

  const colorOverride = highlightAmber
    ? "border-amber-400 bg-amber-50 text-amber-900 dark:border-amber-600 dark:bg-amber-950/60 dark:text-amber-200"
    : "";

  return (
    <div className="inline-flex items-center gap-1">
      <ButtonGroup>
        <Button
          type="button"
          size="xs"
          color="light"
          onClick={() => onChange(clampInt(value - 1))}
          disabled={disabled || value <= min}
          aria-label={`Decrease ${ariaLabel}`}
          className={`${btnHeight} rounded-r-none border-r-0 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-sm [&>span]:font-bold`}
        >
          −
        </Button>
        <TextInput
          type="number"
          sizing="sm"
          inputMode="numeric"
          min={min}
          max={max}
          step={1}
          disabled={disabled}
          aria-label={ariaLabel}
          value={displayValue}
          onFocus={() => {
            setDraft(String(value));
            setFocused(true);
          }}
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
              draft.trim() !== "" && Number.isFinite(parsed) ? clampInt(parsed) : min;
            setDraft(String(finalVal));
            if (finalVal !== value) {
              onChange(finalVal);
            }
          }}
          className={`${inputSize} [&_input]:h-full [&_input]:rounded-none [&_input]:px-1.5 [&_input]:text-center [&_input]:font-medium ${colorOverride}`}
        />
        <Button
          type="button"
          size="xs"
          color="light"
          onClick={() => onChange(clampInt(value + 1))}
          disabled={disabled || (max !== undefined && value >= max)}
          aria-label={`Increase ${ariaLabel}`}
          className={`${btnHeight} rounded-l-none border-l-0 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-sm [&>span]:font-bold`}
        >
          +
        </Button>
      </ButtonGroup>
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
