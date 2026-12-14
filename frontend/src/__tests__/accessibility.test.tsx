import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AppHeader } from "../components/AppHeader";
import { ColumnFilterPopover } from "../components/ColumnFilterPopover";
import { ImageLightbox, LightboxItem } from "../components/ImageLightbox";
import { InStockFilterPopover } from "../components/InStockFilterPopover";
import { StockTable } from "../components/StockTable";
import { SupplierAutocompleteInput } from "../components/SupplierAutocompleteInput";
import { UndoToast } from "../components/UndoToast";
import { makeStockItem } from "./testFixtures";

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
        <InStockFilterPopover
          idPrefix="instock"
          checked={false}
          onChange={vi.fn()}
        />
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
        <UndoToast
          message="Added ITEM-1 to cart"
          onUndo={vi.fn()}
          onDismiss={vi.fn()}
        />
      </MemoryRouter>
    );

    const checkoutLink = screen.getByRole("link", { name: /Checkout/i });
    expect(checkoutLink).toHaveAttribute("aria-current", "page");
    expect(screen.getByText("Reconnecting")).toBeInTheDocument();

    const toast = screen.getByText("Added ITEM-1 to cart").closest('[role="status"]');
    expect(toast).not.toBeNull();
    expect(toast).toHaveAttribute("aria-live", "polite");
  });
});
