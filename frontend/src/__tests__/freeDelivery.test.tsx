import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import {
  buildTopUpCartItem,
  computeFreeDeliveryStatus,
  normalizeSupplierKeyAndDisplay,
  rankTopUpSuggestions,
  validateFreeDeliveryMinInput,
} from "../lib/supplierDeliveryHelpers";
import { CheckoutPage } from "../pages/CheckoutPage";
import {
  AddToCartItemInput,
  CartItem,
  CartResponse,
  ItemPendingStatus,
  SupplierDeliveryMinimum,
} from "../types/orders";
import { StockItem } from "../types/stock";
import { EMPTY_ORDERS_RESPONSE, makeAnalyzeResponse, makeStockItem } from "./testFixtures";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makePending(overrides: Partial<ItemPendingStatus> = {}): ItemPendingStatus {
  return {
    inCartQty: 0,
    onOrderQty: 0,
    onOrderTickets: [],
    isPending: false,
    ...overrides,
  };
}

function makeCartItem(overrides: Partial<CartItem> = {}): CartItem {
  return {
    id: 1,
    itemNo: "BASE-1",
    sku: "BASE-1",
    sourceItemNo: null,
    isAlternative: false,
    isNewItem: false,
    groupId: null,
    description: "Base Syntech SSD",
    supplierRaw: "Syntech (Pty) Ltd",
    supplierKey: "syntech",
    supplierDisplay: "Syntech",
    cat: "SSD",
    unitPrice: 500,
    inStock: 0,
    averageSales: 4,
    monthlySales: [4, 4, 4, 4, 4, 4],
    outlierIndices: [],
    margin: 20,
    lastPurchased: "2026-10-01",
    lastSold: "2026-11-01",
    orderedQty: 2,
    calculatedRecommendedQty: 4,
    isOverRecommended: false,
    doubleOrderConfirmed: false,
    confirmedBy: null,
    isSpecialOrder: false,
    confirmedAt: null,
    onOrderQty: 0,
    onOrderTickets: [],
    duplicateRefs: [],
    createdAt: "2026-12-01T10:00:00Z",
    updatedAt: "2026-12-01T10:00:00Z",
    ...overrides,
  };
}

function buildCartFromItems(items: CartItem[]): CartResponse {
  const bySupplier = new Map<string, CartItem[]>();
  for (const item of items) {
    const list = bySupplier.get(item.supplierKey);
    if (list) list.push(item);
    else bySupplier.set(item.supplierKey, [item]);
  }
  const suppliers = Array.from(bySupplier.entries()).map(([supplierKey, groupItems]) => ({
    supplierKey,
    supplierDisplay: groupItems[0].supplierDisplay,
    itemCount: groupItems.length,
    totalUnits: groupItems.reduce((acc, it) => acc + it.orderedQty, 0),
    totalCost: groupItems.reduce((acc, it) => acc + it.orderedQty * it.unitPrice, 0),
    overRecommendedCount: groupItems.filter((it) => it.isOverRecommended).length,
    onOrderConflictCount: groupItems.filter((it) => it.onOrderQty > 0).length,
    items: groupItems,
  }));

  const inCartByKey: CartResponse["statusIndex"]["inCartByKey"] = {};
  for (const item of items) {
    const key = item.itemNo.trim().toLowerCase();
    const existing = inCartByKey[key] ?? { totalQty: 0, lines: [] };
    existing.totalQty += item.orderedQty;
    existing.lines.push({
      cartItemId: item.id,
      sku: item.sku,
      itemNo: item.itemNo,
      supplierKey: item.supplierKey,
      supplierDisplay: item.supplierDisplay,
      qty: item.orderedQty,
    });
    inCartByKey[key] = existing;
  }

  return {
    suppliers,
    items,
    totalItems: items.length,
    totalUnits: items.reduce((acc, it) => acc + it.orderedQty, 0),
    totalCost: items.reduce((acc, it) => acc + it.orderedQty * it.unitPrice, 0),
    onOrderConflicts: items.filter((it) => it.onOrderQty > 0),
    statusIndex: {
      inCartByKey,
      onOrderByKey: {},
      duplicateSkus: {},
    },
  };
}

