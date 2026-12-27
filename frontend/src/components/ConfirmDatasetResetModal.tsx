import { FormEvent, useRef, useState } from "react";
import {
  Button,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  TextInput,
} from "flowbite-react";

interface ConfirmDatasetResetModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  actionTitle: string;
  actionDetail: string;
  confirmButtonLabel: string;
  totalOverrideCount: number;
  busy?: boolean;
}

/**
 * Confirmation modal requiring exact uppercase `RESET` before uploading or
 * changing stock/supplier XML datasets, since doing so resets all connected
 * devices back to the top and clears all manual Recommended Qty overrides.
 */
export function ConfirmDatasetResetModal({
  open,
  onClose,
  onConfirm,
  actionTitle,
  actionDetail,
  confirmButtonLabel,
  totalOverrideCount,
  busy = false,
}: ConfirmDatasetResetModalProps) {
  const [confirmText, setConfirmText] = useState("");
  const [prevOpen, setPrevOpen] = useState(open);
  const inputRef = useRef<HTMLInputElement>(null);

  if (open !== prevOpen) {
    setPrevOpen(open);
    setConfirmText("");
  }

  const isConfirmed = confirmText === "RESET";
  const showCaseHint =
    confirmText.length > 0 && !isConfirmed && confirmText.trim().toUpperCase() === "RESET";

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!isConfirmed || busy) return;
    onConfirm();
  };

  return (
    <Modal show={open} onClose={onClose} size="md" initialFocus={inputRef}>
      <ModalHeader>{actionTitle}</ModalHeader>
      <form onSubmit={handleSubmit}>
        <ModalBody className="space-y-4">
          <div className="rounded-lg border border-red-200 bg-red-50/70 p-3 text-sm text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200">
            <p className="font-semibold">{actionDetail}</p>
            <ul className="mt-2 list-disc space-y-1 pl-4 text-xs text-red-800 dark:text-red-300">
              <li>
                All connected devices will be <strong>reset back to the top item</strong>.
              </li>
              <li>
                All manually edited Recommended Quantities will be{" "}
                <strong>reset to system defaults</strong>
                {totalOverrideCount > 0
                  ? ` (${totalOverrideCount} local ${
                      totalOverrideCount === 1 ? "override" : "overrides"
                    } will be cleared)`
                  : ""}
                .
              </li>
            </ul>
          </div>

          <div>
            <Label
              htmlFor="dataset-reset-confirm-input"
              className="mb-1.5 block text-sm text-gray-700 dark:text-neutral-300"
            >
              Type{" "}
              <code className="rounded bg-red-100 px-1.5 py-0.5 font-mono text-xs font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                RESET
              </code>{" "}
              (case-sensitive) to confirm:
            </Label>
            <TextInput
              id="dataset-reset-confirm-input"
              ref={inputRef}
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="RESET"
              autoComplete="off"
              spellCheck={false}
              disabled={busy}
            />
            {showCaseHint && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                Must match exact uppercase: RESET (no extra spaces).
              </p>
            )}
          </div>
        </ModalBody>
        <ModalFooter className="justify-end">
          <Button color="light" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button color="failure" type="submit" disabled={!isConfirmed || busy}>
            {busy ? "Applying..." : confirmButtonLabel}
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
