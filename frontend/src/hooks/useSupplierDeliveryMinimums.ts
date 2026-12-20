import { useCallback, useEffect, useState } from "react";
import { apiFetch } from "../lib/apiClient";
import { extractApiError } from "../lib/apiError";
import {
  SupplierDeliveryMinimum,
  SupplierDeliveryMinimumMutationResponse,
  SupplierDeliveryMinimumsResponse,
} from "../types/orders";

export function useSupplierDeliveryMinimums(enabled: boolean) {
  const [minimums, setMinimums] = useState<Record<string, SupplierDeliveryMinimum>>({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refreshMinimums = useCallback(async () => {
    setLoading(true);
    try {
      const res = await apiFetch("/api/suppliers/delivery-minimums");
      if (!res.ok) {
        throw await extractApiError(
          res,
          `Failed to load supplier delivery minimums (${res.status})`
        );
      }
      const json: SupplierDeliveryMinimumsResponse = await res.json();
      setMinimums(json.minimums ?? {});
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load supplier delivery minimums");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!enabled) return;
    void refreshMinimums();
  }, [enabled, refreshMinimums]);

  const saveDeliveryMinimum = useCallback(
    async (
      supplierKey: string,
      freeDeliveryMin: number | null,
      supplierDisplay?: string
    ): Promise<void> => {
      const res = await apiFetch(
        `/api/suppliers/delivery-minimums/${encodeURIComponent(supplierKey)}`,
        {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            freeDeliveryMin,
            supplierDisplay: supplierDisplay ?? null,
          }),
        }
      );
      if (!res.ok) {
        throw await extractApiError(res, `Failed to save free-delivery minimum (${res.status})`);
      }
      const json: SupplierDeliveryMinimumMutationResponse = await res.json();
      setMinimums(json.minimums ?? {});
      setError(null);
    },
    []
  );

  return {
    minimums,
    loading,
    error,
    refreshMinimums,
    saveDeliveryMinimum,
  };
}
