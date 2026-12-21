import { FormEvent, useEffect, useRef, useState } from "react";
import {
  Button,
  Checkbox,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  TextInput,
} from "flowbite-react";
import { useOptionalAuth } from "../hooks/useAuth";
import { AddToCartItemInput, DoubleOrderConfirmPayload, ItemPendingStatus } from "../types/orders";

export interface DoubleOrderPreviewItem {
  item: AddToCartItemInput;
  pending: ItemPendingStatus;
}

interface DoubleOrderConfirmModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: (payload: DoubleOrderConfirmPayload) => void;
  conflicts: DoubleOrderPreviewItem[];
  busy?: boolean;
}

/**
 * Confirmation modal triggered when adding an item that is already In Cart or On Order.
 * Requires the user's name, an explicit special-order checkbox option, and exact uppercase `CONFIRM`.
 */
export function DoubleOrderConfirmModal({
  open,
  onClose,
  onConfirm,
  conflicts,
  busy = false,
}: DoubleOrderConfirmModalProps) {
  const auth = useOptionalAuth();
  const signedInUsername = auth?.user?.username ?? null;
  const [confirmedBy, setConfirmedBy] = useState("");
  const [isSpecialOrder, setIsSpecialOrder] = useState(false);
  const [confirmText, setConfirmText] = useState("");
  const [prevOpen, setPrevOpen] = useState(open);
  const nameRef = useRef<HTMLInputElement>(null);
  const confirmInputRef = useRef<HTMLInputElement>(null);

  // Reset synchronously when reopening so a post-paint effect cannot wipe early input.
  if (open !== prevOpen) {
    setPrevOpen(open);
    if (open) {
      setConfirmText("");
      setIsSpecialOrder(false);
    }
  }

  // Guard initial focus instead of FloatingFocusManager's unguarded rAF focus, which can
  // steal focus back to the first/readonly input if the user or test interacts right on open.
  useEffect(() => {
    if (!open) return;
    const target = signedInUsername ? confirmInputRef.current : nameRef.current;
    if (!target) return;
    const dialog = target.closest('[role="dialog"]');
    if (dialog && dialog.contains(document.activeElement)) return;
    target.focus();
  }, [open, signedInUsername]);

  const effectiveName = signedInUsername ?? confirmedBy;
  const trimmedName = effectiveName.trim();
  const isWordValid = confirmText === "CONFIRM";
  const canSubmit = Boolean(trimmedName) && isWordValid && !busy;
  const showCaseHint =
    confirmText.length > 0 && !isWordValid && confirmText.trim().toUpperCase() === "CONFIRM";

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!canSubmit) return;
    onConfirm({ confirmedBy: trimmedName, isSpecialOrder });
  };

  return (
    <Modal show={open} onClose={onClose} size="lg" initialFocus={-1}>
      <ModalHeader>Double-Order Confirmation Required</ModalHeader>
      <form onSubmit={handleSubmit}>
        <ModalBody className="space-y-4">
          <div className="rounded-lg border border-amber-300 bg-amber-50/80 p-3 text-sm text-amber-950 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
            <p className="font-semibold">One or more items are already In Cart or On Order.</p>
            <p className="mt-1 text-xs text-amber-800 dark:text-amber-300">
              Confirming will merge into the shared cart and flag the order with your name.
            </p>
          </div>

          <div className="max-h-56 space-y-2 overflow-y-auto rounded-lg border border-gray-200 p-2.5 dark:border-neutral-800">
            {conflicts.map(({ item, pending }) => {
              const totalAfter = pending.inCartQty + pending.onOrderQty + item.orderedQty;
              return (
                <div
                  key={`${item.itemNo}-${item.sku}`}
                  className="rounded border border-gray-100 bg-gray-50/70 p-2 text-xs dark:border-neutral-800 dark:bg-neutral-900/60"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                        {item.sku}
                      </span>
                      {item.isNewItem && (
                        <span className="inline-flex items-center rounded-full bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300">
                          New item
                        </span>
                      )}
                    </div>
                    <span className="text-gray-500 dark:text-neutral-400">{item.supplierRaw}</span>
                  </div>
                  <div className="mt-0.5 truncate text-gray-700 dark:text-neutral-300">
                    {item.description}
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-2 text-[11px]">
                    {pending.inCartQty > 0 && (
                      <span className="rounded bg-indigo-100 px-1.5 py-0.5 font-semibold text-indigo-800 dark:bg-indigo-950/70 dark:text-indigo-300">
                        In Cart: {pending.inCartQty}
                      </span>
                    )}
                    {pending.onOrderQty > 0 && (
                      <span className="rounded bg-amber-100 px-1.5 py-0.5 font-semibold text-amber-900 dark:bg-amber-950/70 dark:text-amber-300">
                        On Order: {pending.onOrderQty} (
                        {pending.onOrderTickets
                          .map((t) => `${t.ticketNumber}: ${t.qty}`)
                          .join(", ")}
                        )
                      </span>
                    )}
                    <span className="rounded bg-blue-100 px-1.5 py-0.5 font-semibold text-blue-800 dark:bg-blue-950/70 dark:text-blue-300">
                      Adding: +{item.orderedQty}
                    </span>
                    <span className="rounded bg-gray-200 px-1.5 py-0.5 font-semibold text-gray-800 dark:bg-neutral-800 dark:text-neutral-200">
                      Combined: {totalAfter}
                      {item.isNewItem ? "" : ` (Rec: ${item.calculatedRecommendedQty})`}
                    </span>
                  </div>
                </div>
              );
            })}
          </div>

          <div>
            <Label
              htmlFor="double-order-name"
              className="mb-1 block text-sm text-gray-700 dark:text-neutral-300"
            >
              {signedInUsername ? (
                "Confirmed By (signed-in user)"
              ) : (
                <>
                  Your Name <span className="text-red-500">*</span>
                </>
              )}
            </Label>
            <TextInput
              id="double-order-name"
              ref={nameRef}
              value={effectiveName}
              onChange={(e) => {
                if (!signedInUsername) {
                  setConfirmedBy(e.target.value);
                }
              }}
              placeholder="Enter your full name"
              readOnly={Boolean(signedInUsername)}
              required
              disabled={busy}
            />
          </div>

          <div className="flex items-center gap-2">
            <Checkbox
              id="double-order-special"
              checked={isSpecialOrder}
              onChange={(e) => setIsSpecialOrder(e.target.checked)}
              disabled={busy}
            />
            <Label
              htmlFor="double-order-special"
              className="text-sm text-gray-800 dark:text-neutral-200"
            >
              All items are for a special order
            </Label>
          </div>

          <div>
            <Label
              htmlFor="double-order-confirm-input"
              className="mb-1.5 block text-sm text-gray-700 dark:text-neutral-300"
            >
              Type{" "}
              <code className="rounded bg-red-100 px-1.5 py-0.5 font-mono text-xs font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                CONFIRM
              </code>{" "}
              (case-sensitive) to proceed:
            </Label>
            <TextInput
              id="double-order-confirm-input"
              ref={confirmInputRef}
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="CONFIRM"
              autoComplete="off"
              spellCheck={false}
              disabled={busy}
            />
            {showCaseHint && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                Must match exact uppercase: CONFIRM (no extra spaces).
              </p>
            )}
          </div>
        </ModalBody>
        <ModalFooter className="justify-end">
          <Button color="light" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button color="warning" type="submit" disabled={!canSubmit}>
            {busy ? "Adding..." : "Confirm Double Order"}
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
