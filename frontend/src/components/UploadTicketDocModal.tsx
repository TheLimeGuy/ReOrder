import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import {
  Badge,
  Button,
  Checkbox,
  FileInput,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Radio,
  Select,
  Spinner,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
  TextInput,
} from "flowbite-react";
import { useOptionalAuth } from "../hooks/useAuth";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import {
  OrderTicket,
  ParsedUnmatchedLine,
  ParsePreviewResponse,
  QuoteReconciliationMode,
  TicketDocType,
  UnexpectedLineInput,
} from "../types/orders";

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
      salesOrderQty?: number;
      receivedQty?: number;
      unitPrice?: number;
      lineTotal?: number;
      sourceFilename?: string;
      reason?: string;
    }>;
    reconciliationMode?: QuoteReconciliationMode;
    unexpectedLines?: UnexpectedLineInput[];
  }) => Promise<void>;
}

interface QueuedDocFile {
  key: string;
  file: File;
  label: string;
}

interface EditableExtraLine {
  uid: string;
  include: boolean;
  rawSku: string;
  description: string;
  qty: number;
  unitPrice: string;
  sourceFilename: string;
  parseConfidence: number | null;
  isFreight: boolean;
  suggestedItemId: number | null;
  suggestedSku: string | null;
  matchScore: number | null;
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

const PRICE_TOLERANCE = 0.01;

function computeHasPendingPartialDoc(
  items: NonNullable<OrderTicket["items"]>,
  docType: TicketDocType,
  isRevision: boolean,
  isCompareDoc: boolean
): boolean {
  if (isRevision || !isCompareDoc) return false;
  return items.some((it) => {
    const prior = docType === "quote" ? it.quotedQty : (it.salesOrderQty ?? null);
    return prior !== null && prior !== undefined && prior < it.currentQty;
  });
}

function buildDefaultReconcileMaps(
  items: NonNullable<OrderTicket["items"]>,
  docType: TicketDocType,
  isRevision: boolean,
  splitMode: "final" | "partial",
  isCompareDoc: boolean,
  hasPendingPartialDoc: boolean
): { qtyMap: Record<number, number>; priceMap: Record<number, string> } {
  const qtyMap: Record<number, number> = {};
  const priceMap: Record<number, string> = {};
  for (const it of items) {
    const prior = docType === "quote" ? (it.quotedQty ?? 0) : (it.salesOrderQty ?? 0);
    if (isCompareDoc && !isRevision && splitMode === "partial") {
      qtyMap[it.id] = 0;
    } else if (isCompareDoc && !isRevision && splitMode === "final" && hasPendingPartialDoc) {
      qtyMap[it.id] = Math.max(0, it.currentQty - prior);
    } else {
      qtyMap[it.id] = it.currentQty;
    }
    priceMap[it.id] = "";
  }
  return { qtyMap, priceMap };
}

export function UploadTicketDocModal({
  open,
  onClose,
  ticket,
  initialDocType = "sales_order",
  initialIsRevision = false,
  onUpload,
}: UploadTicketDocModalProps) {
  const auth = useOptionalAuth();
  const signedInUsername = auth?.user?.username ?? null;
  const [docType, setDocType] = useState<TicketDocType>(initialDocType);
  const [isRevision, setIsRevision] = useState(initialIsRevision);
  const [selectedFiles, setSelectedFiles] = useState<QueuedDocFile[]>([]);
  const [label, setLabel] = useState("");
  const [uploadedBy, setUploadedBy] = useState("");
  const [notes, setNotes] = useState("");
  const [poNumber, setPoNumber] = useState(ticket.poNumber ?? "");
  const [extractingPo, setExtractingPo] = useState(false);
  const [poHint, setPoHint] = useState<string | null>(null);
  const [splitMode, setSplitMode] = useState<"final" | "partial">("final");
  const [trackPartialQty, setTrackPartialQty] = useState(true);
  const items = useMemo(() => ticket.items ?? [], [ticket.items]);
  const [qtyMap, setQtyMap] = useState<Record<number, number>>(() => {
    const nextIsCompare = initialDocType === "quote" || initialDocType === "sales_order";
    const nextHasPending = computeHasPendingPartialDoc(
      items,
      initialDocType,
      initialIsRevision,
      nextIsCompare
    );
    return buildDefaultReconcileMaps(
      items,
      initialDocType,
      initialIsRevision,
      "final",
      nextIsCompare,
      nextHasPending
    ).qtyMap;
  });
  const [priceMap, setPriceMap] = useState<Record<number, string>>(() => {
    const nextIsCompare = initialDocType === "quote" || initialDocType === "sales_order";
    const nextHasPending = computeHasPendingPartialDoc(
      items,
      initialDocType,
      initialIsRevision,
      nextIsCompare
    );
    return buildDefaultReconcileMaps(
      items,
      initialDocType,
      initialIsRevision,
      "final",
      nextIsCompare,
      nextHasPending
    ).priceMap;
  });
  const [sourceMap, setSourceMap] = useState<Record<number, string>>({});
  const [reasonMap, setReasonMap] = useState<Record<number, string>>({});
  const [extraLines, setExtraLines] = useState<EditableExtraLine[]>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewData, setPreviewData] = useState<ParsePreviewResponse | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [qtyDraftMap, setQtyDraftMap] = useState<Record<number, string>>({});
  const [extraQtyDraftMap, setExtraQtyDraftMap] = useState<Record<string, string>>({});
  const extractAbortRef = useRef<AbortController | null>(null);

  const isCompareDoc = docType === "quote" || docType === "sales_order";
  const showGrvReconcile = docType === "grv";