describe("supplierDeliveryHelpers unit tests", () => {
  it("normalizes supplier keys identically to backend _normalize_supplier_for_export", () => {
    expect(normalizeSupplierKeyAndDisplay("Syntech (Pty) Ltd")).toEqual({
      supplierKey: "syntech",
      supplierDisplay: "Syntech",
    });
    expect(normalizeSupplierKeyAndDisplay("SYNTECH DISTRIBUTION")).toEqual({
      supplierKey: "syntech",
      supplierDisplay: "SYNTECH",
    });
    expect(normalizeSupplierKeyAndDisplay("Pinnacle Micro")).toEqual({
      supplierKey: "pinnacle",
      supplierDisplay: "Pinnacle",
    });
    expect(normalizeSupplierKeyAndDisplay("Axiz Africa CC")).toEqual({
      supplierKey: "axiz",
      supplierDisplay: "Axiz",
    });
    expect(normalizeSupplierKeyAndDisplay("Tech Africa Micro")).toEqual({
      supplierKey: "tech",
      supplierDisplay: "Tech",
    });
    expect(normalizeSupplierKeyAndDisplay("—")).toEqual({
      supplierKey: "unknownsupplier",
      supplierDisplay: "Unknown Supplier",
    });
    expect(normalizeSupplierKeyAndDisplay("   ")).toEqual({
      supplierKey: "unknownsupplier",
      supplierDisplay: "Unknown Supplier",
    });
  });

  it("computes free-delivery status and validates threshold inputs", () => {
    expect(computeFreeDeliveryStatus(500, null).hasMinimum).toBe(false);
    expect(computeFreeDeliveryStatus(500, undefined).hasMinimum).toBe(false);
    expect(computeFreeDeliveryStatus(0, 0)).toMatchObject({
      hasMinimum: true,
      minimum: 0,
      isMet: true,
      progressPct: 100,
    });
    expect(computeFreeDeliveryStatus(1999.99, 2000)).toMatchObject({
      hasMinimum: true,
      minimum: 2000,
      remaining: 0.01,
      isMet: false,
      progressPct: 99,
    });
    expect(computeFreeDeliveryStatus(2000, 2000)).toMatchObject({
      hasMinimum: true,
      remaining: 0,
      isMet: true,
      progressPct: 100,
    });

    expect(validateFreeDeliveryMinInput("")).toMatchObject({ valid: false });
    expect(validateFreeDeliveryMinInput("-5")).toMatchObject({ valid: false });
    expect(validateFreeDeliveryMinInput("NaN")).toMatchObject({ valid: false });
    expect(validateFreeDeliveryMinInput("Infinity")).toMatchObject({ valid: false });
    expect(validateFreeDeliveryMinInput("abc")).toMatchObject({ valid: false });
    expect(validateFreeDeliveryMinInput("2500.556")).toEqual({ valid: true, value: 2500.56 });
    expect(validateFreeDeliveryMinInput("0")).toEqual({ valid: true, value: 0 });
  });

  it("ranks zero-stock and low-cover items ahead of well-stocked items, prefers in-stock feed items, and excludes queued/covered items", () => {
    const items: StockItem[] = [
      makeStockItem({
        itemNo: "WELL-STOCKED",
        supplier: "SYNTECH DISTRIBUTION",
        inStock: 50,
        averageSales: 10,
        needsOrder: false,
        cost: 200,
      }),
      makeStockItem({
        itemNo: "LOW-COVER",
        supplier: "Syntech (Pty) Ltd",
        inStock: 2,
        averageSales: 10,
        needsOrder: true,
        cost: 300,
      }),
      makeStockItem({
        itemNo: "ZERO-SLOW",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 2,
        needsOrder: true,
        cost: 150,
      }),
      makeStockItem({
        itemNo: "ZERO-FAST",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 15,
        needsOrder: true,
        cost: 180,
      }),
      makeStockItem({
        itemNo: "FEED-OOS",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 30,
        needsOrder: true,
        cost: 400,
        supplierMatches: [
          {
            supplierName: "Syntech",
            sku: "FEED-OOS",
            description: "OOS item",
            price: 390,
            stockQty: 0,
            stockBreakdown: null,
            eta: null,
            url: null,
            matchType: "exact",
            matchScore: 100,
            priceRelation: "cheaper",
            isPrimarySupplier: true,
          },
        ],
      }),
      makeStockItem({
        itemNo: "FEED-INSTOCK",
        supplier: "Syntech",
        inStock: 1,
        averageSales: 10,
        needsOrder: true,
        cost: 250,
        supplierMatches: [
          {
            supplierName: "Syntech",
            sku: "FEED-INSTOCK",
            description: "In-stock feed item",
            price: 240,
            stockQty: 12,
            stockBreakdown: null,
            eta: null,
            url: null,
            matchType: "exact",
            matchScore: 100,
            priceRelation: "cheaper",
            isPrimarySupplier: true,
          },
        ],
      }),
      makeStockItem({
        itemNo: "IN-CART-FULL",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 5,
        needsOrder: true,
        cost: 100,
      }),
      makeStockItem({
        itemNo: "ON-ORDER-FULL",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 6,
        needsOrder: true,
        cost: 100,
      }),
      makeStockItem({
        itemNo: "PARTIAL-ORDER",
        supplier: "Syntech",
        inStock: 1,
        averageSales: 5,
        needsOrder: true,
        cost: 120,
      }),
      makeStockItem({
        itemNo: "OTHER-SUP",
        supplier: "Pinnacle Micro",
        inStock: 0,
        averageSales: 20,
        needsOrder: true,
        cost: 100,
      }),
      makeStockItem({
        itemNo: "DEAD-ITEM",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 0,
        needsOrder: false,
        cost: 100,
      }),
      makeStockItem({
        itemNo: "ZERO-PRICE",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 5,
        needsOrder: true,
        cost: 0,
      }),
    ];

    const pendingMap: Record<string, ItemPendingStatus> = {
      "IN-CART-FULL": makePending({ inCartQty: 5, isPending: true }),
      "ON-ORDER-FULL": makePending({ onOrderQty: 6, isPending: true }),
      "PARTIAL-ORDER": makePending({
        onOrderQty: 2,
        onOrderTickets: [
          {
            ticketId: 10,
            ticketNumber: "ORD-0010",
            supplierKey: "syntech",
            supplierDisplay: "Syntech",
            status: "po_created",
            sku: "PARTIAL-ORDER",
            qty: 2,
          },
        ],
        isPending: true,
      }),
    };

    const ranked = rankTopUpSuggestions(
      items,
      "syntech",
      (itemNo) => pendingMap[itemNo] ?? makePending()
    );

    expect(ranked.map((r) => r.item.itemNo)).toEqual([
      "FEED-INSTOCK",
      "ZERO-FAST",
      "ZERO-SLOW",
      "LOW-COVER",
      "PARTIAL-ORDER",
      "WELL-STOCKED",
      "FEED-OOS",
    ]);

    const feedInStock = ranked[0];
    expect(feedInStock.unitPrice).toBe(240);
    expect(feedInStock.supplierStockState).toBe("in_stock");
    expect(buildTopUpCartItem(feedInStock, 3).orderedQty).toBe(3);

    const partial = ranked.find((r) => r.item.itemNo === "PARTIAL-ORDER");
    expect(partial).toBeDefined();
    expect(partial?.suggestedQty).toBe(2);
    expect(partial?.isPartiallyOnOrder).toBe(true);
  });
});

