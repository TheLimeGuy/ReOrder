import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Button, Checkbox, Label, Popover } from "flowbite-react";

interface InStockFilterPopoverProps {
  idPrefix: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
  /**
   * Render via fixed-position portal to document.body when mounted inside an
   * overflow-x-auto table wrapper, because flowbite-react v0.10.2 <Popover>
   * uses absolute positioning without FloatingPortal and gets clipped.
   */
  portal?: boolean;
}

/**
 * Compact column-header filter button using official Flowbite <Popover>
 * for toggling the "In stock at supplier" filter (with optional portal mode).
 */
export function InStockFilterPopover({
  idPrefix,
  checked,
  onChange,
  portal = false,
}: InStockFilterPopoverProps) {
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number }>({
    top: 0,
    left: 0,
  });
  const buttonRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!portal || !open) return;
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
  }, [portal, open]);

  const checkboxId = `${idPrefix}-in-stock-at-supplier`;

  const panelContent = (
    <div className="w-full text-left font-normal normal-case">
      <Label
        htmlFor={checkboxId}
        className="flex cursor-pointer items-center gap-2 rounded px-1 py-1.5 text-xs font-medium text-gray-800 hover:bg-gray-50 dark:text-neutral-200 dark:hover:bg-neutral-900"
      >
        <Checkbox id={checkboxId} checked={checked} onChange={(e) => onChange(e.target.checked)} />
        <span>In stock at supplier</span>
      </Label>
      <p className="mt-1 px-1 text-[11px] leading-relaxed text-gray-500 dark:text-neutral-400">
        Show only items with supplier stock &gt; 0 (excludes out-of-stock items and feeds without
        live stock counts).
      </p>
      <div className="mt-2.5 flex items-center justify-end border-t border-gray-100 pt-2 dark:border-neutral-800">
        <Button size="xs" color="light" onClick={() => onChange(false)} disabled={!checked}>
          Clear
        </Button>
      </div>
    </div>
  );

  const triggerButton = (
    <Button
      ref={buttonRef}
      type="button"
      size="xs"
      color={checked ? "blue" : "light"}
      onClick={(e) => {
        e.stopPropagation();
        if (portal) {
          setOpen((prev) => !prev);
        }
      }}
      aria-label="Filter In Stock"
      aria-expanded={open}
      aria-haspopup="dialog"
      title={checked ? "Filter In Stock (In stock at supplier)" : "Filter In Stock"}
      className="ml-1.5 border-0 bg-transparent dark:bg-transparent [&>span]:gap-1 [&>span]:px-1 [&>span]:py-0.5 [&>span]:text-[11px]"
    >
      <svg
        aria-hidden="true"
        className="h-3.5 w-3.5"
        fill={checked ? "currentColor" : "none"}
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
      {checked && <span className="font-semibold">1</span>}
    </Button>
  );

  if (portal) {
    return (
      <span
        className="inline-flex items-center"
        role="presentation"
        onClick={(e) => e.stopPropagation()}
      >
        {triggerButton}
        {open &&
          createPortal(
            <div
              ref={popoverRef}
              role="dialog"
              aria-label="Filter In Stock"
              style={{ top: coords.top, left: coords.left }}
              className="fixed z-50 w-72 rounded-lg border border-gray-200 bg-white p-3 text-left text-sm font-normal normal-case shadow-xl dark:border-neutral-800 dark:bg-neutral-950"
            >
              {panelContent}
            </div>,
            document.body
          )}
      </span>
    );
  }

  return (
    <span
      className="inline-flex items-center"
      role="presentation"
      onClick={(e) => e.stopPropagation()}
    >
      <Popover
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) {
            buttonRef.current?.focus();
          }
        }}
        trigger="click"
        placement="bottom-start"
        arrow={false}
        aria-label="Filter In Stock"
        content={panelContent}
      >
        {triggerButton}
      </Popover>
    </span>
  );
}
