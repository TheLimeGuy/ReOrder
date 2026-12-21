import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { CancelTicketModal } from "../components/CancelTicketModal";
import { ClearCartModal } from "../components/ClearCartModal";
import { ColumnFilterPopover } from "../components/ColumnFilterPopover";
import { ConfirmDatasetResetModal } from "../components/ConfirmDatasetResetModal";
import { DeleteTicketModal } from "../components/DeleteTicketModal";
import { DoubleOrderConfirmModal } from "../components/DoubleOrderConfirmModal";
import { InStockFilterPopover } from "../components/InStockFilterPopover";
import { ResetQuantitiesModal } from "../components/ResetQuantitiesModal";
import { StockDeckCard } from "../components/StockDeckCard";
import { StockTable } from "../components/StockTable";
import { SupplierAutocompleteInput } from "../components/SupplierAutocompleteInput";
import { UndoToast } from "../components/UndoToast";
import { StockRowItem } from "../lib/stockViewHelpers";
import { makeStockItem } from "./testFixtures";

function makeRow(overrides: Partial<StockRowItem> = {}): StockRowItem {
  return {
    ...makeStockItem(overrides),
    recommendedQty: overrides.recommendedQty ?? 4,
    calculatedRecommendedQty: overrides.calculatedRecommendedQty ?? 4,
  };
}

describe("SupplierAutocompleteInput", () => {
  it("ranks prefix matches, supports keyboard navigation/selection, reset, and Escape revert", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <SupplierAutocompleteInput
        itemNo="ITEM-1"
        value="Rectron"
        originalSupplier="Syntech"
        options={["My Syntech", "Syntech", "Pinnacle", "Rectron"]}
        onChange={onChange}
      />
    );

    const input = screen.getByRole("combobox", { name: "Supplier for ITEM-1" });
    await user.click(input);
    await user.clear(input);
    await user.type(input, "syn");

    const options = await screen.findAllByRole("option");
    expect(options[0]).toHaveTextContent("Syntech");
    expect(options[1]).toHaveTextContent("My Syntech");

    await user.keyboard("{ArrowDown}{Enter}");
    expect(onChange).toHaveBeenCalledWith("ITEM-1", "My Syntech");

    // Reset button restores original supplier (null override)
    await user.click(screen.getByRole("button", { name: "Reset supplier for ITEM-1" }));
    expect(onChange).toHaveBeenCalledWith("ITEM-1", null);

    // Escape discards draft edits
    await user.click(input);
    await user.clear(input);
    await user.type(input, "Nope");
    await user.keyboard("{Escape}");
    expect(input).toHaveValue("Rectron");
  });
});