  const hasPendingPartialDoc = useMemo(
    () => computeHasPendingPartialDoc(items, docType, isRevision, isCompareDoc),
    [isRevision, isCompareDoc, docType, items]
  );

  const effectiveMode: QuoteReconciliationMode = useMemo(() => {
    if (!isCompareDoc || isRevision) return "replace";
    if (splitMode === "partial") return "accumulate";
    return hasPendingPartialDoc ? "finalize" : "replace";
  }, [isCompareDoc, isRevision, splitMode, hasPendingPartialDoc]);

  const openResetKey = open
    ? `${initialDocType}\0${String(initialIsRevision)}\0${ticket.poNumber ?? ""}`
    : null;
  const [prevOpenResetKey, setPrevOpenResetKey] = useState(openResetKey);
  const [prevReconcileKey, setPrevReconcileKey] = useState({
    open,
    docType,
    isRevision,
    splitMode,
    items,
  });

  const allowMultiple = isCompareDoc && !isRevision;
  const previewActive = open && isCompareDoc && selectedFiles.length > 0;
  const previewKey = previewActive
    ? `${ticket.id}\0${docType}\0${String(isRevision)}\0${effectiveMode}\0${selectedFiles
        .map((s) => s.key)
        .join("\x1f")}`
    : null;
  const [prevPreviewKey, setPrevPreviewKey] = useState<string | null>(previewKey);

  if (openResetKey !== prevOpenResetKey) {
    setPrevOpenResetKey(openResetKey);
    if (open) {
      const nextIsCompare = initialDocType === "quote" || initialDocType === "sales_order";
      const nextHasPending = computeHasPendingPartialDoc(
        items,
        initialDocType,
        initialIsRevision,
        nextIsCompare
      );
      const maps = buildDefaultReconcileMaps(
        items,
        initialDocType,
        initialIsRevision,
        "final",
        nextIsCompare,
        nextHasPending
      );
      setDocType(initialDocType);
      setIsRevision(initialIsRevision);
      setSelectedFiles([]);
      setLabel("");
      setNotes("");
      setPoNumber(ticket.poNumber ?? "");
      setPoHint(null);
      setSplitMode("final");
      setTrackPartialQty(true);
      setPreviewData(null);
      setPreviewError(null);
      setPreviewLoading(false);
      setPrevPreviewKey(null);
      setExtraLines([]);
      setError(null);
      setQtyMap(maps.qtyMap);
      setQtyDraftMap({});
      setExtraQtyDraftMap({});
      setPriceMap(maps.priceMap);
      setSourceMap({});
      setReasonMap({});
      setPrevReconcileKey({
        open: true,
        docType: initialDocType,
        isRevision: initialIsRevision,
        splitMode: "final",
        items,
      });
    }
  } else {
    if (
      open &&
      (prevReconcileKey.open !== open ||
        prevReconcileKey.docType !== docType ||
        prevReconcileKey.isRevision !== isRevision ||
        prevReconcileKey.splitMode !== splitMode ||
        prevReconcileKey.items !== items)
    ) {
      setPrevReconcileKey({ open, docType, isRevision, splitMode, items });
      const maps = buildDefaultReconcileMaps(
        items,
        docType,
        isRevision,
        splitMode,
        isCompareDoc,
        hasPendingPartialDoc
      );
      setQtyMap(maps.qtyMap);
      setQtyDraftMap({});
      setExtraQtyDraftMap({});
      setPriceMap(maps.priceMap);
      setSourceMap({});
      setReasonMap({});
      setExtraLines([]);
    }

    if (!allowMultiple && selectedFiles.length > 1) {
      setSelectedFiles((prev) => prev.slice(0, 1));
    }

    if (previewKey !== prevPreviewKey) {
      setPrevPreviewKey(previewKey);
      if (previewKey === null) {
        setPreviewData(null);
        setPreviewError(null);
        setPreviewLoading(false);
      } else {
        setPreviewLoading(true);
        setPreviewError(null);
      }
    }
  }

  useEffect(() => {
    if (!open) {
      extractAbortRef.current?.abort();
      extractAbortRef.current = null;
    }
    return () => {
      extractAbortRef.current?.abort();
      extractAbortRef.current = null;
    };
  }, [open]);

