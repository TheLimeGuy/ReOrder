import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";
import { applyRoundingPreview, calculatePreviewPrice, formatZarPrice } from "../lib/pricingFormat";
import { PublicPricingItem, PublicPricingResponse } from "../types/pricing";

class MockEventSource {
  static instances: MockEventSource[] = [];
  url: string;
  closed = false;

  constructor(url: string) {
    this.url = url;
    MockEventSource.instances.push(this);
  }

  addEventListener() {}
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

const SAMPLE_ITEMS: PublicPricingItem[] = [
  {
    sku: "SSD-1TB",
    description: "Crucial 1TB NVMe SSD",
    category: "SSD",
    imageUrl: "https://cdn.example.com/ssd.jpg",
    availability: "in_stock",
    priceInclVat: 1437.5,
  },
  {
    sku: "MON-24FHD",
    description: "LG 24 inch FHD Monitor",
    category: "MON",
    imageUrl: "javascript:alert(1)",
    availability: "available_to_order",
    priceInclVat: 2875.0,
  },
  {
    sku: "CAB-HDMI2M",
    description: "HDMI 2m Cable",
    category: "CAB",
    imageUrl: null,
    availability: "out_of_stock",
    priceInclVat: null,
  },
];

function makePricingResponse(
  items: PublicPricingItem[],
  overrides: Partial<PublicPricingResponse> = {}
): PublicPricingResponse {
  return {
    items,
    categories: ["CAB", "MON", "SSD"],
    totalItems: items.length,
    page: 1,
    pageSize: 24,
    totalPages: 1,
    vatPct: 15,
    currency: "ZAR",
    ...overrides,
  };
}

describe("Customer-facing pricing page & staff settings modal", () => {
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

  it("renders /pricing without login, calls only public endpoints, hides staff settings button, and shows zero internal terms", async () => {
    const requestedUrls: string[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      requestedUrls.push(url);
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Authentication required" }, 401);
      }
      if (url.startsWith("/api/public/pricing/items")) {
        return jsonResponse(makePricingResponse(SAMPLE_ITEMS));
      }
      return jsonResponse({ detail: `Unexpected call: ${url}` }, 500);
    });

    const { container } = render(
      <MemoryRouter initialEntries={["/pricing"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText("Product Price List")).toBeInTheDocument();
    expect(await screen.findByText("Crucial 1TB NVMe SSD")).toBeInTheDocument();
    expect(screen.getByText("R1,437.50")).toBeInTheDocument();
    expect(screen.getByText("R2,875.00")).toBeInTheDocument();
    expect(screen.getByText("Price on request")).toBeInTheDocument();
    expect(screen.queryByText("Sign in to ReOrder")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pricing Settings" })).not.toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Staff navigation" })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("navigation", { name: "Mobile staff navigation" })
    ).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Staff Login" })).toHaveAttribute("href", "/login");

    // Valid image rendered safely, unsafe javascript: image stripped
    const ssdImg = screen.getByRole("img", { name: "Crucial 1TB NVMe SSD" });
    expect(ssdImg).toHaveAttribute("src", "https://cdn.example.com/ssd.jpg");
    expect(ssdImg).toHaveAttribute("referrerpolicy", "no-referrer");
    expect(screen.queryByRole("img", { name: "LG 24 inch FHD Monitor" })).not.toBeInTheDocument();

    // Zero cost / margin / supplier / distributor leakage in rendered text
    const visibleText = container.textContent?.toLowerCase() ?? "";
    for (const forbidden of [
      "dealer cost",
      "margin",
      "supplier",
      "distributor",
      "markup",
      "price_excl",
    ]) {
      expect(visibleText).not.toContain(forbidden);
    }

    // No protected API calls or SSE opened when logged out
    expect(requestedUrls.some((u) => u.startsWith("/api/default"))).toBe(false);
    expect(requestedUrls.some((u) => u.startsWith("/api/cart"))).toBe(false);
    expect(requestedUrls.some((u) => u.startsWith("/api/orders"))).toBe(false);
    expect(requestedUrls.some((u) => u.startsWith("/api/session"))).toBe(false);
    expect(requestedUrls.some((u) => u.startsWith("/api/pricing/settings"))).toBe(false);
    expect(MockEventSource.instances).toHaveLength(0);
  });

