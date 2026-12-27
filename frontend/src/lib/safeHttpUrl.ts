/**
 * Strictly validate an external HTTP/HTTPS URL before rendering in <a href> or <img src>.
 * Rejects javascript:, data:, vbscript:, file:, protocol-relative //, and malformed URLs.
 */
export function safeHttpUrl(raw?: string | null): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  // eslint-disable-next-line no-control-regex -- Intentionally rejecting ASCII control characters in URLs
  if (/[\u0000-\u001F\u007F]/.test(trimmed)) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
      return null;
    }
    if (!parsed.hostname) {
      return null;
    }
    return parsed.href;
  } catch {
    return null;
  }
}

/**
 * Allow either a strict external http(s) URL or a same-origin /api/ relative endpoint.
 */
export function safeDocumentUrl(raw?: string | null): string | null {
  if (!raw) return null;
  const trimmed = raw.trim();
  // eslint-disable-next-line no-control-regex -- Intentionally rejecting ASCII control characters in URLs
  if (!trimmed || /[\u0000-\u001F\u007F]/.test(trimmed)) return null;
  if (trimmed.startsWith("/api/") && !trimmed.startsWith("//")) {
    return trimmed;
  }
  return safeHttpUrl(trimmed);
}