  // Auto-run parse-preview when Quote or Sales Order file(s) are selected
  useEffect(() => {
    if (!open || !isCompareDoc || selectedFiles.length === 0) {
      return;
    }

    const controller = new AbortController();
    const runPreview = async () => {
      try {
        const form = new FormData();
        if (selectedFiles.length === 1) {
          form.append("file", selectedFiles[0].file);
        } else {
          for (const s of selectedFiles) {
            form.append("files", s.file);
          }
        }
        form.append("doc_type", docType);
        form.append("is_revision", String(isRevision));
        form.append("reconciliation_mode", effectiveMode);

        const res = await apiFetch(`/api/orders/${ticket.id}/documents/parse-preview`, {
          method: "POST",
          body: form,
          signal: controller.signal,
        });
        if (!res.ok) {
          throw await extractApiError(res, `Preview failed (${res.status})`);
        }
        const data: ParsePreviewResponse = await res.json();
        if (controller.signal.aborted) return;
        setPreviewData(data);

        const anyParsed = data.files.some((f) => f.parseStatus === "parsed");
        if (anyParsed) {
          setQtyMap((prev) => {
            const next = { ...prev };
            for (const m of data.matchedItems) {
              if (m.parsedQty !== null) {
                next[m.itemId] = m.parsedQty;
              }
            }
            return next;
          });
          setQtyDraftMap({});
          setPriceMap((prev) => {
            const next = { ...prev };
            for (const m of data.matchedItems) {
              if (m.parsedUnitPrice !== null) {
                next[m.itemId] = m.parsedUnitPrice.toFixed(2);
              }
            }
            return next;
          });
          const nextSources: Record<number, string> = {};
          for (const m of data.matchedItems) {
            if (m.sourceFilenames.length > 0) {
              nextSources[m.itemId] = m.sourceFilenames[0];
            }
          }
          setSourceMap(nextSources);
        }

        setExtraLines(
          data.unmatchedLines.map((u: ParsedUnmatchedLine, idx: number) => ({
            uid: `${u.sourceFilename}:${u.rawSku}:${idx}`,
            include: !u.isFreight,
            rawSku: u.rawSku,
            description: u.description,
            qty: u.qty,
            unitPrice: u.unitPrice !== null ? u.unitPrice.toFixed(2) : "",
            sourceFilename: u.sourceFilename,
            parseConfidence: u.parseConfidence,
            isFreight: Boolean(u.isFreight),
            suggestedItemId: u.suggestedItemId ?? null,
            suggestedSku: u.suggestedSku ?? null,
            matchScore: u.matchScore ?? null,
          }))
        );
      } catch (err) {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        setPreviewError(err instanceof Error ? err.message : "Failed to parse document preview");
      } finally {
        if (!controller.signal.aborted) {
          setPreviewLoading(false);
        }
      }
    };

    void runPreview();
    return () => {
      controller.abort();
    };
  }, [open, isCompareDoc, selectedFiles, docType, isRevision, effectiveMode, ticket.id]);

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
    extractAbortRef.current?.abort();
    const extractController = new AbortController();
    extractAbortRef.current = extractController;
    setExtractingPo(true);
    setPoHint(null);
    try {
      const form = new FormData();
      form.append("file", selected);
      const res = await apiFetch("/api/orders/extract-po-number", {
        method: "POST",
        body: form,
        signal: extractController.signal,
      });
      if (extractController.signal.aborted) return;
      if (res.ok) {
        const json: { poNumber: string | null } = await res.json();
        if (extractController.signal.aborted) return;
        if (json.poNumber) {
          setPoNumber(json.poNumber);
          setPoHint("Auto-detected from PDF — please verify");
        } else {
          setPoHint("Could not auto-detect PO # from file — please enter manually");
        }
      }
    } catch {
      // Ignore extraction failure or abort; user can enter manually
    } finally {
      if (!extractController.signal.aborted) {
        setExtractingPo(false);
      }
    }
  };

  const existingNonRevCount = ticket.documents.filter(
    (d) => d.docType === docType && !d.isRevision
  ).length;
  const showAddVsRevision = isCompareDoc && existingNonRevCount > 0;
  const isPartialDoc = isCompareDoc && !isRevision && splitMode === "partial";
  const isFinalizeDoc =
    isCompareDoc && !isRevision && splitMode === "final" && hasPendingPartialDoc;

  const liveStats = useMemo(() => {
    let shortfalls = 0;
    let shortfallUnits = 0;
    let overages = 0;
    let overageUnits = 0;
    let priceChanges = 0;
    for (const it of items) {
      const prior =
        isCompareDoc && !isRevision && (isPartialDoc || isFinalizeDoc)
          ? ((docType === "quote" ? it.quotedQty : it.salesOrderQty) ?? 0)
          : 0;
      const val = qtyMap[it.id] ?? (isPartialDoc ? 0 : it.currentQty);
      const combined = isPartialDoc || isFinalizeDoc ? prior + val : val;
      if (!isPartialDoc && combined < it.currentQty) {
        shortfalls += 1;
        shortfallUnits += it.currentQty - combined;
      }
      if (combined > it.originalOrderedQty) {
        overages += 1;
        overageUnits += combined - it.originalOrderedQty;
      }
      const pRaw = priceMap[it.id];
      if (pRaw !== undefined && pRaw.trim() !== "") {
        const parsedP = Number(pRaw);
        if (!Number.isNaN(parsedP) && Math.abs(parsedP - it.unitPrice) > PRICE_TOLERANCE) {
          priceChanges += 1;
        }
      }
    }
    const includedExtras = extraLines.filter((e) => e.include);
    const extraCount = includedExtras.length;
    const extraUnits = includedExtras.reduce((acc, e) => acc + Math.max(0, e.qty), 0);
    return {
      shortfalls,
      shortfallUnits,
      overages,
      overageUnits,
      priceChanges,
      extraCount,
      extraUnits,
    };
  }, [
    items,
    isCompareDoc,
    isRevision,
    isPartialDoc,
    isFinalizeDoc,
    docType,
    qtyMap,
    priceMap,
    extraLines,
  ]);

  const modalTitle = isRevision
    ? "Upload Revised Document"
    : showAddVsRevision
      ? docType === "quote"
        ? "Add Another Supplier Quote"
        : "Add Another Sales Order"
      : "Upload Stage Document";

  const handleMapExtraToItem = (extraUid: string, targetItemId: number) => {
    const line = extraLines.find((e) => e.uid === extraUid);
    if (!line) return;
    setQtyMap((prev) => ({
      ...prev,
      [targetItemId]: (prev[targetItemId] ?? 0) + Math.max(0, line.qty),
    }));
    if (line.unitPrice.trim() !== "") {
      setPriceMap((prev) => ({ ...prev, [targetItemId]: line.unitPrice }));
    }
    if (line.sourceFilename) {
      setSourceMap((prev) => ({ ...prev, [targetItemId]: line.sourceFilename }));
    }
    setExtraLines((prev) => prev.filter((e) => e.uid !== extraUid));
  };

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
      const resolveItemQty = (itemId: number, fallback: number, maxQty?: number): number => {
        const draftRaw = qtyDraftMap[itemId];
        let val: number;
        if (draftRaw !== undefined) {
          const parsed = Number(draftRaw);
          val = draftRaw.trim() !== "" && Number.isFinite(parsed) ? Math.round(parsed) : 0;
        } else {
          val = Math.round(qtyMap[itemId] ?? fallback);
        }
        const nonNeg = Math.max(0, val);
        return maxQty !== undefined ? Math.min(maxQty, nonNeg) : nonNeg;
      };

      const resolveExtraQty = (ex: EditableExtraLine): number => {
        const draftRaw = extraQtyDraftMap[ex.uid];
        if (draftRaw !== undefined) {
          const parsed = Number(draftRaw);
          return draftRaw.trim() !== "" && Number.isFinite(parsed)
            ? Math.max(0, Math.round(parsed))
            : 0;
        }
        return Math.max(0, Math.round(ex.qty));
      };

      let reconciliation:
        | Array<{
            itemId: number;
            quotedQty?: number;
            salesOrderQty?: number;
            receivedQty?: number;
            unitPrice?: number;
            sourceFilename?: string;
            reason?: string;
          }>
        | undefined;
      let reconciliationMode: QuoteReconciliationMode | undefined;
      let unexpectedLinesPayload: UnexpectedLineInput[] | undefined;

      if (isCompareDoc) {
        const shouldSendReconcile = !isPartialDoc || trackPartialQty;
        if (shouldSendReconcile) {
          for (const it of items) {
            const pStr = priceMap[it.id];
            if (pStr !== undefined && pStr.trim() !== "") {
              const pNum = Number(pStr);
              if (!Number.isFinite(pNum) || pNum < 0) {
                setError(`Invalid price for ${it.sku}: must be a non-negative number.`);
                setBusy(false);
                return;
              }
            }
          }
          reconciliation = items.map((it) => {
            const qtyVal = resolveItemQty(it.id, isPartialDoc ? 0 : it.currentQty);
            const pStr = priceMap[it.id];
            const pNum = pStr !== undefined && pStr.trim() !== "" ? Number(pStr) : NaN;
            const parsedPrice = Number.isFinite(pNum) && pNum >= 0 ? pNum : undefined;
            return {
              itemId: it.id,
              ...(docType === "quote" ? { quotedQty: qtyVal } : { salesOrderQty: qtyVal }),
              ...(parsedPrice !== undefined ? { unitPrice: parsedPrice } : {}),
              ...(sourceMap[it.id] ? { sourceFilename: sourceMap[it.id] } : {}),
              ...(reasonMap[it.id] ? { reason: reasonMap[it.id] } : {}),
            };
          });
          reconciliationMode = effectiveMode;
        }
        const includedRaw = extraLines.filter(
          (ex) => ex.include && (ex.rawSku.trim() || ex.description.trim())
        );
        for (const ex of includedRaw) {
          if (ex.unitPrice.trim() !== "") {
            const pNum = Number(ex.unitPrice);
            if (!Number.isFinite(pNum) || pNum < 0) {
              setError(
                `Invalid price for extra line ${ex.rawSku || ex.description}: must be a non-negative number.`
              );
              setBusy(false);
              return;
            }
          }
        }
        const includedExtras = includedRaw.map((ex) => {
          const pNum = ex.unitPrice.trim() !== "" ? Number(ex.unitPrice) : NaN;
          return {
            rawSku: ex.rawSku.trim() || "EXTRA",
            description: ex.description.trim(),
            qty: resolveExtraQty(ex),
            unitPrice: Number.isFinite(pNum) && pNum >= 0 ? pNum : null,
            sourceFilename: ex.sourceFilename || selectedFiles[0]?.file.name,
            parseConfidence: ex.parseConfidence,
          };
        });
        if (includedExtras.length > 0) {
          unexpectedLinesPayload = includedExtras;
        }
      } else if (showGrvReconcile) {
        reconciliation = items.map((it) => ({
          itemId: it.id,
          receivedQty: resolveItemQty(it.id, it.currentQty, it.currentQty),
          reason: reasonMap[it.id] || undefined,
        }));
      }

      await onUpload({
        files: selectedFiles.map((s) => s.file),
        docType,
        isRevision,
        label: selectedFiles.length === 1 ? label : undefined,
        labels: selectedFiles.length > 1 ? selectedFiles.map((s) => s.label.trim()) : undefined,
        notes,
        uploadedBy: signedInUsername ?? uploadedBy,
        poNumber: docType === "po" ? poNumber.trim() : undefined,
        reconciliation,
        reconciliationMode,
        unexpectedLines: unexpectedLinesPayload,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal show={open} onClose={onClose} size={isCompareDoc ? "4xl" : "xl"}>
      <ModalHeader>
        {modalTitle} — {ticket.ticketNumber}
      </ModalHeader>
      <form onSubmit={handleSubmit}>
        <ModalBody className="max-h-[75vh] space-y-4 overflow-y-auto">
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
                {signedInUsername ? "Uploaded By (signed-in user)" : "Uploaded By (optional)"}
              </Label>
              <TextInput
                id="doc-uploaded-by"
                sizing="sm"
                value={signedInUsername ?? uploadedBy}
                onChange={(e) => {
                  if (!signedInUsername) {
                    setUploadedBy(e.target.value);
                  }
                }}
                placeholder="Your name"
                readOnly={Boolean(signedInUsername)}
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
                <Label className="flex cursor-pointer items-start gap-2 rounded-md border border-gray-200 bg-white p-2 text-xs font-normal dark:border-neutral-800 dark:bg-neutral-950">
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
                      Split warehouse / branch (aggregates with existing docs)
                    </span>
                  </span>
                </Label>
                <Label className="flex cursor-pointer items-start gap-2 rounded-md border border-gray-200 bg-white p-2 text-xs font-normal dark:border-neutral-800 dark:bg-neutral-950">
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
                      Saves new revision &amp; resets baseline for this stage
                    </span>
                  </span>
                </Label>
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
                Revised document (saves new version and moves ticket back to this document&apos;s
                stage)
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
                  Queued for upload ({selectedFiles.length} file
                  {selectedFiles.length > 1 ? "s" : ""})
                </div>
                {selectedFiles.map((entry, idx) => (
                  <div
                    key={entry.key}
                    className="flex flex-wrap items-center gap-2 rounded-md border border-gray-200 bg-white px-2 py-1.5 text-xs dark:border-neutral-800 dark:bg-neutral-950"
                  >
                    <span className="min-w-0 flex-1 truncate font-medium text-gray-800 dark:text-neutral-200">
                      {entry.file.name}
                    </span>
                    <span className="shrink-0 text-[11px] text-gray-600 dark:text-neutral-400">
                      {formatFileSize(entry.file.size)}
                    </span>
                    {selectedFiles.length > 1 && (
                      <TextInput
                        sizing="sm"
                        type="text"
                        aria-label={`Branch label for ${entry.file.name}`}
                        value={entry.label}
                        onChange={(e) => {
                          const val = e.target.value;
                          setSelectedFiles((prev) =>
                            prev.map((item, i) => (i === idx ? { ...item, label: val } : item))
                          );
                        }}
                        placeholder="Branch / Label (e.g. JHB)"
                        disabled={busy}
                        className="w-40"
                      />
                    )}
                    <Button
                      type="button"
                      size="xs"
                      color="light"
                      aria-label={`Remove ${entry.file.name}`}
                      onClick={() => setSelectedFiles((prev) => prev.filter((_, i) => i !== idx))}
                      disabled={busy}
                      className="border-0 bg-transparent text-gray-500 hover:text-red-600 dark:bg-transparent dark:hover:text-red-400 [&>span]:px-1.5 [&>span]:py-0.5 [&>span]:font-semibold"
                      title="Remove file"
                    >
                      ×
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {isCompareDoc && selectedFiles.length > 0 && (
            <div className="rounded-lg border border-gray-200 bg-gray-50/80 p-2.5 text-xs dark:border-neutral-800 dark:bg-neutral-900/60">
              {previewLoading ? (
                <div className="flex items-center gap-2 text-gray-600 dark:text-neutral-300">
                  <Spinner size="xs" />
                  <span>Parsing document line items &amp; comparing against PO...</span>
                </div>
              ) : previewError ? (
                <div className="text-amber-700 dark:text-amber-300">
                  {previewError} — you can still verify or enter quantities &amp; prices manually
                  below.
                </div>
              ) : previewData ? (
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-gray-700 dark:text-neutral-200">
                      Line Extraction:
                    </span>
                    {previewData.files.map((f) => (
                      <Badge
                        key={f.filename}
                        color={f.parseStatus === "parsed" ? "success" : "warning"}
                        size="xs"
                      >
                        {f.filename}:{" "}
                        {f.parseStatus === "parsed"
                          ? `${f.detectedLayout} · ${f.lineCount} line(s)`
                          : "manual entry"}
                      </Badge>
                    ))}
                  </div>
                  {previewData.files.some((f) => f.warnings.length > 0) && (
                    <div className="text-[11px] text-amber-800 dark:text-amber-300">
                      {previewData.files.flatMap((f) => f.warnings).join(" ")}
                    </div>
                  )}
                </div>
              ) : null}
            </div>
          )}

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
                placeholder={extractingPo ? "Detecting PO # from PDF..." : "e.g. PO-12345"}
                required
                disabled={busy || extractingPo}
              />
              {poHint && (
                <p className="mt-1 text-[11px] text-blue-700 dark:text-blue-400">{poHint}</p>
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

          {(isCompareDoc || showGrvReconcile) && items.length > 0 && (
            <div className="space-y-2.5">
              {isCompareDoc && !isRevision && (
                <div className="space-y-2 rounded-lg border border-purple-200 bg-purple-50/50 p-2.5 dark:border-purple-900/60 dark:bg-purple-950/20">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-purple-950 dark:text-purple-200">
                      {docType === "quote"
                        ? "Quote Comparison Mode"
                        : "Sales Order Comparison Mode"}
                    </span>
                    <div className="flex flex-wrap items-center gap-3 text-xs">
                      <Label className="flex cursor-pointer items-center gap-1.5 text-xs font-normal">
                        <Radio
                          name="doc-split-mode"
                          checked={splitMode === "final"}
                          onChange={() => setSplitMode("final")}
                          disabled={busy}
                        />
                        <span>Final (reconcile full PO)</span>
                      </Label>
                      <Label className="flex cursor-pointer items-center gap-1.5 text-xs font-normal">
                        <Radio
                          name="doc-split-mode"
                          checked={splitMode === "partial"}
                          onChange={() => setSplitMode("partial")}
                          disabled={busy}
                        />
                        <span>Partial / split branch (more expected)</span>
                      </Label>
                    </div>
                  </div>
                  {isPartialDoc && (
                    <div className="space-y-1.5 text-[11px] text-purple-900 dark:text-purple-300">
                      <p>
                        Records this branch&apos;s quantities &amp; prices without flagging
                        missing/shortfall items prematurely.
                      </p>
                      <Label className="flex cursor-pointer items-center gap-2 text-[11px] font-medium text-purple-900 dark:text-purple-300">
                        <Checkbox
                          checked={trackPartialQty}
                          onChange={(e) => setTrackPartialQty(e.target.checked)}
                          disabled={busy}
                        />
                        <span>Record quantities &amp; prices from this branch document</span>
                      </Label>
                    </div>
                  )}
                </div>
              )}

              {(!isPartialDoc || trackPartialQty) && (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-gray-800 dark:text-neutral-200">
                      {showGrvReconcile
                        ? "GRV Received Quantities"
                        : isPartialDoc
                          ? "Line Items Covered by This Branch Document"
                          : isFinalizeDoc
                            ? "Final Line Comparison (combined with prior partial docs)"
                            : `${DOC_LABELS[docType]} vs. Original PO Comparison`}
                    </span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {liveStats.shortfalls > 0 && (
                        <Badge color="warning" size="xs">
                          {liveStats.shortfalls} shortfall(s) (-{liveStats.shortfallUnits}) → Action
                          Required
                        </Badge>
                      )}
                      {liveStats.overages > 0 && (
                        <Badge color="purple" size="xs">
                          {liveStats.overages} overage(s) (+{liveStats.overageUnits})
                        </Badge>
                      )}
                      {liveStats.priceChanges > 0 && (
                        <Badge color="failure" size="xs">
                          {liveStats.priceChanges} price variance(s)
                        </Badge>
                      )}
                      {liveStats.extraCount > 0 && (
                        <Badge color="indigo" size="xs">
                          {liveStats.extraCount} extra line(s) (+{liveStats.extraUnits})
                        </Badge>
                      )}
                    </div>
                  </div>

                  <div className="max-h-64 overflow-y-auto rounded-lg border border-gray-200 dark:border-neutral-800">
                    <Table className="text-xs">
                      <TableHead className="sticky top-0 z-10 text-[11px]">
                        <TableRow>
                          <TableHeadCell className="px-2 py-1.5">SKU</TableHeadCell>
                          <TableHeadCell className="px-2 py-1.5">Description</TableHeadCell>
                          <TableHeadCell className="px-2 py-1.5 text-right">PO Qty</TableHeadCell>
                          {(isPartialDoc || isFinalizeDoc) && (
                            <TableHeadCell className="px-2 py-1.5 text-right">Prev</TableHeadCell>
                          )}
                          <TableHeadCell className="px-2 py-1.5 text-right">
                            {showGrvReconcile ? "Received" : "Doc Qty"}
                          </TableHeadCell>
                          {isCompareDoc && (
                            <>
                              <TableHeadCell className="px-2 py-1.5 text-right">
                                PO Price
                              </TableHeadCell>
                              <TableHeadCell className="px-2 py-1.5 text-right">
                                Doc Price
                              </TableHeadCell>
                              <TableHeadCell className="px-2 py-1.5">Flags</TableHeadCell>
                            </>
                          )}
                          {!isPartialDoc && (
                            <TableHeadCell className="px-2 py-1.5">Reason</TableHeadCell>
                          )}
                        </TableRow>
                      </TableHead>
                      <TableBody className="divide-y divide-gray-100 dark:divide-neutral-800">
                        {items.map((it) => {
                          const prior =
                            isPartialDoc || isFinalizeDoc
                              ? ((docType === "quote" ? it.quotedQty : it.salesOrderQty) ?? 0)
                              : 0;
                          const val = qtyMap[it.id] ?? (isPartialDoc ? 0 : it.currentQty);
                          const combined = isPartialDoc || isFinalizeDoc ? prior + val : val;
                          const isShort = !isPartialDoc && combined < it.currentQty;
                          const isOver = combined > it.originalOrderedQty;
                          const pStr = priceMap[it.id] ?? "";
                          const parsedP =
                            pStr.trim() !== "" && !Number.isNaN(Number(pStr)) ? Number(pStr) : null;
                          const priceDiff = parsedP !== null ? parsedP - it.unitPrice : 0;
                          const hasPriceVar =
                            parsedP !== null &&
                            it.unitPrice > 0 &&
                            Math.abs(priceDiff) > PRICE_TOLERANCE;
                          const pricePct =
                            hasPriceVar && it.unitPrice > 0 ? (priceDiff / it.unitPrice) * 100 : 0;

                          return (
                            <TableRow
                              key={it.id}
                              className={
                                isShort || (hasPriceVar && priceDiff > 0)
                                  ? "bg-amber-50/60 dark:bg-amber-950/20"
                                  : isOver
                                    ? "bg-purple-50/40 dark:bg-purple-950/15"
                                    : ""
                              }
                            >
                              <TableCell className="whitespace-nowrap px-2 py-1.5 font-mono font-medium">
                                {it.sku}
                              </TableCell>
                              <TableCell className="max-w-[160px] truncate px-2 py-1.5">
                                {it.description}
                              </TableCell>
                              <TableCell className="whitespace-nowrap px-2 py-1.5 text-right font-mono">
                                {it.originalOrderedQty}
                              </TableCell>
                              {(isPartialDoc || isFinalizeDoc) && (
                                <TableCell className="whitespace-nowrap px-2 py-1.5 text-right font-mono text-gray-500">
                                  {prior}
                                </TableCell>
                              )}
                              <TableCell className="whitespace-nowrap px-2 py-1.5 text-right">
                                <TextInput
                                  sizing="sm"
                                  type="number"
                                  min={0}
                                  max={showGrvReconcile ? it.currentQty : undefined}
                                  step={1}
                                  aria-label={`${showGrvReconcile ? "Received" : "Document"} quantity for ${it.sku}`}
                                  value={qtyDraftMap[it.id] ?? String(val)}
                                  onChange={(e) => {
                                    const raw = e.target.value;
                                    if (raw === "") {
                                      setQtyDraftMap((prev) => ({ ...prev, [it.id]: "" }));
                                      return;
                                    }
                                    const parsed = Number(raw);
                                    if (!Number.isFinite(parsed) || parsed < 0) return;
                                    setQtyDraftMap((prev) => ({ ...prev, [it.id]: raw }));
                                    const rounded = Math.round(parsed);
                                    const clamped = showGrvReconcile
                                      ? Math.max(0, Math.min(it.currentQty, rounded))
                                      : Math.max(0, rounded);
                                    setQtyMap((prev) => ({ ...prev, [it.id]: clamped }));
                                  }}
                                  onBlur={() => {
                                    const raw = qtyDraftMap[it.id];
                                    if (raw === undefined) return;
                                    const parsed = Number(raw);
                                    const rounded =
                                      raw.trim() !== "" && Number.isFinite(parsed)
                                        ? Math.round(parsed)
                                        : 0;
                                    const clamped = showGrvReconcile
                                      ? Math.max(0, Math.min(it.currentQty, rounded))
                                      : Math.max(0, rounded);
                                    setQtyMap((prev) => ({ ...prev, [it.id]: clamped }));
                                    setQtyDraftMap((prev) => {
                                      const next = { ...prev };
                                      delete next[it.id];
                                      return next;
                                    });
                                  }}
                                  className="ml-auto w-16 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-right [&_input]:font-mono [&_input]:text-xs"
                                  disabled={busy}
                                />
                              </TableCell>
                              {isCompareDoc && (
                                <>
                                  <TableCell className="whitespace-nowrap px-2 py-1.5 text-right font-mono text-gray-500">
                                    {it.unitPrice.toFixed(2)}
                                  </TableCell>
                                  <TableCell className="whitespace-nowrap px-2 py-1.5 text-right">
                                    <TextInput
                                      sizing="sm"
                                      type="number"
                                      step="0.01"
                                      min={0}
                                      aria-label={`Document unit price for ${it.sku}`}
                                      value={pStr}
                                      placeholder={it.unitPrice.toFixed(2)}
                                      onChange={(e) => {
                                        const raw = e.target.value;
                                        if (
                                          raw !== "" &&
                                          (!Number.isFinite(Number(raw)) || Number(raw) < 0)
                                        ) {
                                          return;
                                        }
                                        setPriceMap((prev) => ({
                                          ...prev,
                                          [it.id]: raw,
                                        }));
                                      }}
                                      className="ml-auto w-20 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-right [&_input]:font-mono [&_input]:text-xs"
                                      disabled={busy}
                                    />
                                  </TableCell>
                                  <TableCell className="whitespace-nowrap px-2 py-1.5">
                                    <div className="flex flex-wrap gap-1">
                                      {!isPartialDoc && combined === 0 && it.currentQty > 0 && (
                                        <span className="rounded bg-red-100 px-1.5 py-0.5 text-[10px] font-semibold text-red-800 dark:bg-red-950 dark:text-red-300">
                                          Missing -{it.currentQty}
                                        </span>
                                      )}
                                      {isShort && combined > 0 && (
                                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                                          Short -{it.currentQty - combined}
                                        </span>
                                      )}
                                      {isOver && (
                                        <span className="rounded bg-purple-100 px-1.5 py-0.5 text-[10px] font-semibold text-purple-800 dark:bg-purple-950 dark:text-purple-300">
                                          Over +{combined - it.originalOrderedQty}
                                        </span>
                                      )}
                                      {hasPriceVar && (
                                        <span
                                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                                            priceDiff > 0
                                              ? "bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-300"
                                              : "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
                                          }`}
                                        >
                                          {priceDiff > 0 ? "+" : ""}
                                          {pricePct.toFixed(1)}%
                                        </span>
                                      )}
                                    </div>
                                  </TableCell>
                                </>
                              )}
                              {!isPartialDoc && (
                                <TableCell className="px-2 py-1.5">
                                  <TextInput
                                    sizing="sm"
                                    type="text"
                                    aria-label={`Discrepancy reason for ${it.sku}`}
                                    value={reasonMap[it.id] ?? ""}
                                    onChange={(e) =>
                                      setReasonMap((prev) => ({
                                        ...prev,
                                        [it.id]: e.target.value,
                                      }))
                                    }
                                    placeholder={isShort ? "Short-shipped / OOS" : "—"}
                                    disabled={!isShort || busy}
                                    className="w-full min-w-[110px] [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-xs"
                                  />
                                </TableCell>
                              )}
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </div>
                </>
              )}

              {isCompareDoc && (
                <div className="space-y-2 rounded-lg border border-gray-200 bg-gray-50/60 p-2.5 dark:border-neutral-800 dark:bg-neutral-900/40">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-gray-800 dark:text-neutral-200">
                      Unmatched / Extra Document Lines ({extraLines.filter((e) => e.include).length}{" "}
                      selected)
                    </span>
                    <Button
                      type="button"
                      size="xs"
                      color="light"
                      onClick={() =>
                        setExtraLines((prev) => [
                          ...prev,
                          {
                            uid: `manual-${Date.now()}-${prev.length}`,
                            include: true,
                            rawSku: "",
                            description: "",
                            qty: 1,
                            unitPrice: "",
                            sourceFilename: selectedFiles[0]?.file.name ?? "",
                            parseConfidence: null,
                            isFreight: false,
                            suggestedItemId: null,
                            suggestedSku: null,
                            matchScore: null,
                          },
                        ])
                      }
                      disabled={busy}
                    >
                      + Add Extra Line
                    </Button>
                  </div>

                  {extraLines.length === 0 ? (
                    <p className="text-[11px] text-gray-500 dark:text-neutral-400">
                      No unexpected or substituted SKUs detected.
                    </p>
                  ) : (
                    <div className="space-y-1.5">
                      {extraLines.map((ex) => (
                        <div
                          key={ex.uid}
                          className="flex flex-wrap items-center gap-2 rounded border border-gray-200 bg-white p-2 text-xs dark:border-neutral-800 dark:bg-neutral-950"
                        >
                          <Checkbox
                            aria-label={`Include extra line ${ex.rawSku || ex.description || "item"}`}
                            checked={ex.include}
                            onChange={(e) =>
                              setExtraLines((prev) =>
                                prev.map((row) =>
                                  row.uid === ex.uid ? { ...row, include: e.target.checked } : row
                                )
                              )
                            }
                            disabled={busy}
                          />
                          <TextInput
                            sizing="sm"
                            type="text"
                            aria-label="Extra line SKU"
                            value={ex.rawSku}
                            placeholder="SKU"
                            onChange={(e) =>
                              setExtraLines((prev) =>
                                prev.map((row) =>
                                  row.uid === ex.uid ? { ...row, rawSku: e.target.value } : row
                                )
                              )
                            }
                            className="w-28 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:font-mono [&_input]:text-xs"
                            disabled={busy}
                          />
                          <TextInput
                            sizing="sm"
                            type="text"
                            aria-label="Extra line description"
                            value={ex.description}
                            placeholder="Description"
                            onChange={(e) =>
                              setExtraLines((prev) =>
                                prev.map((row) =>
                                  row.uid === ex.uid ? { ...row, description: e.target.value } : row
                                )
                              )
                            }
                            className="min-w-[140px] flex-1 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-xs"
                            disabled={busy}
                          />
                          <TextInput
                            sizing="sm"
                            type="number"
                            min={0}
                            step={1}
                            aria-label={`Quantity for extra line ${ex.rawSku || "item"}`}
                            value={extraQtyDraftMap[ex.uid] ?? String(ex.qty)}
                            onChange={(e) => {
                              const raw = e.target.value;
                              if (raw === "") {
                                setExtraQtyDraftMap((prev) => ({ ...prev, [ex.uid]: "" }));
                                return;
                              }
                              const v = Number(raw);
                              if (!Number.isFinite(v) || v < 0) return;
                              setExtraQtyDraftMap((prev) => ({ ...prev, [ex.uid]: raw }));
                              setExtraLines((prev) =>
                                prev.map((row) =>
                                  row.uid === ex.uid
                                    ? { ...row, qty: Math.max(0, Math.round(v)) }
                                    : row
                                )
                              );
                            }}
                            onBlur={() => {
                              const raw = extraQtyDraftMap[ex.uid];
                              if (raw === undefined) return;
                              const v = Number(raw);
                              const clamped =
                                raw.trim() !== "" && Number.isFinite(v)
                                  ? Math.max(0, Math.round(v))
                                  : 0;
                              setExtraLines((prev) =>
                                prev.map((row) =>
                                  row.uid === ex.uid ? { ...row, qty: clamped } : row
                                )
                              );
                              setExtraQtyDraftMap((prev) => {
                                const next = { ...prev };
                                delete next[ex.uid];
                                return next;
                              });
                            }}
                            className="w-14 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-right [&_input]:font-mono [&_input]:text-xs"
                            disabled={busy}
                          />
                          <TextInput
                            sizing="sm"
                            type="number"
                            step="0.01"
                            min={0}
                            aria-label={`Price for extra line ${ex.rawSku || "item"}`}
                            value={ex.unitPrice}
                            placeholder="Price"
                            onChange={(e) => {
                              const raw = e.target.value;
                              if (
                                raw !== "" &&
                                (!Number.isFinite(Number(raw)) || Number(raw) < 0)
                              ) {
                                return;
                              }
                              setExtraLines((prev) =>
                                prev.map((row) =>
                                  row.uid === ex.uid ? { ...row, unitPrice: raw } : row
                                )
                              );
                            }}
                            className="w-20 [&_input]:px-1.5 [&_input]:py-0.5 [&_input]:text-right [&_input]:font-mono [&_input]:text-xs"
                            disabled={busy}
                          />
                          <Select
                            sizing="sm"
                            aria-label={`Map extra line ${ex.rawSku || "item"} to PO SKU`}
                            value=""
                            onChange={(e) => {
                              const id = parseInt(e.target.value, 10);
                              if (!Number.isNaN(id)) handleMapExtraToItem(ex.uid, id);
                            }}
                            disabled={busy}
                            className="max-w-[190px] [&_select]:py-0.5 [&_select]:text-[11px]"
                          >
                            <option value="">
                              {ex.suggestedSku
                                ? `Map to PO (suggest: ${ex.suggestedSku} ${ex.matchScore ?? ""}%)`
                                : "Map to PO SKU..."}
                            </option>
                            {items.map((it) => (
                              <option key={it.id} value={it.id}>
                                {it.sku} — {it.description.slice(0, 28)}
                              </option>
                            ))}
                          </Select>
                          {ex.isFreight && (
                            <Badge color="gray" size="xs">
                              Freight
                            </Badge>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </ModalBody>
        <ModalFooter className="justify-end">
          <Button color="light" type="button" onClick={onClose} disabled={busy}>
            Cancel
          </Button>
          <Button
            color="blue"
            type="submit"
            disabled={
              busy ||
              previewLoading ||
              selectedFiles.length === 0 ||
              (docType === "po" && !poNumber.trim())
            }
          >
            {busy
              ? "Uploading..."
              : selectedFiles.length > 1
                ? `Upload ${selectedFiles.length} Documents`
                : "Upload Document"}
          </Button>
        </ModalFooter>
      </form>
    </Modal>
  );
}
