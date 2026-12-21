import { useCallback, useEffect, useRef } from "react";
import { Button, Modal, ModalBody } from "flowbite-react";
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
 * Full-screen image preview powered by Flowbite <Modal> with initial focus on
 * the close button, Escape/backdrop dismissal, and explicit focus restoration.
 */
export function ImageLightbox({ item, onClose }: ImageLightboxProps) {
  const bodyRef = useRef<HTMLDivElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement | null>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);

  const setCloseButtonNode = useCallback((node: HTMLButtonElement | null) => {
    closeButtonRef.current = node;
    if (node) {
      node.focus();
    }
  }, []);

  useEffect(() => {
    if (item && !wasOpenRef.current) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
      wasOpenRef.current = true;
    } else if (!item && wasOpenRef.current) {
      wasOpenRef.current = false;
      const toRestore = previousFocusRef.current;
      previousFocusRef.current = null;
      toRestore?.focus();
    }
  }, [item]);

  useEffect(() => {
    if (!item) return;
    const handleTabTrap = (e: KeyboardEvent) => {
      if (e.key !== "Tab" || !bodyRef.current) return;
      const focusables = Array.from(
        bodyRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), a[href], [tabindex]:not([tabindex="-1"])'
        )
      ).filter((el) => !el.hasAttribute("data-floating-ui-focus-guard"));
      if (focusables.length === 0) return;
      const first = focusables[0];
      const last = focusables[focusables.length - 1];
      const active = document.activeElement;
      if (e.shiftKey) {
        if (active === first || !bodyRef.current.contains(active)) {
          e.preventDefault();
          last.focus();
        }
      } else if (active === last || !bodyRef.current.contains(active)) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", handleTabTrap, true);
    return () => {
      document.removeEventListener("keydown", handleTabTrap, true);
    };
  }, [item]);

  const safeSrc = item ? safeHttpUrl(item.src) : null;
  const safeUrl = item ? safeHttpUrl(item.url) : null;

  return (
    <Modal
      show={Boolean(item)}
      onClose={onClose}
      dismissible
      size="4xl"
      initialFocus={closeButtonRef}
      aria-label={item ? `Image preview for ${item.sku}` : undefined}
      theme={{
        root: {
          show: {
            on: "flex bg-black/90 backdrop-blur-sm",
          },
        },
        content: {
          base: "relative h-auto w-full p-4",
          inner:
            "relative flex max-h-[92dvh] flex-col items-center bg-transparent shadow-none border-0 dark:bg-transparent dark:border-0",
        },
        body: {
          base: "flex flex-col items-center gap-3 p-0",
        },
      }}
    >
      <ModalBody>
        <div ref={bodyRef} className="flex flex-col items-center gap-3">
          <Button
            ref={setCloseButtonNode}
            type="button"
            size="sm"
            color="dark"
            pill
            onClick={onClose}
            aria-label="Close image preview"
            title="Close (Esc)"
            className="fixed right-4 top-4 z-50 h-11 w-11 bg-white/15 text-white hover:bg-white/25 dark:bg-white/15 dark:hover:bg-white/25 [&>span]:flex [&>span]:h-full [&>span]:w-full [&>span]:items-center [&>span]:justify-center [&>span]:p-0 [&>span]:text-2xl [&>span]:font-bold"
          >
            ×
          </Button>

          {item && (
            <>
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
            </>
          )}
        </div>
      </ModalBody>
    </Modal>
  );
}