describe("UndoToast", () => {
  it("renders nothing when null and triggers Undo/Dismiss callbacks when visible", async () => {
    const user = userEvent.setup();
    const onUndo = vi.fn();
    const onDismiss = vi.fn();
    const { rerender, container } = render(
      <UndoToast message={null} onUndo={onUndo} onDismiss={onDismiss} />
    );
    expect(container.firstChild).toBeNull();

    rerender(<UndoToast message="Added 2 item(s)" onUndo={onUndo} onDismiss={onDismiss} />);
    expect(screen.getByRole("status")).toHaveTextContent("Added 2 item(s)");
    await user.click(screen.getByRole("button", { name: "Undo" }));
    expect(onUndo).toHaveBeenCalledTimes(1);
    await user.click(screen.getByRole("button", { name: "Dismiss notification" }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});

describe("ColumnFilterPopover and InStockFilterPopover", () => {
  it("filters options, toggles selection, selects visible, clears, and closes on Escape (portal)", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(
      <ColumnFilterPopover
        idPrefix="sup"
        label="Supplier"
        options={["Syntech", "Pinnacle", "Rectron"]}
        selected={["Rectron"]}
        onChange={onChange}
        searchPlaceholder="Search suppliers..."
        emptyText="No match"
        portal
      />
    );

    const trigger = screen.getByRole("button", { name: "Filter Supplier" });
    await user.click(trigger);

    const search = screen.getByPlaceholderText("Search suppliers...");
    await user.type(search, "syn");
    await user.click(screen.getByRole("button", { name: /Select visible \(1\)/i }));
    expect(onChange).toHaveBeenCalledWith(["Syntech"]);

    await user.click(screen.getByRole("button", { name: "Clear" }));
    expect(onChange).toHaveBeenCalledWith([]);

    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog", { name: "Filter Supplier" })).not.toBeInTheDocument();
  });

  it("toggles InStockFilterPopover in both Flowbite Popover and portal modes", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    const { unmount } = render(
      <InStockFilterPopover idPrefix="tbl" checked={false} onChange={onChange} portal />
    );

    await user.click(screen.getByRole("button", { name: "Filter In Stock" }));
    await user.click(screen.getByLabelText("In stock at supplier"));
    expect(onChange).toHaveBeenCalledWith(true);

    unmount();
    render(<InStockFilterPopover idPrefix="card" checked={true} onChange={onChange} />);
    await user.click(screen.getByRole("button", { name: "Filter In Stock" }));
    await user.click(await screen.findByRole("button", { name: "Clear" }));
    expect(onChange).toHaveBeenCalledWith(false);
  });
});

describe("Confirmation modals", () => {
  it("DoubleOrderConfirmModal requires operator name and exact uppercase CONFIRM", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    render(
      <DoubleOrderConfirmModal
        open={true}
        onClose={vi.fn()}
        onConfirm={onConfirm}
        conflicts={[
          {
            item: {
              itemNo: "ITEM-1",
              sku: "ITEM-1",
              isAlternative: false,
              description: "Test SSD",
              supplierRaw: "Syntech",
              cat: "SSD",
              unitPrice: 500,
              inStock: 0,
              averageSales: 3,
              monthlySales: [3, 3],
              outlierIndices: [],
              margin: 20,
              lastPurchased: "2026-01-01",
              lastSold: "2026-02-01",
              orderedQty: 2,
              calculatedRecommendedQty: 3,
            },
            pending: {
              inCartQty: 1,
              onOrderQty: 2,
              onOrderTickets: [
                {
                  ticketId: 1,
                  ticketNumber: "ORD-0001",
                  status: "pending_po",
                  qty: 2,
                  supplierKey: "syntech",
                  supplierDisplay: "Syntech",
                  sku: "ITEM-1",
                },
              ],
              isPending: true,
            },
          },
        ]}
      />
    );

    const submitBtn = screen.getByRole("button", { name: /Confirm Double Order/i });
    expect(submitBtn).toBeDisabled();

    await user.type(screen.getByLabelText(/Your Name/i), "Liam");
    await user.type(screen.getByPlaceholderText("CONFIRM"), "confirm");
    expect(submitBtn).toBeDisabled();
    expect(screen.getByText(/exact uppercase: CONFIRM/i)).toBeInTheDocument();

    await user.clear(screen.getByPlaceholderText("CONFIRM"));
    await user.type(screen.getByPlaceholderText("CONFIRM"), "CONFIRM");
    await user.click(screen.getByLabelText(/Special order/i));
    expect(submitBtn).not.toBeDisabled();
    await user.click(submitBtn);
    expect(onConfirm).toHaveBeenCalledWith({ confirmedBy: "Liam", isSpecialOrder: true });
  });

  it("DoubleOrderConfirmModal resets confirmation fields when reopened without wiping early input", async () => {
    const user = userEvent.setup();
    const conflict = [
      {
        item: {
          itemNo: "ITEM-1",
          sku: "ITEM-1",
          isAlternative: false,
          description: "Test SSD",
          supplierRaw: "Syntech",
          cat: "SSD",
          unitPrice: 500,
          inStock: 0,
          averageSales: 3,
          monthlySales: [3, 3],
          outlierIndices: [],
          margin: 20,
          lastPurchased: "2026-01-01",
          lastSold: "2026-02-01",
          orderedQty: 2,
          calculatedRecommendedQty: 3,
        },
        pending: {
          inCartQty: 1,
          onOrderQty: 0,
          onOrderTickets: [],
          isPending: true,
        },
      },
    ];

    const { rerender } = render(
      <DoubleOrderConfirmModal
        open={true}
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        conflicts={conflict}
      />
    );

    const confirmInput = screen.getByPlaceholderText("CONFIRM");
    await user.type(confirmInput, "CONFIRM");
    await user.click(screen.getByLabelText(/Special order/i));
    expect(confirmInput).toHaveValue("CONFIRM");
    expect(screen.getByLabelText(/Special order/i)).toBeChecked();

    rerender(
      <DoubleOrderConfirmModal
        open={false}
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        conflicts={conflict}
      />
    );
    rerender(
      <DoubleOrderConfirmModal
        open={true}
        onClose={vi.fn()}
        onConfirm={vi.fn()}
        conflicts={conflict}
      />
    );

    expect(screen.getByPlaceholderText("CONFIRM")).toHaveValue("");
    expect(screen.getByLabelText(/Special order/i)).not.toBeChecked();
  });

  it("ClearCartModal, ConfirmDatasetResetModal, ResetQuantitiesModal, DeleteTicketModal, CancelTicketModal enforce guards", async () => {
    const user = userEvent.setup();
    const onClearCart = vi.fn();
    const onResetDataset = vi.fn();
    const onResetQty = vi.fn();
    const onDelete = vi.fn();
    const onCancel = vi.fn();

    const { unmount: unmountClearCart } = render(
      <ClearCartModal
        open={true}
        onClose={vi.fn()}
        onConfirm={onClearCart}
        totalItems={2}
        totalUnits={5}
      />
    );
    await user.type(screen.getByPlaceholderText("CLEAR"), "CLEAR");
    await user.click(screen.getByRole("button", { name: "Clear Shared Cart" }));
    expect(onClearCart).toHaveBeenCalledTimes(1);
    unmountClearCart();

    const { unmount: unmountResetQty } = render(
      <ResetQuantitiesModal
        open={true}
        onClose={vi.fn()}
        onConfirm={onResetQty}
        itemOverrideCount={2}
        altOverrideCount={1}
        newItemOverrideCount={1}
      />
    );
    await user.type(screen.getByPlaceholderText("CLEAR"), "CLEAR");
    await user.click(screen.getByRole("button", { name: "Reset All Quantities" }));
    expect(onResetQty).toHaveBeenCalledTimes(1);
    unmountResetQty();

    const { unmount: unmountDataset } = render(
      <ConfirmDatasetResetModal
        open={true}
        onClose={vi.fn()}
        onConfirm={onResetDataset}
        actionTitle="Replace Stock File"
        actionDetail="Uploading resets views."
        confirmButtonLabel="Upload Stock"
        totalOverrideCount={3}
      />
    );
    const resetInput = screen.getByPlaceholderText("RESET");
    await user.type(resetInput, "reset");
    expect(screen.getByText(/exact uppercase: RESET/i)).toBeInTheDocument();
    await user.clear(resetInput);
    await user.type(resetInput, "RESET");
    await user.click(screen.getByRole("button", { name: "Upload Stock" }));
    expect(onResetDataset).toHaveBeenCalledTimes(1);
    unmountDataset();

    const { unmount: unmountDelete } = render(
      <DeleteTicketModal
        open={true}
        onClose={vi.fn()}
        onConfirm={onDelete}
        ticketNumber="ORD-0099"
        supplierDisplay="Syntech"
      />
    );
    await user.type(screen.getByPlaceholderText("DELETE"), "DELETE");
    await user.click(screen.getByRole("button", { name: "Permanently Delete" }));
    expect(onDelete).toHaveBeenCalledTimes(1);
    unmountDelete();

    render(
      <CancelTicketModal
        open={true}
        onClose={vi.fn()}
        onConfirm={onCancel}
        ticketNumber="ORD-0098"
        supplierDisplay="Pinnacle"
      />
    );
    await user.type(screen.getByLabelText("Reason (optional)"), "  Wrong supplier  ");
    await user.click(screen.getByRole("button", { name: "Confirm Cancel Ticket" }));
    expect(onCancel).toHaveBeenCalledWith("Wrong supplier");
  });
});

describe("StockTable and StockDeckCard interactions", () => {
  it("expands a group in StockTable, triggers sort, and splits an item", async () => {
    const user = userEvent.setup();
    const onSort = vi.fn();
    const onToggleGroupExpand = vi.fn();
    const onSplitItem = vi.fn();
    const m1 = makeRow({ itemNo: "GRP-1", groupId: "g1", groupSize: 2, groupLabel: "USB 64GB" });
    const m2 = makeRow({
      itemNo: "GRP-2",
      groupId: "g1",
      groupSize: 2,
      groupLabel: "USB 64GB",
      description: "Kingston 64GB USB Flash Drive",
    });

    const { rerender } = render(
      <StockTable
        items={[m1, m2]}
        page={1}
        pageSize={50}
        onPageChange={vi.fn()}
        onPageSizeChange={vi.fn()}
        onRecommendedQtyChange={vi.fn()}
        sortKey="itemNo"
        sortDir="asc"
        onSort={onSort}
        groupSimilar={true}
        groupPlacement="natural"
        expandedGroups={new Set()}
        onToggleGroupExpand={onToggleGroupExpand}
        expandedSupplierItems={new Set()}
        onToggleSupplierExpand={vi.fn()}
        onSplitItem={onSplitItem}
        hasSupplierFeeds={false}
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
        groupCount={1}
        allGroupsExpanded={false}
        onToggleExpandAll={vi.fn()}
      />
    );

    await user.click(screen.getByText("Itemno"));
    expect(onSort).toHaveBeenCalledWith("itemNo");

    await user.click(screen.getByRole("button", { name: /2 catalog variants/i }));
    expect(onToggleGroupExpand).toHaveBeenCalledWith("g1");

    rerender(
      <StockTable
        items={[m1, m2]}
        page={1}
        pageSize={50}
        onPageChange={vi.fn()}
        onPageSizeChange={vi.fn()}
        onRecommendedQtyChange={vi.fn()}
        sortKey="itemNo"
        sortDir="asc"
        onSort={onSort}
        groupSimilar={true}
        groupPlacement="natural"
        expandedGroups={new Set(["g1"])}
        onToggleGroupExpand={onToggleGroupExpand}
        expandedSupplierItems={new Set()}
        onToggleSupplierExpand={vi.fn()}
        onSplitItem={onSplitItem}
        hasSupplierFeeds={false}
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
        groupCount={1}
        allGroupsExpanded={true}
        onToggleExpandAll={vi.fn()}
      />
    );

    const splitBtns = screen.getAllByRole("button", { name: /Not the same/i });
    await user.click(splitBtns[0]);
    expect(onSplitItem).toHaveBeenCalled();
  });

  it("navigates slides in StockDeckCard and triggers add-to-cart and split", async () => {
    const user = userEvent.setup();
    const onAddToCart = vi.fn();
    const onSplitItem = vi.fn();
    const m1 = makeRow({ itemNo: "DK-1", groupId: "gd1", groupSize: 2, recommendedQty: 3 });
    const m2 = makeRow({
      itemNo: "DK-2",
      groupId: "gd1",
      groupSize: 2,
      description: "Alt Brand 64GB USB Flash Drive",
      recommendedQty: 2,
    });

    render(
      <StockDeckCard
        entry={{
          kind: "group",
          groupId: "gd1",
          label: "USB 64GB",
          primary: m1,
          members: [m1, m2],
          totalRecommended: 5,
          totalCalculatedRecommended: 5,
          totalStock: 2,
          totalAvg: 10,
        }}
        hasSupplierFeeds={false}
        altQtyOverrides={{}}
        supplierOptions={["Supplier A"]}
        onRecommendedQtyChange={vi.fn()}
        onAltRecommendedQtyChange={vi.fn()}
        onSplitItem={onSplitItem}
        onOpenLightbox={vi.fn()}
        onAddToCart={onAddToCart}
      />
    );

    await user.click(screen.getByRole("button", { name: /Add to Cart/i }));
    expect(onAddToCart).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: /Supplier:/i }));
    await user.click(screen.getByRole("button", { name: /Not the same/i }));
    expect(onSplitItem).toHaveBeenCalled();
  });
});
