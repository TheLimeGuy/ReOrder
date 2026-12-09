interface ClearQtyButtonProps {
  qty: number;
  onClear: () => void;
  ariaLabel?: string;
  size?: "sm" | "md";
  className?: string;
}

/**
 * Compact × button to reset a recommended/order quantity input back to 0.
 * Stays mounted when disabled so toggling between 0 and >0 never shifts layout.
 */
export function ClearQtyButton({
  qty,
  onClear,
  ariaLabel = "Clear recommended quantity to 0",
  size = "md",
  className = "",
}: ClearQtyButtonProps) {
  const sizeClass = size === "sm" ? "h-6 w-6 text-xs" : "h-7 w-7 text-sm";

  return (
    <button
      type="button"
      onClick={onClear}
      disabled={qty <= 0}
      aria-label={ariaLabel}
      title="Clear recommended quantity to 0"
      className={`${sizeClass} inline-flex shrink-0 items-center justify-center rounded-md border border-gray-300 bg-white font-semibold leading-none text-gray-500 transition-colors hover:border-red-300 hover:bg-red-50 hover:text-red-600 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:border-gray-300 disabled:hover:bg-white disabled:hover:text-gray-500 dark:border-neutral-800 dark:bg-neutral-900 dark:text-neutral-400 dark:hover:border-red-800 dark:hover:bg-red-950/50 dark:hover:text-red-400 dark:disabled:hover:border-neutral-800 dark:disabled:hover:bg-neutral-900 dark:disabled:hover:text-neutral-400 ${className}`}
    >
      ×
    </button>
  );
}
