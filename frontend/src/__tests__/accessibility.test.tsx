import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Alert, ThemeProvider } from "flowbite-react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import App from "../App";
import { AppHeader } from "../components/AppHeader";
import { ColumnFilterPopover } from "../components/ColumnFilterPopover";
import { ImageLightbox, LightboxItem } from "../components/ImageLightbox";
import { InStockFilterPopover } from "../components/InStockFilterPopover";
import { OptionsDrawer } from "../components/OptionsDrawer";
import { StockTable } from "../components/StockTable";
import { SupplierAutocompleteInput } from "../components/SupplierAutocompleteInput";
import { UndoToast } from "../components/UndoToast";
import { amoledTheme } from "../theme/amoledTheme";
import {
  EMPTY_CART_RESPONSE,
  EMPTY_ORDERS_RESPONSE,
  makeAnalyzeResponse,
  makeStockItem,
} from "./testFixtures";

describe("WCAG AA accessibility across lightbox, table headers, popovers, combobox, and header", () => {
  it("ImageLightbox moves focus on open, traps Tab, closes on Escape, and restores focus", async () => {
    const user = userEvent.setup();

    function Wrapper() {
      const [item, setItem] = useState<LightboxItem | null>(null);
      return (
        <div>
          <button
            type="button"
            onClick={() =>
              setItem({
                src: "https://example.com/img.png",
                sku: "SKU-1",
                description: "Test Product",
                url: "https://example.com/item",
              })
            }
          >
            Open Lightbox
          </button>
          <ImageLightbox item={item} onClose={() => setItem(null)} />
        </div>
      );
    }

    render(<Wrapper />);

    const trigger = screen.getByRole("button", { name: "Open Lightbox" });
    trigger.focus();
    await user.click(trigger);

    const closeBtn = screen.getByRole("button", { name: "Close image preview" });
    const link = screen.getByRole("link", { name: /Open supplier page/i });
    expect(closeBtn).toHaveFocus();

    await user.tab();
    expect(link).toHaveFocus();
    await user.tab();
    expect(closeBtn).toHaveFocus();
    await user.tab({ shift: true });
    expect(link).toHaveFocus();

    await user.keyboard("{Escape}");
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(trigger).toHaveFocus();
  });

  it("StockTable renders button sort triggers with aria-sort on headers", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();

    render(
      <StockTable
        items={[{ ...makeStockItem(), recommendedQty: 4 }]}
        page={1}
        pageSize={50}
        onPageChange={vi.fn()}
        onPageSizeChange={vi.fn()}
        onRecommendedQtyChange={vi.fn()}
        sortKey="averageSales"
        sortDir="desc"
        onSort={onSort}
        groupSimilar={false}
        groupPlacement="natural"
        expandedGroups={new Set()}
        onToggleGroupExpand={vi.fn()}
        expandedSupplierItems={new Set()}
        onToggleSupplierExpand={vi.fn()}
        onSplitItem={vi.fn()}
        altQtyOverrides={{}}
        onAltRecommendedQtyChange={vi.fn()}
        suppliers={["Supplier A"]}
        selectedSuppliers={[]}
        onSelectedSuppliersChange={vi.fn()}
        categories={["FD"]}
        selectedCategories={[]}
        onSelectedCategoriesChange={vi.fn()}
        inStockAtSupplierOnly={false}
        onInStockAtSupplierOnlyChange={vi.fn()}
        groupCount={0}
        allGroupsExpanded={false}
        onToggleExpandAll={vi.fn()}
      />
    );

    const avgHeader = screen.getByRole("columnheader", { name: /Average Sales/i });
    expect(avgHeader).toHaveAttribute("aria-sort", "descending");

    const itemHeader = screen.getByRole("columnheader", { name: /Itemno/i });
    expect(itemHeader).toHaveAttribute("aria-sort", "none");

    const sortBtn = screen.getByRole("button", { name: "Itemno" });
    await user.click(sortBtn);
    expect(onSort).toHaveBeenCalledWith("itemNo");
  });

  it("ColumnFilterPopover and InStockFilterPopover expose ARIA dialog states and restore focus on Escape", async () => {
    const user = userEvent.setup();

    render(
      <div>
        <ColumnFilterPopover
          idPrefix="sup"
          label="Supplier"
          options={["Supplier A", "Supplier B"]}
          selected={[]}
          onChange={vi.fn()}
          searchPlaceholder="Search..."
          emptyText="None"
        />
        <InStockFilterPopover idPrefix="instock" checked={false} onChange={vi.fn()} />
      </div>
    );

    const supTrigger = screen.getByRole("button", { name: "Filter Supplier" });
    expect(supTrigger).toHaveAttribute("aria-expanded", "false");
    expect(supTrigger).toHaveAttribute("aria-haspopup", "dialog");

    await user.click(supTrigger);
    expect(supTrigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("dialog", { name: "Filter Supplier" })).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(supTrigger).toHaveAttribute("aria-expanded", "false");
    expect(supTrigger).toHaveFocus();

    const stockTrigger = screen.getByRole("button", { name: "Filter In Stock" });
    await user.click(stockTrigger);
    expect(stockTrigger).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("dialog", { name: "Filter In Stock" })).toBeInTheDocument();

    await user.keyboard("{Escape}");
    expect(stockTrigger).toHaveFocus();
  });

  it("SupplierAutocompleteInput sets aria-controls and aria-activedescendant", async () => {
    const user = userEvent.setup();

    render(
      <SupplierAutocompleteInput
        itemNo="ITEM-1"
        value="Supplier A"
        options={["Supplier A", "Supplier B", "Super Supplier"]}
        onChange={vi.fn()}
      />
    );

    const input = screen.getByRole("combobox", { name: "Supplier for ITEM-1" });
    await user.click(input);
    await user.clear(input);
    await user.type(input, "Sup");

    const listbox = screen.getByRole("listbox");
    expect(input).toHaveAttribute("aria-controls", listbox.id);
    const activeId = input.getAttribute("aria-activedescendant");
    expect(activeId).toBeTruthy();
    expect(document.getElementById(activeId!)).toHaveTextContent("Supplier A");

    await user.keyboard("{ArrowDown}");
    const nextActiveId = input.getAttribute("aria-activedescendant");
    expect(document.getElementById(nextActiveId!)).toHaveTextContent("Supplier B");
  });

  it("AppHeader uses NavLink aria-current and UndoToast uses role=status", () => {
    render(
      <MemoryRouter initialEntries={["/checkout"]}>
        <AppHeader
          search=""
          onSearchChange={vi.fn()}
          viewMode="table"
          onViewModeChange={vi.fn()}
          activeFilterCount={0}
          selectedSuppliers={[]}
          selectedCategories={[]}
          inStockAtSupplierOnly={false}
          onClearSuppliers={vi.fn()}
          onClearCategories={vi.fn()}
          onClearInStockAtSupplierOnly={vi.fn()}
          onClearAllFilters={vi.fn()}
          onOpenMenu={vi.fn()}
          cartItemCount={2}
          cartUnitCount={5}
          activeOrderCount={1}
          actionRequiredCount={0}
          isDark={false}
          onToggleTheme={vi.fn()}
          sseStatus="reconnecting"
        />
        <UndoToast message="Added ITEM-1 to cart" onUndo={vi.fn()} onDismiss={vi.fn()} />
      </MemoryRouter>
    );

    const checkoutLink = screen.getByRole("link", { name: /Checkout/i });
    expect(checkoutLink).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Reconnecting")).toBeInTheDocument();

    const toast = screen.getByText("Added ITEM-1 to cart").closest('[role="status"]');
    expect(toast).not.toBeNull();
    expect(toast).toHaveAttribute("aria-live", "polite");
  });

  it("OptionsDrawer is completely absent from the accessibility tree when closed and present when open", () => {
    const baseProps = {
      onClose: vi.fn(),
      sortKey: "averageSales" as const,
      sortDir: "desc" as const,
      onSort: vi.fn(),
      suppliers: ["Syntech"],
      selectedSuppliers: [],
      onSelectedSuppliersChange: vi.fn(),
      categories: ["SSD"],
      selectedCategories: [],
      onSelectedCategoriesChange: vi.fn(),
      inStockAtSupplierOnly: false,
      onInStockAtSupplierOnlyChange: vi.fn(),
      activeFilterCount: 0,
      onClearFilters: vi.fn(),
      viewMode: "table" as const,
      onViewModeChange: vi.fn(),
      needsOrderOnly: true,
      onNeedsOrderOnlyChange: vi.fn(),
      hidePendingItems: true,
      onHidePendingItemsChange: vi.fn(),
      coverMonths: 1,
      onCoverMonthsChange: vi.fn(),
      groupSimilar: true,
      onGroupSimilarChange: vi.fn(),
      groupPlacement: "natural" as const,
      onGroupPlacementChange: vi.fn(),
      onUploadStockClick: vi.fn(),
      feedCount: 1,
      onOpenXmlModal: vi.fn(),
      onOpenImportDefaults: vi.fn(),
      totalOverrideCount: 0,
      onOpenResetModal: vi.fn(),
      cartItemCount: 0,
      activeOrderCount: 0,
      actionRequiredCount: 0,
      loading: false,
      isDark: false,
      onToggleTheme: vi.fn(),
    };

    const { rerender } = render(
      <MemoryRouter>
        <OptionsDrawer open={false} {...baseProps} />
      </MemoryRouter>
    );

    expect(screen.queryByRole("dialog", { name: /menu & options/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Filter Supplier/i })).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Stock Import Defaults/i })
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /Switch to AMOLED Dark Mode/i })
    ).not.toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <OptionsDrawer open={true} {...baseProps} />
      </MemoryRouter>
    );

    expect(screen.getByRole("dialog", { name: /menu & options/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Filter Supplier/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Stock Import Defaults/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Switch to AMOLED Dark Mode/i })).toBeInTheDocument();
  });

  it("renders a <main> landmark and single <h1> on /, /checkout, /orders, /orders/:id, and /pricing", async () => {
    const jsonResponse = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });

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
      if (url === "/api/orders/1") {
        return jsonResponse({
          id: 1,
          ticketNumber: "DRAFT-0001",
          ticketKind: "standard",
          supplierKey: "syntech",
          supplierDisplay: "Syntech",
          status: "pending_po",
          poNumber: null,
          parentTicketId: null,
          actionReason: null,
          resolved: false,
          hasDuplicateSkus: false,
          hasLoweredQty: false,
          hasOverRecommended: false,
          hasDiscrepancies: false,
          unacknowledgedDiscrepancyCount: 0,
          itemCount: 0,
          totalUnits: 0,
          totalCost: 0,
          totalShortfallUnits: 0,
          createdAt: "2026-12-20T00:00:00Z",
          updatedAt: "2026-12-20T00:00:00Z",
          items: [],
          documents: [],
          discrepancies: [],
          activityLog: [],
        });
      }
      if (url.startsWith("/api/public/pricing/items")) {
        return jsonResponse({
          items: [],
          categories: [],
          totalItems: 0,
          totalPages: 1,
          page: 1,
          pageSize: 24,
          vatPct: 15,
        });
      }
      return jsonResponse({});
    });

    for (const route of ["/", "/checkout", "/orders", "/orders/1", "/pricing"]) {
      const { unmount } = render(
        <MemoryRouter initialEntries={[route]}>
          <App />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByRole("main")).toBeInTheDocument();
        expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
      });
      unmount();
    }
  });

  it("shows an inline notice when a category filter pauses supplier-feed search and clears it on click", async () => {
    const user = userEvent.setup();
    const xmlSearchUrls: string[] = [];
    const jsonResponse = (body: unknown, status = 200) =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
      });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/auth/me") {
        return jsonResponse({ id: 1, username: "staff", isAdmin: true });
      }
      if (url.startsWith("/api/default")) {
        return jsonResponse({
          ...makeAnalyzeResponse(),
          categories: ["FD", "RAM"],
          loadedFeeds: [
            {
              feedId: "feed-1",
              name: "Syntech",
              supplierName: "Syntech",
              source: "upload",
              format: "xml",
              itemCount: 10,
              hasStock: true,
              hasPrice: true,
              hasImages: false,
            },
          ],
        });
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
      if (url.startsWith("/api/xml/search")) {
        xmlSearchUrls.push(url);
        return jsonResponse({ items: [], totalMatches: 0, truncated: false });
      }
      return jsonResponse({});
    });

    render(
      <MemoryRouter initialEntries={["/"]}>
        <App />
      </MemoryRouter>
    );

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Filter Cat" })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "Filter Cat" }));
    await user.click(screen.getByLabelText("FD"));
    await user.keyboard("{Escape}");

    const searchInput = screen.getByLabelText("Search item number or description");
    await user.type(searchInput, "PSD34G16002");

    expect(
      await screen.findByText(/Supplier feed search for new items is paused/i)
    ).toBeInTheDocument();
    expect(xmlSearchUrls).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: "Clear category filter" }));

    await waitFor(() => {
      expect(
        screen.queryByText(/Supplier feed search for new items is paused/i)
      ).not.toBeInTheDocument();
    });
    await waitFor(() => {
      expect(xmlSearchUrls.some((u) => u.includes("PSD34G16002"))).toBe(true);
    });
  });

  it("amoledTheme overrides Alert dismiss button colors for dark mode", () => {
    render(
      <ThemeProvider theme={amoledTheme}>
        <Alert color="success" onDismiss={vi.fn()}>
          Saved successfully
        </Alert>
      </ThemeProvider>
    );

    const dismissBtn = screen.getByRole("button", { name: "Dismiss" });
    expect(dismissBtn.className).not.toContain("dark:bg-green-200");
    expect(dismissBtn.className).toContain("dark:bg-emerald-950/60");
    expect(dismissBtn.className).toContain("dark:text-emerald-300");
  });
});
