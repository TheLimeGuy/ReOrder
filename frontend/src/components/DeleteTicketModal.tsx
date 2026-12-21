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

interface DeleteTicketModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  ticketNumber: string;
  supplierDisplay: string;
  busy?: boolean;
}

export function DeleteTicketModal({
  open,
  onClose,
  onConfirm,
  ticketNumber,
  supplierDisplay,
  busy = false,
}: DeleteTicketModalProps) {
  const [confirmText, setConfirmText] = useState("");
  const [prevOpen, setPrevOpen] = useState(open);
  const inputRef = useRef<HTMLInputElement>(null);

  if (open !== prevOpen) {
    setPrevOpen(open);
    setConfirmText("");
  }

  const isConfirmed = confirmText === "DELETE";

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!isConfirmed || busy) return;
    onConfirm();
  };

  return (
    <Modal show={open} onClose={onClose} size="md" initialFocus={inputRef}>
      <ModalHeader>Delete Cancelled Ticket</ModalHeader>
      <form onSubmit={handleSubmit}>
        <ModalBody className="space-y-4">
          <div className="rounded-lg border border-red-200 bg-red-50/70 p-3 text-sm text-red-900 dark:border-red-900/60 dark:bg-red-950/30 dark:text-red-200">
            <p className="font-semibold">
              Permanently delete {ticketNumber} ({supplierDisplay}) and all uploaded documents?
            </p>
            <p className="mt-1 text-xs">This action cannot be undone.</p>
          </div>
          <div>
            <Label
              htmlFor="delete-ticket-confirm-input"
              className="mb-1.5 block text-sm text-gray-700 dark:text-neutral-300"
            >
              Type{" "}
              <code className="rounded bg-red-100 px-1.5 py-0.5 font-mono text-xs font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                DELETE
              </code>{" "}
              (case-sensitive) to confirm:
            </Label>
            <TextInput
              id="delete-ticket-confirm-input"
              ref={inputRef}
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder="DELETE"
              autoComplete="off"
              spellCheck={false}
              disabled={busy}
            />
          </div>
        </ModalBody>
        <ModalFooter className="justify-end">
          <Button color="light" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button color="failure" type="submit" disabled={!isConfirmed || busy}>
            {busy ? "Deleting..." : "Permanently Delete"}
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
