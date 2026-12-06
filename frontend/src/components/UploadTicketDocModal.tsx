import { FormEvent, useEffect, useState } from "react";
import {
  Button,
  Checkbox,
  FileInput,
  Label,
  Modal,
  Select,
  TextInput,
} from "flowbite-react";
import { OrderTicket, TicketDocType } from "../types/orders";

interface UploadTicketDocModalProps {
  open: boolean;
  onClose: () => void;
  ticket: OrderTicket;
  initialDocType?: TicketDocType;
  initialIsRevision?: boolean;
  onUpload: (params: {
    file: File;
    docType: TicketDocType;
    isRevision: boolean;
    notes?: string;
    uploadedBy?: string;
    poNumber?: string;
    reconciliation?: Array<{
      itemId: number;
      quotedQty?: number;
      receivedQty?: number;
      reason?: string;
    }>;
  }) => Promise<void>;
}

const DOC_LABELS: Record<TicketDocType, string> = {
  po: "PO Document",
  quote: "Supplier Quote",
  sales_order: "Sales Order",
  grv: "GRV (Goods Received Voucher)",
};

export function UploadTicketDocModal({
  open,
  onClose,
  ticket,
  initialDocType = "sales_order",
  initialIsRevision = false,
  onUpload,
}: UploadTicketDocModalProps) {
  const [docType, setDocType] = useState<TicketDocType>(initialDocType);
  const [isRevision, setIsRevision] = useState(initialIsRevision);
  const [file, setFile] = useState<File | null>(null);
  const [uploadedBy, setUploadedBy] = useState("");
  const [notes, setNotes] = useState("");
  const [poNumber, setPoNumber] = useState("");
  const [extractingPo, setExtractingPo] = useState(false);
  const [poHint, setPoHint] = useState<string | null>(null);
  const [qtyMap, setQtyMap] = useState<Record<number, number>>({});
  const [reasonMap, setReasonMap] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setDocType(initialDocType);
    setIsRevision(initialIsRevision);
    setFile(null);
    setNotes("");
    setPoNumber(ticket.poNumber ?? "");
    setPoHint(null);
    setError(null);
    const initialQty: Record<number, number> = {};
    for (const it of ticket.items ?? []) {
      initialQty[it.id] = it.currentQty;
    }
    setQtyMap(initialQty);
    setReasonMap({});
  }, [open, initialDocType, initialIsRevision, ticket.items, ticket.poNumber]);

  const handleFileChange = async (selected: File | null) => {
    setFile(selected);
    if (!selected || docType !== "po") return;
    setExtractingPo(true);
    setPoHint(null);
    try {
      const form = new FormData();
      form.append("file", selected);
      const res = await fetch("/api/orders/extract-po-number", {
        method: "POST",
        credentials: "same-origin",
        body: form,
      });
      if (res.ok) {
        const json: { poNumber: string | null } = await res.json();
        if (json.poNumber) {
          setPoNumber(json.poNumber);
          setPoHint("Auto-detected from PDF — please verify");
        } else {
          setPoHint("Could not auto-detect PO # from file — please enter manually");
        }
      }
    } catch {
      // Ignore extraction failure; user can enter manually
    } finally {
      setExtractingPo(false);
    }
  };

  const items = ticket.items ?? [];
  const showQuoteReconcile = docType === "quote";
  const showGrvReconcile = docType === "grv";

  const shortfallCount = items.filter(
    (it) => (qtyMap[it.id] ?? it.currentQty) < it.currentQty
  ).length;

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) {
      setError("Please select a document file to upload.");
      return;
    }
    if (docType === "po" && !poNumber.trim()) {
      setError("Please enter the PO Number from your inventory management software.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const reconciliation =
        showQuoteReconcile
          ? items.map((it) => ({
              itemId: it.id,
              quotedQty: qtyMap[it.id] ?? it.currentQty,
              reason: reasonMap[it.id] || undefined,
            }))
          : showGrvReconcile
          ? items.map((it) => ({
              itemId: it.id,
              receivedQty: qtyMap[it.id] ?? it.currentQty,
              reason: reasonMap[it.id] || undefined,
            }))
          : undefined;

      await onUpload({
        file,
        docType,
        isRevision,
        notes,
        uploadedBy,
        poNumber: docType === "po" ? poNumber.trim() : undefined,
        reconciliation,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal show={open} onClose={onClose} size="xl">
      <Modal.Header>
        {isRevision ? "Upload Revised Document" : "Upload Stage Document"} —{" "}
        {ticket.ticketNumber}
      </Modal.Header>
      <form onSubmit={handleSubmit}>
        <Modal.Body className="space-y-4">
          {error && (
            <div className="rounded-lg border border-red-200 bg-red-50 p-2.5 text-xs text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-300">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <Label htmlFor="doc-type-select" className="mb-1 block text-xs">
                Document Type
              </Label>
              <Select
                id="doc-type-select"
                sizing="sm"
                value={docType}
                onChange={(e) => setDocType(e.target.value as TicketDocType)}
                disabled={busy}
              >
                <option value="quote">{DOC_LABELS.quote}</option>
                <option value="sales_order">{DOC_LABELS.sales_order}</option>
                <option value="grv">{DOC_LABELS.grv}</option>
                <option value="po">{DOC_LABELS.po}</option>
              </Select>
            </div>
            <div>
              <Label htmlFor="doc-uploaded-by" className="mb-1 block text-xs">
                Uploaded By (optional)
              </Label>
              <TextInput
                id="doc-uploaded-by"
                sizing="sm"
                value={uploadedBy}
                onChange={(e) => setUploadedBy(e.target.value)}
                placeholder="Your name"
                disabled={busy}
              />
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Checkbox
              id="doc-is-revision"
              checked={isRevision}
              onChange={(e) => setIsRevision(e.target.checked)}
              disabled={busy}
            />
            <Label htmlFor="doc-is-revision" className="text-xs">
              Revised document (saves new version and moves ticket back to this document&apos;s stage)
            </Label>
          </div>

          <div>
            <Label htmlFor="doc-file-input" className="mb-1 block text-xs">
              Document File (PDF, CSV, XLSX, image)
            </Label>
            <FileInput
              id="doc-file-input"
              sizing="sm"
              onChange={(e) => void handleFileChange(e.target.files?.[0] ?? null)}
              disabled={busy}
            />
          </div>

          {docType === "po" && (
            <div>
              <Label htmlFor="doc-po-number" className="mb-1 block text-xs">
                PO Number <span className="text-red-500">*</span>
              </Label>
              <TextInput
                id="doc-po-number"
                sizing="sm"
                value={poNumber}
                onChange={(e) => setPoNumber(e.target.value)}
                placeholder={
                  extractingPo ? "Detecting PO # from PDF..." : "e.g. PO-12345"
                }
                required
                disabled={busy || extractingPo}
              />
              {poHint && (
                <p className="mt-1 text-[11px] text-blue-700 dark:text-blue-400">
                  {poHint}
                </p>
              )}
            </div>
          )}

          <div>
            <Label htmlFor="doc-notes" className="mb-1 block text-xs">
              Notes (optional)
            </Label>
            <TextInput
              id="doc-notes"
              sizing="sm"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Reference number, supplier ETA, or discrepancy note"
              disabled={busy}
            />
          </div>

          {(showQuoteReconcile || showGrvReconcile) && items.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-gray-800 dark:text-neutral-200">
                  {showQuoteReconcile
                    ? "Supplier Quote Quantities (can only lower quantities)"
                    : "GRV Received Quantities"}
                </span>
                {shortfallCount > 0 && (
                  <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-900 dark:bg-amber-950/70 dark:text-amber-300">
                    {shortfallCount} shortfall line(s) will create an Action Required ticket
                  </span>
                )}
              </div>
              <div className="max-h-60 overflow-y-auto rounded-lg border border-gray-200 dark:border-neutral-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-gray-50 text-[11px] uppercase text-gray-600 dark:bg-neutral-900 dark:text-neutral-400">
                    <tr>
                      <th className="px-2.5 py-1.5">SKU</th>
                      <th className="px-2.5 py-1.5">Description</th>
                      <th className="px-2.5 py-1.5 text-right">Ordered</th>
                      <th className="px-2.5 py-1.5 text-right">
                        {showQuoteReconcile ? "Quoted" : "Received"}
                      </th>
                      <th className="px-2.5 py-1.5">Reason (if lower)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
                    {items.map((it) => {
                      const val = qtyMap[it.id] ?? it.currentQty;
                      const isLower = val < it.currentQty;
                      return (
                        <tr
                          key={it.id}
                          className={
                            isLower
                              ? "bg-amber-50/60 dark:bg-amber-950/20"
                              : ""
                          }
                        >
                          <td className="whitespace-nowrap px-2.5 py-1.5 font-mono font-medium">
                            {it.sku}
                          </td>
                          <td className="max-w-[180px] truncate px-2.5 py-1.5">
                            {it.description}
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5 text-right font-mono">
                            {it.currentQty}
                          </td>
                          <td className="whitespace-nowrap px-2.5 py-1.5 text-right">
                            <input
                              type="number"
                              min={0}
                              max={it.currentQty}
                              value={val}
                              onChange={(e) => {
                                const parsed = parseInt(e.target.value, 10);
                                const clamped = Number.isNaN(parsed)
                                  ? 0
                                  : Math.max(0, Math.min(it.currentQty, parsed));
                                setQtyMap((prev) => ({ ...prev, [it.id]: clamped }));
                              }}
                              className="w-16 rounded border border-gray-300 bg-white px-1.5 py-0.5 text-right text-xs dark:border-neutral-700 dark:bg-neutral-950"
                              disabled={busy}
                            />
                          </td>
                          <td className="px-2.5 py-1.5">
                            <input
                              type="text"
                              value={reasonMap[it.id] ?? ""}
                              onChange={(e) =>
                                setReasonMap((prev) => ({
                                  ...prev,
                                  [it.id]: e.target.value,
                                }))
                              }
                              placeholder={isLower ? "Short-shipped / OOS" : "—"}
                              disabled={!isLower || busy}
                              className="w-full rounded border border-gray-200 bg-white px-1.5 py-0.5 text-xs disabled:opacity-40 dark:border-neutral-800 dark:bg-neutral-950"
                            />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </Modal.Body>
        <Modal.Footer className="justify-end">
          <Button color="light" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button
            color="blue"
            type="submit"
            disabled={busy || !file || (docType === "po" && !poNumber.trim())}
          >
            {busy ? "Uploading..." : "Upload Document"}
          </Button>
        </Modal.Footer>
      </form>
    </Modal>
  );
}
