import { FormEvent, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  FileInput,
  Label,
  Modal,
  TextInput,
} from "flowbite-react";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import { XmlFeedSummary } from "../types/stock";
import { ConfirmDatasetResetModal } from "./ConfirmDatasetResetModal";

interface ImportSupplierProductsModalProps {
  open: boolean;
  onClose: () => void;
  feeds: XmlFeedSummary[];
  onFeedsUpdated: () => void;
  totalOverrideCount?: number;
  onDatasetResetConfirmed?: (epoch?: number, reason?: string) => void;
}

type PendingXmlAction =
  | { type: "upload"; files: File[] }
  | { type: "url"; url: string }
  | { type: "remove"; feedId: string; feedName: string };

interface SavedXmlFileInfo {
  filename: string;
  overwritten: boolean;
  supplierName: string;
  feedId: string;
}

function formatSavedFilesNotice(savedFiles: SavedXmlFileInfo[]): string {
  if (savedFiles.length === 1) {
    const f = savedFiles[0];
    return `Saved local feed "${f.filename}" (${
      f.overwritten ? "overwrote existing local file" : "created new local file"
    } for ${f.supplierName}).`;
  }
  const summary = savedFiles
    .map((f) => `${f.filename} (${f.overwritten ? "overwritten" : "new"})`)
    .join(", ");
  return `Saved ${savedFiles.length} local feed files: ${summary}.`;
}

const DETECTED_COLUMN_LABELS: Array<[string, string]> = [
  ["sku", "SKU"],
  ["vendorCode", "Vendor Code"],
  ["description", "Description"],
  ["stockQty", "Qty"],
  ["price", "Price"],
  ["brand", "Brand"],
  ["category", "Category"],
  ["barcode", "Barcode"],
  ["imageUrl", "Image"],
  ["url", "URL"],
  ["eta", "ETA"],
  ["status", "Status"],
];

function formatDetectedColumns(cols?: Record<string, string>): string | null {
  if (!cols) return null;
  const parts: string[] = [];
  for (const [key, label] of DETECTED_COLUMN_LABELS) {
    if (cols[key]) {
      parts.push(`${label} ← ${cols[key]}`);
    }
  }
  return parts.length > 0 ? parts.join(" · ") : null;
}

