import { FormEvent, useCallback, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Checkbox,
  FileInput,
  HelperText,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
  Select,
  Spinner,
  TabItem,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
  Tabs,
  TextInput,
} from "flowbite-react";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import { ConnectorAuthMode, SupplierConnectorSummary, XmlFeedSummary } from "../types/stock";
import { ConfirmDatasetResetModal } from "./ConfirmDatasetResetModal";

interface ImportSupplierProductsModalProps {
  open: boolean;
  onClose: () => void;
  feeds: XmlFeedSummary[];
  onFeedsUpdated: () => void;
  totalOverrideCount?: number;
  currentEpoch?: number;
  onDatasetResetConfirmed?: (epoch?: number, reason?: string) => void;
}

interface ConnectorRequestPayload {
  name: string;
  supplierName: string;
  connectorType: "rest_json";
  enabled: boolean;
  endpointUrl: string;
  itemsPath: string;
  fieldMapping: Record<string, string>;
  authMode: ConnectorAuthMode;
  authEnvVar: string | null;
  authHeaderName: string | null;
  cacheTtlSeconds: number;
}

type PendingXmlAction =
  | { type: "upload"; files: File[] }
  | { type: "url"; url: string }
  | { type: "remove"; feedId: string; feedName: string }
  | { type: "delete_connector"; connectorId: string; connectorName: string }
  | { type: "refresh_connector"; connector: SupplierConnectorSummary }
  | {
      type: "update_connector";
      connectorId: string;
      connectorName: string;
      payload: ConnectorRequestPayload;
    };

interface SavedXmlFileInfo {
  filename: string;
  overwritten: boolean;
  supplierName: string;
  feedId: string;
}

interface ConnectorFormState {
  name: string;
  supplierName: string;
  endpointUrl: string;
  itemsPath: string;
  authMode: ConnectorAuthMode;
  authEnvVar: string;
  authHeaderName: string;
  cacheTtlSeconds: string;
  enabled: boolean;
  fieldMapping: Record<string, string>;
}

const AUTH_ENV_VAR_RE = /^SUPPLIER_API_[A-Z0-9_]{1,64}$/;

const MAPPING_FIELDS: Array<{ key: string; label: string; placeholder: string }> = [
  { key: "sku", label: "SKU path", placeholder: "sku" },
  { key: "vendorCode", label: "Vendor code path", placeholder: "vendorCode" },
  { key: "description", label: "Description path", placeholder: "description" },
  { key: "price", label: "Price path", placeholder: "price" },
  { key: "stockQty", label: "Stock qty path", placeholder: "stockQty" },
  { key: "stockBreakdown", label: "Stock breakdown path", placeholder: "warehouses" },
  { key: "eta", label: "ETA path", placeholder: "eta" },
  { key: "url", label: "Product URL path", placeholder: "url" },
  { key: "imageUrl", label: "Image URL path", placeholder: "imageUrl" },
  { key: "brand", label: "Brand path", placeholder: "brand" },
  { key: "barcode", label: "Barcode path", placeholder: "ean" },
  { key: "category", label: "Category path", placeholder: "category" },
];

const EMPTY_CONNECTOR_FORM: ConnectorFormState = {
  name: "",
  supplierName: "",
  endpointUrl: "",
  itemsPath: "",
  authMode: "none",
  authEnvVar: "",
  authHeaderName: "X-API-Key",
  cacheTtlSeconds: "300",
  enabled: true,
  fieldMapping: {},
};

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

function formatEndpointDisplay(endpointUrl: string): string {
  try {
    const parsed = new URL(endpointUrl);
    return `${parsed.origin}${parsed.pathname}`;
  } catch {
    return endpointUrl;
  }
}

function formatRefreshTime(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "Never";
  return dt.toLocaleString();
}

function statusBadgeMeta(
  enabled: boolean,
  status: "idle" | "ok" | "error"
): { color: "success" | "failure" | "warning" | "gray"; label: string } {
  if (!enabled) return { color: "warning", label: "Disabled" };
  if (status === "ok") return { color: "success", label: "OK" };
  if (status === "error") return { color: "failure", label: "Error" };
  return { color: "gray", label: "Idle" };
}

