import { act, renderHook, waitFor } from "@testing-library/react";
import { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider, useAuth, useOptionalAuth } from "../hooks/useAuth";
import { useSharedCartAndOrders } from "../hooks/useSharedCartAndOrders";
import { useTheme } from "../hooks/useTheme";
import { EMPTY_CART_RESPONSE, EMPTY_ORDERS_RESPONSE, makeOrderTicket } from "./testFixtures";

function jsonRes(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("useAuth", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("throws when useAuth is used outside AuthProvider and useOptionalAuth returns null", () => {
    const { result } = renderHook(() => useOptionalAuth());
    expect(result.current).toBeNull();
    expect(() => renderHook(() => useAuth())).toThrow(
      "useAuth must be used within an AuthProvider"
    );
  });

  it("hydrates user, performs CSRF login, and clears state on logout", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url === "/api/auth/me") return jsonRes({ detail: "Auth required" }, 401);
      if (url === "/api/auth/login" && init?.method === "POST") {
        expect(new Headers(init.headers).get("X-Requested-With")).toBe("XMLHttpRequest");
        return jsonRes({ id: 7, username: "alice", isAdmin: true });
      }
      if (url === "/api/auth/logout" && init?.method === "POST") {
        return jsonRes({ ok: true });
      }
      return jsonRes({}, 404);
    });

    const wrapper = ({ children }: { children: ReactNode }) => (
      <AuthProvider>{children}</AuthProvider>
    );
    const { result } = renderHook(() => useAuth(), { wrapper });

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current.user).toBeNull();

    await act(async () => {
      await result.current.login("alice", "pw");
    });
    expect(result.current.user).toEqual({ id: 7, username: "alice", isAdmin: true });

    await act(async () => {
      await result.current.logout();
    });
    expect(result.current.user).toBeNull();
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/logout", expect.any(Object));
  });
});

describe("useTheme", () => {
  let listeners: Array<(e: MediaQueryListEvent) => void> = [];
  let matchesDark = false;

  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("dark");
    document.documentElement.style.colorScheme = "";
    listeners = [];
    matchesDark = false;
    Object.defineProperty(window, "matchMedia", {
      configurable: true,
      writable: true,
      value: vi.fn().mockImplementation((query: string) => ({
        matches: matchesDark,
        media: query,
        addEventListener: (_evt: string, cb: (e: MediaQueryListEvent) => void) => {
          listeners.push(cb);
        },
        removeEventListener: (_evt: string, cb: (e: MediaQueryListEvent) => void) => {
          listeners = listeners.filter((l) => l !== cb);
        },
      })),
    });
  });

  it("tracks system preference until user explicitly toggles and persists", () => {
    matchesDark = true;
    const { result } = renderHook(() => useTheme());
    expect(result.current.theme).toBe("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    // OS switches to light before user overrides
    act(() => {
      for (const cb of listeners) {
        cb({ matches: false } as MediaQueryListEvent);
      }
    });
    expect(result.current.theme).toBe("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);

    // User toggles to dark -> persists in localStorage
    act(() => {
      result.current.toggleTheme();
    });
    expect(result.current.theme).toBe("dark");
    expect(localStorage.getItem("reorder-theme")).toBe("dark");

    // Further OS changes are ignored
    act(() => {
      for (const cb of listeners) {
        cb({ matches: false } as MediaQueryListEvent);
      }
    });
    expect(result.current.theme).toBe("dark");
  });
});

describe("useSharedCartAndOrders", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("loads cart/orders, adds items with undo toast, undoes, and performs order lifecycle calls", async () => {
    const sampleTicket = makeOrderTicket({
      id: 55,
      ticketNumber: "ORD-0055",
      status: "pending_po",
    });
    const populatedCart = {
      ...EMPTY_CART_RESPONSE,
      totalItems: 1,
      totalUnits: 2,
      totalCost: 200,
      statusIndex: {
        inCartByKey: {
          "item-1": {
            totalQty: 2,
            lines: [
              {
                cartItemId: 1,
                supplierKey: "syntech",
                supplierDisplay: "Syntech",
                sku: "ITEM-1",
                qty: 2,
              },
            ],
          },
        },
        onOrderByKey: {},
        duplicateSkus: {},
      },
    };

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url === "/api/cart" && method === "GET") return jsonRes(populatedCart);
      if (url === "/api/orders" && method === "GET") return jsonRes(EMPTY_ORDERS_RESPONSE);
      if (url === "/api/cart/items" && method === "POST") {
        return jsonRes({
          cart: populatedCart,
          undoDeltas: [{ itemId: 1, prevQty: 0, newQty: 2 }],
        });
      }
      if (url === "/api/cart/undo" && method === "POST") return jsonRes(EMPTY_CART_RESPONSE);
      if (url === "/api/cart/items/1" && method === "PATCH") return jsonRes(populatedCart);
      if (url === "/api/cart/items/1" && method === "DELETE") return jsonRes(EMPTY_CART_RESPONSE);
      if (url === "/api/cart/clear" && method === "POST") return jsonRes(EMPTY_CART_RESPONSE);
      if (url === "/api/cart/checkout/syntech" && method === "POST") {
        return jsonRes({ ticket: sampleTicket, cart: EMPTY_CART_RESPONSE });
      }
      if (url === "/api/orders/55/cancel" && method === "POST") {
        return jsonRes({ ...sampleTicket, status: "cancelled" });
      }
      if (url === "/api/orders/55/resolve" && method === "POST") {
        return jsonRes({ ...sampleTicket, status: "resolved", resolved: true });
      }
      if (url === "/api/orders/55" && method === "DELETE") return jsonRes({ deleted: true });
      return jsonRes({}, 404);
    });

    const { result } = renderHook(() => useSharedCartAndOrders());
    await waitFor(() => expect(result.current.cart.totalUnits).toBe(2));

    expect(result.current.getPendingStatus("ITEM-1").inCartQty).toBe(2);

    await act(async () => {
      await result.current.addToCart([
        {
          itemNo: "ITEM-1",
          sku: "ITEM-1",
          isAlternative: false,
          description: "Flash Drive",
          supplierRaw: "Syntech",
          cat: "FD",
          unitPrice: 100,
          inStock: 0,
          averageSales: 2,
          monthlySales: [2, 2],
          outlierIndices: [],
          margin: 25,
          lastPurchased: "2026-01-01",
          lastSold: "2026-02-01",
          orderedQty: 2,
          calculatedRecommendedQty: 2,
        },
      ]);
    });
    expect(result.current.undoState?.label).toBeTruthy();

    await act(async () => {
      await result.current.undoLastAdd();
    });
    expect(result.current.undoState).toBeNull();
    expect(result.current.cart.totalUnits).toBe(0);

    await act(async () => {
      await result.current.updateCartQty(1, 3);
      await result.current.removeCartItem(1);
      await result.current.clearCart();
      const ticket = await result.current.checkoutSupplier("syntech");
      expect(ticket.id).toBe(55);
      await result.current.cancelTicket(55, "No longer needed");
      await result.current.resolveActionTicket(55, "Resolved via credit");
      await result.current.deleteTicket(55);
    });
  });
});
