import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import {
  AddToCartItemInput,
  AddToOrderResponse,
  CartResponse,
  DoubleOrderConfirmPayload,
  ItemPendingStatus,
  OrdersDashboardResponse,
  OrderStatusIndex,
  OrderTicket,
  QuoteReconciliationMode,
  TicketDocType,
  UnexpectedLineInput,
  UndoDelta,
} from "../types/orders";

const EMPTY_STATUS_INDEX: OrderStatusIndex = {
  inCartByKey: {},
  onOrderByKey: {},
  duplicateSkus: {},
};

const EMPTY_CART: CartResponse = {
  suppliers: [],
  items: [],
  totalItems: 0,
  totalUnits: 0,
  totalCost: 0,
  onOrderConflicts: [],
  statusIndex: EMPTY_STATUS_INDEX,
};

const EMPTY_ORDERS: OrdersDashboardResponse = {
  actionRequired: [],
  activeByStage: {
    pending_po: [],
    po_created: [],
    quote_received: [],
    dispatched: [],
  },
  bookedIn: [],
  cancelled: [],
  allOnOrderSummary: {
    ticketCount: 0,
    itemCount: 0,
    totalUnits: 0,
    totalCost: 0,
  },
  supplierOnOrderSummaries: [],
  statusIndex: EMPTY_STATUS_INDEX,
};

export interface UndoState {
  deltas: UndoDelta[];
  label: string;
}

export function triggerFileDownload(url: string, fallbackName?: string): void {
  const a = document.createElement("a");
  a.href = url;
  if (fallbackName) {
    a.download = fallbackName;
  }
  document.body.appendChild(a);
  a.click();
  a.remove();
}

export async function downloadBlobEndpoint(url: string, fallbackName: string): Promise<void> {
  const res = await apiFetch(url);
  if (!res.ok) {
    throw await extractApiError(res, `Download failed (${res.status})`);
  }

  const blob = await res.blob();
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const filename = match?.[1] || fallbackName;

  const objectUrl = URL.createObjectURL(blob);
  try {
    triggerFileDownload(objectUrl, filename);
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  }
}

