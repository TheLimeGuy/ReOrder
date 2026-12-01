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
import { XmlFeedSummary } from "../types/stock";

interface ImportSupplierProductsModalProps {
  open: boolean;
  onClose: () => void;
  feeds: XmlFeedSummary[];
  onFeedsUpdated: () => void;
}

export function ImportSupplierProductsModal({
  open,
  onClose,
  feeds,
  onFeedsUpdated,
}: ImportSupplierProductsModalProps) {
  const [url, setUrl] = useState("");
  const [supplierName, setSupplierName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleFileUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const formData = new FormData();
      Array.from(files).forEach((f) => formData.append("files", f));
      const params = new URLSearchParams();
      if (supplierName.trim()) {
        params.set("supplier_name", supplierName.trim());
      }
      const res = await fetch(
        `/api/xml/upload${params.toString() ? `?${params.toString()}` : ""}`,
        { method: "POST", body: formData }
      );
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(detail || `Upload failed (${res.status})`);
      }
      onFeedsUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to upload XML file");
    } finally {
      setBusy(false);
    }
  };

  const handleUrlImport = async (e: FormEvent) => {
    e.preventDefault();
    if (!url.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/xml/url", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: url.trim(),
          supplierName: supplierName.trim() || null,
        }),
      });
      if (!res.ok) {
        const detail = await res.text();
        throw new Error(detail || `Import failed (${res.status})`);
      }
      setUrl("");
      onFeedsUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to import XML URL");
    } finally {
      setBusy(false);
    }
  };

  const handleRemoveFeed = async (feedId: string) => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`/api/xml/${encodeURIComponent(feedId)}`, {
        method: "DELETE",
      });
      if (!res.ok) {
        throw new Error(`Failed to remove feed (${res.status})`);
      }
      onFeedsUpdated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to remove feed");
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

        <div>
          <h3 className="mb-2 text-sm font-semibold text-gray-800 dark:text-neutral-200">
            Active XML Feeds ({feeds.length})
          </h3>
          <p className="mb-2 text-xs text-gray-500 dark:text-neutral-400">
            XML files in the project root are loaded automatically. You can also upload additional .xml files or import a feed URL below.
          </p>
          {feeds.length === 0 ? (
            <div className="rounded-lg border border-dashed border-gray-300 p-4 text-center text-sm text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
              No supplier XML feeds loaded yet.
            </div>
          ) : (
            <div className="divide-y divide-gray-200 rounded-lg border border-gray-200 bg-gray-50 dark:divide-neutral-800 dark:border-neutral-800 dark:bg-black">
              {feeds.map((feed) => (
                <div
                  key={feed.feedId}
                  className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm"
                >
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-gray-900 dark:text-neutral-100">
                      {feed.supplierName}
                    </span>
                    <span className="font-mono text-xs text-gray-500 dark:text-neutral-400">
                      {feed.name}
                    </span>
                    <Badge color="gray" size="xs">
                      {feed.itemCount.toLocaleString()} items
                    </Badge>
                    <Badge color={feed.source === "local" ? "info" : "purple"} size="xs">
                      {feed.source}
                    </Badge>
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
                      onClick={() => void handleRemoveFeed(feed.feedId)}
                    >
                      Remove
                    </Button>
                  )}
                </div>
              ))}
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
              value="Upload supplier .xml file(s)"
              className="mb-1 block"
            />
            <FileInput
              id="xml-file-upload"
              accept=".xml"
              multiple
              disabled={busy}
              onChange={(e) => void handleFileUpload(e.target.files)}
            />
          </div>
        </div>

        <form onSubmit={handleUrlImport} className="space-y-2 border-t border-gray-200 pt-4 dark:border-neutral-800">
          <Label htmlFor="xml-url-input" value="Import from XML URL" />
          <div className="flex gap-2">
            <TextInput
              id="xml-url-input"
              type="url"
              placeholder="https://supplier.example.com/feed.xml"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              disabled={busy}
              className="flex-1"
            />
            <Button type="submit" color="blue" disabled={busy || !url.trim()}>
              {busy ? "Importing..." : "Fetch XML"}
            </Button>
          </div>
        </form>
      </Modal.Body>
      <Modal.Footer>
        <Button color="light" onClick={onClose}>
          Close
        </Button>
      </Modal.Footer>
    </Modal>
  );
}
