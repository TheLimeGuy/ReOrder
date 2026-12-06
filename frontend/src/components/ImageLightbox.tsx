import { useEffect } from "react";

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
 * Full-screen image preview overlay with Escape/backdrop/X dismissal
 * that preserves the underlying page scroll position.
 */
export function ImageLightbox({ item, onClose }: ImageLightboxProps) {
  useEffect(() => {
    if (!item) return;
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.body.style.overflow = prevOverflow;
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [item, onClose]);

  if (!item) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={`Image preview for ${item.sku}`}
      onClick={onClose}
      className="fixed inset-0 z-50 flex flex-col items-center justify-center bg-black/90 p-4 backdrop-blur-sm"
    >
      <button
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
        <div className="flex items-center justify-center rounded-xl bg-white p-3 shadow-2xl">
          <img
            src={item.src}
            alt={item.description}
            referrerPolicy="no-referrer"
            className="max-h-[78dvh] max-w-[88vw] object-contain"
          />
        </div>
        <div className="max-w-xl text-center text-sm text-white">
          <div className="font-mono text-xs text-neutral-300">{item.sku}</div>
          <div className="mt-0.5 font-medium text-white">{item.description}</div>
          {item.url && (
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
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
