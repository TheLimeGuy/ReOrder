import { FormEvent, useMemo, useState } from "react";
import {
  Accordion,
  AccordionContent,
  AccordionPanel,
  AccordionTitle,
  Alert,
  Badge,
  Button,
  Progress,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeadCell,
  TableRow,
  TextInput,
} from "flowbite-react";
import { QtyStepper } from "./QtyStepper";
import {
  buildTopUpCartItem,
  computeFreeDeliveryStatus,
  rankTopUpSuggestions,
  validateFreeDeliveryMinInput,
} from "../lib/supplierDeliveryHelpers";
import { AddToCartItemInput, ItemPendingStatus } from "../types/orders";
import { StockItem } from "../types/stock";

interface SupplierDeliveryPanelProps {
  supplierKey: string;
  supplierDisplay: string;
  currentTotal: number;
  freeDeliveryMin: number | null | undefined;
  stockItems: StockItem[];
  getPendingStatus: (itemNo: string, sku?: string) => ItemPendingStatus;
  onSaveMinimum?: (
    supplierKey: string,
    freeDeliveryMin: number | null,
    supplierDisplay?: string
  ) => Promise<void>;
  onAddToCart?: (items: AddToCartItemInput[]) => void;
  coverMonths?: number;
  busy?: boolean;
}

const MAX_SUGGESTIONS = 10;

