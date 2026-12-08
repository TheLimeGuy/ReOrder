import { FormEvent, useEffect, useMemo, useState } from "react";
import {
  Button,
  Checkbox,
  FileInput,
  Label,
  Modal,
  Radio,
  Select,
  TextInput,
} from "flowbite-react";
import { OrderTicket, QuoteReconciliationMode, TicketDocType } from "../types/orders";

interface UploadTicketDocModalProps {
  open: boolean;
  onClose: () => void;
  ticket: OrderTicket;
  initialDocType?: TicketDocType;
  initialIsRevision?: boolean;
  onUpload: (params: {
    file?: File;
    files?: File[];
    docType: TicketDocType;
    isRevision: boolean;
    label?: string;
    labels?: string[];
    notes?: string;
    uploadedBy?: string;
    poNumber?: string;
    reconciliation?: Array<{
      itemId: number;
      quotedQty?: number;
      receivedQty?: number;
      reason?: string;
    }>;
    reconciliationMode?: QuoteReconciliationMode;
  }) => Promise<void>;
}

interface QueuedDocFile {
  key: string;
  file: File;
  label: string;
}

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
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
  const [selectedFiles, setSelectedFiles] = useState<QueuedDocFile[]>([]);
  const [label, setLabel] = useState("");
  const [uploadedBy, setUploadedBy] = useState("");
  const [notes, setNotes] = useState("");
  const [poNumber, setPoNumber] = useState("");
  const [extractingPo, setExtractingPo] = useState(false);
  const [poHint, setPoHint] = useState<string | null>(null);
  const [quoteSplitMode, setQuoteSplitMode] = useState<"final" | "partial">("final");
  const [trackPartialQty, setTrackPartialQty] = useState(false);
  const [qtyMap, setQtyMap] = useState<Record<number, number>>({});
  const [reasonMap, setReasonMap] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const items = useMemo(() => ticket.items ?? [], [ticket.items]);
  const hasPendingPartialQuote = useMemo(
    () =>
      !isRevision &&
      items.some((it) => it.quotedQty !== null && it.quotedQty < it.currentQty),
    [isRevision, items]
  );

  useEffect(() => {
    if (!open) return;
    setDocType(initialDocType);
    setIsRevision(initialIsRevision);
    setSelectedFiles([]);
    setLabel("");
    setNotes("");
    setPoNumber(ticket.poNumber ?? "");
    setPoHint(null);
    setQuoteSplitMode("final");
    setTrackPartialQty(false);
    setError(null);
  }, [open, initialDocType, initialIsRevision, ticket.poNumber]);

  useEffect(() => {
    if (!open) return;
    const nextQty: Record<number, number> = {};
    for (const it of items) {
      if (docType === "quote" && !isRevision && quoteSplitMode === "partial") {
        nextQty[it.id] = 0;
      } else if (
        docType === "quote" &&
        !isRevision &&
        quoteSplitMode === "final" &&
        hasPendingPartialQuote
      ) {
        nextQty[it.id] = Math.max(0, it.currentQty - (it.quotedQty ?? 0));
      } else {
        nextQty[it.id] = it.currentQty;
      }
    }
    setQtyMap(nextQty);
    setReasonMap({});
  }, [open, docType, isRevision, quoteSplitMode, trackPartialQty, hasPendingPartialQuote, items]);

  const allowMultiple = (docType === "quote" || docType === "sales_order") && !isRevision;

  useEffect(() => {
    if (!allowMultiple && selectedFiles.length > 1) {
      setSelectedFiles((prev) => prev.slice(0, 1));
    }
  }, [allowMultiple, selectedFiles.length]);

  const handleFilesSelected = async (
    fileList: FileList | null,
    inputEl: HTMLInputElement | null
  ) => {
    if (!fileList || fileList.length === 0) return;
    const picked = Array.from(fileList);
    if (allowMultiple) {
      setSelectedFiles((prev) => {
        const seen = new Set(prev.map((p) => p.key));
        const next = [...prev];
        for (const f of picked) {
          const key = `${f.name}:${f.size}:${f.lastModified}`;
          if (!seen.has(key)) {
            seen.add(key);
            next.push({ key, file: f, label: "" });
          }
        }
        return next;
      });
      if (inputEl) inputEl.value = "";
      return;
    }

    const selected = picked[0];
    setSelectedFiles([
      {
        key: `${selected.name}:${selected.size}:${selected.lastModified}`,
        file: selected,
        label: "",
      },
    ]);
    if (docType !== "po") return;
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

  const isMultiDocType = docType === "quote" || docType === "sales_order";
  const existingNonRevCount = ticket.documents.filter(
    (d) => d.docType === docType && !d.isRevision
  ).length;
  const showAddVsRevision = isMultiDocType && existingNonRevCount > 0;

  const showQuoteReconcile = docType === "quote";
  const showGrvReconcile = docType === "grv";
  const isPartialQuote = showQuoteReconcile && !isRevision && quoteSplitMode === "partial";
  const isFinalizeQuote = showQuoteReconcile && !isRevision && quoteSplitMode === "final" && hasPendingPartialQuote;

  const shortfallCount = isPartialQuote
    ? 0
    : items.filter((it) => {
        const val = qtyMap[it.id] ?? it.currentQty;
        if (isFinalizeQuote) {
          return (it.quotedQty ?? 0) + val < it.currentQty;
        }
        return val < it.currentQty;
      }).length;

  const modalTitle = isRevision
    ? "Upload Revised Document"
    : showAddVsRevision
    ? docType === "quote"
      ? "Add Another Supplier Quote"
      : "Add Another Sales Order"
    : "Upload Stage Document";

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (selectedFiles.length === 0) {
      setError("Please select at least one document file to upload.");
      return;
    }
    if (docType === "po" && !poNumber.trim()) {
      setError("Please enter the PO Number from your inventory management software.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      let reconciliation:
        | Array<{
            itemId: number;
            quotedQty?: number;
            receivedQty?: number;
            reason?: string;
          }>
        | undefined;
      let reconciliationMode: QuoteReconciliationMode | undefined;

      if (showQuoteReconcile) {
        if (isPartialQuote) {
          if (trackPartialQty) {
            reconciliation = items.map((it) => ({
              itemId: it.id,
              quotedQty: qtyMap[it.id] ?? 0,
            }));
            reconciliationMode = "accumulate";
          }
        } else if (isFinalizeQuote) {
          reconciliation = items.map((it) => ({
            itemId: it.id,
            quotedQty: qtyMap[it.id] ?? Math.max(0, it.currentQty - (it.quotedQty ?? 0)),
            reason: reasonMap[it.id] || undefined,
          }));
          reconciliationMode = "finalize";
        } else {
          reconciliation = items.map((it) => ({
            itemId: it.id,
            quotedQty: qtyMap[it.id] ?? it.currentQty,
            reason: reasonMap[it.id] || undefined,
          }));
          reconciliationMode = "replace";
        }
      } else if (showGrvReconcile) {
        reconciliation = items.map((it) => ({
          itemId: it.id,
          receivedQty: qtyMap[it.id] ?? it.currentQty,
          reason: reasonMap[it.id] || undefined,
        }));
      }

      await onUpload({
        files: selectedFiles.map((s) => s.file),
        docType,
        isRevision,
        label: selectedFiles.length === 1 ? label : undefined,
        labels:
          selectedFiles.length > 1
            ? selectedFiles.map((s) => s.label.trim())
            : undefined,
        notes,
        uploadedBy,
        poNumber: docType === "po" ? poNumber.trim() : undefined,
        reconciliation,
        reconciliationMode,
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
        {modalTitle} — {ticket.ticketNumber}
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

          {showAddVsRevision ? (
            <div className="space-y-1.5 rounded-lg border border-gray-200 bg-gray-50/70 p-2.5 dark:border-neutral-800 dark:bg-neutral-900/60">
              <div className="text-xs font-semibold text-gray-800 dark:text-neutral-200">
                Upload Mode ({existingNonRevCount} existing {DOC_LABELS[docType]} on ticket)
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <label className="flex cursor-pointer items-start gap-2 rounded-md border border-gray-200 bg-white p-2 text-xs dark:border-neutral-800 dark:bg-neutral-950">
                  <Radio
                    name="doc-upload-mode"
                    checked={!isRevision}
                    onChange={() => setIsRevision(false)}
                    disabled={busy}
                    className="mt-0.5"
                  />
                  <span>
                    <span className="block font-semibold text-gray-900 dark:text-neutral-100">
                      Add additional document
                    </span>
                    <span className="text-[11px] text-gray-500 dark:text-neutral-400">
                      Split warehouse / branch (keeps current stage &amp; existing docs)
                    </span>
                  </span>
                </label>
                <label className="flex cursor-pointer items-start gap-2 rounded-md border border-gray-200 bg-white p-2 text-xs dark:border-neutral-800 dark:bg-neutral-950">
                  <Radio
                    name="doc-upload-mode"
                    checked={isRevision}
                    onChange={() => setIsRevision(true)}
                    disabled={busy}
                    className="mt-0.5"
                  />
                  <span>
                    <span className="block font-semibold text-gray-900 dark:text-neutral-100">
                      Replace / Revised document
                    </span>
                    <span className="text-[11px] text-gray-500 dark:text-neutral-400">
                      Saves new revision &amp; moves ticket back to this stage
                    </span>
                  </span>
                </label>
              </div>
            </div>
          ) : (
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
          )}

          <div>
            <Label htmlFor="doc-file-input" className="mb-1 block text-xs">
              {allowMultiple
                ? "Document Files — select one or more (PDF, CSV, XLSX, image)"
                : "Document File (PDF, CSV, XLSX, image)"}
            </Label>
            <FileInput
              id="doc-file-input"
              sizing="sm"
              multiple={allowMultiple}
              onChange={(e) => void handleFilesSelected(e.target.files, e.target)}
              disabled={busy}
            />
            {selectedFiles.length > 0 && allowMultiple && (
              <div className="mt-2 space-y-1.5 rounded-lg border border-gray-200 bg-gray-50/70 p-2 dark:border-neutral-800 dark:bg-neutral-900/60">
                <div className="text-[11px] font-semibold text-gray-600 dark:text-neutral-400">
                  Queued for upload ({selectedFiles.length} file{selectedFiles.length > 1 ? "s" : ""})
                </div>
                {selectedFiles.map((entry, idx) => (
                  <div
                    key={entry.key}
                    className="flex flex-wrap items-center gap-2 rounded-md border border-gray-200 bg-white px-2 py-1.5 text-xs dark:border-neutral-800 dark:bg-neutral-950"
                  >
                    <span className="min-w-0 flex-1 truncate font-medium text-gray-800 dark:text-neutral-200">
                      {entry.file.name}
                    </span>
                    <span className="shrink-0 text-[11px] text-gray-400">
                      {formatFileSize(entry.file.size)}
                    </span>
                    {selectedFiles.length > 1 && (
                      <input
                        type="text"
                        value={entry.label}
                        onChange={(e) => {
                          const val = e.target.value;
                          setSelectedFiles((prev) =>
                            prev.map((item, i) => (i === idx ? { ...item, label: val } : item))
                          );
                        }}
                        placeholder="Branch / Label (e.g. JHB)"
                        disabled={busy}
                        className="w-40 rounded border border-gray-300 bg-white px-2 py-0.5 text-xs dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
                      />
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedFiles((prev) => prev.filter((_, i) => i !== idx))
                      }
                      disabled={busy}
                      className="rounded px-1.5 py-0.5 text-xs font-semibold text-gray-500 hover:bg-gray-100 hover:text-red-600 dark:hover:bg-neutral-800 dark:hover:text-red-400"
                      title="Remove file"
                    >
                      ×
                    </button>
                  </div>
                ))}
              </div>
            )}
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

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {selectedFiles.length <= 1 && (
              <div>
                <Label htmlFor="doc-label" className="mb-1 block text-xs">
                  Branch / Warehouse Label (optional)
                </Label>
                <TextInput
                  id="doc-label"
                  sizing="sm"
                  value={label}
                  onChange={(e) => setLabel(e.target.value)}
                  placeholder="e.g. JHB, CPT, Warehouse 2"
                  disabled={busy}
                />
              </div>
            )}
            <div className={selectedFiles.length > 1 ? "sm:col-span-2" : ""}>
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
          </div>

          {(showQuoteReconcile || showGrvReconcile) && items.length > 0 && (
            <div className="space-y-2">
              {showQuoteReconcile && !isRevision && (
                <div className="space-y-2 rounded-lg border border-purple-200 bg-purple-50/50 p-2.5 dark:border-purple-900/60 dark:bg-purple-950/20">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-purple-950 dark:text-purple-200">
                      Quote Reconciliation Mode
                    </span>
                    <div className="flex flex-wrap items-center gap-3 text-xs">
                      <label className="flex cursor-pointer items-center gap-1.5">
                        <Radio
                          name="quote-split-mode"
                          checked={quoteSplitMode === "final"}
                          onChange={() => setQuoteSplitMode("final")}
                          disabled={busy}
                        />
                        <span>Final quote (reconcile shortfalls)</span>
                      </label>
                      <label className="flex cursor-pointer items-center gap-1.5">
                        <Radio
                          name="quote-split-mode"
                          checked={quoteSplitMode === "partial"}
                          onChange={() => setQuoteSplitMode("partial")}
                          disabled={busy}
                        />
                        <span>Partial / split quote (more quotes expected)</span>
                      </label>
                    </div>
                  </div>
                  {isPartialQuote && (
                    <div className="space-y-1.5 text-[11px] text-purple-900 dark:text-purple-300">
                      <p>
                        Attaches this branch&apos;s quote without lowering ordered quantities or creating premature shortfall tickets.
                      </p>
                      <label className="flex cursor-pointer items-center gap-2 font-medium">
                        <Checkbox
                          checked={trackPartialQty}
                          onChange={(e) => setTrackPartialQty(e.target.checked)}
                          disabled={busy}
                        />
                        <span>Record quantities covered by this branch&apos;s quote</span>
                      </label>
                    </div>
                  )}
                </div>
              )}

              {(!isPartialQuote || trackPartialQty) && (
                <>
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-gray-800 dark:text-neutral-200">
                      {isPartialQuote
                        ? "Quantities Covered by This Branch Quote"
                        : isFinalizeQuote
                        ? "Final Quote Quantities (combined with prior partial quotes)"
                        : showQuoteReconcile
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
                          {(isPartialQuote || isFinalizeQuote) && (
                            <th className="px-2.5 py-1.5 text-right">Prev Quoted</th>
                          )}
                          {isPartialQuote && (
                            <th className="px-2.5 py-1.5 text-right">Remaining</th>
                          )}
                          <th className="px-2.5 py-1.5 text-right">
                            {isPartialQuote || isFinalizeQuote
                              ? "This Quote"
                              : showQuoteReconcile
                              ? "Quoted"
                              : "Received"}
                          </th>
                          {isFinalizeQuote && (
                            <th className="px-2.5 py-1.5 text-right">Total</th>
                          )}
                          {!isPartialQuote && (
                            <th className="px-2.5 py-1.5">Reason (if lower)</th>
                          )}
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100 dark:divide-neutral-800">
                        {items.map((it) => {
                          const prevQuoted = it.quotedQty ?? 0;
                          const remaining = Math.max(0, it.currentQty - prevQuoted);
                          const maxVal =
                            isPartialQuote || isFinalizeQuote ? remaining : it.currentQty;
                          const val = qtyMap[it.id] ?? (isPartialQuote ? 0 : maxVal);
                          const combined =
                            isPartialQuote || isFinalizeQuote ? prevQuoted + val : val;
                          const isLower = !isPartialQuote && combined < it.currentQty;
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
                              {(isPartialQuote || isFinalizeQuote) && (
                                <td className="whitespace-nowrap px-2.5 py-1.5 text-right font-mono text-gray-500">
                                  {prevQuoted}
                                </td>
                              )}
                              {isPartialQuote && (
                                <td className="whitespace-nowrap px-2.5 py-1.5 text-right font-mono text-gray-500">
                                  {remaining}
                                </td>
                              )}
                              <td className="whitespace-nowrap px-2.5 py-1.5 text-right">
                                <input
                                  type="number"
                                  min={0}
                                  max={maxVal}
                                  value={val}
                                  onChange={(e) => {
                                    const parsed = parseInt(e.target.value, 10);
                                    const clamped = Number.isNaN(parsed)
                                      ? 0
                                      : Math.max(0, Math.min(maxVal, parsed));
                                    setQtyMap((prev) => ({ ...prev, [it.id]: clamped }));
                                  }}
                                  className="w-16 rounded border border-gray-300 bg-white px-1.5 py-0.5 text-right text-xs dark:border-neutral-700 dark:bg-neutral-950"
                                  disabled={busy}
                                />
                              </td>
                              {isFinalizeQuote && (
                                <td className="whitespace-nowrap px-2.5 py-1.5 text-right font-mono font-semibold">
                                  {combined}
                                </td>
                              )}
                              {!isPartialQuote && (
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
                              )}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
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
            disabled={busy || selectedFiles.length === 0 || (docType === "po" && !poNumber.trim())}
          >
            {busy
              ? "Uploading..."
              : selectedFiles.length > 1
              ? `Upload ${selectedFiles.length} Documents`
              : "Upload Document"}
          </Button>
        </Modal.Footer>
      </form>
    </Modal>
  );
}
