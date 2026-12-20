export const CSRF_HEADER_NAME = "X-Requested-With";
export const CSRF_HEADER_VALUE = "XMLHttpRequest";

const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function onUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(): void {
  for (const listener of unauthorizedListeners) {
    listener();
  }
}

function toHeaderRecord(headers?: HeadersInit): Record<string, string> {
  const out: Record<string, string> = {};
  if (!headers) return out;
  if (headers instanceof Headers) {
    headers.forEach((value, key) => {
      out[key] = value;
    });
    return out;
  }
  if (Array.isArray(headers)) {
    for (const [key, value] of headers) {
      out[key] = value;
    }
    return out;
  }
  for (const [key, value] of Object.entries(headers)) {
    if (value !== undefined) {
      out[key] = String(value);
    }
  }
  return out;
}

function hasHeaderCaseInsensitive(
  headers: Record<string, string>,
  targetName: string
): boolean {
  const lower = targetName.toLowerCase();
  return Object.keys(headers).some((k) => k.toLowerCase() === lower);
}

function resolveUrlString(input: RequestInfo | URL): string {
  if (typeof input === "string") return input;
  if (input instanceof URL) return input.toString();
  return input.url;
}

/**
 * Shared fetch wrapper adding credentials, CSRF custom header on mutating methods,
 * and centralized 401 session-expiration notifications.
 */
export async function apiFetch(
  input: RequestInfo | URL,
  init: RequestInit = {}
): Promise<Response> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = toHeaderRecord(init.headers);
  if (
    MUTATING_METHODS.has(method) &&
    !hasHeaderCaseInsensitive(headers, CSRF_HEADER_NAME)
  ) {
    headers[CSRF_HEADER_NAME] = CSRF_HEADER_VALUE;
  }

  const nextInit: RequestInit = {
    ...init,
    credentials: init.credentials ?? "same-origin",
  };
  if (Object.keys(headers).length > 0) {
    nextInit.headers = headers;
  }

  const res = await fetch(input, nextInit);
  if (res.status === 401) {
    const url = resolveUrlString(input);
    if (
      !url.startsWith("/api/auth/login") &&
      !url.startsWith("/api/auth/me") &&
      !url.startsWith("/api/auth/logout")
    ) {
      notifyUnauthorized();
    }
  }
  return res;
}
