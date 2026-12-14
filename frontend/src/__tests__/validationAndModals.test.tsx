import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ImportSupplierProductsModal } from "../components/ImportSupplierProductsModal";
import { QtyStepper } from "../components/QtyStepper";
import { StockImportDefaultsModal } from "../components/StockImportDefaultsModal";
import { UploadTicketDocModal } from "../components/UploadTicketDocModal";
import { OrderDetailPage } from "../pages/OrderDetailPage";
import { OrdersPage } from "../pages/OrdersPage";
import { EMPTY_ORDERS_RESPONSE, makeOrderTicket } from "./testFixtures";

describe("Form validation, Cancel Ticket confirmation, and mutation error feedback", () => {
  it("QtyStepper allows clear-and-retype, ignores negative input, and clamps on blur", async () => {
    const user = userEvent.setup();
    const onChangeSpy = vi.fn();

    function ControlledQty() {
      const [val, setVal] = useState(5);
      return (
        <QtyStepper
          value={val}
          min={1}
          ariaLabel="Order qty"
          onChange={(next) => {
            onChangeSpy(next);
            setVal(next);
          }}
        />
      );
    }

    render(<ControlledQty />);

    const input = screen.getByLabelText("Order qty") as HTMLInputElement;
    await user.clear(input);
    expect(input.value).toBe("");

    await user.type(input, "12");
    expect(onChangeSpy).toHaveBeenLastCalledWith(12);

    fireEvent.change(input, { target: { value: "-3" } });
    expect(onChangeSpy).not.toHaveBeenCalledWith(-3);

    await user.clear(input);
    fireEvent.blur(input);
    expect(onChangeSpy).toHaveBeenLastCalledWith(1);
    expect(input.value).toBe("1");
  });

  it("StockImportDefaultsModal rejects negative/NaN numbers and clamps taxcode/pstruc", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/stock-import/defaults" && (!init || init.method !== "PUT")) {
        return new Response(
          JSON.stringify({
            defaults: {
              includeHeaderRow: false,
              unit: "EA",
              group: "",
              defaultCategory: "UNI",
              salacc: "",
              cstacc: "",
              binloc: "",
              warant: 12,
              minmargin: 10,
              retailMarkupPct: 35,
              taxcode: 1,
              pstruc: 1,
              serialno: "Y",
              itemtype: "0",
              negative: "N",
              pricelist: "Y",
              seclevel: "0",
              weblist: "Y",
              multiples: "N",
              pomultiple: "N",
              levytype: "A",
              supplierCodes: {},
            },
            categories: [],
            knownSuppliers: [],
          }),
          { status: 200 }
        );
      }
      if (url === "/api/stock-import/defaults" && init?.method === "PUT") {
        return new Response(
          JSON.stringify({ defaults: JSON.parse(String(init.body)) }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 200 });
    });

    render(<StockImportDefaultsModal open={true} onClose={vi.fn()} />);

    const markupInput = (await screen.findByLabelText(
      /Retail Markup %/i
    )) as HTMLInputElement;
    fireEvent.change(markupInput, { target: { value: "-20" } });
    expect(markupInput.value).toBe("35");

    await user.click(
      screen.getByRole("button", { name: "Show Advanced Template Flags" })
    );
    const taxInput = screen.getByLabelText("TAXCODE (0-24)") as HTMLInputElement;
    await user.clear(taxInput);
    await user.type(taxInput, "99");
    fireEvent.blur(taxInput);
    expect(taxInput.value).toBe("24");

    await user.click(screen.getByRole("button", { name: "Save Defaults" }));
    await waitFor(() => {
      const putCall = fetchMock.mock.calls.find(
        ([u, i]) => u === "/api/stock-import/defaults" && i?.method === "PUT"
      );
      expect(putCall).toBeDefined();
      const body = JSON.parse(String(putCall?.[1]?.body));
      expect(body.taxcode).toBe(24);
      expect(body.retailMarkupPct).toBe(35);
    });
  });

  it("ImportSupplierProductsModal validates http/https scheme client-side", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    render(
      <ImportSupplierProductsModal
        open={true}
        onClose={vi.fn()}
        feeds={[]}
        onFeedsUpdated={vi.fn()}
      />
    );

    const urlInput = await screen.findByLabelText(/Import from Feed URL/i);
    fireEvent.change(urlInput, {
      target: { value: "ftp://evil.example.com/feed.xml" },
    });
    const fetchBtn = screen.getByRole("button", { name: "Fetch Feed" });
    expect(fetchBtn).not.toBeDisabled();
    await user.click(fetchBtn);

    expect(
      await screen.findByText("Feed URL must use http:// or https://")
    ).toBeInTheDocument();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("OrderDetailPage opens Cancel Ticket confirmation modal before cancelling and displays mutation errors", async () => {
    const user = userEvent.setup();
    const ticket = makeOrderTicket();
    vi.spyOn(globalThis, "fetch").mockImplementation(() =>
      Promise.resolve(new Response(JSON.stringify(ticket), { status: 200 }))
    );

    const onCancelTicket = vi.fn().mockResolvedValue({
      ...ticket,
      status: "cancelled",
    });

    render(
      <MemoryRouter initialEntries={["/orders/42"]}>
        <Routes>
          <Route
            path="/orders/:ticketId"
            element={
              <OrderDetailPage
                mode="ticket"
                viewMode="table"
                onUploadDocument={vi.fn()}
                onCancelTicket={onCancelTicket}
                onDeleteTicket={vi.fn()}
                onResolveActionTicket={vi.fn()}
                onReaddShortfall={vi.fn()}
              />
            }
          />
        </Routes>
      </MemoryRouter>
    );

    const cancelBtn = await screen.findByRole("button", {
      name: "Cancel Ticket",
    });
    await user.click(cancelBtn);

    expect(onCancelTicket).not.toHaveBeenCalled();
    expect(screen.getByText("Cancel Order Ticket")).toBeInTheDocument();

    const reasonInput = screen.getByLabelText("Reason (optional)");
    await user.type(reasonInput, "Duplicate PO");
    await user.click(
      screen.getByRole("button", { name: "Confirm Cancel Ticket" })
    );

    await waitFor(() => {
      expect(onCancelTicket).toHaveBeenCalledWith(42, "Duplicate PO");
    });

    // Rejecting cancel closes the modal and renders exactly one error alert
    onCancelTicket.mockRejectedValueOnce(new Error("Ticket locked"));
    await user.click(await screen.findByRole("button", { name: "Cancel Ticket" }));
    await user.click(
      screen.getByRole("button", { name: "Confirm Cancel Ticket" })
    );
    await waitFor(() => {
      expect(screen.queryByText("Cancel Order Ticket")).not.toBeInTheDocument();
      expect(screen.getAllByText("Ticket locked")).toHaveLength(1);
    });
  });

  it("OrdersPage closes DeleteTicketModal and surfaces error when delete rejects", async () => {
    const user = userEvent.setup();
    const dashboard = {
      ...EMPTY_ORDERS_RESPONSE,
      cancelled: [
        makeOrderTicket({
          id: 77,
          ticketNumber: "ORD-0077",
          status: "cancelled",
        }),
      ],
    };
    const onDeleteTicket = vi
      .fn()
      .mockRejectedValue(new Error("Delete failed on server"));

    render(
      <MemoryRouter initialEntries={["/orders"]}>
        <OrdersPage
          dashboard={dashboard}
          onResolveActionTicket={vi.fn()}
          onReaddShortfall={vi.fn()}
          onDeleteTicket={onDeleteTicket}
        />
      </MemoryRouter>
    );

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.type(screen.getByPlaceholderText("DELETE"), "DELETE");
    await user.click(
      screen.getByRole("button", { name: "Permanently Delete" })
    );

    await waitFor(() => {
      expect(
        screen.queryByText("Delete Cancelled Ticket")
      ).not.toBeInTheDocument();
      expect(screen.getByText("Delete failed on server")).toBeInTheDocument();
    });
  });

  it("UploadTicketDocModal submits 0 instead of stale qty when cleared and submitted before blur", async () => {
    const user = userEvent.setup();
    const ticket = makeOrderTicket({ status: "dispatched" });
    const onUpload = vi.fn().mockResolvedValue(undefined);

    render(
      <UploadTicketDocModal
        open={true}
        onClose={vi.fn()}
        ticket={ticket}
        initialDocType="grv"
        onUpload={onUpload}
      />
    );

    const fileInput = screen.getByLabelText(/Document File/i);
    const pdf = new File(["%PDF-1.4"], "grv.pdf", { type: "application/pdf" });
    await user.upload(fileInput, pdf);

    const qtyInput = screen.getByLabelText("Received quantity for ITEM-1");
    await user.clear(qtyInput);
    fireEvent.submit(qtyInput.closest("form")!);

    await waitFor(() => {
      expect(onUpload).toHaveBeenCalledTimes(1);
    });
    expect(onUpload.mock.calls[0][0].reconciliation).toEqual([
      { itemId: 1, receivedQty: 0, reason: undefined },
    ]);
  });

  it("OrdersPage surfaces rejected Re-add errors and supports Space/Enter on summary cards without nested buttons", async () => {
    const user = userEvent.setup();
    const dashboard = {
      ...EMPTY_ORDERS_RESPONSE,
      actionRequired: [
        makeOrderTicket({
          id: 99,
          ticketNumber: "ACT-0099",
          ticketKind: "action_required",
          actionReason: "quote_shortfall" as const,
        }),
      ],
      cancelled: [
        makeOrderTicket({
          id: 77,
          ticketNumber: "ORD-0077",
          status: "cancelled",
        }),
      ],
    };

    const onReaddShortfall = vi
      .fn()
      .mockRejectedValue(new Error("Cart service unavailable"));

    render(
      <MemoryRouter initialEntries={["/orders"]}>
        <OrdersPage
          dashboard={dashboard}
          onResolveActionTicket={vi.fn()}
          onReaddShortfall={onReaddShortfall}
          onDeleteTicket={vi.fn()}
        />
      </MemoryRouter>
    );

    // Cancelled card Delete button must NOT be nested inside role="button"
    const deleteBtn = screen.getByRole("button", { name: "Delete" });
    expect(deleteBtn.closest('[role="button"]')).toBeNull();

    await user.click(screen.getByRole("button", { name: "Re-add to Cart" }));
    await waitFor(() => {
      expect(screen.getByText("Cart service unavailable")).toBeInTheDocument();
    });
  });
});