function connectorEditInvalidatesData(
  existing: SupplierConnectorSummary | undefined,
  next: ConnectorRequestPayload
): boolean {
  if (!existing) return true;
  if (
    existing.enabled !== next.enabled ||
    existing.endpointUrl !== next.endpointUrl ||
    existing.supplierName !== next.supplierName ||
    existing.itemsPath !== next.itemsPath ||
    existing.authMode !== next.authMode ||
    (existing.authEnvVar ?? null) !== next.authEnvVar ||
    (existing.authHeaderName ?? null) !== next.authHeaderName
  ) {
    return true;
  }
  const prevKeys = Object.keys(existing.fieldMapping).sort();
  const nextKeys = Object.keys(next.fieldMapping).sort();
  if (prevKeys.length !== nextKeys.length) return true;
  for (let i = 0; i < prevKeys.length; i += 1) {
    if (prevKeys[i] !== nextKeys[i]) return true;
    if (existing.fieldMapping[prevKeys[i]] !== next.fieldMapping[nextKeys[i]]) return true;
  }
  return false;
}

export function ImportSupplierProductsModal({
  open,
  onClose,
  feeds,
  onFeedsUpdated,
  totalOverrideCount = 0,
  currentEpoch,
  onDatasetResetConfirmed,
}: ImportSupplierProductsModalProps) {
  const [url, setUrl] = useState("");
  const [supplierName, setSupplierName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingAction, setPendingAction] = useState<PendingXmlAction | null>(null);

  const [connectors, setConnectors] = useState<SupplierConnectorSummary[]>([]);
  const [connectorsLoaded, setConnectorsLoaded] = useState(false);
  const [connectorsLoading, setConnectorsLoading] = useState(false);
  const [connectorError, setConnectorError] = useState<string | null>(null);
  const [connectorNotice, setConnectorNotice] = useState<string | null>(null);
  const [refreshingConnectorId, setRefreshingConnectorId] = useState<string | null>(null);
  const [savingConnector, setSavingConnector] = useState(false);
  const [editingConnectorId, setEditingConnectorId] = useState<string | null>(null);
  const [showFieldMapping, setShowFieldMapping] = useState(false);
  const [connectorForm, setConnectorForm] = useState<ConnectorFormState>(EMPTY_CONNECTOR_FORM);
  const [prevOpen, setPrevOpen] = useState(open);

  if (open !== prevOpen) {
    setPrevOpen(open);
    if (!open) {
      setEditingConnectorId(null);
      setConnectorForm(EMPTY_CONNECTOR_FORM);
      setShowFieldMapping(false);
      setConnectorError(null);
      setConnectorNotice(null);
      setConnectorsLoaded(false);
    }
  }

  const loadConnectors = useCallback(async () => {
    setConnectorsLoading(true);
    setConnectorError(null);
    try {
      const res = await apiFetch("/api/connectors");
      if (!res.ok) {
        throw await extractApiError(res, `Failed to load connectors (${res.status})`);
      }
      const json: { connectors?: SupplierConnectorSummary[] } = await res.json();
      setConnectors(Array.isArray(json.connectors) ? json.connectors : []);
      setConnectorsLoaded(true);
    } catch (err) {
      setConnectorError(err instanceof Error ? err.message : "Failed to load API connectors");
    } finally {
      setConnectorsLoading(false);
    }
  }, []);

  const handleTabChange = (activeTab: number) => {
    if (activeTab === 1 && !connectorsLoaded && !connectorsLoading) {
      void loadConnectors();
    }
  };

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

  const handleEditConnector = (connector: SupplierConnectorSummary) => {
    setEditingConnectorId(connector.id);
    setConnectorForm({
      name: connector.name,
      supplierName: connector.supplierName,
      endpointUrl: connector.endpointUrl,
      itemsPath: connector.itemsPath,
      authMode: connector.authMode,
      authEnvVar: connector.authEnvVar ?? "",
      authHeaderName: connector.authHeaderName ?? "X-API-Key",
      cacheTtlSeconds: String(connector.cacheTtlSeconds),
      enabled: connector.enabled,
      fieldMapping: { ...connector.fieldMapping },
    });
    setShowFieldMapping(Object.keys(connector.fieldMapping).length > 0);
    setConnectorError(null);
    setConnectorNotice(null);
  };

  const handleCancelEdit = () => {
    setEditingConnectorId(null);
    setConnectorForm(EMPTY_CONNECTOR_FORM);
    setShowFieldMapping(false);
    setConnectorError(null);
  };

  const didEpochBump = useCallback(
    (nextEpoch?: number): boolean => {
      if (typeof nextEpoch !== "number") return false;
      if (typeof currentEpoch === "number") return nextEpoch > currentEpoch;
      return true;
    },
    [currentEpoch]
  );

  const performSaveConnector = async (
    payload: ConnectorRequestPayload,
    editConnectorId: string | null
  ): Promise<boolean> => {
    setSavingConnector(true);
    setConnectorError(null);
    setConnectorNotice(null);
    try {
      const isEdit = editConnectorId !== null;
      const targetUrl = isEdit
        ? `/api/connectors/${encodeURIComponent(editConnectorId)}`
        : "/api/connectors";
      const res = await apiFetch(targetUrl, {
        method: isEdit ? "PUT" : "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        throw await extractApiError(res, `${isEdit ? "Update" : "Create"} failed (${res.status})`);
      }
      const json: {
        connectors?: SupplierConnectorSummary[];
        connector?: SupplierConnectorSummary;
        datasetEpoch?: number;
      } = await res.json();
      if (Array.isArray(json.connectors)) {
        setConnectors(json.connectors);
      } else {
        await loadConnectors();
      }
      setConnectorsLoaded(true);
      setConnectorNotice(
        isEdit
          ? `Updated connector "${json.connector?.name ?? payload.name}".`
          : `Added connector "${json.connector?.name ?? payload.name}". Click Refresh to fetch items.`
      );
      setEditingConnectorId(null);
      setConnectorForm(EMPTY_CONNECTOR_FORM);
      setShowFieldMapping(false);
      if (isEdit && didEpochBump(json.datasetEpoch)) {
        onDatasetResetConfirmed?.(json.datasetEpoch, "Supplier connector updated");
        onFeedsUpdated();
      }
      return true;
    } catch (err) {
      setConnectorError(err instanceof Error ? err.message : "Failed to save connector");
      return false;
    } finally {
      setSavingConnector(false);
    }
  };

  const handleSaveConnector = async (e: FormEvent) => {
    e.preventDefault();
    const name = connectorForm.name.trim();
    const supName = connectorForm.supplierName.trim();
    const endpoint = connectorForm.endpointUrl.trim();
    if (!name || !supName || !endpoint) {
      setConnectorError("Connector name, supplier name, and endpoint URL are required.");
      return;
    }
    try {
      const parsed = new URL(endpoint);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
        setConnectorError("Endpoint URL must use http:// or https://");
        return;
      }
      if (parsed.username || parsed.password) {
        setConnectorError(
          "Endpoint URL must not contain embedded credentials; use an env var auth mode."
        );
        return;
      }
    } catch {
      setConnectorError("Please enter a valid http:// or https:// endpoint URL");
      return;
    }

    const ttlNum = Number.parseInt(connectorForm.cacheTtlSeconds.trim(), 10);
    if (!Number.isFinite(ttlNum) || ttlNum < 10 || ttlNum > 86400) {
      setConnectorError("Cache TTL must be an integer between 10 and 86400 seconds.");
      return;
    }

    const authEnvVar = connectorForm.authEnvVar.trim();
    if (connectorForm.authMode !== "none" && !AUTH_ENV_VAR_RE.test(authEnvVar)) {
      setConnectorError(
        "Auth env var must start with SUPPLIER_API_ and use uppercase letters, digits, or underscores."
      );
      return;
    }

    const cleanedMapping: Record<string, string> = {};
    for (const [key, val] of Object.entries(connectorForm.fieldMapping)) {
      const trimmedVal = val.trim();
      if (trimmedVal) {
        cleanedMapping[key] = trimmedVal;
      }
    }

    const payload: ConnectorRequestPayload = {
      name,
      supplierName: supName,
      connectorType: "rest_json",
      enabled: connectorForm.enabled,
      endpointUrl: endpoint,
      itemsPath: connectorForm.itemsPath.trim(),
      fieldMapping: cleanedMapping,
      authMode: connectorForm.authMode,
      authEnvVar: connectorForm.authMode === "none" ? null : authEnvVar,
      authHeaderName:
        connectorForm.authMode === "api_key_header"
          ? connectorForm.authHeaderName.trim() || "X-API-Key"
          : null,
      cacheTtlSeconds: ttlNum,
    };

    if (editingConnectorId !== null && totalOverrideCount > 0) {
      const existing = connectors.find((c) => c.id === editingConnectorId);
      if (connectorEditInvalidatesData(existing, payload)) {
        setPendingAction({
          type: "update_connector",
          connectorId: editingConnectorId,
          connectorName: name,
          payload,
        });
        return;
      }
    }

    await performSaveConnector(payload, editingConnectorId);
  };

  const performRefreshConnector = async (connector: SupplierConnectorSummary) => {
    setRefreshingConnectorId(connector.id);
    setConnectorError(null);
    setConnectorNotice(null);
    try {
      const res = await apiFetch(`/api/connectors/${encodeURIComponent(connector.id)}/refresh`, {
        method: "POST",
      });
      if (!res.ok) {
        throw await extractApiError(res, `Refresh failed (${res.status})`);
      }
      const json: {
        connector?: SupplierConnectorSummary;
        connectors?: SupplierConnectorSummary[];
        cached?: boolean;
        datasetEpoch?: number;
      } = await res.json();
      if (Array.isArray(json.connectors)) {
        setConnectors(json.connectors);
      } else {
        await loadConnectors();
      }
      const count = json.connector?.itemCount ?? 0;
      setConnectorNotice(
        `Refreshed "${connector.name}" (${count.toLocaleString()} item${count === 1 ? "" : "s"}).`
      );
      if (!json.cached && didEpochBump(json.datasetEpoch)) {
        onDatasetResetConfirmed?.(json.datasetEpoch, "Supplier connector refreshed");
        onFeedsUpdated();
      }
    } catch (err) {
      setConnectorError(err instanceof Error ? err.message : "Connector refresh failed");
      await loadConnectors();
    } finally {
      setRefreshingConnectorId(null);
    }
  };

  const handleRefreshConnector = async (connector: SupplierConnectorSummary) => {
    if (totalOverrideCount > 0) {
      setPendingAction({ type: "refresh_connector", connector });
      return;
    }
    await performRefreshConnector(connector);
  };

  const executePendingAction = async () => {
    if (!pendingAction) return;
    if (pendingAction.type === "refresh_connector") {
      const target = pendingAction.connector;
      setBusy(true);
      setPendingAction(null);
      try {
        await performRefreshConnector(target);
      } finally {
        setBusy(false);
      }
      return;
    }
    if (pendingAction.type === "update_connector") {
      const { connectorId, payload } = pendingAction;
      setBusy(true);
      setPendingAction(null);
      try {
        await performSaveConnector(payload, connectorId);
      } finally {
        setBusy(false);
      }
      return;
    }

    setBusy(true);
    setError(null);
    setNotice(null);
    setConnectorError(null);
    setConnectorNotice(null);
    try {
      let json: {
        datasetEpoch?: number;
        savedFiles?: SavedXmlFileInfo[];
        connectors?: SupplierConnectorSummary[];
      } = {};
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
        const res = await apiFetch(`/api/xml/${encodeURIComponent(pendingAction.feedId)}`, {
          method: "DELETE",
        });
        if (!res.ok) {
          throw await extractApiError(res, `Failed to remove feed (${res.status})`);
        }
        json = await res.json();
        reason = "Supplier feed removed";
      } else if (pendingAction.type === "delete_connector") {
        const res = await apiFetch(
          `/api/connectors/${encodeURIComponent(pendingAction.connectorId)}`,
          { method: "DELETE" }
        );
        if (!res.ok) {
          throw await extractApiError(res, `Failed to delete connector (${res.status})`);
        }
        json = await res.json();
        if (Array.isArray(json.connectors)) {
          setConnectors(json.connectors);
        }
        if (editingConnectorId === pendingAction.connectorId) {
          handleCancelEdit();
        }
        setConnectorNotice(`Deleted connector "${pendingAction.connectorName}".`);
        reason = "Supplier connector removed";
      }

      const shouldNotifyReset =
        pendingAction.type !== "delete_connector" || didEpochBump(json.datasetEpoch);
      setPendingAction(null);
      if (shouldNotifyReset) {
        onDatasetResetConfirmed?.(json.datasetEpoch, reason);
        onFeedsUpdated();
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Feed operation failed";
      if (pendingAction.type === "delete_connector") {
        setConnectorError(msg);
      } else {
        setError(msg);
      }
      setPendingAction(null);
    } finally {
      setBusy(false);
    }
  };

  const apiFeedCount = feeds.filter((f) => f.source === "api").length;
  const connectorsTabTitle = connectorsLoaded
    ? `REST API Connectors (${connectors.length})`
    : apiFeedCount > 0
      ? `REST API Connectors (${apiFeedCount})`
      : "REST API Connectors";

  return (
    <Modal show={open} onClose={onClose} size="4xl">
      <ModalHeader>Import supplier products</ModalHeader>
      <ModalBody>
        <Tabs
          aria-label="Supplier product sources"
          variant="underline"
          onActiveTabChange={handleTabChange}
        >
          <TabItem active title={`XML & CSV Feeds (${feeds.length})`}>
            <div className="space-y-5 pt-2">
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
                  XML and CSV files in the feeds directory load automatically. Uploading .xml or
                  .csv files or importing a URL saves them locally and overwrites any matching
                  existing local feed. API-backed sources appear here once refreshed and are managed
                  in the REST API Connectors tab.
                </p>
                {feeds.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-gray-300 p-4 text-center text-sm text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
                    No supplier XML or CSV feeds loaded yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-800">
                    <Table hoverable>
                      <TableHead>
                        <TableRow>
                          <TableHeadCell>Supplier</TableHeadCell>
                          <TableHeadCell>Source</TableHeadCell>
                          <TableHeadCell>Format</TableHeadCell>
                          <TableHeadCell>Items</TableHeadCell>
                          <TableHeadCell>Details</TableHeadCell>
                          <TableHeadCell>
                            <span className="sr-only">Actions</span>
                          </TableHeadCell>
                        </TableRow>
                      </TableHead>
                      <TableBody className="divide-y divide-gray-200 dark:divide-neutral-800">
                        {feeds.map((feed) => {
                          const detectedSummary = formatDetectedColumns(feed.detectedColumns);
                          const feedFormat = (feed.format ?? "xml").toUpperCase();
                          const isApi = feed.source === "api";
                          const apiStatus = isApi
                            ? statusBadgeMeta(true, feed.status ?? "ok")
                            : null;
                          return (
                            <TableRow
                              key={feed.feedId}
                              className="bg-white dark:border-neutral-800 dark:bg-black"
                            >
                              <TableCell className="whitespace-nowrap">
                                <div className="font-semibold text-gray-900 dark:text-neutral-100">
                                  {feed.supplierName}
                                </div>
                                <div className="font-mono text-xs text-gray-500 dark:text-neutral-400">
                                  {feed.name}
                                </div>
                              </TableCell>
                              <TableCell>
                                <Badge
                                  color={
                                    isApi ? "indigo" : feed.source === "local" ? "info" : "purple"
                                  }
                                  size="xs"
                                >
                                  {feed.source}
                                </Badge>
                              </TableCell>
                              <TableCell>
                                <Badge
                                  color={
                                    feedFormat === "CSV"
                                      ? "success"
                                      : feedFormat === "API"
                                        ? "indigo"
                                        : "gray"
                                  }
                                  size="xs"
                                >
                                  {feedFormat}
                                </Badge>
                              </TableCell>
                              <TableCell className="whitespace-nowrap">
                                {feed.itemCount.toLocaleString()}
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-wrap items-center gap-1.5">
                                  {apiStatus && (
                                    <Badge color={apiStatus.color} size="xs">
                                      {apiStatus.label}
                                    </Badge>
                                  )}
                                  {isApi && feed.authConfigured && (
                                    <Badge color="success" size="xs">
                                      Auth configured
                                    </Badge>
                                  )}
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
                                {detectedSummary && (
                                  <div className="mt-1 text-[11px] text-gray-500 dark:text-neutral-400">
                                    Columns: {detectedSummary}
                                  </div>
                                )}
                                {isApi && feed.lastError && (
                                  <div className="mt-1 text-[11px] text-red-600 dark:text-red-400">
                                    {feed.lastError}
                                  </div>
                                )}
                              </TableCell>
                              <TableCell>
                                {feed.source !== "local" && !isApi && (
                                  <Button
                                    size="xs"
                                    color="light"
                                    disabled={busy}
                                    onClick={() => handleRemoveFeed(feed.feedId, feed.name)}
                                  >
                                    Remove
                                  </Button>
                                )}
                              </TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </div>
                )}
              </div>

              <div className="grid grid-cols-1 gap-4 border-t border-gray-200 pt-4 dark:border-neutral-800 md:grid-cols-2">
                <div>
                  <Label htmlFor="xml-supplier-override" className="mb-1 block">
                    Supplier name (optional override)
                  </Label>
                  <TextInput
                    id="xml-supplier-override"
                    placeholder="Auto-detected if blank"
                    value={supplierName}
                    onChange={(e) => setSupplierName(e.target.value)}
                    disabled={busy}
                  />
                </div>

                <div>
                  <Label htmlFor="xml-file-upload" className="mb-1 block">
                    Upload supplier .xml or .csv file(s)
                  </Label>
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

              <form
                onSubmit={handleUrlImport}
                className="space-y-2 border-t border-gray-200 pt-4 dark:border-neutral-800"
              >
                <Label htmlFor="xml-url-input">Import from Feed URL (XML or CSV)</Label>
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
            </div>
          </TabItem>

          <TabItem title={connectorsTabTitle}>
            <div className="space-y-5 pt-2">
              {connectorError && (
                <Alert color="failure" onDismiss={() => setConnectorError(null)}>
                  {connectorError}
                </Alert>
              )}
              {connectorNotice && (
                <Alert color="success" onDismiss={() => setConnectorNotice(null)}>
                  {connectorNotice}
                </Alert>
              )}

              <div className="space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h3 className="text-sm font-semibold text-gray-800 dark:text-neutral-200">
                      Configured REST/JSON Connectors
                    </h3>
                    <p className="text-xs text-gray-500 dark:text-neutral-400">
                      API credentials are never saved in ReOrder or sent to the browser. Reference a
                      server environment variable named{" "}
                      <span className="font-mono">SUPPLIER_API_*</span>.
                    </p>
                  </div>
                  <Button
                    size="xs"
                    color="light"
                    disabled={connectorsLoading}
                    onClick={() => void loadConnectors()}
                  >
                    Reload List
                  </Button>
                </div>

                {connectorsLoading && !connectorsLoaded ? (
                  <div
                    role="status"
                    aria-label="Loading API connectors"
                    className="flex items-center justify-center rounded-lg border border-gray-200 p-6 dark:border-neutral-800"
                  >
                    <Spinner size="md" />
                    <span className="ml-2 text-sm text-gray-600 dark:text-neutral-300">
                      Loading connectors...
                    </span>
                  </div>
                ) : connectors.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-gray-300 p-4 text-center text-sm text-gray-500 dark:border-neutral-800 dark:text-neutral-400">
                    No REST API connectors configured yet.
                  </div>
                ) : (
                  <div className="overflow-x-auto rounded-lg border border-gray-200 dark:border-neutral-800">
                    <Table hoverable>
                      <TableHead>
                        <TableRow>
                          <TableHeadCell>Connector</TableHeadCell>
                          <TableHeadCell>Status</TableHeadCell>
                          <TableHeadCell>Auth</TableHeadCell>
                          <TableHeadCell>Items</TableHeadCell>
                          <TableHeadCell>Last Refresh</TableHeadCell>
                          <TableHeadCell>Actions</TableHeadCell>
                        </TableRow>
                      </TableHead>
                      <TableBody className="divide-y divide-gray-200 dark:divide-neutral-800">
                        {connectors.map((conn) => {
                          const meta = statusBadgeMeta(conn.enabled, conn.status);
                          const isRefreshing = refreshingConnectorId === conn.id;
                          return (
                            <TableRow
                              key={conn.id}
                              className="bg-white dark:border-neutral-800 dark:bg-black"
                            >
                              <TableCell>
                                <div className="font-semibold text-gray-900 dark:text-neutral-100">
                                  {conn.name}
                                </div>
                                <div className="text-xs text-gray-600 dark:text-neutral-300">
                                  {conn.supplierName}
                                </div>
                                <div className="max-w-xs truncate font-mono text-[11px] text-gray-500 dark:text-neutral-400">
                                  {formatEndpointDisplay(conn.endpointUrl)}
                                </div>
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-col items-start gap-1">
                                  <Badge color={meta.color} size="xs">
                                    {meta.label}
                                  </Badge>
                                  {conn.lastError && (
                                    <span className="max-w-xs text-[11px] text-red-600 dark:text-red-400">
                                      {conn.lastError}
                                    </span>
                                  )}
                                </div>
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-col items-start gap-1">
                                  {conn.authMode === "none" ? (
                                    <Badge color="gray" size="xs">
                                      No auth
                                    </Badge>
                                  ) : conn.authConfigured ? (
                                    <Badge color="success" size="xs">
                                      Auth configured
                                    </Badge>
                                  ) : (
                                    <Badge color="warning" size="xs">
                                      Env missing
                                    </Badge>
                                  )}
                                  {conn.authEnvVar && (
                                    <span className="font-mono text-[11px] text-gray-500 dark:text-neutral-400">
                                      {conn.authEnvVar}
                                    </span>
                                  )}
                                </div>
                              </TableCell>
                              <TableCell className="whitespace-nowrap">
                                {conn.itemCount.toLocaleString()}
                              </TableCell>
                              <TableCell className="whitespace-nowrap text-xs">
                                <div>{formatRefreshTime(conn.lastRefreshAt)}</div>
                                <div className="mt-1">
                                  <Badge color="gray" size="xs">
                                    TTL {conn.cacheTtlSeconds}s
                                  </Badge>
                                </div>
                              </TableCell>
                              <TableCell>
                                <div className="flex flex-wrap gap-1.5">
                                  <Button
                                    size="xs"
                                    color="blue"
                                    disabled={
                                      !conn.enabled ||
                                      isRefreshing ||
                                      busy ||
                                      refreshingConnectorId !== null
                                    }
                                    onClick={() => void handleRefreshConnector(conn)}
                                    aria-label={`Refresh ${conn.name}`}
                                  >
                                    {isRefreshing ? (
                                      <>
                                        <Spinner size="xs" className="mr-1.5" />
                                        Refreshing
                                      </>
                                    ) : (
                                      "Refresh"
                                    )}
                                  </Button>
                                  <Button
                                    size="xs"
                                    color="light"
                                    disabled={busy || savingConnector}
                                    onClick={() => handleEditConnector(conn)}
                                    aria-label={`Edit ${conn.name}`}
                                  >
                                    Edit
                                  </Button>
                                  <Button
                                    size="xs"
                                    color="failure"
                                    disabled={busy || isRefreshing}
                                    onClick={() =>
                                      setPendingAction({
                                        type: "delete_connector",
                                        connectorId: conn.id,
                                        connectorName: conn.name,
                                      })
                                    }
                                    aria-label={`Delete ${conn.name}`}
                                  >
                                    Delete
                                  </Button>
                                </div>
                              </TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </div>
                )}
              </div>

              <form
                onSubmit={(e) => void handleSaveConnector(e)}
                className="space-y-4 rounded-lg border border-gray-200 p-4 dark:border-neutral-800"
              >
                <div className="flex items-center justify-between">
                  <h4 className="text-sm font-semibold text-gray-800 dark:text-neutral-200">
                    {editingConnectorId ? "Edit REST API Connector" : "Add REST API Connector"}
                  </h4>
                  {editingConnectorId && (
                    <Button size="xs" color="light" onClick={handleCancelEdit}>
                      Cancel Edit
                    </Button>
                  )}
                </div>

                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  <div>
                    <Label htmlFor="conn-name" className="mb-1 block">
                      Connector Name
                    </Label>
                    <TextInput
                      id="conn-name"
                      placeholder="e.g. Syntech Live API"
                      value={connectorForm.name}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({ ...prev, name: e.target.value }))
                      }
                      disabled={savingConnector}
                      required
                    />
                  </div>
                  <div>
                    <Label htmlFor="conn-supplier" className="mb-1 block">
                      Supplier Name
                    </Label>
                    <TextInput
                      id="conn-supplier"
                      placeholder="e.g. Syntech"
                      value={connectorForm.supplierName}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({ ...prev, supplierName: e.target.value }))
                      }
                      disabled={savingConnector}
                      required
                    />
                  </div>
                  <div className="md:col-span-2">
                    <Label htmlFor="conn-url" className="mb-1 block">
                      Endpoint URL
                    </Label>
                    <TextInput
                      id="conn-url"
                      type="url"
                      placeholder="https://api.supplier.example/v1/products"
                      value={connectorForm.endpointUrl}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({ ...prev, endpointUrl: e.target.value }))
                      }
                      disabled={savingConnector}
                      required
                    />
                  </div>
                  <div>
                    <Label htmlFor="conn-items-path" className="mb-1 block">
                      Items JSON Path (optional)
                    </Label>
                    <TextInput
                      id="conn-items-path"
                      placeholder="e.g. data.items (blank if top-level array)"
                      value={connectorForm.itemsPath}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({ ...prev, itemsPath: e.target.value }))
                      }
                      disabled={savingConnector}
                    />
                  </div>
                  <div>
                    <Label htmlFor="conn-ttl" className="mb-1 block">
                      Cache TTL (seconds)
                    </Label>
                    <TextInput
                      id="conn-ttl"
                      type="number"
                      min={10}
                      max={86400}
                      value={connectorForm.cacheTtlSeconds}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({
                          ...prev,
                          cacheTtlSeconds: e.target.value,
                        }))
                      }
                      disabled={savingConnector}
                    />
                  </div>
                  <div>
                    <Label htmlFor="conn-auth-mode" className="mb-1 block">
                      Auth Mode
                    </Label>
                    <Select
                      id="conn-auth-mode"
                      value={connectorForm.authMode}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({
                          ...prev,
                          authMode: e.target.value as ConnectorAuthMode,
                        }))
                      }
                      disabled={savingConnector}
                    >
                      <option value="none">None</option>
                      <option value="bearer">Bearer Token (env var)</option>
                      <option value="api_key_header">API Key Header (env var)</option>
                      <option value="basic">Basic Auth (env var user:pass)</option>
                    </Select>
                  </div>
                  {connectorForm.authMode !== "none" && (
                    <div>
                      <Label htmlFor="conn-auth-env" className="mb-1 block">
                        Auth Environment Variable Name
                      </Label>
                      <TextInput
                        id="conn-auth-env"
                        placeholder="SUPPLIER_API_SYNTECH_TOKEN"
                        value={connectorForm.authEnvVar}
                        onChange={(e) =>
                          setConnectorForm((prev) => ({
                            ...prev,
                            authEnvVar: e.target.value.toUpperCase(),
                          }))
                        }
                        disabled={savingConnector}
                      />
                      <HelperText>
                        {connectorForm.authMode === "basic"
                          ? "Server env var value format: username:password"
                          : "Referenced by name only; secret value stays on the server."}
                      </HelperText>
                    </div>
                  )}
                  {connectorForm.authMode === "api_key_header" && (
                    <div>
                      <Label htmlFor="conn-auth-header" className="mb-1 block">
                        API Key Header Name
                      </Label>
                      <TextInput
                        id="conn-auth-header"
                        placeholder="X-API-Key"
                        value={connectorForm.authHeaderName}
                        onChange={(e) =>
                          setConnectorForm((prev) => ({
                            ...prev,
                            authHeaderName: e.target.value,
                          }))
                        }
                        disabled={savingConnector}
                      />
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <Checkbox
                      id="conn-enabled"
                      checked={connectorForm.enabled}
                      onChange={(e) =>
                        setConnectorForm((prev) => ({ ...prev, enabled: e.target.checked }))
                      }
                      disabled={savingConnector}
                    />
                    <Label htmlFor="conn-enabled">Connector enabled</Label>
                  </div>
                  <Button
                    type="button"
                    size="xs"
                    color="light"
                    onClick={() => setShowFieldMapping((prev) => !prev)}
                  >
                    {showFieldMapping ? "Hide Field Mapping" : "Show Field Mapping"}
                  </Button>
                </div>

                {showFieldMapping && (
                  <div className="grid grid-cols-1 gap-3 border-t border-gray-200 pt-3 dark:border-neutral-800 md:grid-cols-3">
                    {MAPPING_FIELDS.map((field) => (
                      <div key={field.key}>
                        <Label htmlFor={`conn-map-${field.key}`} className="mb-1 block text-xs">
                          {field.label}
                        </Label>
                        <TextInput
                          id={`conn-map-${field.key}`}
                          sizing="sm"
                          placeholder={field.placeholder}
                          value={connectorForm.fieldMapping[field.key] ?? ""}
                          onChange={(e) =>
                            setConnectorForm((prev) => ({
                              ...prev,
                              fieldMapping: {
                                ...prev.fieldMapping,
                                [field.key]: e.target.value,
                              },
                            }))
                          }
                          disabled={savingConnector}
                        />
                      </div>
                    ))}
                  </div>
                )}

                <div className="flex justify-end gap-2">
                  <Button type="submit" color="blue" disabled={savingConnector}>
                    {savingConnector ? (
                      <>
                        <Spinner size="xs" className="mr-1.5" />
                        Saving...
                      </>
                    ) : editingConnectorId ? (
                      "Save Connector"
                    ) : (
                      "Add Connector"
                    )}
                  </Button>
                </div>
              </form>
            </div>
          </TabItem>
        </Tabs>
      </ModalBody>
      <ModalFooter>
        <Button color="light" onClick={onClose}>
          Close
        </Button>
      </ModalFooter>

      <ConfirmDatasetResetModal
        open={pendingAction !== null}
        onClose={() => !busy && setPendingAction(null)}
        onConfirm={() => void executePendingAction()}
        busy={busy}
        totalOverrideCount={totalOverrideCount}
        actionTitle={
          pendingAction?.type === "remove"
            ? "Remove Supplier Feed & Reset"
            : pendingAction?.type === "delete_connector"
              ? "Delete API Connector & Reset"
              : pendingAction?.type === "refresh_connector"
                ? "Refresh API Connector & Reset"
                : pendingAction?.type === "update_connector"
                  ? "Update API Connector & Reset"
                  : "Update Supplier Feed & Reset"
        }
        actionDetail={
          pendingAction?.type === "upload"
            ? `Uploading ${pendingAction.files.length} feed file(s) will update supplier matches.`
            : pendingAction?.type === "url"
              ? "Importing this supplier feed URL will update supplier matches."
              : pendingAction?.type === "remove"
                ? `Removing "${pendingAction.feedName}" will update supplier matches.`
                : pendingAction?.type === "delete_connector"
                  ? `Deleting "${pendingAction.connectorName}" will remove its cached items and update supplier matches.`
                  : pendingAction?.type === "refresh_connector"
                    ? `Refreshing "${pendingAction.connector.name}" will update supplier matches and reset local quantity overrides.`
                    : pendingAction?.type === "update_connector"
                      ? `Updating "${pendingAction.connectorName}" will clear its cached items and update supplier matches.`
                      : ""
        }
        confirmButtonLabel={
          pendingAction?.type === "remove"
            ? "Remove & Reset All"
            : pendingAction?.type === "delete_connector"
              ? "Delete & Reset All"
              : pendingAction?.type === "refresh_connector"
                ? "Refresh & Reset All"
                : pendingAction?.type === "update_connector"
                  ? "Update & Reset All"
                  : "Apply Feed & Reset All"
        }
      />
    </Modal>
  );
}
