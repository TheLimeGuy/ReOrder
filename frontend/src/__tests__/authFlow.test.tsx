import { act, render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { useDeviceSession } from "../hooks/useDeviceSession";
import { getSafeRedirectTarget } from "../pages/LoginPage";
import {
  EMPTY_CART_RESPONSE,
  EMPTY_ORDERS_RESPONSE,
  makeAnalyzeResponse,
} from "./testFixtures";

class MockEventSource {
  static instances: MockEventSource[] = [];
  url: string;
  onopen: ((ev: Event) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private listeners = new Map<string, Array<(ev: MessageEvent) => void>>();
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener(type: string, cb: EventListenerOrEventListenerObject) {
    const arr = this.listeners.get(type) ?? [];
    arr.push(cb as (ev: MessageEvent) => void);
    this.listeners.set(type, arr);
  }

  close() {
    this.closed = true;
  }
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Frontend authentication, route protection, CSRF headers, and SSE lifecycle", () => {
  const OriginalEventSource = globalThis.EventSource;

  beforeEach(() => {
    localStorage.clear();
    MockEventSource.instances = [];
    (globalThis as unknown as { EventSource: typeof EventSource }).EventSource =
      MockEventSource as unknown as typeof EventSource;
  });

  afterEach(() => {
    (globalThis as unknown as { EventSource: typeof EventSource }).EventSource =
      OriginalEventSource;
  });

  it.each(["/", "/checkout", "/orders", "/orders/42"])(
    "redirects unauthenticated navigation from %s to /login without protected API or SSE calls",
    async (initialRoute) => {
      const requestedUrls: string[] = [];
      vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
        const url = typeof input === "string" ? input : input.toString();
        requestedUrls.push(url);
        if (url === "/api/auth/me") {
          return jsonResponse({ detail: "Authentication required" }, 401);
        }
        return jsonResponse({ detail: "Should not be called" }, 500);
      });

      render(
        <MemoryRouter initialEntries={[initialRoute]}>
          <App />
        </MemoryRouter>
      );

      expect(await screen.findByText("Sign in to ReOrder")).toBeInTheDocument();
      expect(screen.getByTestId("flowbite-card")).toBeInTheDocument();
      expect(screen.getByLabelText("Username")).toBeInTheDocument();
      expect(screen.getByLabelText("Password")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();

      expect(requestedUrls).toEqual(["/api/auth/me"]);
      expect(MockEventSource.instances).toHaveLength(0);
    }
  );

  it("displays Flowbite Alert errors on 401 and 429 login failures", async () => {
    const user = userEvent.setup();
    let loginAttempts = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Authentication required" }, 401);
      }
      if (url === "/api/auth/login" && init?.method === "POST") {
        loginAttempts += 1;
        const headers = new Headers(init.headers);
        expect(headers.get("X-Requested-With")).toBe("XMLHttpRequest");
        if (loginAttempts === 1) {
          return jsonResponse({ detail: "Invalid username or password" }, 401);
        }
        return jsonResponse(
          { detail: "Too many failed login attempts. Try again later." },
          429
        );
      }
      return jsonResponse({}, 404);
    });

    render(
      <MemoryRouter initialEntries={["/login"]}>
        <App />
      </MemoryRouter>
    );

    const usernameInput = await screen.findByLabelText("Username");
    const passwordInput = screen.getByLabelText("Password");
    const submitBtn = screen.getByRole("button", { name: "Sign in" });

    await user.type(usernameInput, "alice");
    await user.type(passwordInput, "wrong-password");
    await user.click(submitBtn);

    const alert401 = await screen.findByRole("alert");
    expect(alert401).toHaveTextContent("Invalid username or password");

    await user.click(submitBtn);
    const alert429 = await screen.findByRole("alert");
    expect(alert429).toHaveTextContent(
      "Too many failed login attempts. Try again later."
    );
  });

  it("logs in, opens SSE, displays user + Log out in AppHeader, and closes SSE on logout", async () => {
    const user = userEvent.setup();
    let authenticated = false;
    const mutationHeaders: Record<string, string | null> = {};

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        if (!authenticated) {
          return jsonResponse({ detail: "Authentication required" }, 401);
        }
        return jsonResponse({ id: 7, username: "alice", isAdmin: true });
      }
      if (url === "/api/auth/login" && init?.method === "POST") {
        mutationHeaders.login = new Headers(init.headers).get("X-Requested-With");
        authenticated = true;
        return jsonResponse({ id: 7, username: "alice", isAdmin: true });
      }
      if (url === "/api/auth/logout" && init?.method === "POST") {
        mutationHeaders.logout = new Headers(init.headers).get("X-Requested-With");
        authenticated = false;
        return jsonResponse({ ok: true });
      }
      if (url.startsWith("/api/default")) {
        return jsonResponse(makeAnalyzeResponse());
      }
      if (url === "/api/session") {
        return jsonResponse({
          deviceId: "dev-auth-1",
          datasetEpoch: 1,
          lastResetReason: null,
          activeStockName: "STOCKLEVELINFO.TXT",
          position: null,
        });
      }
      if (url === "/api/cart") return jsonResponse(EMPTY_CART_RESPONSE);
      if (url === "/api/orders") return jsonResponse(EMPTY_ORDERS_RESPONSE);
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/checkout"]}>
        <App />
      </MemoryRouter>
    );

    // Redirected to /login; SSE must not open before login
    expect(await screen.findByText("Sign in to ReOrder")).toBeInTheDocument();
    expect(MockEventSource.instances).toHaveLength(0);

    await user.type(screen.getByLabelText("Username"), "alice");
    await user.type(screen.getByLabelText("Password"), "strong-pass");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    // Redirects back to /checkout and renders authenticated header with username & Log out
    expect(await screen.findByText("Cart & Supplier Checkout")).toBeInTheDocument();
    expect(screen.getByTitle("Signed in as alice")).toHaveTextContent("alice");
    const logoutBtn = screen.getByRole("button", { name: "Log out" });
    expect(logoutBtn).toBeInTheDocument();
    expect(mutationHeaders.login).toBe("XMLHttpRequest");

    // SSE opened upon authentication
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const es = MockEventSource.instances[0];
    expect(es.url).toBe("/api/events");
    expect(es.closed).toBe(false);

    // Logout revokes session, closes SSE, and returns to /login
    await user.click(logoutBtn);
    expect(await screen.findByText("Sign in to ReOrder")).toBeInTheDocument();
    expect(mutationHeaders.logout).toBe("XMLHttpRequest");
    expect(es.closed).toBe(true);
  });

  it("clears auth state, closes SSE, and redirects to /login when an API call returns 401", async () => {
    const user = userEvent.setup();

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "alice", isAdmin: true });
      }
      if (url.startsWith("/api/default")) {
        return jsonResponse(makeAnalyzeResponse());
      }
      if (url === "/api/session") {
        return jsonResponse({
          deviceId: "dev-auth-2",
          datasetEpoch: 1,
          lastResetReason: null,
          activeStockName: "STOCKLEVELINFO.TXT",
          position: null,
        });
      }
      if (url === "/api/cart") return jsonResponse(EMPTY_CART_RESPONSE);
      if (url === "/api/orders") return jsonResponse(EMPTY_ORDERS_RESPONSE);
      if (url === "/api/cart/items" && init?.method === "POST") {
        expect(new Headers(init.headers).get("X-Requested-With")).toBe(
          "XMLHttpRequest"
        );
        return jsonResponse({ detail: "Session expired" }, 401);
      }
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    const addBtn = await screen.findByRole("button", { name: "Add to Cart" });
    await waitFor(() => {
      expect(MockEventSource.instances).toHaveLength(1);
    });
    const es = MockEventSource.instances[0];

    await user.click(addBtn);

    expect(await screen.findByText("Sign in to ReOrder")).toBeInTheDocument();
    expect(es.closed).toBe(true);
  });

  it("useDeviceSession only opens EventSource when enabled and closes cleanly when disabled", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse({
        deviceId: "dev-hook-1",
        datasetEpoch: 1,
        lastResetReason: null,
        activeStockName: null,
        position: null,
      })
    );

    const { rerender } = renderHook(
      ({ enabled }: { enabled: boolean }) =>
        useDeviceSession({
          enabled,
          onRemoteDatasetReset: vi.fn(),
        }),
      { initialProps: { enabled: false } }
    );

    await act(async () => {
      await Promise.resolve();
    });
    expect(MockEventSource.instances).toHaveLength(0);
    expect(fetchMock).not.toHaveBeenCalled();

    rerender({ enabled: true });
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/session",
      expect.objectContaining({ credentials: "same-origin" })
    );
    expect(MockEventSource.instances).toHaveLength(1);
    const es = MockEventSource.instances[0];
    expect(es.closed).toBe(false);

    rerender({ enabled: false });
    expect(es.closed).toBe(true);
  });

  it("getSafeRedirectTarget rejects open-redirect vectors including backslashes", () => {
    expect(getSafeRedirectTarget({ from: "/checkout?tab=1" })).toBe("/checkout?tab=1");
    expect(getSafeRedirectTarget({ from: "//evil.example" })).toBe("/");
    expect(getSafeRedirectTarget({ from: "/\\evil.example" })).toBe("/");
    expect(getSafeRedirectTarget({ from: "/foo\\bar" })).toBe("/");
    expect(getSafeRedirectTarget({ from: "https://evil.example" })).toBe("/");
    expect(getSafeRedirectTarget({ from: "/login" })).toBe("/");
    expect(getSafeRedirectTarget(null)).toBe("/");
  });
});