  it("filters by search, category, in-stock toggle, sort, and switches between cards and table views", async () => {
    const user = userEvent.setup();
    const pricingUrls: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ detail: "Authentication required" }, 401);
      }
      if (url.startsWith("/api/public/pricing/items")) {
        pricingUrls.push(url);
        const parsed = new URL(url, "http://localhost");
        let filtered = [...SAMPLE_ITEMS];
        const q = parsed.searchParams.get("q")?.toLowerCase() ?? "";
        const cat = parsed.searchParams.get("category") ?? "";
        const inStock = parsed.searchParams.get("in_stock_only") === "true";
        if (q) {
          filtered = filtered.filter(
            (i) => i.description.toLowerCase().includes(q) || i.sku.toLowerCase().includes(q)
          );
        }
        if (cat) {
          filtered = filtered.filter((i) => i.category === cat);
        }
        if (inStock) {
          filtered = filtered.filter((i) => i.availability === "in_stock");
        }
        return jsonResponse(makePricingResponse(filtered));
      }
      return jsonResponse({}, 404);
    });

    render(
      <MemoryRouter initialEntries={["/pricing"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText("Crucial 1TB NVMe SSD")).toBeInTheDocument();

    // Category filter
    await user.selectOptions(screen.getByLabelText("Category"), "MON");
    await waitFor(() => {
      expect(screen.getByText("LG 24 inch FHD Monitor")).toBeInTheDocument();
      expect(screen.queryByText("Crucial 1TB NVMe SSD")).not.toBeInTheDocument();
    });

    // Clear filters
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => {
      expect(screen.getByText("Crucial 1TB NVMe SSD")).toBeInTheDocument();
      expect(screen.getByText("LG 24 inch FHD Monitor")).toBeInTheDocument();
    });

    // Search input (debounced)
    await user.type(screen.getByLabelText("Search Products"), "HDMI");
    await waitFor(() => {
      expect(screen.getByText("HDMI 2m Cable")).toBeInTheDocument();
      expect(screen.queryByText("Crucial 1TB NVMe SSD")).not.toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Clear search" }));
    await waitFor(() => {
      expect(screen.getByText("Crucial 1TB NVMe SSD")).toBeInTheDocument();
    });

    // In stock only toggle
    await user.click(screen.getByLabelText("In stock only"));
    await waitFor(() => {
      expect(screen.getByText("Crucial 1TB NVMe SSD")).toBeInTheDocument();
      expect(screen.queryByText("LG 24 inch FHD Monitor")).not.toBeInTheDocument();
      expect(screen.queryByText("HDMI 2m Cable")).not.toBeInTheDocument();
    });

    // Sort select
    await user.selectOptions(screen.getByLabelText("Sort By"), "price_desc");
    await waitFor(() => {
      expect(pricingUrls.some((u) => u.includes("sort=price_desc"))).toBe(true);
    });

    // Switch to Flowbite Table view
    await user.click(screen.getByRole("button", { name: "Table" }));
    const table = await screen.findByTestId("table-element");
    expect(within(table).getByText("SSD-1TB")).toBeInTheDocument();
    expect(within(table).getByText("R1,437.50")).toBeInTheDocument();
  });

  it("shows Pricing Settings button when logged in, opens Flowbite Modal, saves settings with CSRF header, and refreshes prices", async () => {
    const user = userEvent.setup();
    let savedSettings = {
      vatPct: 15,
      defaultMarginPct: 25,
      categoryMargins: { SSD: 20 },
      roundingMode: "exact",
    };
    let pricingFetches = 0;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "staff", isAdmin: true });
      }
      if (url.startsWith("/api/public/pricing/items")) {
        pricingFetches += 1;
        const price = savedSettings.roundingMode === "dot_99" ? 1391.99 : 1380.0;
        return jsonResponse(
          makePricingResponse([{ ...SAMPLE_ITEMS[0], priceInclVat: price }], {
            vatPct: savedSettings.vatPct,
          })
        );
      }
      if (url === "/api/pricing/settings" && (!init?.method || init.method === "GET")) {
        return jsonResponse({
          settings: savedSettings,
          categories: ["MON", "SSD"],
          roundingModes: ["exact", "nearest_1", "nearest_5", "dot_99"],
        });
      }
      if (url === "/api/pricing/settings" && init?.method === "PUT") {
        expect(new Headers(init.headers).get("X-Requested-With")).toBe("XMLHttpRequest");
        savedSettings = JSON.parse(String(init.body));
        return jsonResponse({ settings: savedSettings });
      }
      return jsonResponse({}, 404);
    });

    render(
      <MemoryRouter initialEntries={["/pricing"]}>
        <App />
      </MemoryRouter>
    );

    expect(await screen.findByText("R1,380.00")).toBeInTheDocument();

    const mobileNav = screen.getByRole("navigation", { name: "Mobile staff navigation" });
    expect(mobileNav.className).toContain("sm:hidden");
    expect(within(mobileNav).getByRole("link", { name: "Reorder" })).toHaveAttribute("href", "/");
    expect(within(mobileNav).getByRole("link", { name: "Checkout" })).toHaveAttribute(
      "href",
      "/checkout"
    );
    expect(within(mobileNav).getByRole("link", { name: "Orders" })).toHaveAttribute(
      "href",
      "/orders"
    );

    const desktopNav = screen.getByRole("navigation", { name: "Staff navigation" });
    expect(desktopNav.className).toContain("sm:inline-flex");
    expect(within(desktopNav).getByRole("link", { name: "Reorder" })).toHaveAttribute("href", "/");

    const settingsBtn = screen.getByRole("button", { name: "Pricing Settings" });
    await user.click(settingsBtn);

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Pricing Settings")).toBeInTheDocument();
    expect(await within(dialog).findByLabelText("VAT (%)")).toHaveValue(15);

    const vatInput = within(dialog).getByLabelText("VAT (%)");
    await user.clear(vatInput);
    await user.type(vatInput, "16");

    await user.selectOptions(within(dialog).getByLabelText("Rounding Mode"), "dot_99");

    // Add a custom category rule
    await user.type(within(dialog).getByLabelText("Add Category Code"), "cab");
    await user.type(within(dialog).getByLabelText("Margin (%)"), "30");
    await user.click(within(dialog).getByRole("button", { name: "Add Rule" }));
    expect(within(dialog).getByLabelText("Margin percentage for CAB")).toHaveValue(30);

    const fetchesBeforeSave = pricingFetches;
    await user.click(within(dialog).getByRole("button", { name: "Save Settings" }));

    expect(await within(dialog).findByText("Pricing settings saved.")).toBeInTheDocument();
    expect(savedSettings).toEqual({
      vatPct: 16,
      defaultMarginPct: 25,
      categoryMargins: { CAB: 30, SSD: 20 },
      roundingMode: "dot_99",
    });

    await waitFor(() => {
      expect(pricingFetches).toBeGreaterThan(fetchesBeforeSave);
      expect(screen.getByText("R1,391.99")).toBeInTheDocument();
    });
  });

  it("formats ZAR prices and computes rounding previews accurately", () => {
    expect(formatZarPrice(null)).toBe("Price on request");
    expect(formatZarPrice(99.9)).toBe("R99.90");
    expect(formatZarPrice(12345.678)).toBe("R12,345.68");

    expect(applyRoundingPreview(114.49, "nearest_1")).toBe(114);
    expect(applyRoundingPreview(114.5, "nearest_1")).toBe(115);
    expect(applyRoundingPreview(112.49, "nearest_5")).toBe(110);
    expect(applyRoundingPreview(112.5, "nearest_5")).toBe(115);
    expect(applyRoundingPreview(115.0, "dot_99")).toBe(114.99);
    expect(applyRoundingPreview(115.01, "dot_99")).toBe(115.99);
    expect(calculatePreviewPrice(100, 20, 15, "exact")).toBe(138);
    expect(calculatePreviewPrice(100, 20, 16, "dot_99")).toBe(139.99);
  });
});