export function ImportSupplierProductsModal({
  open,
  onClose,
  feeds,
  onFeedsUpdated,
  totalOverrideCount = 0,
  onDatasetResetConfirmed,
}: ImportSupplierProductsModalProps) {
  const [url, setUrl] = useState("");
  const [supplierName, setSupplierName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<PendingXmlAction | null>(
    null
  );

  const handleFileUpload = (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setPendingAction({ type: "upload", files: Array.from(files) });
  };

  const handleUrlImport = (e: FormEvent) => {
    e.preventDefault();
    const trimmed = url.trim();
    if (!trimmed) return;
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        setError("Feed URL must use http:// or https://");
        return;
      }
    } catch {
      setError("Please enter a valid http:// or https:// URL");
      return;
    }
    setError(null);
    setPendingAction({ type: "url", url: trimmed });
  };

  const handleRemoveFeed = (feedId: string, feedName: string) => {
    setPendingAction({ type: "remove", feedId, feedName });
  };

  const executePendingAction = async () => {
    if (!pendingAction) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      let json: { datasetEpoch?: number; savedFiles?: SavedXmlFileInfo[] } = {};
      let reason = "Supplier feeds updated";

      if (pendingAction.type === "upload") {
        const formData = new FormData();
        pendingAction.files.forEach((f) => formData.append("files", f));
        const params = new URLSearchParams();
        if (supplierName.trim()) {
          params.set("supplier_name", supplierName.trim());
        }
        const res = await apiFetch(
          `/api/xml/upload${params.toString() ? `?${params.toString()}` : ""}`,
          { method: "POST", body: formData }
        );
        if (!res.ok) {
          throw await extractApiError(res, `Upload failed (${res.status})`);
        }
        json = await res.json();
        reason = "Supplier feed uploaded";
        if (json.savedFiles && json.savedFiles.length > 0) {
          setNotice(formatSavedFilesNotice(json.savedFiles));
        }
      } else if (pendingAction.type === "url") {
        const res = await apiFetch("/api/xml/url", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            url: pendingAction.url,
            supplierName: supplierName.trim() || null,
          }),
        });
        if (!res.ok) {
          throw await extractApiError(res, `Import failed (${res.status})`);
        }
        json = await res.json();
        setUrl("");
        reason = "Supplier feed imported from URL";
        if (json.savedFiles && json.savedFiles.length > 0) {
          setNotice(formatSavedFilesNotice(json.savedFiles));
        }
      } else if (pendingAction.type === "remove") {
        const res = await apiFetch(
          `/api/xml/${encodeURIComponent(pendingAction.feedId)}`,
          { method: "DELETE" }
        );
        if (!res.ok) {
          throw await extractApiError(
            res,
            `Failed to remove feed (${res.status})`
          );
        }
        json = await res.json();
        reason = "Supplier feed removed";
      }

      setPendingAction(null);
      onDatasetResetConfirmed?.(json.datasetEpoch, reason);
      onFeedsUpdated();
    } catch (err) {
      setPendingAction(null);
      setError(err instanceof Error ? err.message : "Feed operation failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal show={open} onClose={onClose} size="3xl">
      <Modal.Header>Import supplier products</Modal.Header>
      <Modal.Body className="space-y-5">
        {error && (
          <Alert color="failure" onDismiss={() => setError(null)}>
            {error}
          </Alert>
        )}
        {notice && (
          <Alert color="success" onDismiss={() => setNotice(null)}>
            {notice}
          </Alert>
        )}

        <div>
          <h3 className="mb-2 text-sm font-semibold text-gray-800 dark:text-neutral-200">
            Active Supplier Feeds ({feeds.length})
          </h3>
          <p className="mb-2 text-xs text-gray-500 dark:text-neutral-400">
            XML and CSV files in the project root are loaded automatically. Uploading .xml or .csv files or importing a URL saves them locally and overwrites any matching existing local feed.
          </p>
          {feeds.length === 0 ? (
            <div className="rounded-lg border border-dashed border-gray-300 p-4 text-center text-sm text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
              No supplier XML or CSV feeds loaded yet.
            </div>
          ) : (
            <div className="divide-y divide-gray-200 rounded-lg border border-gray-200 bg-gray-50 dark:divide-neutral-800 dark:border-neutral-800 dark:bg-black">
              {feeds.map((feed) => {
                const detectedSummary = formatDetectedColumns(
                  feed.detectedColumns
                );
                const feedFormat = (feed.format ?? "xml").toUpperCase();
                return (
                  <div
                    key={feed.feedId}
                    className="space-y-1 px-3 py-2 text-sm"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-gray-900 dark:text-neutral-100">
                          {feed.supplierName}
                        </span>
                        <span className="font-mono text-xs text-gray-500 dark:text-neutral-400">
                          {feed.name}
                        </span>
                        <Badge
                          color={feedFormat === "CSV" ? "success" : "gray"}
                          size="xs"
                        >
                          {feedFormat}
                        </Badge>
                        <Badge color="gray" size="xs">
                          {feed.itemCount.toLocaleString()} items
                        </Badge>
                        <Badge color={feed.source === "local" ? "info" : "purple"} size="xs">
                          {feed.source}
                        </Badge>
                        {feed.hasImages && (
                          <Badge color="indigo" size="xs">
                            Images
                          </Badge>
                        )}
                        {!feed.hasStock && !feed.hasPrice && (
                          <Badge color="warning" size="xs">
                            Catalog only
                          </Badge>
                        )}
                      </div>
                      {feed.source !== "local" && (
                        <Button
                          size="xs"
                          color="light"
                          disabled={busy}
                          onClick={() => handleRemoveFeed(feed.feedId, feed.name)}
                        >
                          Remove
                        </Button>
                      )}
                    </div>
                    {detectedSummary && (
                      <div className="text-[11px] text-gray-500 dark:text-neutral-400">
                        Columns: {detectedSummary}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 border-t border-gray-200 pt-4 dark:border-neutral-800 md:grid-cols-2">
          <div>
            <Label
              htmlFor="xml-supplier-override"
              value="Supplier name (optional override)"
              className="mb-1 block"
            />
            <TextInput
              id="xml-supplier-override"
              placeholder="Auto-detected if blank"
              value={supplierName}
              onChange={(e) => setSupplierName(e.target.value)}
              disabled={busy}
            />
          </div>

          <div>
            <Label
              htmlFor="xml-file-upload"
              value="Upload supplier .xml or .csv file(s)"
              className="mb-1 block"
            />
            <FileInput
              id="xml-file-upload"
              accept=".xml,.csv,text/csv,application/xml,text/xml"
              multiple
              disabled={busy}
              onChange={(e) => {
                handleFileUpload(e.target.files);
                e.target.value = "";
              }}
            />
          </div>
        </div>

        <form onSubmit={handleUrlImport} className="space-y-2 border-t border-gray-200 pt-4 dark:border-neutral-800">
          <Label htmlFor="xml-url-input" value="Import from Feed URL (XML or CSV)" />
          <div className="flex gap-2">
            <TextInput
              id="xml-url-input"
              type="url"
              placeholder="https://supplier.example.com/feed.xml or stocklist.csv"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              disabled={busy}
              className="flex-1"
            />
            <Button type="submit" color="blue" disabled={busy || !url.trim()}>
              {busy ? "Importing..." : "Fetch Feed"}
            </Button>
          </div>
        </form>
      </Modal.Body>
      <Modal.Footer>
        <Button color="light" onClick={onClose}>
          Close
        </Button>
      </Modal.Footer>

      <ConfirmDatasetResetModal
        open={pendingAction !== null}
        onClose={() => !busy && setPendingAction(null)}
        onConfirm={() => void executePendingAction()}
        busy={busy}
        totalOverrideCount={totalOverrideCount}
        actionTitle={
          pendingAction?.type === "remove"
            ? "Remove Supplier Feed & Reset"
            : "Update Supplier Feed & Reset"
        }
        actionDetail={
          pendingAction?.type === "upload"
            ? `Uploading ${pendingAction.files.length} feed file(s) will update supplier matches.`
            : pendingAction?.type === "url"
            ? "Importing this supplier feed URL will update supplier matches."
            : pendingAction?.type === "remove"
            ? `Removing "${pendingAction.feedName}" will update supplier matches.`
            : ""
        }
        confirmButtonLabel={
          pendingAction?.type === "remove"
            ? "Remove & Reset All"
            : "Apply Feed & Reset All"
        }
      />
    </Modal>
  );
}
