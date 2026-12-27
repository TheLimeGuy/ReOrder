import { useEffect, useMemo, useState } from "react";
import {
  Alert,
  Badge,
  Button,
  Label,
  Modal,
  ModalBody,
  ModalFooter,
  ModalHeader,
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
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import { calculatePreviewPrice, formatZarPrice, ROUNDING_MODE_OPTIONS } from "../lib/pricingFormat";
import { PricingRoundingMode, PricingSettings, PricingSettingsResponse } from "../types/pricing";

interface PricingSettingsModalProps {
  open: boolean;
  onClose: () => void;
  onSaved: () => void;
}

const DEFAULT_SETTINGS: PricingSettings = {
  vatPct: 15,
  defaultMarginPct: 25,
  categoryMargins: {},
  roundingMode: "exact",
};

function parsePctDraft(raw: string, min: number, max: number, label: string): number {
  const trimmed = raw.trim();
  if (!trimmed) {
    throw new Error(`${label} is required.`);
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num < min || num > max) {
    throw new Error(`${label} must be a number between ${min} and ${max}.`);
  }
  return Math.round(num * 10000) / 10000;
}

export function PricingSettingsModal({ open, onClose, onSaved }: PricingSettingsModalProps) {
  const [vatDraft, setVatDraft] = useState(String(DEFAULT_SETTINGS.vatPct));
  const [defaultMarginDraft, setDefaultMarginDraft] = useState(
    String(DEFAULT_SETTINGS.defaultMarginPct)
  );
  const [roundingMode, setRoundingMode] = useState<PricingRoundingMode>(
    DEFAULT_SETTINGS.roundingMode
  );
  const [knownCategories, setKnownCategories] = useState<string[]>([]);
  const [categoryDrafts, setCategoryDrafts] = useState<Record<string, string>>({});
  const [newCatCode, setNewCatCode] = useState("");
  const [newCatMargin, setNewCatMargin] = useState("");
  const [loading, setLoading] = useState(open);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [prevOpen, setPrevOpen] = useState(open);

  if (open !== prevOpen) {
    setPrevOpen(open);
    if (open) {
      setLoading(true);
      setError(null);
      setSavedMsg(null);
    }
  }

  const applyServerSettings = (settings: PricingSettings, categories: string[]) => {
    setVatDraft(String(settings.vatPct));
    setDefaultMarginDraft(String(settings.defaultMarginPct));
    setRoundingMode(settings.roundingMode);
    const mergedCats = Array.from(
      new Set([...categories, ...Object.keys(settings.categoryMargins)])
    ).sort((a, b) => a.localeCompare(b));
    setKnownCategories(mergedCats);
    const drafts: Record<string, string> = {};
    for (const [cat, pct] of Object.entries(settings.categoryMargins)) {
      drafts[cat] = String(pct);
    }
    setCategoryDrafts(drafts);
  };

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    apiFetch("/api/pricing/settings", { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          throw await extractApiError(res, `Failed to load pricing settings (${res.status})`);
        }
        return (await res.json()) as PricingSettingsResponse;
      })
      .then((data) => {
        if (controller.signal.aborted) return;
        applyServerSettings(data.settings, data.categories ?? []);
      })
      .catch((err) => {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load pricing settings");
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });

    return () => controller.abort();
  }, [open]);

  const previewNumbers = useMemo(() => {
    const vat = Number(vatDraft);
    const margin = Number(defaultMarginDraft);
    if (!Number.isFinite(vat) || vat < 0 || vat > 100) return null;
    if (!Number.isFinite(margin) || margin < 0 || margin > 500) return null;
    const exclWithMargin = 100 * (1 + margin / 100);
    const inclVat = calculatePreviewPrice(100, margin, vat, roundingMode);
    if (inclVat === null) return null;
    return { exclWithMargin, inclVat };
  }, [vatDraft, defaultMarginDraft, roundingMode]);

  const handleAddCategoryRule = () => {
    setError(null);
    const cleanCode = newCatCode.trim().toUpperCase();
    if (!cleanCode) {
      setError("Enter a category code before adding a rule.");
      return;
    }
    if (cleanCode.length > 32) {
      setError("Category code must be 32 characters or fewer.");
      return;
    }
    let parsedMargin: number;
    try {
      parsedMargin = parsePctDraft(newCatMargin, 0, 500, `Margin for ${cleanCode}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid category margin.");
      return;
    }
    setKnownCategories((prev) =>
      prev.includes(cleanCode) ? prev : [...prev, cleanCode].sort((a, b) => a.localeCompare(b))
    );
    setCategoryDrafts((prev) => ({ ...prev, [cleanCode]: String(parsedMargin) }));
    setNewCatCode("");
    setNewCatMargin("");
  };

  const handleClearCategoryRule = (category: string) => {
    setCategoryDrafts((prev) => {
      if (!(category in prev)) return prev;
      const next = { ...prev };
      delete next[category];
      return next;
    });
  };

  const handleSave = async () => {
    setError(null);
    setSavedMsg(null);
    let payload: PricingSettings;
    try {
      const vatPct = parsePctDraft(vatDraft, 0, 100, "VAT %");
      const defaultMarginPct = parsePctDraft(defaultMarginDraft, 0, 500, "Default Margin %");
      const categoryMargins: Record<string, number> = {};
      for (const [cat, raw] of Object.entries(categoryDrafts)) {
        const trimmed = raw.trim();
        if (!trimmed) continue;
        categoryMargins[cat] = parsePctDraft(trimmed, 0, 500, `Margin for ${cat}`);
      }
      payload = {
        vatPct,
        defaultMarginPct,
        categoryMargins,
        roundingMode,
      };
    } catch (err) {
      setError(err instanceof Error ? err.message : "Invalid pricing settings.");
      return;
    }

    setSaving(true);
    try {
      const res = await apiFetch("/api/pricing/settings", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!res.ok) {
        throw await extractApiError(res, `Failed to save pricing settings (${res.status})`);
      }
      const data = (await res.json()) as { settings: PricingSettings };
      applyServerSettings(data.settings, knownCategories);
      setSavedMsg("Pricing settings saved.");
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save pricing settings");
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal show={open} onClose={() => !saving && onClose()} size="2xl">
      <ModalHeader>Pricing Settings</ModalHeader>
      <ModalBody className="max-h-[75vh] space-y-5 overflow-y-auto">
        {error && (
          <Alert color="failure" onDismiss={() => setError(null)}>
            {error}
          </Alert>
        )}
        {savedMsg && (
          <Alert color="success" onDismiss={() => setSavedMsg(null)}>
            {savedMsg}
          </Alert>
        )}

        {loading ? (
          <div className="flex items-center justify-center py-8">
            <Spinner size="lg" aria-label="Loading pricing settings" />
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <Label htmlFor="pricing-vat-pct" className="mb-1 block">
                  VAT (%)
                </Label>
                <TextInput
                  id="pricing-vat-pct"
                  sizing="sm"
                  type="number"
                  min={0}
                  max={100}
                  step="0.01"
                  value={vatDraft}
                  onChange={(e) => setVatDraft(e.target.value)}
                />
              </div>

              <div>
                <Label htmlFor="pricing-default-margin" className="mb-1 block">
                  Default Margin (%)
                </Label>
                <TextInput
                  id="pricing-default-margin"
                  sizing="sm"
                  type="number"
                  min={0}
                  max={500}
                  step="0.01"
                  value={defaultMarginDraft}
                  onChange={(e) => setDefaultMarginDraft(e.target.value)}
                />
              </div>

              <div>
                <Label htmlFor="pricing-rounding-mode" className="mb-1 block">
                  Rounding Mode
                </Label>
                <Select
                  id="pricing-rounding-mode"
                  sizing="sm"
                  value={roundingMode}
                  onChange={(e) => setRoundingMode(e.target.value as PricingRoundingMode)}
                >
                  {ROUNDING_MODE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </Select>
              </div>
            </div>

            <Alert color="info">
              <div className="text-xs">
                <strong>Formula Preview (Base R100.00 excl. VAT):</strong>{" "}
                {previewNumbers ? (
                  <span>
                    {formatZarPrice(100)} → {formatZarPrice(previewNumbers.exclWithMargin)} excl.
                    VAT → <strong>{formatZarPrice(previewNumbers.inclVat)} incl. VAT</strong>
                  </span>
                ) : (
                  <span>Enter valid VAT and Default Margin values to preview.</span>
                )}
              </div>
            </Alert>

            <div className="space-y-2.5 border-t border-gray-200 pt-4 dark:border-neutral-800">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-600 dark:text-neutral-400">
                  Category Margin Overrides (%)
                </h3>
                <span className="text-xs text-gray-500 dark:text-neutral-400">
                  Leave blank to use default margin
                </span>
              </div>

              <div className="max-h-56 overflow-y-auto rounded-lg border border-gray-200 dark:border-neutral-800">
                <Table hoverable>
                  <TableHead>
                    <TableRow>
                      <TableHeadCell>Category</TableHeadCell>
                      <TableHeadCell>Margin (%)</TableHeadCell>
                      <TableHeadCell className="text-right">Action</TableHeadCell>
                    </TableRow>
                  </TableHead>
                  <TableBody className="divide-y divide-gray-200 dark:divide-neutral-800">
                    {knownCategories.length === 0 ? (
                      <TableRow>
                        <TableCell
                          colSpan={3}
                          className="text-center text-xs text-gray-500 dark:text-neutral-400"
                        >
                          No categories detected yet. Add a category rule below.
                        </TableCell>
                      </TableRow>
                    ) : (
                      knownCategories.map((cat) => {
                        const raw = categoryDrafts[cat] ?? "";
                        const hasOverride = raw.trim().length > 0;
                        return (
                          <TableRow key={cat}>
                            <TableCell>
                              <Badge color="gray" className="w-fit font-mono">
                                {cat}
                              </Badge>
                            </TableCell>
                            <TableCell>
                              <TextInput
                                sizing="sm"
                                type="number"
                                min={0}
                                max={500}
                                step="0.01"
                                className="w-36"
                                aria-label={`Margin percentage for ${cat}`}
                                placeholder={`Default (${defaultMarginDraft || "0"}%)`}
                                value={raw}
                                onChange={(e) =>
                                  setCategoryDrafts((prev) => ({
                                    ...prev,
                                    [cat]: e.target.value,
                                  }))
                                }
                              />
                            </TableCell>
                            <TableCell className="text-right">
                              {hasOverride ? (
                                <Button
                                  type="button"
                                  size="xs"
                                  color="light"
                                  onClick={() => handleClearCategoryRule(cat)}
                                >
                                  Use Default
                                </Button>
                              ) : (
                                <span className="text-xs text-gray-500 dark:text-neutral-400">
                                  Default
                                </span>
                              )}
                            </TableCell>
                          </TableRow>
                        );
                      })
                    )}
                  </TableBody>
                </Table>
              </div>

              <div className="flex flex-wrap items-end gap-2 pt-1">
                <div className="min-w-[140px] flex-1">
                  <Label htmlFor="new-pricing-cat-code" className="mb-1 block text-xs">
                    Add Category Code
                  </Label>
                  <TextInput
                    id="new-pricing-cat-code"
                    sizing="sm"
                    maxLength={32}
                    placeholder="e.g. SSD"
                    value={newCatCode}
                    onChange={(e) => setNewCatCode(e.target.value.toUpperCase())}
                  />
                </div>
                <div className="w-32">
                  <Label htmlFor="new-pricing-cat-margin" className="mb-1 block text-xs">
                    Margin (%)
                  </Label>
                  <TextInput
                    id="new-pricing-cat-margin"
                    sizing="sm"
                    type="number"
                    min={0}
                    max={500}
                    step="0.01"
                    placeholder="e.g. 22"
                    value={newCatMargin}
                    onChange={(e) => setNewCatMargin(e.target.value)}
                  />
                </div>
                <Button type="button" size="sm" color="light" onClick={handleAddCategoryRule}>
                  Add Rule
                </Button>
              </div>
            </div>
          </>
        )}
      </ModalBody>
      <ModalFooter>
        <Button color="blue" onClick={() => void handleSave()} disabled={saving || loading}>
          {saving ? "Saving..." : "Save Settings"}
        </Button>
        <Button color="light" onClick={onClose} disabled={saving}>
          Close
        </Button>
      </ModalFooter>
    </Modal>
  );
}
