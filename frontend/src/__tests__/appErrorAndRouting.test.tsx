import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { ErrorBoundary } from "../components/ErrorBoundary";
import {
  EMPTY_CART_RESPONSE,
  EMPTY_ORDERS_RESPONSE,
  makeAnalyzeResponse,
  makeStockItem,
} from "./testFixtures";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("App error handling, routing, abort guards, and double-click protection", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("stops after 1 failed /api/default 500 fetch, shows parsed detail (not raw JSON), and recovers on Retry", async () => {
    const user = userEvent.setup();
    let defaultCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "staff", isAdmin: true });
      }
      if (url.startsWith("/api/default")) {
        defaultCalls += 1;
        if (defaultCalls === 1) {
          return jsonResponse({ detail: "Database unavailable" }, 500);
        }
        return jsonResponse(makeAnalyzeResponse());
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
      if (url === "/api/cart") return jsonResponse(EMPTY_CART_RESPONSE);
      if (url === "/api/orders") return jsonResponse(EMPTY_ORDERS_RESPONSE);
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("Database unavailable")).toBeInTheDocument();
    });
    expect(screen.queryByText(/\{"detail"/)).not.toBeInTheDocument();

    // Wait a tick to ensure no infinite retry loop fires extra /api/default requests
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(defaultCalls).toBe(1);

    const retryButtons = screen.getAllByRole("button", { name: "Retry" });
    await user.click(retryButtons[0]);

    await waitFor(() => {
      expect(screen.getByText("ITEM-1")).toBeInTheDocument();
    });
    expect(defaultCalls).toBe(2);
  });

  it("renders onboarding prompt on /api/default 404 without infinite retry loop", async () => {
    let defaultCalls = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "staff", isAdmin: true });
      }
      if (url.startsWith("/api/default")) {
        defaultCalls += 1;
        return jsonResponse(
          { detail: "STOCKLEVELINFO.TXT not found in project root" },
          404
        );
      }
      if (url === "/api/session") {
        return jsonResponse({
          deviceId: "dev-1",
          datasetEpoch: 1,
          lastResetReason: null,
          activeStockName: null,
          position: null,
        });
      }
      if (url === "/api/cart") return jsonResponse(EMPTY_CART_RESPONSE);
      if (url === "/api/orders") return jsonResponse(EMPTY_ORDERS_RESPONSE);
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("No Stock File Loaded")).toBeInTheDocument();
    });
    expect(
      screen.getByRole("button", { name: /Upload STOCKLEVELINFO\.TXT/i })
    ).toBeInTheDocument();

    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    expect(defaultCalls).toBe(1);
  });

  it("aborts stale /api/default request when coverMonths changes rapidly", async () => {
    const user = userEvent.setup();
    let resolveFirst: ((res: Response) => void) | null = null;
    const signals: Array<AbortSignal | null | undefined> = [];
    let callIdx = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return Promise.resolve(
          jsonResponse({ id: 1, username: "staff", isAdmin: true })
        );
      }
      if (url.startsWith("/api/default")) {
        signals.push(init?.signal);
        callIdx += 1;
        if (callIdx === 1) {
          return new Promise<Response>((resolve) => {
            resolveFirst = resolve;
          });
        }
        return Promise.resolve(
          jsonResponse(
            makeAnalyzeResponse([makeStockItem({ itemNo: "LATEST-ITEM" })])
          )
        );
      }
      if (url === "/api/session") {
        return Promise.resolve(
          jsonResponse({
            deviceId: "dev-1",
            datasetEpoch: 1,
            lastResetReason: null,
            activeStockName: "STOCKLEVELINFO.TXT",
            position: null,
          })
        );
      }
      if (url === "/api/cart") return Promise.resolve(jsonResponse(EMPTY_CART_RESPONSE));
      if (url === "/api/orders") return Promise.resolve(jsonResponse(EMPTY_ORDERS_RESPONSE));
      return Promise.resolve(jsonResponse({}));
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    // Open drawer and change Stock Cover Threshold before first request finishes
    await user.click(await screen.findByRole("button", { name: /Open menu/i }));
    const coverSelect = await screen.findByLabelText("Stock Cover Threshold");
    await user.selectOptions(coverSelect, "0.5");

    await waitFor(() => {
      expect(screen.getByText("LATEST-ITEM")).toBeInTheDocument();
    });
    expect(signals[0]?.aborted).toBe(true);

    // Resolve the stale first request after latest already rendered; UI must keep LATEST-ITEM
    await act(async () => {
      resolveFirst?.(
        jsonResponse(
          makeAnalyzeResponse([makeStockItem({ itemNo: "STALE-ITEM" })])
        )
      );
    });
    expect(screen.getByText("LATEST-ITEM")).toBeInTheDocument();
    expect(screen.queryByText("STALE-ITEM")).not.toBeInTheDocument();
  });

  it("blocks duplicate POST /api/cart/items requests on double-click of Add to Cart", async () => {
    const user = userEvent.setup();
    let addCalls = 0;
    let resolveAdd: ((res: Response) => void) | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return Promise.resolve(
          jsonResponse({ id: 1, username: "staff", isAdmin: true })
        );
      }
      if (url.startsWith("/api/default")) {
        return Promise.resolve(jsonResponse(makeAnalyzeResponse()));
      }
      if (url === "/api/session") {
        return Promise.resolve(
          jsonResponse({
            deviceId: "dev-1",
            datasetEpoch: 1,
            lastResetReason: null,
            activeStockName: "STOCKLEVELINFO.TXT",
            position: null,
          })
        );
      }
      if (url === "/api/cart") return Promise.resolve(jsonResponse(EMPTY_CART_RESPONSE));
      if (url === "/api/orders") return Promise.resolve(jsonResponse(EMPTY_ORDERS_RESPONSE));
      if (url === "/api/cart/items" && init?.method === "POST") {
        addCalls += 1;
        return new Promise<Response>((resolve) => {
          resolveAdd = resolve;
        });
      }
      return Promise.resolve(jsonResponse({}));
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    const addBtn = await screen.findByRole("button", { name: "Add to Cart" });
    await user.click(addBtn);
    expect(addBtn).toBeDisabled();
    await user.click(addBtn);

    expect(addCalls).toBe(1);

    await act(async () => {
      resolveAdd?.(
        jsonResponse({ cart: EMPTY_CART_RESPONSE, undoDeltas: [] })
      );
    });
    await waitFor(() => {
      expect(addBtn).not.toBeDisabled();
    });
  });

  it("renders a 404 route for unknown paths", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "staff", isAdmin: true });
      }
      if (url.startsWith("/api/default")) {
        return jsonResponse(makeAnalyzeResponse());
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
      if (url === "/api/cart") return jsonResponse(EMPTY_CART_RESPONSE);
      if (url === "/api/orders") return jsonResponse(EMPTY_ORDERS_RESPONSE);
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/does-not-exist"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByText("Page Not Found")).toBeInTheDocument();
    });
    expect(screen.getByRole("link", { name: "Back to Reorder" })).toHaveAttribute(
      "href",
      "/"
    );
  });

  it("ErrorBoundary catches render errors and recovers on Try Again", async () => {
    const user = userEvent.setup();
    const consoleSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    let shouldThrow = true;

    function Bomb() {
      if (shouldThrow) {
        throw new Error("Boom during render");
      }
      return <div>Recovered cleanly</div>;
    }

    render(
      <ErrorBoundary>
        <Bomb />
      </ErrorBoundary>
    );

    expect(screen.getByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByText("Boom during render")).toBeInTheDocument();

    shouldThrow = false;
    await user.click(screen.getByRole("button", { name: "Try Again" }));
    expect(screen.getByText("Recovered cleanly")).toBeInTheDocument();
    consoleSpy.mockRestore();
  });
});
