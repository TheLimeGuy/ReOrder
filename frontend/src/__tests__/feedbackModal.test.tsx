import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppHeader } from "../components/AppHeader";
import { FeedbackModal } from "../components/FeedbackModal";
import { OptionsDrawer } from "../components/OptionsDrawer";
import { FeedbackContextSnapshot } from "../types/feedback";

function Harness({
  route = "/checkout",
  contextOverride,
}: {
  route?: string;
  contextOverride?: FeedbackContextSnapshot;
}) {
  const [open, setOpen] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);

  return (
    <MemoryRouter initialEntries={[route]}>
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
        onOpenMenu={() => setDrawerOpen(true)}
        cartItemCount={1}
        cartUnitCount={2}
        activeOrderCount={0}
        actionRequiredCount={0}
        isDark={false}
        onToggleTheme={vi.fn()}
        onOpenFeedback={() => setOpen(true)}
      />
      <OptionsDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        sortKey="averageSales"
        sortDir="desc"
        onSort={vi.fn()}
        suppliers={[]}
        selectedSuppliers={[]}
        onSelectedSuppliersChange={vi.fn()}
        categories={[]}
        selectedCategories={[]}
        onSelectedCategoriesChange={vi.fn()}
        inStockAtSupplierOnly={false}
        onInStockAtSupplierOnlyChange={vi.fn()}
        activeFilterCount={0}
        onClearFilters={vi.fn()}
        viewMode="table"
        onViewModeChange={vi.fn()}
        needsOrderOnly={true}
        onNeedsOrderOnlyChange={vi.fn()}
        hidePendingItems={true}
        onHidePendingItemsChange={vi.fn()}
        coverMonths={1}
        onCoverMonthsChange={vi.fn()}
        groupSimilar={true}
        onGroupSimilarChange={vi.fn()}
        groupPlacement="natural"
        onGroupPlacementChange={vi.fn()}
        onUploadStockClick={vi.fn()}
        feedCount={0}
        onOpenXmlModal={vi.fn()}
        onOpenImportDefaults={vi.fn()}
        totalOverrideCount={0}
        onOpenResetModal={vi.fn()}
        cartItemCount={1}
        activeOrderCount={0}
        actionRequiredCount={0}
        loading={false}
        isDark={false}
        onToggleTheme={vi.fn()}
        onOpenFeedback={() => setOpen(true)}
      />
      <FeedbackModal
        open={open}
        onClose={() => setOpen(false)}
        context={
          contextOverride ?? {
            route,
            viewMode: "cards",
            datasetEpoch: 9,
          }
        }
      />
    </MemoryRouter>
  );
}

