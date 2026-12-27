import { ReactNode, useEffect, useState } from "react";
import { safeHttpUrl } from "../lib/safeHttpUrl";

interface ProductImageProps {
  src?: string | null;
  alt: string;
  onOpenLightbox?: () => void;
  onAvailabilityChange?: (available: boolean) => void;
  overlays?: ReactNode;
  compact?: boolean;
  showPlaceholder?: boolean;
}

/**
 * Portrait product image showcase that collapses completely (renders null)
 * when no URL is present or if loading fails, keeping no-image cards compact.
 */
export function ProductImage({
  src,
  alt,
  onOpenLightbox,
  onAvailabilityChange,
  overlays,
  compact = false,
  showPlaceholder = false,
}: ProductImageProps) {
  const safeSrc = safeHttpUrl(src);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);

  const failed = Boolean(safeSrc) && failedSrc === safeSrc;
  const loaded = Boolean(safeSrc) && loadedSrc === safeSrc;
  const available = Boolean(safeSrc) && !failed;

  useEffect(() => {
    onAvailabilityChange?.(available);
  }, [available, onAvailabilityChange]);

  if (!available || !safeSrc) {
    if (!showPlaceholder) {
      return null;
    }
    return (
      <div
        className={`relative flex ${
          compact ? "h-28 p-1.5" : "h-40 p-2.5"
        } w-full shrink-0 flex-col items-center justify-center overflow-hidden border-b border-gray-100 bg-gray-50/80 text-gray-600 dark:border-neutral-800 dark:bg-neutral-900/60 dark:text-neutral-400`}
      >
        <svg
          className="h-8 w-8 opacity-60"
          fill="none"
          stroke="currentColor"
          viewBox="0 0 24 24"
          aria-hidden="true"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            strokeWidth={1.5}
            d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"
          />
        </svg>
        <span className="mt-1 text-[11px] font-medium">No image</span>
        {overlays}
      </div>
    );
  }

  return (
    <div
      className={`relative flex ${
        compact ? "h-28 p-1.5" : "h-40 p-2.5"
      } w-full shrink-0 items-center justify-center overflow-hidden border-b border-gray-100 bg-white dark:border-neutral-800 dark:bg-neutral-100`}
    >
      {!loaded && (
        <div aria-hidden="true" className="absolute inset-3 animate-pulse rounded bg-gray-100" />
      )}
      {/* eslint-disable-next-line no-restricted-syntax -- Frameless image zoom trigger; Flowbite Button chrome/padding distorts portrait product images */}
      <button
        type="button"
        onClick={onOpenLightbox}
        disabled={!onOpenLightbox}
        title="Click to view full-screen image"
        aria-label={`View full-screen image for ${alt}`}
        className={`relative flex h-full w-full items-center justify-center focus:outline-hidden focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-blue-500 ${
          onOpenLightbox ? "cursor-zoom-in" : "cursor-default"
        }`}
      >
        <img
          src={safeSrc}
          alt={alt}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onLoad={() => setLoadedSrc(safeSrc)}
          onError={() => setFailedSrc(safeSrc)}
          className={`max-h-full max-w-full object-contain transition-opacity duration-200 ${
            loaded ? "opacity-100" : "opacity-0"
          }`}
        />
      </button>
      {overlays}
      {onOpenLightbox && loaded && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute bottom-1.5 right-1.5 inline-flex h-6 w-6 items-center justify-center rounded-full bg-black/55 text-xs font-bold text-white shadow-sm"
        >
          ⤢
        </span>
      )}
    </div>
  );
}
