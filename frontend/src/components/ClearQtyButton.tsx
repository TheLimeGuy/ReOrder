import { Button } from "flowbite-react";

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
    <Button
      type="button"
      size="xs"
      color="light"
      onClick={onClear}
      disabled={qty <= 0}
      aria-label={ariaLabel}
      title="Clear recommended quantity to 0"
      className={`${sizeClass} shrink-0 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:font-semibold [&>span]:leading-none text-gray-500 hover:border-red-300 hover:bg-red-50 hover:text-red-600 disabled:opacity-30 dark:text-neutral-400 dark:hover:border-red-800 dark:hover:bg-red-950/50 dark:hover:text-red-400 ${className}`}
    >
      ×
    </Button>
  );
}
