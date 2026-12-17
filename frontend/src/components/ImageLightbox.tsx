import { useEffect, useRef } from "react";
import { safeHttpUrl } from "../lib/safeHttpUrl";

export interface LightboxItem {
  src: string;
  sku: string;
  description: string;
  url?: string | null;
}

interface ImageLightboxProps {
  item: LightboxItem | null;
  onClose: () => void;
}

/**
 * Full-screen image preview overlay with focus trap, Escape/backdrop/X
 * dismissal, and focus restoration on close.
 */
export function ImageLightbox({ item, onClose }: ImageLightboxProps) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!item) return;
    previousFocusRef.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    closeButtonRef.current?.focus();

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        onClose();
        return;
      }
      if (e.key === "Tab" && dialogRef.current) {
        const focusables = Array.from(
          dialogRef.current.querySelectorAll<HTMLElement>(
            'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
          )
        );
        if (focusables.length === 0) return;
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;
        if (e.shiftKey) {
          if (active === first || !dialogRef.current.contains(active)) {
            e.preventDefault();
            last.focus();
          }
        } else if (active === last || !dialogRef.current.contains(active)) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", handleKeyDown);
      previousFocusRef.current?.focus();
    };
  }, [item, onClose]);

  if (!item) return null;
  const safeSrc = safeHttpUrl(item.src);
  const safeUrl = safeHttpUrl(item.url);

  return (
    <div
      ref={dialogRef}
      role="dialog"
      aria-modal="true"
      aria-label={`Image preview for ${item.sku}`}
      onClick={onClose}
      className="fixed inset-0 z-50 flex flex-col items-center justify-center bg-black/90 p-4 backdrop-blur-sm"
    >
      <button
        ref={closeButtonRef}
        type="button"
        onClick={onClose}
        aria-label="Close image preview"
        title="Close (Esc)"
        className="fixed right-4 top-4 z-50 inline-flex h-11 w-11 items-center justify-center rounded-full bg-white/15 text-2xl font-bold text-white shadow-lg transition hover:bg-white/25 focus:outline-none focus:ring-2 focus:ring-white"
      >
        ×
      </button>

      <div
        onClick={(e) => e.stopPropagation()}
        className="flex max-w-[94vw] flex-col items-center gap-3"
      >
        {safeSrc && (
          <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-2xl">
            <img
              src={safeSrc}
              alt={item.description}
              referrerPolicy="no-referrer"
              className="max-h-[78dvh] max-w-[88vw] object-contain"
            />
          </div>
        )}
        <div className="max-w-xl text-center text-sm text-white">
          <div className="font-mono text-xs text-neutral-300">{item.sku}</div>
          <div className="mt-0.5 font-medium text-white">{item.description}</div>
          {safeUrl && (
            <a
              href={safeUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="mt-1.5 inline-flex items-center gap-1 text-xs font-medium text-blue-300 hover:text-blue-200 hover:underline"
            >
              Open supplier page ↗
            </a>
          )}
        </div>
      </div>
    </div>
  );
}
