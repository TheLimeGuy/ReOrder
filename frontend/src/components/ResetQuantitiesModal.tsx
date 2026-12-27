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

interface ResetQuantitiesModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  itemOverrideCount: number;
  altOverrideCount: number;
  newItemOverrideCount?: number;
}

/**
 * Confirmation modal requiring an exact, case-sensitive `CLEAR` entry
 * before reverting all manually edited item and alternative quantities.
 */
export function ResetQuantitiesModal({
  open,
  onClose,
  onConfirm,
  itemOverrideCount,
  altOverrideCount,
  newItemOverrideCount = 0,
}: ResetQuantitiesModalProps) {
  const [confirmText, setConfirmText] = useState("");
  const [prevOpen, setPrevOpen] = useState(open);
  const inputRef = useRef<HTMLInputElement>(null);

  if (open !== prevOpen) {
    setPrevOpen(open);
    setConfirmText("");
  }

  const isConfirmed = confirmText === "CLEAR";
  const showCaseHint =
    confirmText.length > 0 && !isConfirmed && confirmText.trim().toUpperCase() === "CLEAR";

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!isConfirmed) return;
    onConfirm();
  };

  return (
    <Modal show={open} onClose={onClose} size="md" initialFocus={inputRef}>
      <ModalHeader>Reset Recommended Quantities</ModalHeader>
      <form onSubmit={handleSubmit}>
        <ModalBody className="space-y-4">
          <div className="rounded-lg border border-red-200 bg-red-50/70 p-3 text-sm text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200">
            <p className="font-semibold">
              This will revert all manually edited quantities back to system-calculated defaults.
            </p>
            <p className="mt-1 text-xs text-red-800 dark:text-red-300">
              {itemOverrideCount} item {itemOverrideCount === 1 ? "override" : "overrides"}
              {newItemOverrideCount > 0 ? (
                <>
                  , {altOverrideCount} alternative{" "}
                  {altOverrideCount === 1 ? "override" : "overrides"}, and {newItemOverrideCount}{" "}
                  new-item {newItemOverrideCount === 1 ? "override" : "overrides"}
                </>
              ) : (
                <>
                  {" "}
                  and {altOverrideCount} alternative{" "}
                  {altOverrideCount === 1 ? "override" : "overrides"}
                </>
              )}{" "}
              will be cleared from your saved browser storage.
            </p>
          </div>

          <div>
            <Label
              htmlFor="reset-confirm-input"
              className="mb-1.5 block text-sm text-gray-700 dark:text-neutral-300"
            >
              Type{" "}
              <code className="rounded bg-red-100 px-1.5 py-0.5 font-mono text-xs font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                CLEAR
              </code>{" "}
              (case-sensitive) to confirm:
            </Label>
            <TextInput
              id="reset-confirm-input"
              ref={inputRef}
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="CLEAR"
              autoComplete="off"
              spellCheck={false}
            />
            {showCaseHint && (
              <p className="mt-1 text-xs text-amber-700 dark:text-amber-400">
                Must match exact uppercase: CLEAR (no extra spaces).
              </p>
            )}
          </div>
        </ModalBody>
        <ModalFooter className="justify-end">
          <Button color="light" type="button" onClick={onClose}>
            Cancel
          </Button>
          <Button color="failure" type="submit" disabled={!isConfirmed}>
            Reset All Quantities
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