export function SupplierDeliveryPanel({
  supplierKey,
  supplierDisplay,
  currentTotal,
  freeDeliveryMin,
  stockItems,
  getPendingStatus,
  onSaveMinimum,
  onAddToCart,
  coverMonths = 1,
  busy = false,
}: SupplierDeliveryPanelProps) {
  const [editing, setEditing] = useState(false);
  const [draftMin, setDraftMin] = useState("");
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [draftQtys, setDraftQtys] = useState<
    Record<string, { baseSuggested: number; qty: number }>
  >({});

  const status = useMemo(
    () => computeFreeDeliveryStatus(currentTotal, freeDeliveryMin),
    [currentTotal, freeDeliveryMin]
  );

  const suggestions = useMemo(() => {
    if (!status.hasMinimum || status.isMet) return [];
    return rankTopUpSuggestions(stockItems, supplierKey, getPendingStatus, {
      coverMonths,
      limit: MAX_SUGGESTIONS,
    });
  }, [status.hasMinimum, status.isMet, stockItems, supplierKey, getPendingStatus, coverMonths]);

  const openEditor = () => {
    setDraftMin(status.hasMinimum && status.minimum !== null ? String(status.minimum) : "");
    setFormError(null);
    setEditing(true);
  };

  const closeEditor = () => {
    if (saving) return;
    setEditing(false);
    setFormError(null);
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    if (!onSaveMinimum || saving) return;
    const validation = validateFreeDeliveryMinInput(draftMin);
    if (!validation.valid) {
      setFormError(validation.error);
      return;
    }
    setSaving(true);
    setFormError(null);
    try {
      await onSaveMinimum(supplierKey, validation.value, supplierDisplay);
      setEditing(false);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to save minimum");
    } finally {
      setSaving(false);
    }
  };

  const handleClear = async () => {
    if (!onSaveMinimum || saving) return;
    setSaving(true);
    setFormError(null);
    try {
      await onSaveMinimum(supplierKey, null, supplierDisplay);
      setEditing(false);
      setDraftMin("");
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to clear minimum");
    } finally {
      setSaving(false);
    }
  };

  const getQtyForCandidate = (itemNo: string, suggestedQty: number): number => {
    const entry = draftQtys[itemNo];
    if (entry && entry.baseSuggested === suggestedQty) {
      return entry.qty;
    }
    return suggestedQty;
  };

  const setQtyForCandidate = (itemNo: string, suggestedQty: number, nextQty: number) => {
    setDraftQtys((prev) => ({
      ...prev,
      [itemNo]: { baseSuggested: suggestedQty, qty: Math.max(1, Math.round(nextQty)) },
    }));
  };

  return (
    <div className="border-b border-gray-100 bg-gray-50/50 px-4 py-2.5 dark:border-neutral-800 dark:bg-neutral-950/80">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {status.hasMinimum ? (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <Badge color={status.isMet ? "success" : "warning"} size="xs">
              {status.isMet
                ? "Free delivery reached"
                : `${status.remaining.toFixed(2)} away from free delivery`}
            </Badge>
            <span className="font-mono text-gray-600 dark:text-neutral-400">
              {status.currentTotal.toFixed(2)} / {(status.minimum ?? 0).toFixed(2)} minimum
            </span>
          </div>
        ) : (
          <span className="text-xs text-gray-500 dark:text-neutral-400">
            No free-delivery minimum configured
          </span>
        )}

        {onSaveMinimum && !editing && (
          <Button type="button" size="xs" color="light" onClick={openEditor} disabled={busy}>
            {status.hasMinimum ? "Edit minimum" : "Set minimum"}
          </Button>
        )}
      </div>

      {status.hasMinimum && (
        <div className="mt-2">
          <Progress
            progress={status.progressPct}
            color={status.isMet ? "green" : "yellow"}
            size="sm"
            aria-label={`Free delivery progress for ${supplierDisplay}`}
          />
        </div>
      )}

      {editing && onSaveMinimum && (
        <form
          noValidate
          onSubmit={(e) => void handleSave(e)}
          className="mt-2.5 flex flex-wrap items-center gap-2"
        >
          <TextInput
            type="number"
            sizing="sm"
            min="0"
            step="0.01"
            inputMode="decimal"
            value={draftMin}
            onChange={(e) => {
              setDraftMin(e.target.value);
              if (formError) setFormError(null);
            }}
            placeholder="e.g. 2500.00"
            aria-label={`Free-delivery minimum for ${supplierDisplay}`}
            disabled={saving}
            className="w-40"
          />
          <Button type="submit" size="xs" color="blue" disabled={saving}>
            {saving ? "Saving..." : "Save"}
          </Button>
          {status.hasMinimum && (
            <Button
              type="button"
              size="xs"
              color="light"
              disabled={saving}
              onClick={() => void handleClear()}
            >
              Clear
            </Button>
          )}
          <Button type="button" size="xs" color="light" disabled={saving} onClick={closeEditor}>
            Cancel
          </Button>
          {formError && (
            <span role="alert" className="text-xs font-medium text-red-600 dark:text-red-400">
              {formError}
            </span>
          )}
        </form>
      )}

      {status.hasMinimum && !status.isMet && (
        <div className="mt-2.5">
          <Accordion collapseAll flush>
            <AccordionPanel>
              <AccordionTitle>
                <span className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold text-gray-800 dark:text-neutral-200">
                    Urgent top-up suggestions ({suggestions.length})
                  </span>
                  <span className="text-[11px] font-normal text-gray-500 dark:text-neutral-400">
                    Ranked by stock cover &amp; supplier availability
                  </span>
                </span>
              </AccordionTitle>
              <AccordionContent>
                {suggestions.length === 0 ? (
                  <Alert color="info">
                    No additional eligible items from {supplierDisplay} are available for top-up
                    right now.
                  </Alert>
                ) : (
                  <div className="overflow-x-auto">
                    <Table hoverable className="text-xs">
                      <TableHead className="text-[11px]">
                        <TableRow>
                          <TableHeadCell className="px-3 py-2">SKU</TableHeadCell>
                          <TableHeadCell className="px-3 py-2">Description</TableHeadCell>
                          <TableHeadCell className="px-3 py-2 text-right">
                            Stock / Avg (Cover)
                          </TableHeadCell>
                          <TableHeadCell className="px-3 py-2 text-right">Unit Price</TableHeadCell>
                          <TableHeadCell className="px-3 py-2 text-right">Qty</TableHeadCell>
                          <TableHeadCell className="px-3 py-2 text-right">Subtotal</TableHeadCell>
                          <TableHeadCell className="px-3 py-2 text-right">Action</TableHeadCell>
                        </TableRow>
                      </TableHead>
                      <TableBody className="divide-y divide-gray-100 dark:divide-neutral-800">
                        {suggestions.map((suggestion) => {
                          const qty = getQtyForCandidate(
                            suggestion.item.itemNo,
                            suggestion.suggestedQty
                          );
                          const subtotal = qty * suggestion.unitPrice;
                          return (
                            <TableRow key={suggestion.item.itemNo}>
                              <TableCell className="whitespace-nowrap px-3 py-2">
                                <div className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                                  {suggestion.item.itemNo}
                                </div>
                                <div className="mt-1 flex flex-wrap gap-1">
                                  <Badge color={suggestion.urgencyColor} size="xs">
                                    {suggestion.urgencyLabel}
                                  </Badge>
                                  {suggestion.supplierStockState === "in_stock" && (
                                    <Badge color="success" size="xs">
                                      In stock ({suggestion.supplierStockQty})
                                    </Badge>
                                  )}
                                  {suggestion.supplierStockState === "out_of_stock" && (
                                    <Badge color="failure" size="xs">
                                      OOS at supplier
                                    </Badge>
                                  )}
                                  {suggestion.isPartiallyOnOrder && (
                                    <Badge color="warning" size="xs">
                                      On order: {suggestion.onOrderQty}
                                    </Badge>
                                  )}
                                  {suggestion.inCartQty > 0 && (
                                    <Badge color="indigo" size="xs">
                                      In cart: {suggestion.inCartQty}
                                    </Badge>
                                  )}
                                </div>
                              </TableCell>
                              <TableCell className="min-w-[200px] px-3 py-2 text-gray-800 dark:text-neutral-200">
                                {suggestion.item.description}
                              </TableCell>
                              <TableCell className="whitespace-nowrap px-3 py-2 text-right font-mono text-gray-700 dark:text-neutral-300">
                                {suggestion.item.inStock} / {suggestion.item.averageSales} (
                                {suggestion.stockCoverMonths !== null
                                  ? `${suggestion.stockCoverMonths.toFixed(1)} mo`
                                  : "—"}
                                )
                              </TableCell>
                              <TableCell className="whitespace-nowrap px-3 py-2 text-right font-mono">
                                {suggestion.unitPrice.toFixed(2)}
                              </TableCell>
                              <TableCell className="whitespace-nowrap px-3 py-2 text-right">
                                <div className="flex justify-end">
                                  <QtyStepper
                                    size="sm"
                                    min={1}
                                    value={qty}
                                    disabled={busy}
                                    ariaLabel={`Top-up quantity for ${suggestion.item.itemNo}`}
                                    onChange={(next) =>
                                      setQtyForCandidate(
                                        suggestion.item.itemNo,
                                        suggestion.suggestedQty,
                                        next
                                      )
                                    }
                                  />
                                </div>
                              </TableCell>
                              <TableCell className="whitespace-nowrap px-3 py-2 text-right font-mono font-semibold">
                                {subtotal.toFixed(2)}
                              </TableCell>
                              <TableCell className="whitespace-nowrap px-3 py-2 text-right">
                                <div className="flex justify-end">
                                  <Button
                                    type="button"
                                    size="xs"
                                    color="blue"
                                    disabled={busy || !onAddToCart}
                                    aria-label={`Add ${suggestion.item.itemNo} to cart`}
                                    onClick={() =>
                                      onAddToCart?.([
                                        buildTopUpCartItem(suggestion, qty, coverMonths),
                                      ])
                                    }
                                  >
                                    Add to Cart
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
              </AccordionContent>
            </AccordionPanel>
          </Accordion>
        </div>
      )}
    </div>
  );
}