describe("CheckoutPage free-delivery tracking and urgent top-up suggestions", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("omits warnings when no minimum is set, validates inline edits, updates status live on qty changes, and adds top-up suggestions with immediate shortfall recalculation", async () => {
    const user = userEvent.setup();
    const saveMinimumSpy = vi.fn().mockResolvedValue(undefined);

    const catalogItems: StockItem[] = [
      makeStockItem({
        itemNo: "BASE-1",
        supplier: "Syntech (Pty) Ltd",
        description: "Base Syntech SSD",
        inStock: 0,
        averageSales: 4,
        needsOrder: true,
        cost: 500,
      }),
      makeStockItem({
        itemNo: "TOPUP-1",
        supplier: "Syntech",
        description: "Urgent NVMe Drive",
        inStock: 0,
        averageSales: 3,
        needsOrder: true,
        cost: 400,
        supplierMatches: [
          {
            supplierName: "Syntech",
            sku: "TOPUP-1",
            description: "Urgent NVMe Drive",
            price: 400,
            stockQty: 15,
            stockBreakdown: null,
            eta: null,
            url: null,
            matchType: "exact",
            matchScore: 100,
            priceRelation: "equal",
            isPrimarySupplier: true,
          },
        ],
      }),
    ];

    function StatefulCheckout({
      initialMinimums,
    }: {
      initialMinimums: Record<string, SupplierDeliveryMinimum>;
    }) {
      const [items, setItems] = useState<CartItem[]>([makeCartItem({ orderedQty: 2 })]);
      const [minimums, setMinimums] = useState(initialMinimums);
      const cart = buildCartFromItems(items);

      const getPendingStatus = (itemNo: string): ItemPendingStatus => {
        const match = items.find((it) => it.itemNo === itemNo);
        if (!match) return makePending();
        return makePending({ inCartQty: match.orderedQty, isPending: true });
      };

      const handleAddToCart = (toAdd: AddToCartItemInput[]) => {
        setItems((prev) => {
          const next = [...prev];
          for (const input of toAdd) {
            next.push(
              makeCartItem({
                id: next.length + 10,
                itemNo: input.itemNo,
                sku: input.sku,
                description: input.description,
                unitPrice: input.unitPrice,
                orderedQty: input.orderedQty,
                calculatedRecommendedQty: input.calculatedRecommendedQty,
              })
            );
          }
          return next;
        });
      };

      return (
        <MemoryRouter>
          <CheckoutPage
            cart={cart}
            orders={EMPTY_ORDERS_RESPONSE}
            stockItems={catalogItems}
            getPendingStatus={getPendingStatus}
            onUpdateQty={async (itemId, qty) => {
              setItems((prev) =>
                prev.map((it) => (it.id === itemId ? { ...it, orderedQty: qty } : it))
              );
            }}
            onRemoveItem={async (itemId) => {
              setItems((prev) => prev.filter((it) => it.id !== itemId));
            }}
            onClearCart={async () => setItems([])}
            onCheckoutSupplier={async () => {
              throw new Error("unused");
            }}
            onAddToExistingOrder={async () => {
              throw new Error("unused");
            }}
            deliveryMinimums={minimums}
            onSaveDeliveryMinimum={async (supplierKey, freeDeliveryMin, supplierDisplay) => {
              await saveMinimumSpy(supplierKey, freeDeliveryMin, supplierDisplay);
              setMinimums((prev) => {
                const next = { ...prev };
                if (freeDeliveryMin === null) {
                  delete next[supplierKey];
                } else {
                  next[supplierKey] = {
                    supplierKey,
                    supplierDisplay: supplierDisplay ?? supplierKey,
                    freeDeliveryMin,
                    updatedAt: null,
                  };
                }
                return next;
              });
            }}
            onAddToCart={handleAddToCart}
          />
        </MemoryRouter>
      );
    }

    // Start with no threshold configured: no warning badge or progressbar
    render(<StatefulCheckout initialMinimums={{}} />);
    expect(screen.getByText("No free-delivery minimum configured")).toBeInTheDocument();
    expect(screen.queryByText(/away from free delivery/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();

    // Set a minimum with inline validation against negative values
    await user.click(screen.getByRole("button", { name: "Set minimum" }));
    const minInput = screen.getByLabelText("Free-delivery minimum for Syntech");
    fireEvent.change(minInput, { target: { value: "-10" } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(screen.getByRole("alert")).toHaveTextContent(/cannot be negative/i);
    expect(saveMinimumSpy).not.toHaveBeenCalled();

    fireEvent.change(minInput, { target: { value: "2000" } });
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => {
      expect(saveMinimumSpy).toHaveBeenCalledWith("syntech", 2000, "Syntech");
    });

    // Cart has 2 * 500 = 1000.00 -> shortfall is 1000.00
    expect(screen.getByText("1000.00 away from free delivery")).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();

    // Increasing qty updates shortfall live -> 3 * 500 = 1500.00 -> 500.00 away
    await user.click(screen.getByRole("button", { name: "Increase Cart quantity for BASE-1" }));
    expect(screen.getByText("500.00 away from free delivery")).toBeInTheDocument();

    // Expand urgent top-up suggestions accordion (BASE-1 still needs 1 more unit, TOPUP-1 needs 3 and is in stock at supplier)
    await user.click(screen.getByRole("button", { name: /Urgent top-up suggestions \(2\)/i }));
    const topupRow = screen.getByText("TOPUP-1").closest("tr") as HTMLElement;
    expect(within(topupRow).getByText("Urgent NVMe Drive")).toBeInTheDocument();
    expect(within(topupRow).getByText("0 / 3 (0.0 mo)")).toBeInTheDocument();
    expect(within(topupRow).getByText("In stock (15)")).toBeInTheDocument();
    expect(within(topupRow).getByText("1200.00")).toBeInTheDocument();

    // Adjust suggested qty from 3 -> 2 (subtotal updates to 800.00) and click Add to Cart
    await user.click(
      within(topupRow).getByRole("button", { name: "Decrease Top-up quantity for TOPUP-1" })
    );
    expect(within(topupRow).getByText("800.00")).toBeInTheDocument();

    await user.click(within(topupRow).getByRole("button", { name: "Add TOPUP-1 to cart" }));

    // Cart total is now 1500 + 800 = 2300 >= 2000 -> Free delivery reached!
    expect(screen.getByText("Free delivery reached")).toBeInTheDocument();
    expect(screen.queryByText(/away from free delivery/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Urgent top-up suggestions/i)).not.toBeInTheDocument();

    // Decreasing cart qty back below threshold restores the shortfall warning live
    await user.click(screen.getByRole("button", { name: "Decrease Cart quantity for BASE-1" }));
    expect(screen.getByText("200.00 away from free delivery")).toBeInTheDocument();
  });

  it("triggers the existing DoubleOrderConfirmModal when adding a partially on-order suggestion in App", async () => {
    const user = userEvent.setup();
    let cartState: CartResponse = buildCartFromItems([makeCartItem({ orderedQty: 1 })]);
    const ordersState = {
      ...EMPTY_ORDERS_RESPONSE,
      statusIndex: {
        inCartByKey: cartState.statusIndex.inCartByKey,
        onOrderByKey: {
          "partial-1": {
            totalQty: 2,
            tickets: [
              {
                ticketId: 99,
                ticketNumber: "ORD-0099",
                supplierKey: "syntech",
                supplierDisplay: "Syntech",
                status: "po_created" as const,
                sku: "PARTIAL-1",
                qty: 2,
              },
            ],
          },
        },
        duplicateSkus: {},
      },
    };

    const stockData = makeAnalyzeResponse([
      makeStockItem({
        itemNo: "BASE-1",
        supplier: "Syntech (Pty) Ltd",
        description: "Base Syntech SSD",
        inStock: 0,
        averageSales: 4,
        needsOrder: true,
        cost: 500,
      }),
      makeStockItem({
        itemNo: "PARTIAL-1",
        supplier: "Syntech",
        description: "Partially Ordered Drive",
        inStock: 0,
        averageSales: 5,
        needsOrder: true,
        cost: 600,
      }),
    ]);

    let postCartCalls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "buyer", isAdmin: true });
      }
      if (url.startsWith("/api/default")) {
        return jsonResponse(stockData);
      }
      if (url === "/api/session") {
        return jsonResponse({
          deviceId: "dev-1",
          datasetEpoch: 1,
          lastResetReason: null,
          activeStockName: "STOCKLEVELINFO.TXT",
          position: null,
        });
      }
      if (url === "/api/suppliers/delivery-minimums") {
        return jsonResponse({
          minimums: {
            syntech: {
              supplierKey: "syntech",
              supplierDisplay: "Syntech",
              freeDeliveryMin: 2000,
              updatedAt: null,
            },
          },
        });
      }
      if (url === "/api/cart") {
        return jsonResponse(cartState);
      }
      if (url === "/api/orders") {
        return jsonResponse(ordersState);
      }
      if (url === "/api/cart/items" && init?.method === "POST") {
        postCartCalls += 1;
        const payload = JSON.parse(String(init.body)) as {
          items: AddToCartItemInput[];
          confirmation: { confirmedBy: string; isSpecialOrder: boolean } | null;
        };
        expect(payload.confirmation?.confirmedBy).toBe("buyer");
        const added = payload.items[0];
        cartState = buildCartFromItems([
          ...cartState.items,
          makeCartItem({
            id: 50,
            itemNo: added.itemNo,
            sku: added.sku,
            description: added.description,
            unitPrice: added.unitPrice,
            orderedQty: added.orderedQty,
            calculatedRecommendedQty: added.calculatedRecommendedQty,
            onOrderQty: 2,
          }),
        ]);
        return jsonResponse({
          cart: cartState,
          undoDeltas: [{ cartItemId: 50, addedQty: added.orderedQty, wasCreated: true }],
        });
      }
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/checkout"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("1500.00 away from free delivery")).toBeInTheDocument();
    });

    // Both BASE-1 (3 units remaining) and PARTIAL-1 (3 units remaining, 2 on order) are eligible
    await user.click(screen.getByRole("button", { name: /Urgent top-up suggestions \(2\)/i }));
    const partialRow = screen.getByText("PARTIAL-1").closest("tr") as HTMLElement;
    expect(within(partialRow).getByText("On order: 2")).toBeInTheDocument();

    // Clicking Add to Cart triggers the existing DoubleOrderConfirmModal instead of immediately POSTing
    await user.click(within(partialRow).getByRole("button", { name: "Add PARTIAL-1 to cart" }));
    await waitFor(() => {
      expect(screen.getByText("Double-Order Confirmation Required")).toBeInTheDocument();
    });
    expect(postCartCalls).toBe(0);

    // Complete uppercase CONFIRM and submit
    const confirmInput = screen.getByLabelText(/Type.*CONFIRM/i);
    await user.type(confirmInput, "CONFIRM");
    await user.click(screen.getByRole("button", { name: "Confirm Double Order" }));

    // Suggested qty was 5 - 2 = 3 units * 600 = 1800 -> cart becomes 500 + 1800 = 2300 >= 2000
    await waitFor(() => {
      expect(postCartCalls).toBe(1);
      expect(screen.getByText("Free delivery reached")).toBeInTheDocument();
    });
  });

  it("scales CheckoutPage omitted-item recommended quantities by coverMonths (#176)", async () => {
    const user = userEvent.setup();
    const stockItems = [
      makeStockItem({
        itemNo: "COVER-LOW",
        description: "Low Cover Item",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 1,
        needsOrder: true,
        cost: 100,
      }),
      makeStockItem({
        itemNo: "COVER-MID",
        description: "Mid Cover Item",
        supplier: "Syntech",
        inStock: 0,
        averageSales: 3,
        needsOrder: true,
        cost: 100,
      }),
    ];

    const emptyCart = buildCartFromItems([]);
    const getPendingStatus = () => ({
      inCartQty: 0,
      onOrderQty: 0,
      onOrderTickets: [],
      isPending: false,
    });

    const { rerender } = render(
      <MemoryRouter>
        <CheckoutPage
          cart={emptyCart}
          orders={EMPTY_ORDERS_RESPONSE}
          stockItems={stockItems}
          getPendingStatus={getPendingStatus}
          coverMonths={0.25}
          onUpdateQty={async () => {}}
          onRemoveItem={async () => {}}
          onClearCart={async () => {}}
          onCheckoutSupplier={async () => {
            throw new Error("unused");
          }}
          onAddToExistingOrder={async () => {
            throw new Error("unused");
          }}
        />
      </MemoryRouter>
    );

    // At coverMonths=0.25: COVER-LOW -> round(0.25)=0 (excluded), COVER-MID -> round(0.75)=1
    await user.click(screen.getByRole("button", { name: "Show items" }));
    expect(screen.queryByText("COVER-LOW")).not.toBeInTheDocument();
    const midRow = screen.getByText("COVER-MID").closest("tr") as HTMLElement;
    expect(midRow).toBeTruthy();
    expect(within(midRow).getByText("1")).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <CheckoutPage
          cart={emptyCart}
          orders={EMPTY_ORDERS_RESPONSE}
          stockItems={stockItems}
          getPendingStatus={getPendingStatus}
          coverMonths={0.75}
          onUpdateQty={async () => {}}
          onRemoveItem={async () => {}}
          onClearCart={async () => {}}
          onCheckoutSupplier={async () => {
            throw new Error("unused");
          }}
          onAddToExistingOrder={async () => {
            throw new Error("unused");
          }}
        />
      </MemoryRouter>
    );

    // At coverMonths=0.75: COVER-LOW -> round(0.75)=1, COVER-MID -> round(2.25)=2
    const lowRowUpdated = screen.getByText("COVER-LOW").closest("tr") as HTMLElement;
    const midRowUpdated = screen.getByText("COVER-MID").closest("tr") as HTMLElement;
    expect(within(lowRowUpdated).getByText("1")).toBeInTheDocument();
    expect(within(midRowUpdated).getByText("2")).toBeInTheDocument();
  });
});
