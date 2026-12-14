export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/**
 * Parse a raw HTTP error body (FastAPI `{"detail": "..."}` or validation array)
 * into a clean human-readable message without exposing raw JSON syntax.
 */
export function parseApiErrorText(raw: string, fallback: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return fallback;

  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (parsed && typeof parsed === "object" && "detail" in parsed) {
      const detail = (parsed as { detail?: unknown }).detail;
      if (typeof detail === "string" && detail.trim()) {
        return detail.trim();
      }
      if (Array.isArray(detail)) {
        const msgs = detail
          .map((entry) => {
            if (typeof entry === "string") return entry.trim();
            if (entry && typeof entry === "object" && "msg" in entry) {
              const msg = (entry as { msg?: unknown }).msg;
              return typeof msg === "string" ? msg.trim() : "";
            }
            return "";
          })
          .filter(Boolean);
        if (msgs.length > 0) {
          return msgs.join("; ");
        }
      }
    }
    if (typeof parsed === "string" && parsed.trim()) {
      return parsed.trim();
    }
  } catch {
    // Plain-text response body
  }

  return trimmed;
}

/**
 * Read an unsuccessful `fetch` Response and return a structured `ApiError`
 * with a cleanly parsed message.
 */
export async function extractApiError(
  res: Response,
  fallback: string
): Promise<ApiError> {
  try {
    const text = await res.text();
    return new ApiError(parseApiErrorText(text, fallback), res.status);
  } catch {
    return new ApiError(fallback, res.status);
  }
}
