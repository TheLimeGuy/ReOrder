import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ImageLightbox } from "../components/ImageLightbox";
import { NewSupplierItemCard } from "../components/NewSupplierItemCard";
import { OrderItemsCardGrid } from "../components/OrderItemsCardGrid";
import { StockDeckCard } from "../components/StockDeckCard";
import { StockTable } from "../components/StockTable";
import { safeDocumentUrl, safeHttpUrl } from "../lib/safeHttpUrl";
import { CatalogTableEntry, StockRowItem } from "../lib/stockViewHelpers";
import { OrderDetailPage } from "../pages/OrderDetailPage";
import { NewSupplierItem } from "../types/stock";
import { makeOrderTicket, makeStockItem } from "./testFixtures";

describe("safeHttpUrl and safeDocumentUrl", () => {
  it("allows http and https URLs and rejects unsafe schemes", () => {
    expect(safeHttpUrl("https://example.com/product?id=1")).toBe(
      "https://example.com/product?id=1"
    );
    expect(safeHttpUrl("http://cdn.example.com/img.png")).toBe(
      "http://cdn.example.com/img.png"
    );

    expect(safeHttpUrl("javascript:alert(1)")).toBeNull();
    expect(safeHttpUrl("JAVASCRIPT:alert(1)")).toBeNull();
    expect(safeHttpUrl("java\tscript:alert(1)")).toBeNull();
    expect(safeHttpUrl("data:text/html,<script>alert(1)</script>")).toBeNull();
    expect(safeHttpUrl("vbscript:msgbox(1)")).toBeNull();
    expect(safeHttpUrl("file:///etc/passwd")).toBeNull();
    expect(safeHttpUrl("//evil.example.com/phish")).toBeNull();
    expect(safeHttpUrl("")).toBeNull();
    expect(safeHttpUrl(null)).toBeNull();
    expect(safeHttpUrl(undefined)).toBeNull();
  });

  it("safeDocumentUrl permits same-origin /api/ download paths while blocking XSS schemes", () => {
    expect(safeDocumentUrl("/api/orders/12/documents/3")).toBe(
      "/api/orders/12/documents/3"
    );
    expect(safeDocumentUrl("javascript:alert(1)")).toBeNull();
    expect(safeDocumentUrl("data:text/html,xss")).toBeNull();
    expect(safeDocumentUrl("//evil.example.com/doc.pdf")).toBeNull();
  });

  it("strips unsafe URLs and enforces rel='noopener noreferrer' across UI components", async () => {
    const user = userEvent.setup();
    const unsafeJs = "javascript:alert(1)";
    const unsafeData = "data:text/html,<script>alert(1)</script>";
    const safeUrl = "https://supplier.example.com/item";
    const safeImg = "https://supplier.example.com/img.png";

    // 1. ImageLightbox with unsafe url/src then safe url/src
    const { rerender } = render(
      <ImageLightbox
        item={{
          src: unsafeData,
          sku: "SKU-1",
          description: "Unsafe item",
          url: unsafeJs,
        }}
        onClose={vi.fn()}
      />
    );
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();

    rerender(
      <ImageLightbox
        item={{
          src: safeImg,
          sku: "SKU-1",
          description: "Safe item",
          url: safeUrl,
        }}
        onClose={vi.fn()}
      />
    );
    expect(screen.getByRole("img")).toHaveAttribute("src", safeImg);
    const lbLink = screen.getByRole("link", { name: /Open supplier page/i });
    expect(lbLink).toHaveAttribute("href", safeUrl);
    expect(lbLink).toHaveAttribute("rel", "noopener noreferrer");

    // 2. NewSupplierItemCard with unsafe url & imageUrl
    const unsafeNewItem: NewSupplierItem = {
      supplierName: "Syntech",
      supplierKey: "syntech",
      sku: "NEW-XSS",
      description: "Unsafe New Item",
      price: 100,
      stockQty: 5,
      stockBreakdown: null,
      eta: null,
      url: unsafeJs,
      imageUrl: unsafeData,
      matchScore: 95,
    };
    const { container: cardContainer } = render(
      <NewSupplierItemCard
        item={unsafeNewItem}
        qty={1}
        onQtyChange={vi.fn()}
        onOpenLightbox={vi.fn()}
      />
    );
    expect(cardContainer.querySelector("a")).toBeNull();
    expect(cardContainer.querySelector("img")).toBeNull();

    // Also verify safe URL renders with rel="noopener noreferrer" in NewSupplierItemCard
    const { container: safeCardContainer } = render(
      <NewSupplierItemCard
        item={{ ...unsafeNewItem, sku: "NEW-SAFE", url: safeUrl, imageUrl: safeImg }}
        qty={1}
        onQtyChange={vi.fn()}
        onOpenLightbox={vi.fn()}
      />
    );
    const cardLinks = Array.from(safeCardContainer.querySelectorAll("a"));
    expect(cardLinks.length).toBeGreaterThanOrEqual(1);
    for (const a of cardLinks) {
      expect(a).toHaveAttribute("href", safeUrl);
      expect(a).toHaveAttribute("rel", "noopener noreferrer");
    }

    // 3. StockDeckCard with unsafe url & imageUrl on supplier match (including switching to alt slide)
    const unsafeStockRow: StockRowItem = {
      ...makeStockItem({
        imageUrl: unsafeData,
        supplierMatches: [
          {
            supplierName: "Syntech",
            sku: "ALT-XSS",
            description: "Alt Unsafe",
            price: 100,
            stockQty: 5,
            stockBreakdown: null,
            eta: null,
            url: unsafeJs,
            imageUrl: unsafeData,
            matchType: "alternative",
            matchScore: 90,
            priceRelation: "equal",
            isPrimarySupplier: false,
          },
        ],
      }),
      recommendedQty: 4,
      calculatedRecommendedQty: 4,
    };
    const unsafeEntry: CatalogTableEntry = {
      kind: "single",
      item: unsafeStockRow,
    };
    const { container: deckContainer } = render(
      <StockDeckCard
        entry={unsafeEntry}
        hasSupplierFeeds={true}
        altQtyOverrides={{}}
        supplierOptions={["Syntech"]}
        onRecommendedQtyChange={vi.fn()}
        onAltRecommendedQtyChange={vi.fn()}
        onSupplierChange={vi.fn()}
        onSplitItem={vi.fn()}
        onOpenLightbox={vi.fn()}
      />
    );
    const nextBtn = deckContainer.querySelector(
      'button[aria-label*="Next"]'
    ) as HTMLElement | null;
    if (nextBtn) {
      await user.click(nextBtn);
    }
    expect(deckContainer.querySelector("a")).toBeNull();
    expect(deckContainer.querySelector("img")).toBeNull();

    // 4. StockTable with expanded supplier matches & unsafe new supplier item
    const { container: tableContainer } = render(
      <StockTable
        items={[unsafeStockRow]}
        newSupplierItems={[unsafeNewItem]}
        page={1}
        pageSize={50}
        onPageChange={vi.fn()}
        onPageSizeChange={vi.fn()}
        onRecommendedQtyChange={vi.fn()}
        sortKey="itemNo"
        sortDir="asc"
        onSort={vi.fn()}
        groupSimilar={false}
        groupPlacement="natural"
        expandedGroups={new Set()}
        onToggleGroupExpand={vi.fn()}
        expandedSupplierItems={new Set([unsafeStockRow.itemNo])}
        onToggleSupplierExpand={vi.fn()}
        onSplitItem={vi.fn()}
        hasSupplierFeeds={true}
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
    expect(tableContainer.querySelector("a")).toBeNull();

    // 5. OrderItemsCardGrid with unsafe imageUrl
    const baseItems = makeOrderTicket().items ?? [];
    const ticket = makeOrderTicket({
      items: [
        {
          ...baseItems[0],
          imageUrl: unsafeData,
        },
      ],
      documents: [
        {
          id: 10,
          ticketId: 42,
          docType: "po",
          version: 1,
          isRevision: false,
          label: null,
          sequenceNumber: 1,
          originalFilename: "po.pdf",
          contentType: "application/pdf",
          fileSize: 120,
          notes: null,
          uploadedBy: null,
          uploadedAt: "2026-12-10T10:00:00Z",
          downloadUrl: "/api/orders/42/documents/10",
        },
        {
          id: 11,
          ticketId: 42,
          docType: "quote",
          version: 1,
          isRevision: false,
          label: null,
          sequenceNumber: 1,
          originalFilename: "xss.pdf",
          contentType: "application/pdf",
          fileSize: 120,
          notes: null,
          uploadedBy: null,
          uploadedAt: "2026-12-10T10:00:00Z",
          downloadUrl: unsafeJs,
        },
      ],
    });
    const { container: gridContainer } = render(
      <MemoryRouter>
        <OrderItemsCardGrid items={ticket.items ?? []} />
      </MemoryRouter>
    );
    expect(gridContainer.querySelector("img")).toBeNull();

    // 6. OrderDetailPage sanitizes doc.downloadUrl and uses rel="noopener noreferrer"
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(ticket), { status: 200 })
    );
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
                onCancelTicket={vi.fn()}
                onDeleteTicket={vi.fn()}
                onResolveActionTicket={vi.fn()}
                onReaddShortfall={vi.fn()}
              />
            }
          />
        </Routes>
      </MemoryRouter>
    );
    const poLink = await screen.findByRole("link", { name: /po\.pdf/i });
    expect(poLink).toHaveAttribute("href", "/api/orders/42/documents/10");
    expect(poLink).toHaveAttribute("rel", "noopener noreferrer");
    expect(screen.queryByRole("link", { name: /xss\.pdf/i })).not.toBeInTheDocument();
  });
});
