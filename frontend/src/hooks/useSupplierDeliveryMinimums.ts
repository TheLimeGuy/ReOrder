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
  const [loading, setLoading] = useState(enabled);
  const [error, setError] = useState<string | null>(null);
  const [prevEnabled, setPrevEnabled] = useState(enabled);

  if (enabled !== prevEnabled) {
    setPrevEnabled(enabled);
    if (enabled) {
      setLoading(true);
    }
  }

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
    const controller = new AbortController();
    apiFetch("/api/suppliers/delivery-minimums", { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) {
          throw await extractApiError(
            res,
            `Failed to load supplier delivery minimums (${res.status})`
          );
        }
        return (await res.json()) as SupplierDeliveryMinimumsResponse;
      })
      .then((json) => {
        if (controller.signal.aborted) return;
        setMinimums(json.minimums ?? {});
        setError(null);
      })
      .catch((err) => {
        if (
          controller.signal.aborted ||
          (err instanceof DOMException && err.name === "AbortError")
        ) {
          return;
        }
        setError(err instanceof Error ? err.message : "Failed to load supplier delivery minimums");
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [enabled]);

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
