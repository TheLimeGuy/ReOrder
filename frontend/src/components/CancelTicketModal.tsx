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

interface CancelTicketModalProps {
  open: boolean;
  onClose: () => void;
  onConfirm: (reason?: string) => void;
  ticketNumber: string;
  supplierDisplay: string;
  busy?: boolean;
}

export function CancelTicketModal({
  open,
  onClose,
  onConfirm,
  ticketNumber,
  supplierDisplay,
  busy = false,
}: CancelTicketModalProps) {
  const [reason, setReason] = useState("");
  const [prevOpen, setPrevOpen] = useState(open);
  const inputRef = useRef<HTMLInputElement>(null);

  if (open !== prevOpen) {
    setPrevOpen(open);
    if (open) {
      setReason("");
    }
  }

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    onConfirm(reason.trim() || undefined);
  };

  return (
    <Modal show={open} onClose={onClose} size="md" initialFocus={inputRef}>
      <ModalHeader>Cancel Order Ticket</ModalHeader>
      <form onSubmit={handleSubmit}>
        <ModalBody className="space-y-4">
          <div className="rounded-lg border border-amber-200 bg-amber-50/70 p-3 text-sm text-amber-950 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
            <p className="font-semibold">
              Cancel {ticketNumber} ({supplierDisplay})?
            </p>
            <p className="mt-1 text-xs">Items on this ticket will no longer count as on-order.</p>
          </div>
          <div>
            <Label
              htmlFor="cancel-ticket-reason"
              className="mb-1.5 block text-sm text-gray-700 dark:text-neutral-300"
            >
              Reason (optional)
            </Label>
            <TextInput
              id="cancel-ticket-reason"
              ref={inputRef}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="e.g. Replaced by new order or supplier cancelled"
              disabled={busy}
            />
          </div>
        </ModalBody>
        <ModalFooter className="justify-end">
          <Button color="light" type="button" onClick={onClose} disabled={busy}>
            Keep Ticket
          </Button>
          <Button color="failure" type="submit" disabled={busy}>
            {busy ? "Cancelling..." : "Confirm Cancel Ticket"}
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