describe("FeedbackModal and entry points", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("opens from AppHeader and validates required fields before calling fetch", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    render(<Harness />);

    await user.click(screen.getByRole("button", { name: "Send feedback" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("heading", { name: "Send Feedback" })).toBeInTheDocument();

    // Empty submit fails client-side validation
    await user.click(screen.getByRole("button", { name: "Submit Feedback" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Please enter a brief title.");
    expect(fetchSpy).not.toHaveBeenCalled();

    // Whitespace-only description fails validation
    await user.type(screen.getByLabelText("Title"), "Broken export");
    await user.type(screen.getByLabelText("Description"), "   ");
    await user.click(screen.getByRole("button", { name: "Submit Feedback" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Please provide a detailed description."
    );
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("opens from OptionsDrawer for mobile access and toggles steps field by feedback type", async () => {
    const user = userEvent.setup();

    render(<Harness />);

    await user.click(screen.getByRole("button", { name: /Open menu and options/i }));
    await user.click(await screen.findByRole("button", { name: "Send Feedback" }));

    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    expect(screen.getByLabelText(/Steps to reproduce/i)).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Feedback type"), "feature");
    expect(screen.queryByLabelText(/Steps to reproduce/i)).not.toBeInTheDocument();
  });

  it("submits with loading spinner, CSRF header, sanitized context, and success alert with safe link", async () => {
    const user = userEvent.setup();
    localStorage.setItem("auth_token", "must-not-be-sent");
    localStorage.setItem("catalog", JSON.stringify([{ sku: "RAW-CATALOG-SECRET" }]));

    let resolveFetch: ((res: Response) => void) | null = null;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(() => {
      return new Promise<Response>((resolve) => {
        resolveFetch = resolve;
      });
    });

    const dirtyContext = {
      route: "/orders/42?token=leak-in-query",
      viewMode: "cards" as const,
      datasetEpoch: 9,
      token: "should-never-attach",
      catalog: [{ sku: "SECRET-ITEM" }],
    } as unknown as FeedbackContextSnapshot;

    render(<Harness contextOverride={dirtyContext} />);

    await user.click(screen.getByRole("button", { name: "Send feedback" }));
    await user.type(screen.getByLabelText("Title"), "Cart total mismatch");
    await user.type(screen.getByLabelText("Description"), "Total differs by R1 after reload.");
    await user.type(screen.getByLabelText(/Steps to reproduce/i), "1. Add item\n2. Reload page");

    await user.click(screen.getByLabelText(/Attach safe app context/i));
    expect(screen.getByText("Route: /orders/42")).toBeInTheDocument();
    expect(screen.getByText("View: cards")).toBeInTheDocument();
    expect(screen.getByText("Epoch: 9")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Submit Feedback" }));

    // Loading state shows spinner and disables button
    expect(await screen.findByLabelText("Submitting feedback")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Submitting/i })).toBeDisabled();

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/feedback");
    expect(init?.method).toBe("POST");
    const headers = init?.headers as Record<string, string>;
    expect(headers["X-Requested-With"]).toBe("XMLHttpRequest");

    const rawBody = String(init?.body ?? "");
    expect(rawBody).not.toContain("must-not-be-sent");
    expect(rawBody).not.toContain("RAW-CATALOG-SECRET");
    expect(rawBody).not.toContain("should-never-attach");
    expect(rawBody).not.toContain("SECRET-ITEM");
    expect(rawBody).not.toContain("leak-in-query");

    expect(JSON.parse(rawBody)).toEqual({
      type: "bug",
      title: "Cart total mismatch",
      description: "Total differs by R1 after reload.",
      stepsToReproduce: "1. Add item\n2. Reload page",
      context: {
        route: "/orders/42",
        viewMode: "cards",
        datasetEpoch: 9,
      },
    });

    await act(async () => {
      resolveFetch?.(
        new Response(
          JSON.stringify({
            id: 1,
            type: "bug",
            title: "Cart total mismatch",
            reporterUsername: "staff",
            context: { route: "/orders/42", viewMode: "cards", datasetEpoch: 9 },
            githubForwarded: true,
            githubIssueUrl: "https://github.com/acme/reorder/issues/77",
            githubIssueNumber: 77,
            createdAt: "2026-12-20T19:30:00Z",
          }),
          { status: 201, headers: { "Content-Type": "application/json" } }
        )
      );
    });

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Thank you! Feedback saved and forwarded to GitHub.");
    const link = screen.getByRole("link", { name: /View GitHub issue #77/i });
    expect(link).toHaveAttribute("href", "https://github.com/acme/reorder/issues/77");
  });

  it("displays error alert on server error and preserves input values", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Too many feedback submissions." }), {
        status: 429,
        headers: { "Content-Type": "application/json" },
      })
    );

    render(<Harness />);

    await user.click(screen.getByRole("button", { name: "Send feedback" }));
    await user.type(screen.getByLabelText("Title"), "Add keyboard shortcut");
    await user.type(screen.getByLabelText("Description"), "Press / to focus search.");
    await user.click(screen.getByRole("button", { name: "Submit Feedback" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Too many feedback submissions.");
    expect(screen.getByLabelText("Title")).toHaveValue("Add keyboard shortcut");
    expect(screen.getByLabelText("Description")).toHaveValue("Press / to focus search.");
  });

  it("omits context when checkbox is unchecked and ignores non-GitHub issue URLs", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          id: 2,
          type: "feature",
          title: "Bulk notes",
          reporterUsername: "staff",
          context: null,
          githubForwarded: true,
          githubIssueUrl: "https://evil.example/phish",
          githubIssueNumber: 99,
          createdAt: "2026-12-20T19:30:00Z",
        }),
        { status: 201, headers: { "Content-Type": "application/json" } }
      )
    );

    render(<Harness />);

    await user.click(screen.getByRole("button", { name: "Send feedback" }));
    await user.selectOptions(screen.getByLabelText("Feedback type"), "feature");
    await user.type(screen.getByLabelText("Title"), "Bulk notes");
    await user.type(screen.getByLabelText("Description"), "Add notes to multiple orders.");
    await user.click(screen.getByRole("button", { name: "Submit Feedback" }));

    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledTimes(1);
    });
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({
      type: "feature",
      title: "Bulk notes",
      description: "Add notes to multiple orders.",
    });
    expect(screen.queryByRole("link", { name: /View GitHub issue/i })).not.toBeInTheDocument();
  });
});
