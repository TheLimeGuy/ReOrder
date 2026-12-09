import { useState } from "react";
import { Badge, Button } from "flowbite-react";
import {
  buildCartItemFromNewSupplierItem,
  getNewItemKey,
  getStockBadgeColor,
  isAsbisSupplier,
} from "../lib/stockViewHelpers";
import { AddToCartItemInput, ItemPendingStatus } from "../types/orders";
import { NewSupplierItem } from "../types/stock";
import { LightboxItem } from "./ImageLightbox";
import { PendingOrderBadges } from "./PendingOrderBadges";
import { ProductImage } from "./ProductImage";
import { QtyStepper } from "./QtyStepper";

interface NewSupplierItemCardProps {
  item: NewSupplierItem;
  qty: number;
  onQtyChange: (newItemKey: string, qty: number) => void;
  onOpenLightbox: (item: LightboxItem) => void;
  getPendingStatus?: (itemNo: string, sku?: string) => ItemPendingStatus;
  onAddToCart?: (items: AddToCartItemInput[]) => void;
  compactForFeed?: boolean;
}

export function NewSupplierItemCard({
  item,
  qty,
  onQtyChange,
  onOpenLightbox,
  getPendingStatus,
  onAddToCart,
  compactForFeed = false,
}: NewSupplierItemCardProps) {
  const [hasHeroImage, setHasHeroImage] = useState(false);
  const newItemKey = getNewItemKey(item);
  const isAsbis = isAsbisSupplier(item.supplierName);
  const isOutOfStock = item.stockQty === 0;
  const pending = getPendingStatus?.(item.sku, item.sku);
  const hasHeroBand = !compactForFeed || hasHeroImage;

  return (
    <div
      className={`relative flex flex-col rounded-xl border border-emerald-300 bg-white shadow-sm transition-shadow hover:shadow-md dark:border-emerald-800/80 dark:bg-neutral-950 ${
        compactForFeed ? "max-h-full" : "h-full min-h-[596px] min-w-0"
      }`}
    >
      <div className="flex h-8 shrink-0 items-center justify-between gap-2 rounded-t-xl border-b border-emerald-200 bg-emerald-50/70 px-2.5 text-[11px] leading-none text-emerald-950 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-100">
        <div className="flex min-w-0 items-center gap-1.5">
          <span className="truncate font-mono font-semibold" title={item.sku}>
            {item.sku}
          </span>
          <span className="inline-flex shrink-0 items-center rounded-full bg-emerald-600 px-1.5 py-0.5 text-[10px] font-bold text-white dark:bg-emerald-500 dark:text-black">
            New item
          </span>
        </div>
        <span className="shrink-0 font-semibold text-emerald-900 dark:text-emerald-200">
          {item.supplierName}
        </span>
      </div>

      <div
        className={`flex flex-1 flex-col overflow-hidden ${
          compactForFeed ? "rounded-b-xl" : ""
        }`}
      >
        <ProductImage
          src={item.imageUrl}
          alt={item.description}
          compact={compactForFeed}
          showPlaceholder={!compactForFeed}
          onAvailabilityChange={setHasHeroImage}
          onOpenLightbox={
            item.imageUrl
              ? () =>
                  onOpenLightbox({
                    src: item.imageUrl as string,
                    sku: item.sku,
                    description: item.description,
                    url: item.url,
                  })
              : undefined
          }
          overlays={
            <>
              <div className="pointer-events-none absolute left-2 top-2 flex items-center gap-1">
                <Badge color="success" size="xs" className="shadow-sm">
                  New item
                </Badge>
                <Badge color="gray" size="xs" className="shadow-sm">
                  {item.supplierName}
                </Badge>
              </div>
              <div className="pointer-events-none absolute right-2 top-2">
                {item.stockQty === null ? (
                  <Badge color="gray" size="xs" className="shadow-sm">
                    {isAsbis ? "Check" : "N/A"}
                  </Badge>
                ) : (
                  <Badge
                    color={getStockBadgeColor(item.stockQty)}
                    size="xs"
                    className="shadow-sm"
                  >
                    Sup Stk: {item.stockQty}
                  </Badge>
                )}
              </div>
            </>
          }
        />

        <div
          className={`flex flex-1 flex-col ${
            compactForFeed ? "gap-1.5 p-2.5" : "gap-2.5 p-3"
          }`}
        >
          {!hasHeroBand && (
            <div className="flex flex-wrap items-center justify-between gap-1.5">
              <div className="flex flex-wrap items-center gap-1">
                <Badge color="success" size="xs">
                  New item
                </Badge>
                <span className="text-xs font-semibold text-gray-900 dark:text-neutral-100">
                  {item.supplierName}
                </span>
              </div>
              {item.stockQty === null ? (
                <Badge color="gray" size="xs">
                  {isAsbis ? "Check" : "N/A"}
                </Badge>
              ) : (
                <Badge color={getStockBadgeColor(item.stockQty)} size="xs">
                  Sup Stk: {item.stockQty}
                </Badge>
              )}
            </div>
          )}

          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="truncate font-mono text-xs font-semibold text-gray-600 dark:text-neutral-400">
                {item.sku}
              </span>
              {item.category && (
                <Badge
                  color="gray"
                  size="xs"
                  className="max-w-[140px] truncate"
                  title={item.category}
                >
                  <span className="truncate">{item.category}</span>
                </Badge>
              )}
            </div>

            <div
              title={item.description}
              className={`mt-0.5 text-sm font-medium leading-snug text-gray-900 dark:text-neutral-100 ${
                compactForFeed ? "line-clamp-2" : "line-clamp-2 min-h-[2.5rem]"
              }`}
            >
              {item.url ? (
                <a
                  href={item.url}
                  target="_blank"
                  rel="noreferrer"
                  className="text-blue-600 hover:underline dark:text-blue-400"
                >
                  {item.description} ↗
                </a>
              ) : (
                item.description
              )}
            </div>

            {(item.stockBreakdown || item.eta) && (
              <div
                className={`mt-1 flex flex-wrap items-center gap-2 text-[11px] text-gray-500 dark:text-neutral-400 ${
                  compactForFeed ? "" : "line-clamp-2"
                }`}
              >
                {item.stockBreakdown && <span>{item.stockBreakdown}</span>}
                {item.eta && <span>ETA: {item.eta}</span>}
              </div>
            )}
          </div>

          {(pending?.isPending || isOutOfStock || (isAsbis && item.stockQty === null)) && (
            <div className="flex flex-wrap items-center gap-1.5">
              <PendingOrderBadges pending={pending} compact />
              {isOutOfStock && (
                <span className="inline-flex items-center rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-semibold text-red-800 dark:bg-red-950/70 dark:text-red-300">
                  Out of stock at supplier
                </span>
              )}
              {isAsbis && item.stockQty === null && (
                <span
                  className="inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:bg-amber-950/70 dark:text-amber-300"
                  title="We do not have live stock or prices for Asbis. Please check with Asbis before ordering."
                >
                  Check stock &amp; price
                </span>
              )}
            </div>
          )}

          <div
            className={`grid grid-cols-2 gap-2 rounded-lg border border-gray-100 bg-gray-50/70 px-2.5 text-xs dark:border-neutral-800/80 dark:bg-black/60 ${
              compactForFeed ? "py-1" : "py-1.5"
            }`}
          >
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">
                Supplier Price
              </div>
              <div className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                {item.price !== null ? item.price.toFixed(2) : "—"}
              </div>
            </div>
            <div>
              <div className="text-[10px] uppercase text-gray-500 dark:text-neutral-400">
                Supplier Stock
              </div>
              <div className="font-mono font-semibold text-gray-900 dark:text-neutral-100">
                {item.stockQty !== null ? item.stockQty : "N/A"}
              </div>
            </div>
          </div>

          {item.url && (
            <a
              href={item.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 self-start text-xs font-medium text-blue-600 hover:underline dark:text-blue-400"
            >
              <span>View on {item.supplierName}</span>
              <span>↗</span>
            </a>
          )}

          <div
            className={`mt-auto flex flex-col gap-1.5 border-t border-gray-100 dark:border-neutral-800 ${
              compactForFeed ? "pt-1.5" : "pt-2.5"
            }`}
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-semibold text-gray-700 dark:text-neutral-300">
                Order Qty
              </span>
              <QtyStepper
                value={qty}
                highlightAmber={qty > 0}
                showClear
                ariaLabel={`Order quantity for new item ${item.sku}`}
                onChange={(nextQty) => onQtyChange(newItemKey, nextQty)}
              />
            </div>

            {onAddToCart && (
              <Button
                size="xs"
                color="blue"
                className="w-full"
                disabled={qty <= 0}
                title={
                  qty > 0
                    ? `Add ${qty} unit(s) of ${item.sku} to cart`
                    : "Set quantity above 0 to add to cart"
                }
                onClick={() =>
                  onAddToCart([buildCartItemFromNewSupplierItem(item, qty)])
                }
              >
                Add to Cart
              </Button>
            )}
          </div>
        </div>
      </div>

      {!compactForFeed && (
        <div className="flex h-9 shrink-0 items-center justify-center rounded-b-xl border-t border-emerald-100 px-3 text-[11px] font-medium text-emerald-700 dark:border-emerald-900/50 dark:text-emerald-400">
          New item · Not in local stock file
        </div>
      )}
    </div>
  );
}
