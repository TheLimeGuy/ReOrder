import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Label,
  Modal,
  Select,
  Spinner,
  TextInput,
  ToggleSwitch,
} from "flowbite-react";
import { extractApiError } from "../lib/apiError";
import {
  StockImportDefaults,
  StockImportDefaultsResponse,
} from "../types/orders";

interface StockImportDefaultsModalProps {
  open: boolean;
  onClose: () => void;
  onSaved?: () => void;
}

const EMPTY_DEFAULTS: StockImportDefaults = {
  includeHeaderRow: false,
  unit: "",
  group: "",
  defaultCategory: "",
  salacc: "",
  cstacc: "",
  binloc: "",
  warant: null,
  minmargin: null,
  retailMarkupPct: null,
  taxcode: 1,
  pstruc: 1,
  serialno: "Y",
  itemtype: "0",
  negative: "N",
  pricelist: "Y",
  seclevel: "0",
  weblist: "Y",
  multiples: "N",
  pomultiple: "N",
  levytype: "A",
  supplierCodes: {},
};

export function StockImportDefaultsModal({
  open,
  onClose,
  onSaved,
}: StockImportDefaultsModalProps) {
  const [form, setForm] = useState<StockImportDefaults>(EMPTY_DEFAULTS);
  const [categories, setCategories] = useState<string[]>([]);
  const [knownSuppliers, setKnownSuppliers] = useState<
    Array<{ supplierKey: string; supplierDisplay: string }>
  >([]);
  const [customSupplierName, setCustomSupplierName] = useState("");
  const [customSuppCode, setCustomSuppCode] = useState("");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [warantDraft, setWarantDraft] = useState("");
  const [minmarginDraft, setMinmarginDraft] = useState("");
  const [markupDraft, setMarkupDraft] = useState("");
  const [taxcodeDraft, setTaxcodeDraft] = useState("1");
  const [pstrucDraft, setPstrucDraft] = useState("1");

  const syncNumericDrafts = (defaults: StockImportDefaults) => {
    setWarantDraft(defaults.warant !== null ? String(defaults.warant) : "");
    setMinmarginDraft(
      defaults.minmargin !== null ? String(defaults.minmargin) : ""
    );
    setMarkupDraft(
      defaults.retailMarkupPct !== null ? String(defaults.retailMarkupPct) : ""
    );
    setTaxcodeDraft(String(defaults.taxcode));
    setPstrucDraft(String(defaults.pstruc));
  };

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setError(null);
    setSavedMsg(null);
    setLoading(true);
    fetch("/api/stock-import/defaults", {
      credentials: "same-origin",
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) {
          throw await extractApiError(
            res,
            `Failed to load defaults (${res.status})`
          );
        }
        return (await res.json()) as StockImportDefaultsResponse;
      })
      .then((data) => {
        if (controller.signal.aborted) return;
        setForm(data.defaults);
        syncNumericDrafts(data.defaults);
        setCategories(data.categories || []);
        setKnownSuppliers(data.knownSuppliers || []);
      })
      .catch((err) => {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Failed to load defaults");
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [open]);

  const parseBoundedNumber = (
    raw: string,
    opts: { min: number; max?: number; integer?: boolean; nullable?: boolean; fallback: number }
  ): number | null => {
    const trimmed = raw.trim();
    if (trimmed === "") {
      return opts.nullable ? null : opts.fallback;
    }
    const num = Number(trimmed);
    if (!Number.isFinite(num)) {
      return opts.nullable ? null : opts.fallback;
    }
    const normalized = opts.integer ? Math.round(num) : num;
    const clampedMin = Math.max(opts.min, normalized);
    return opts.max !== undefined ? Math.min(opts.max, clampedMin) : clampedMin;
  };

  const handleSave = async () => {
    const sanitizedForm: StockImportDefaults = {
      ...form,
      warant: parseBoundedNumber(warantDraft, {
        min: 0,
        integer: true,
        nullable: true,
        fallback: 0,
      }),
      minmargin: parseBoundedNumber(minmarginDraft, {
        min: 0,
        nullable: true,
        fallback: 0,
      }),
      retailMarkupPct: parseBoundedNumber(markupDraft, {
        min: 0,
        nullable: true,
        fallback: 0,
      }),
      taxcode:
        parseBoundedNumber(taxcodeDraft, {
          min: 0,
          max: 24,
          integer: true,
          fallback: 1,
        }) ?? 1,
      pstruc:
        parseBoundedNumber(pstrucDraft, {
          min: 0,
          max: 50,
          integer: true,
          fallback: 1,
        }) ?? 1,
    };
    setForm(sanitizedForm);
    syncNumericDrafts(sanitizedForm);

    setSaving(true);
    setError(null);
    setSavedMsg(null);
    try {
      const res = await fetch("/api/stock-import/defaults", {
        method: "PUT",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sanitizedForm),
      });
      if (!res.ok) {
        throw await extractApiError(
          res,
          `Failed to save defaults (${res.status})`
        );
      }
      const data: { defaults: StockImportDefaults } = await res.json();
      setForm(data.defaults);
      syncNumericDrafts(data.defaults);
      setSavedMsg("Saved Fincon Stock Import defaults.");
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save defaults");
    } finally {
      setSaving(false);
    }
  };

  const setSupplierCode = (
    supplierKey: string,
    supplierDisplay: string,
    suppCode: string
  ) => {
    const cleaned = suppCode.toUpperCase().slice(0, 6);
    setForm((prev) => {
      const nextCodes = { ...prev.supplierCodes };
      if (!cleaned.trim()) {
        delete nextCodes[supplierKey];
      } else {
        nextCodes[supplierKey] = { supplierDisplay, suppCode: cleaned };
      }
      return { ...prev, supplierCodes: nextCodes };
    });
  };

  const handleAddCustomSupplier = () => {
    const name = customSupplierName.trim();
    const code = customSuppCode.trim().toUpperCase().slice(0, 6);
    if (!name || !code) return;
    const key = name.toLowerCase().replace(/[^a-z0-9]+/g, "") || "custom";
    setSupplierCode(key, name, code);
    if (!knownSuppliers.some((s) => s.supplierKey === key)) {
      setKnownSuppliers((prev) =>
        [...prev, { supplierKey: key, supplierDisplay: name }].sort((a, b) =>
          a.supplierDisplay.localeCompare(b.supplierDisplay)
        )
      );
    }
    setCustomSupplierName("");
    setCustomSuppCode("");
  };

  const exampleCost = 1000;
  const exampleRetail =
    form.retailMarkupPct !== null && form.retailMarkupPct >= 0
      ? (exampleCost * (1 + form.retailMarkupPct / 100)).toFixed(4)
      : "—";

  const supplierRows = [
    ...knownSuppliers,
    ...Object.entries(form.supplierCodes)
      .filter(([k]) => !knownSuppliers.some((s) => s.supplierKey === k))
      .map(([k, v]) => ({
        supplierKey: k,
        supplierDisplay: v.supplierDisplay || k,
      })),
  ];

  return (
    <Modal show={open} onClose={() => !saving && onClose()} size="2xl">
      <Modal.Header>Fincon Stock Import Defaults</Modal.Header>
      <Modal.Body className="max-h-[75vh] space-y-5 overflow-y-auto">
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
            <Spinner size="lg" />
          </div>
        ) : (
          <>
            <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-3 text-xs text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-200">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <strong>Fincon Accounting CSV Format:</strong> Windows-1252
                  (ANSI), CRLF, 54 columns matching{" "}
                  <code>StockImportTemplate.xlsx</code>. Fincon expects{" "}
                  <strong>no header row</strong> by default.
                </div>
                <ToggleSwitch
                  checked={form.includeHeaderRow}
                  label="Include header row"
                  onChange={(v) =>
                    setForm((prev) => ({ ...prev, includeHeaderRow: v }))
                  }
                />
              </div>
            </div>

            <div className="space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                ERP Account &amp; Pricing Defaults
              </h3>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
                <div>
                  <Label htmlFor="si-unit" value="UNIT (max 2)" />
                  <TextInput
                    id="si-unit"
                    sizing="sm"
                    maxLength={2}
                    placeholder="EA"
                    value={form.unit}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        unit: e.target.value.toUpperCase().slice(0, 2),
                      }))
                    }
                  />
                </div>
                <div>
                  <Label htmlFor="si-group" value="GROUP (max 6)" />
                  <TextInput
                    id="si-group"
                    sizing="sm"
                    maxLength={6}
                    value={form.group}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        group: e.target.value.toUpperCase().slice(0, 6),
                      }))
                    }
                  />
                </div>
                <div>
                  <Label
                    htmlFor="si-cat"
                    value="Default CATEGORY (max 3)"
                  />
                  <TextInput
                    id="si-cat"
                    sizing="sm"
                    maxLength={3}
                    list="fincon-cat-options"
                    placeholder="UNI"
                    value={form.defaultCategory}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        defaultCategory: e.target.value
                          .toUpperCase()
                          .slice(0, 3),
                      }))
                    }
                  />
                  <datalist id="fincon-cat-options">
                    {categories.map((c) => (
                      <option key={c} value={c} />
                    ))}
                  </datalist>
                </div>
                <div>
                  <Label htmlFor="si-salacc" value="SALACC (max 6)" />
                  <TextInput
                    id="si-salacc"
                    sizing="sm"
                    maxLength={6}
                    value={form.salacc}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        salacc: e.target.value.toUpperCase().slice(0, 6),
                      }))
                    }
                  />
                </div>
                <div>
                  <Label htmlFor="si-cstacc" value="CSTACC (max 6)" />
                  <TextInput
                    id="si-cstacc"
                    sizing="sm"
                    maxLength={6}
                    value={form.cstacc}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        cstacc: e.target.value.toUpperCase().slice(0, 6),
                      }))
                    }
                  />
                </div>
                <div>
                  <Label htmlFor="si-binloc" value="BINLOC (max 25)" />
                  <TextInput
                    id="si-binloc"
                    sizing="sm"
                    maxLength={25}
                    value={form.binloc}
                    onChange={(e) =>
                      setForm((p) => ({
                        ...p,
                        binloc: e.target.value.toUpperCase().slice(0, 25),
                      }))
                    }
                  />
                </div>
                <div>
                  <Label htmlFor="si-warant" value="WARANT (months)" />
                  <TextInput
                    id="si-warant"
                    sizing="sm"
                    type="number"
                    min={0}
                    step={1}
                    placeholder="12"
                    value={warantDraft}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0)) {
                        return;
                      }
                      setWarantDraft(raw);
                      setForm((p) => ({
                        ...p,
                        warant:
                          raw.trim() === ""
                            ? null
                            : Math.max(0, Math.round(Number(raw))),
                      }));
                    }}
                    onBlur={() => {
                      const val = parseBoundedNumber(warantDraft, {
                        min: 0,
                        integer: true,
                        nullable: true,
                        fallback: 0,
                      });
                      setWarantDraft(val !== null ? String(val) : "");
                      setForm((p) => ({ ...p, warant: val }));
                    }}
                  />
                </div>
                <div>
                  <Label htmlFor="si-minmargin" value="MINMARGIN (%)" />
                  <TextInput
                    id="si-minmargin"
                    sizing="sm"
                    type="number"
                    step="0.01"
                    min={0}
                    value={minmarginDraft}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0)) {
                        return;
                      }
                      setMinmarginDraft(raw);
                      setForm((p) => ({
                        ...p,
                        minmargin:
                          raw.trim() === "" ? null : Math.max(0, Number(raw)),
                      }));
                    }}
                    onBlur={() => {
                      const val = parseBoundedNumber(minmarginDraft, {
                        min: 0,
                        nullable: true,
                        fallback: 0,
                      });
                      setMinmarginDraft(val !== null ? String(val) : "");
                      setForm((p) => ({ ...p, minmargin: val }));
                    }}
                  />
                </div>
                <div>
                  <Label
                    htmlFor="si-markup"
                    value="Retail Markup % (RETAILA-F)"
                  />
                  <TextInput
                    id="si-markup"
                    sizing="sm"
                    type="number"
                    step="0.01"
                    min={0}
                    placeholder="e.g. 35"
                    value={markupDraft}
                    onChange={(e) => {
                      const raw = e.target.value;
                      if (raw !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0)) {
                        return;
                      }
                      setMarkupDraft(raw);
                      setForm((p) => ({
                        ...p,
                        retailMarkupPct:
                          raw.trim() === "" ? null : Math.max(0, Number(raw)),
                      }));
                    }}
                    onBlur={() => {
                      const val = parseBoundedNumber(markupDraft, {
                        min: 0,
                        nullable: true,
                        fallback: 0,
                      });
                      setMarkupDraft(val !== null ? String(val) : "");
                      setForm((p) => ({ ...p, retailMarkupPct: val }));
                    }}
                  />
                </div>
              </div>
              <div className="text-[11px] text-gray-500 dark:text-neutral-400">
                Retail preview: Cost <code>1000.0000</code> →{" "}
                <code>RETAILA–RETAILF = {exampleRetail}</code>
              </div>
            </div>

            <div className="space-y-2 border-t border-gray-200 pt-4 dark:border-neutral-800">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-neutral-400">
                Supplier Account Codes (SUPPCODE, max 6)
              </h3>
              <div className="max-h-44 space-y-2 overflow-y-auto pr-1">
                {supplierRows.map((sup) => (
                  <div
                    key={sup.supplierKey}
                    className="flex items-center justify-between gap-2 text-xs"
                  >
                    <span className="truncate font-medium text-gray-800 dark:text-neutral-200">
                      {sup.supplierDisplay}
                    </span>
                    <TextInput
                      sizing="sm"
                      className="w-28 font-mono"
                      maxLength={6}
                      placeholder="CODE"
                      aria-label={`Supplier code for ${sup.supplierDisplay}`}
                      value={
                        form.supplierCodes[sup.supplierKey]?.suppCode ?? ""
                      }
                      onChange={(e) =>
                        setSupplierCode(
                          sup.supplierKey,
                          sup.supplierDisplay,
                          e.target.value
                        )
                      }
                    />
                  </div>
                ))}
              </div>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <TextInput
                  sizing="sm"
                  className="min-w-[160px] flex-1"
                  placeholder="Add supplier name..."
                  aria-label="New supplier name"
                  value={customSupplierName}
                  onChange={(e) => setCustomSupplierName(e.target.value)}
                />
                <TextInput
                  sizing="sm"
                  className="w-24 font-mono"
                  maxLength={6}
                  placeholder="CODE"
                  aria-label="New supplier code"
                  value={customSuppCode}
                  onChange={(e) =>
                    setCustomSuppCode(e.target.value.toUpperCase().slice(0, 6))
                  }
                />
                <Button
                  size="xs"
                  color="light"
                  onClick={handleAddCustomSupplier}
                >
                  Add
                </Button>
              </div>
            </div>

            <div className="border-t border-gray-200 pt-3 dark:border-neutral-800">
              <button
                type="button"
                onClick={() => setShowAdvanced((v) => !v)}
                className="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
              >
                {showAdvanced
                  ? "Hide Advanced Template Flags"
                  : "Show Advanced Template Flags"}
              </button>

              {showAdvanced && (
                <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div>
                    <Label htmlFor="si-taxcode" value="TAXCODE (0-24)" />
                    <TextInput
                      id="si-taxcode"
                      sizing="sm"
                      type="number"
                      min={0}
                      max={24}
                      step={1}
                      value={taxcodeDraft}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0)) {
                          return;
                        }
                        setTaxcodeDraft(raw);
                        if (raw.trim() !== "") {
                          const clamped =
                            parseBoundedNumber(raw, {
                              min: 0,
                              max: 24,
                              integer: true,
                              fallback: 1,
                            }) ?? 1;
                          setForm((p) => ({ ...p, taxcode: clamped }));
                        }
                      }}
                      onBlur={() => {
                        const clamped =
                          parseBoundedNumber(taxcodeDraft, {
                            min: 0,
                            max: 24,
                            integer: true,
                            fallback: 0,
                          }) ?? 0;
                        setTaxcodeDraft(String(clamped));
                        setForm((p) => ({ ...p, taxcode: clamped }));
                      }}
                    />
                  </div>
                  <div>
                    <Label htmlFor="si-pstruc" value="PSTRUC (0-50)" />
                    <TextInput
                      id="si-pstruc"
                      sizing="sm"
                      type="number"
                      min={0}
                      max={50}
                      step={1}
                      value={pstrucDraft}
                      onChange={(e) => {
                        const raw = e.target.value;
                        if (raw !== "" && (!Number.isFinite(Number(raw)) || Number(raw) < 0)) {
                          return;
                        }
                        setPstrucDraft(raw);
                        if (raw.trim() !== "") {
                          const clamped =
                            parseBoundedNumber(raw, {
                              min: 0,
                              max: 50,
                              integer: true,
                              fallback: 1,
                            }) ?? 1;
                          setForm((p) => ({ ...p, pstruc: clamped }));
                        }
                      }}
                      onBlur={() => {
                        const clamped =
                          parseBoundedNumber(pstrucDraft, {
                            min: 0,
                            max: 50,
                            integer: true,
                            fallback: 0,
                          }) ?? 0;
                        setPstrucDraft(String(clamped));
                        setForm((p) => ({ ...p, pstruc: clamped }));
                      }}
                    />
                  </div>
                  <div>
                    <Label htmlFor="si-serialno" value="SERIALNO" />
                    <Select
                      id="si-serialno"
                      sizing="sm"
                      value={form.serialno}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          serialno: e.target.value as "Y" | "N",
                        }))
                      }
                    >
                      <option value="Y">Y</option>
                      <option value="N">N</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-itemtype" value="ITEMTYPE (0-5)" />
                    <Select
                      id="si-itemtype"
                      sizing="sm"
                      value={form.itemtype}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          itemtype: e.target.value as StockImportDefaults["itemtype"],
                        }))
                      }
                    >
                      {["0", "1", "2", "3", "4", "5"].map((v) => (
                        <option key={v} value={v}>
                          {v}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-negative" value="NEGATIVE" />
                    <Select
                      id="si-negative"
                      sizing="sm"
                      value={form.negative}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          negative: e.target.value as "Y" | "N",
                        }))
                      }
                    >
                      <option value="N">N</option>
                      <option value="Y">Y</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-pricelist" value="PRICELIST" />
                    <Select
                      id="si-pricelist"
                      sizing="sm"
                      value={form.pricelist}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          pricelist: e.target.value as "Y" | "N",
                        }))
                      }
                    >
                      <option value="Y">Y</option>
                      <option value="N">N</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-seclevel" value="SECLEVEL (0-9)" />
                    <Select
                      id="si-seclevel"
                      sizing="sm"
                      value={form.seclevel}
                      onChange={(e) =>
                        setForm((p) => ({ ...p, seclevel: e.target.value }))
                      }
                    >
                      {["0", "1", "2", "3", "4", "5", "6", "7", "8", "9"].map(
                        (v) => (
                          <option key={v} value={v}>
                            {v}
                          </option>
                        )
                      )}
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-weblist" value="WEBLIST" />
                    <Select
                      id="si-weblist"
                      sizing="sm"
                      value={form.weblist}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          weblist: e.target.value as "Y" | "N",
                        }))
                      }
                    >
                      <option value="Y">Y</option>
                      <option value="N">N</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-multiples" value="MULTIPLES" />
                    <Select
                      id="si-multiples"
                      sizing="sm"
                      value={form.multiples}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          multiples: e.target.value as "Y" | "N",
                        }))
                      }
                    >
                      <option value="N">N</option>
                      <option value="Y">Y</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-pomultiple" value="POMULTIPLE" />
                    <Select
                      id="si-pomultiple"
                      sizing="sm"
                      value={form.pomultiple}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          pomultiple: e.target.value as "Y" | "N",
                        }))
                      }
                    >
                      <option value="N">N</option>
                      <option value="Y">Y</option>
                    </Select>
                  </div>
                  <div>
                    <Label htmlFor="si-levytype" value="LEVYTYPE" />
                    <Select
                      id="si-levytype"
                      sizing="sm"
                      value={form.levytype}
                      onChange={(e) =>
                        setForm((p) => ({
                          ...p,
                          levytype: e.target.value as "A" | "P",
                        }))
                      }
                    >
                      <option value="A">A</option>
                      <option value="P">P</option>
                    </Select>
                  </div>
                </div>
              )}
            </div>
          </>
        )}
      </Modal.Body>
      <Modal.Footer>
        <Button color="blue" onClick={() => void handleSave()} disabled={saving || loading}>
          {saving ? "Saving..." : "Save Defaults"}
        </Button>
        <Button color="light" onClick={onClose} disabled={saving}>
          Close
        </Button>
      </Modal.Footer>
    </Modal>
  );
}