export function useSharedCartAndOrders() {
  const [cart, setCart] = useState<CartResponse>(EMPTY_CART);
  const [orders, setOrders] = useState<OrdersDashboardResponse>(EMPTY_ORDERS);
  const [cartLoading, setCartLoading] = useState(true);
  const [cartError, setCartError] = useState<string | null>(null);
  const [ordersLoading, setOrdersLoading] = useState(true);
  const [ordersError, setOrdersError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const addInFlightRef = useRef(false);
  const cartRef = useRef(cart);
  useEffect(() => {
    cartRef.current = cart;
  }, [cart]);
  const [undoState, setUndoState] = useState<UndoState | null>(null);
  const undoTimerRef = useRef<number | null>(null);

  const clearUndoTimer = useCallback(() => {
    if (undoTimerRef.current !== null) {
      window.clearTimeout(undoTimerRef.current);
      undoTimerRef.current = null;
    }
  }, []);

  const refreshCart = useCallback(async () => {
    setCartLoading(true);
    try {
      const res = await apiFetch("/api/cart");
      if (!res.ok) {
        throw await extractApiError(res, `Failed to load cart (${res.status})`);
      }
      const json: CartResponse = await res.json();
      setCart(json);
      setCartError(null);
    } catch (err) {
      setCartError(err instanceof Error ? err.message : "Failed to load shared cart");
    } finally {
      setCartLoading(false);
    }
  }, []);

  const refreshOrders = useCallback(async () => {
    setOrdersLoading(true);
    try {
      const res = await apiFetch("/api/orders");
      if (!res.ok) {
        throw await extractApiError(res, `Failed to load orders (${res.status})`);
      }
      const json: OrdersDashboardResponse = await res.json();
      setOrders(json);
      setOrdersError(null);
    } catch (err) {
      setOrdersError(err instanceof Error ? err.message : "Failed to load orders");
    } finally {
      setOrdersLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;

    apiFetch("/api/cart")
      .then(async (res) => {
        if (!res.ok) {
          throw await extractApiError(res, `Failed to load cart (${res.status})`);
        }
        return (await res.json()) as CartResponse;
      })
      .then((json) => {
        if (!active) return;
        setCart(json);
        setCartError(null);
      })
      .catch((err) => {
        if (!active) return;
        setCartError(err instanceof Error ? err.message : "Failed to load shared cart");
      })
      .finally(() => {
        if (active) {
          setCartLoading(false);
        }
      });

    apiFetch("/api/orders")
      .then(async (res) => {
        if (!res.ok) {
          throw await extractApiError(res, `Failed to load orders (${res.status})`);
        }
        return (await res.json()) as OrdersDashboardResponse;
      })
      .then((json) => {
        if (!active) return;
        setOrders(json);
        setOrdersError(null);
      })
      .catch((err) => {
        if (!active) return;
        setOrdersError(err instanceof Error ? err.message : "Failed to load orders");
      })
      .finally(() => {
        if (active) {
          setOrdersLoading(false);
        }
      });

    return () => {
      active = false;
      clearUndoTimer();
    };
  }, [clearUndoTimer]);

  const statusIndex: OrderStatusIndex = useMemo(() => {
    return {
      inCartByKey: cart.statusIndex?.inCartByKey ?? orders.statusIndex?.inCartByKey ?? {},
      onOrderByKey: orders.statusIndex?.onOrderByKey ?? cart.statusIndex?.onOrderByKey ?? {},
      duplicateSkus: orders.statusIndex?.duplicateSkus ?? cart.statusIndex?.duplicateSkus ?? {},
    };
  }, [cart.statusIndex, orders.statusIndex]);

  const getPendingStatus = useCallback(
    (itemNo: string, sku?: string): ItemPendingStatus => {
      const keys = new Set<string>();
      if (itemNo.trim()) keys.add(itemNo.trim().toLowerCase());
      if (sku && sku.trim()) keys.add(sku.trim().toLowerCase());

      let inCartQty = 0;
      const seenCartIds = new Set<number>();
      let onOrderQty = 0;
      const seenTicketIds = new Set<string>();
      const onOrderTickets: ItemPendingStatus["onOrderTickets"] = [];

      for (const k of keys) {
        const cartEntry = statusIndex.inCartByKey[k];
        if (cartEntry) {
          for (const line of cartEntry.lines) {
            if (!seenCartIds.has(line.cartItemId)) {
              seenCartIds.add(line.cartItemId);
              inCartQty += line.qty;
            }
          }
        }
        const orderEntry = statusIndex.onOrderByKey[k];
        if (orderEntry) {
          for (const t of orderEntry.tickets) {
            const dedupe = `${t.ticketId}::${t.sku}`;
            if (!seenTicketIds.has(dedupe)) {
              seenTicketIds.add(dedupe);
              onOrderQty += t.qty;
              onOrderTickets.push(t);
            }
          }
        }
      }

      return {
        inCartQty,
        onOrderQty,
        onOrderTickets,
        isPending: inCartQty > 0 || onOrderQty > 0,
      };
    },
    [statusIndex]
  );

  const showUndo = useCallback(
    (deltas: UndoDelta[], label: string) => {
      clearUndoTimer();
      setUndoState({ deltas, label });
      undoTimerRef.current = window.setTimeout(() => {
        setUndoState(null);
      }, 8000);
    },
    [clearUndoTimer]
  );

  const addToCart = useCallback(
    async (
      items: AddToCartItemInput[],
      confirmation?: DoubleOrderConfirmPayload
    ): Promise<CartResponse> => {
      if (addInFlightRef.current) {
        return cartRef.current;
      }
      addInFlightRef.current = true;
      setBusy(true);
      try {
        const res = await apiFetch("/api/cart/items", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items, confirmation: confirmation ?? null }),
        });
        if (!res.ok) {
          throw await extractApiError(res, `Failed to add to cart (${res.status})`);
        }
        const json: { cart: CartResponse; undoDeltas: UndoDelta[] } = await res.json();
        setCart(json.cart);
        const totalAdded = items.reduce((acc, it) => acc + it.orderedQty, 0);
        const label =
          items.length === 1
            ? `Added ${items[0].sku} (${totalAdded}) to cart`
            : `Added ${items.length} items (${totalAdded} units) to cart`;
        showUndo(json.undoDeltas, label);
        return json.cart;
      } finally {
        addInFlightRef.current = false;
        setBusy(false);
      }
    },
    [showUndo]
  );

  const undoLastAdd = useCallback(async () => {
    if (!undoState) return;
    const prevUndo = undoState;
    clearUndoTimer();
    setUndoState(null);
    try {
      const res = await apiFetch("/api/cart/undo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ deltas: prevUndo.deltas }),
      });
      if (!res.ok) {
        throw await extractApiError(res, `Failed to undo cart change (${res.status})`);
      }
      const nextCart: CartResponse = await res.json();
      setCart(nextCart);
    } catch (err) {
      setUndoState(prevUndo);
      throw err instanceof Error ? err : new Error("Failed to undo cart change");
    }
  }, [undoState, clearUndoTimer]);

  const dismissUndo = useCallback(() => {
    clearUndoTimer();
    setUndoState(null);
  }, [clearUndoTimer]);

  const updateCartQty = useCallback(async (itemId: number, orderedQty: number) => {
    const res = await apiFetch(`/api/cart/items/${itemId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ orderedQty }),
    });
    if (!res.ok) {
      throw await extractApiError(res, "Failed to update cart quantity");
    }
    const json: CartResponse = await res.json();
    setCart(json);
    return json;
  }, []);

  const removeCartItem = useCallback(async (itemId: number) => {
    const res = await apiFetch(`/api/cart/items/${itemId}`, {
      method: "DELETE",
    });
    if (!res.ok) {
      throw await extractApiError(res, "Failed to remove cart item");
    }
    const json: CartResponse = await res.json();
    setCart(json);
    return json;
  }, []);

  const clearCart = useCallback(async () => {
    const res = await apiFetch("/api/cart/clear", {
      method: "POST",
    });
    if (!res.ok) {
      throw await extractApiError(res, "Failed to clear cart");
    }
    const json: CartResponse = await res.json();
    setCart(json);
    return json;
  }, []);

  const checkoutSupplier = useCallback(
    async (supplierKey: string): Promise<OrderTicket> => {
      setBusy(true);
      try {
        const res = await apiFetch(`/api/cart/checkout/${encodeURIComponent(supplierKey)}`, {
          method: "POST",
        });
        if (!res.ok) {
          throw await extractApiError(res, "Failed to checkout supplier");
        }
        const json: { ticket: OrderTicket; cart: CartResponse } = await res.json();
        setCart(json.cart);
        await refreshOrders();
        triggerFileDownload(
          `/api/orders/${json.ticket.id}/export-po`,
          `${json.ticket.supplierDisplay}-${json.ticket.ticketNumber}.csv`
        );
        return json.ticket;
      } finally {
        setBusy(false);
      }
    },
    [refreshOrders]
  );

  const addCartToOrder = useCallback(
    async (supplierKey: string, ticketId: number): Promise<AddToOrderResponse> => {
      setBusy(true);
      try {
        const res = await apiFetch(
          `/api/cart/add-to-order/${encodeURIComponent(supplierKey)}/${ticketId}`,
          {
            method: "POST",
          }
        );
        if (!res.ok) {
          throw await extractApiError(res, "Failed to add items to existing order");
        }
        const json: AddToOrderResponse = await res.json();
        setCart(json.cart);
        await refreshOrders();
        triggerFileDownload(
          `/api/orders/${json.ticket.id}/export-po`,
          `${json.ticket.supplierDisplay}-${json.ticket.ticketNumber}.csv`
        );
        return json;
      } finally {
        setBusy(false);
      }
    },
    [refreshOrders]
  );

  const uploadTicketDocument = useCallback(
    async (
      ticketId: number,
      params: {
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
      }
    ): Promise<OrderTicket> => {
      const fileList =
        params.files && params.files.length > 0 ? params.files : params.file ? [params.file] : [];
      const form = new FormData();
      if (fileList.length === 1) {
        form.append("file", fileList[0]);
      } else {
        for (const f of fileList) {
          form.append("files", f);
        }
      }
      form.append("doc_type", params.docType);
      form.append("is_revision", String(params.isRevision));
      if (params.label?.trim()) form.append("label", params.label.trim());
      if (params.labels && params.labels.length > 0) {
        form.append("labels_json", JSON.stringify(params.labels));
      }
      if (params.notes?.trim()) form.append("notes", params.notes.trim());
      if (params.uploadedBy?.trim()) form.append("uploaded_by", params.uploadedBy.trim());
      if (params.poNumber?.trim()) form.append("po_number", params.poNumber.trim());
      if (params.reconciliation && params.reconciliation.length > 0) {
        form.append("reconciliation_json", JSON.stringify(params.reconciliation));
      }
      if (params.reconciliationMode) {
        form.append("reconciliation_mode", params.reconciliationMode);
      }
      if (params.unexpectedLines && params.unexpectedLines.length > 0) {
        form.append("unexpected_lines_json", JSON.stringify(params.unexpectedLines));
      }

      const res = await apiFetch(`/api/orders/${ticketId}/documents`, {
        method: "POST",
        body: form,
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to upload document");
      }
      const updated: OrderTicket = await res.json();
      await refreshOrders();
      return updated;
    },
    [refreshOrders]
  );

  const cancelTicket = useCallback(
    async (ticketId: number, reason?: string): Promise<OrderTicket> => {
      const res = await apiFetch(`/api/orders/${ticketId}/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: reason ?? null }),
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to cancel ticket");
      }
      const updated: OrderTicket = await res.json();
      await refreshOrders();
      return updated;
    },
    [refreshOrders]
  );

  const deleteTicket = useCallback(
    async (ticketId: number): Promise<void> => {
      const res = await apiFetch(`/api/orders/${ticketId}`, {
        method: "DELETE",
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to delete cancelled ticket");
      }
      await refreshOrders();
    },
    [refreshOrders]
  );

  const resolveActionTicket = useCallback(
    async (ticketId: number, note?: string): Promise<OrderTicket> => {
      const res = await apiFetch(`/api/orders/${ticketId}/resolve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note: note ?? null }),
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to resolve ticket");
      }
      const updated: OrderTicket = await res.json();
      await refreshOrders();
      return updated;
    },
    [refreshOrders]
  );

  const readdShortfallToCart = useCallback(
    async (ticketId: number): Promise<void> => {
      const res = await apiFetch(`/api/orders/${ticketId}/readd-to-cart`, {
        method: "POST",
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to re-add shortfall to cart");
      }
      const json: { cart: CartResponse } = await res.json();
      setCart(json.cart);
      await refreshOrders();
    },
    [refreshOrders]
  );

  const acknowledgeDiscrepancies = useCallback(
    async (
      ticketId: number,
      params: {
        discrepancyId?: number;
        acknowledgeAll?: boolean;
        actorName?: string;
        note?: string;
      }
    ): Promise<OrderTicket> => {
      const res = await apiFetch(`/api/orders/${ticketId}/discrepancies/acknowledge`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params),
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to acknowledge discrepancies");
      }
      const updated: OrderTicket = await res.json();
      await refreshOrders();
      return updated;
    },
    [refreshOrders]
  );

  const escalateDiscrepancies = useCallback(
    async (
      ticketId: number,
      params?: {
        discrepancyIds?: number[];
        actorName?: string;
        note?: string;
      }
    ): Promise<OrderTicket> => {
      const res = await apiFetch(`/api/orders/${ticketId}/discrepancies/escalate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(params ?? {}),
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to create Action Required ticket");
      }
      const updated: OrderTicket = await res.json();
      await refreshOrders();
      return updated;
    },
    [refreshOrders]
  );

  const rescanTicketDocuments = useCallback(
    async (ticketId: number): Promise<OrderTicket> => {
      const res = await apiFetch(`/api/orders/${ticketId}/documents/rescan`, {
        method: "POST",
      });
      if (!res.ok) {
        throw await extractApiError(res, "Failed to re-scan documents");
      }
      const updated: OrderTicket = await res.json();
      await refreshOrders();
      return updated;
    },
    [refreshOrders]
  );

  const activeOrderCount = useMemo(
    () =>
      orders.activeByStage.pending_po.length +
      orders.activeByStage.po_created.length +
      orders.activeByStage.quote_received.length +
      orders.activeByStage.dispatched.length,
    [orders.activeByStage]
  );

  return {
    cart,
    orders,
    cartLoading,
    cartError,
    ordersLoading,
    ordersError,
    statusIndex,
    activeOrderCount,
    actionRequiredCount: orders.actionRequired.length,
    busy,
    undoState,
    refreshCart,
    refreshOrders,
    getPendingStatus,
    addToCart,
    undoLastAdd,
    dismissUndo,
    updateCartQty,
    removeCartItem,
    clearCart,
    checkoutSupplier,
    addCartToOrder,
    uploadTicketDocument,
    cancelTicket,
    deleteTicket,
    resolveActionTicket,
    readdShortfallToCart,
    acknowledgeDiscrepancies,
    escalateDiscrepancies,
    rescanTicketDocuments,
  };
}
