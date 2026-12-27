import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ImportSupplierProductsModal } from "../components/ImportSupplierProductsModal";
import { SupplierConnectorSummary, XmlFeedSummary } from "../types/stock";

function makeConnector(
  overrides: Partial<SupplierConnectorSummary> = {}
): SupplierConnectorSummary {
  return {
    id: "conn_abc123",
    name: "Syntech REST API",
    supplierName: "Syntech",
    connectorType: "rest_json",
    enabled: true,
    endpointUrl: "https://api.supplier.example/v1/products?debug=1",
    itemsPath: "data.items",
    fieldMapping: { sku: "code" },
    authMode: "bearer",
    authEnvVar: "SUPPLIER_API_SYNTECH_TOKEN",
    authHeaderName: null,
    authConfigured: true,
    cacheTtlSeconds: 300,
    status: "ok",
    itemCount: 42,
    hasCachedItems: true,
    lastRefreshAt: "2026-12-20T12:00:00Z",
    lastError: null,
    createdAt: "2026-12-20T11:00:00Z",
    updatedAt: "2026-12-20T12:00:00Z",
    ...overrides,
  };
}

describe("ImportSupplierProductsModal REST API Connectors tab", () => {
  it("renders API feeds alongside XML/CSV feeds on the first tab without a Remove action for local or api sources", () => {
    const feeds: XmlFeedSummary[] = [
      {
        feedId: "local:syntech.xml",
        name: "syntech.xml",
        supplierName: "Syntech",
        source: "local",
        format: "xml",
        itemCount: 10,
        hasStock: true,
        hasPrice: true,
      },
      {
        feedId: "api:conn_abc123",
        name: "Syntech REST API",
        supplierName: "Syntech",
        source: "api",
        format: "api",
        itemCount: 42,
        hasStock: true,
        hasPrice: true,
        status: "ok",
        authConfigured: true,
      },
    ];

    render(
      <ImportSupplierProductsModal
        open={true}
        onClose={vi.fn()}
        feeds={feeds}
        onFeedsUpdated={vi.fn()}
      />
    );

    expect(screen.getByText("syntech.xml")).toBeInTheDocument();
    expect(screen.getByText("Syntech REST API")).toBeInTheDocument();
    expect(screen.getByText("API")).toBeInTheDocument();
    expect(screen.getByText("XML")).toBeInTheDocument();
    expect(screen.getByText("Auth configured")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove" })).not.toBeInTheDocument();
  });

  it("loads connectors lazily, displays status/error/auth badges without raw secrets, and handles refresh and delete", async () => {
    const user = userEvent.setup();
    const onFeedsUpdated = vi.fn();
    const onDatasetResetConfirmed = vi.fn();

    let connectors: SupplierConnectorSummary[] = [
      makeConnector(),
      makeConnector({
        id: "conn_err999",
        name: "Broken API",
        supplierName: "Pinnacle",
        authMode: "api_key_header",
        authEnvVar: "SUPPLIER_API_PINNACLE_KEY",
        authHeaderName: "X-API-Key",
        authConfigured: false,
        status: "error",
        itemCount: 0,
        hasCachedItems: false,
        lastRefreshAt: null,
        lastError: "Remote server returned an error response",
      }),
    ];

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url === "/api/connectors" && method === "GET") {
        return new Response(JSON.stringify({ connectors }), { status: 200 });
      }
      if (url === "/api/connectors/conn_abc123/refresh" && method === "POST") {
        connectors = connectors.map((c) => (c.id === "conn_abc123" ? { ...c, itemCount: 55 } : c));
        return new Response(
          JSON.stringify({
            connector: connectors[0],
            connectors,
            feeds: [],
            cached: false,
            datasetEpoch: 2,
          }),
          { status: 200 }
        );
      }
      if (url === "/api/connectors/conn_err999" && method === "DELETE") {
        connectors = connectors.filter((c) => c.id !== "conn_err999");
        return new Response(
          JSON.stringify({ deleted: true, connectors, feeds: [], datasetEpoch: 3 }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <ImportSupplierProductsModal
        open={true}
        onClose={vi.fn()}
        feeds={[]}
        onFeedsUpdated={onFeedsUpdated}
        onDatasetResetConfirmed={onDatasetResetConfirmed}
      />
    );

    // No connectors fetch before switching tabs
    expect(fetchMock).not.toHaveBeenCalled();

    await user.click(screen.getByRole("tab", { name: /REST API Connectors/i }));

    expect(await screen.findByText("Syntech REST API")).toBeInTheDocument();
    expect(screen.getByText("Broken API")).toBeInTheDocument();
    expect(screen.getByText("Env missing")).toBeInTheDocument();
    expect(screen.getByText("Remote server returned an error response")).toBeInTheDocument();
    expect(screen.getByText("SUPPLIER_API_SYNTECH_TOKEN")).toBeInTheDocument();
    // Query params stripped from table display
    expect(screen.queryByText(/debug=1/)).not.toBeInTheDocument();

    // Refresh connector
    await user.click(screen.getByRole("button", { name: "Refresh Syntech REST API" }));
    expect(
      await screen.findByText(/Refreshed "Syntech REST API" \(55 items\)\./)
    ).toBeInTheDocument();
    expect(onFeedsUpdated).toHaveBeenCalled();

    // Delete connector via confirmation modal (requires typing RESET)
    await user.click(screen.getByRole("button", { name: "Delete Broken API" }));
    expect(await screen.findByText("Delete API Connector & Reset")).toBeInTheDocument();
    const deleteConfirmBtn = screen.getByRole("button", { name: "Delete & Reset All" });
    expect(deleteConfirmBtn).toBeDisabled();
    fireEvent.change(screen.getByPlaceholderText("RESET"), { target: { value: "RESET" } });
    expect(deleteConfirmBtn).not.toBeDisabled();
    await user.click(deleteConfirmBtn);
    await waitFor(() => {
      expect(screen.getByText(/Deleted connector "Broken API"\./)).toBeInTheDocument();
    });
    expect(onDatasetResetConfirmed).toHaveBeenCalledWith(3, "Supplier connector removed");
  }, 15000);

  it("validates create connector form client-side and submits without raw secrets", async () => {
    const user = userEvent.setup();

    let connectors: SupplierConnectorSummary[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url === "/api/connectors" && method === "GET") {
        return new Response(JSON.stringify({ connectors }), { status: 200 });
      }
      if (url === "/api/connectors" && method === "POST") {
        const body = JSON.parse(String(init?.body));
        expect(body.endpointUrl).toBe("https://api.asbis.example/v2/catalog");
        expect(body.authEnvVar).toBe("SUPPLIER_API_ASBIS_TOKEN");
        expect(body).not.toHaveProperty("apiKey");
        expect(body).not.toHaveProperty("token");
        const created = makeConnector({
          id: "conn_new001",
          name: body.name,
          supplierName: body.supplierName,
          endpointUrl: body.endpointUrl,
          authEnvVar: body.authEnvVar,
          status: "idle",
          itemCount: 0,
        });
        connectors = [created];
        return new Response(JSON.stringify({ connector: created, connectors }), { status: 201 });
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <ImportSupplierProductsModal
        open={true}
        onClose={vi.fn()}
        feeds={[]}
        onFeedsUpdated={vi.fn()}
      />
    );

    await user.click(screen.getByRole("tab", { name: /REST API Connectors/i }));
    expect(await screen.findByText("No REST API connectors configured yet.")).toBeInTheDocument();

    // Client-side validation rejects non-SUPPLIER_API_ env var
    fireEvent.change(screen.getByLabelText("Connector Name"), {
      target: { value: "Asbis Live" },
    });
    fireEvent.change(screen.getByLabelText("Supplier Name"), {
      target: { value: "Asbis" },
    });
    fireEvent.change(screen.getByLabelText("Endpoint URL"), {
      target: { value: "https://api.asbis.example/v2/catalog" },
    });
    await user.selectOptions(screen.getByLabelText("Auth Mode"), "bearer");
    fireEvent.change(screen.getByLabelText("Auth Environment Variable Name"), {
      target: { value: "DATABASE_URL" },
    });
    await user.click(screen.getByRole("button", { name: "Add Connector" }));
    expect(
      await screen.findByText(/Auth env var must start with SUPPLIER_API_/i)
    ).toBeInTheDocument();

    // Fix env var name and submit create
    fireEvent.change(screen.getByLabelText("Auth Environment Variable Name"), {
      target: { value: "SUPPLIER_API_ASBIS_TOKEN" },
    });
    await user.click(screen.getByRole("button", { name: "Add Connector" }));
    expect(await screen.findByText(/Added connector "Asbis Live"/)).toBeInTheDocument();
  }, 15000);

  it("shows a loading spinner and sanitized error alert when loading or refreshing connectors fails", async () => {
    const user = userEvent.setup();
    let resolveFetch!: (res: Response) => void;
    const pendingPromise = new Promise<Response>((resolve) => {
      resolveFetch = resolve;
    });

    vi.spyOn(globalThis, "fetch").mockImplementationOnce(() => pendingPromise);

    render(
      <ImportSupplierProductsModal
        open={true}
        onClose={vi.fn()}
        feeds={[]}
        onFeedsUpdated={vi.fn()}
      />
    );

    await user.click(screen.getByRole("tab", { name: /REST API Connectors/i }));
    expect(
      await screen.findByRole("status", { name: "Loading API connectors" })
    ).toBeInTheDocument();

    resolveFetch(
      new Response(JSON.stringify({ detail: "Connector service unavailable" }), { status: 500 })
    );
    expect(await screen.findByText("Connector service unavailable")).toBeInTheDocument();
  });

  it("gates refresh behind ConfirmDatasetResetModal when local overrides exist and skips reset when epoch is unchanged", async () => {
    const user = userEvent.setup();
    const onFeedsUpdated = vi.fn();
    const onDatasetResetConfirmed = vi.fn();

    let connectors: SupplierConnectorSummary[] = [
      makeConnector(),
      makeConnector({
        id: "conn_disabled",
        name: "Disabled Empty API",
        enabled: false,
        status: "idle",
        itemCount: 0,
        hasCachedItems: false,
        lastRefreshAt: null,
      }),
    ];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();

      if (url === "/api/connectors" && method === "GET") {
        return new Response(JSON.stringify({ connectors }), { status: 200 });
      }
      if (url === "/api/connectors/conn_disabled" && method === "DELETE") {
        connectors = connectors.filter((c) => c.id !== "conn_disabled");
        return new Response(
          JSON.stringify({ deleted: true, connectors, feeds: [], datasetEpoch: 5 }),
          { status: 200 }
        );
      }
      if (url === "/api/connectors/conn_abc123/refresh" && method === "POST") {
        return new Response(
          JSON.stringify({
            connector: connectors[0],
            connectors,
            feeds: [],
            cached: false,
            datasetEpoch: 6,
          }),
          { status: 200 }
        );
      }
      return new Response("{}", { status: 404 });
    });

    render(
      <ImportSupplierProductsModal
        open={true}
        onClose={vi.fn()}
        feeds={[]}
        totalOverrideCount={3}
        currentEpoch={5}
        onFeedsUpdated={onFeedsUpdated}
        onDatasetResetConfirmed={onDatasetResetConfirmed}
      />
    );

    await user.click(screen.getByRole("tab", { name: /REST API Connectors/i }));
    expect(await screen.findByText("Disabled Empty API")).toBeInTheDocument();

    // Deleting a disabled connector with unchanged epoch (5) must NOT trigger reset or refetch
    await user.click(screen.getByRole("button", { name: "Delete Disabled Empty API" }));
    expect(await screen.findByText("Delete API Connector & Reset")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("RESET"), { target: { value: "RESET" } });
    await user.click(screen.getByRole("button", { name: "Delete & Reset All" }));
    await waitFor(() => {
      expect(screen.getByText(/Deleted connector "Disabled Empty API"\./)).toBeInTheDocument();
    });
    expect(onDatasetResetConfirmed).not.toHaveBeenCalled();
    expect(onFeedsUpdated).not.toHaveBeenCalled();

    // Refreshing with local overrides opens ConfirmDatasetResetModal first
    await user.click(screen.getByRole("button", { name: "Refresh Syntech REST API" }));
    expect(await screen.findByText("Refresh API Connector & Reset")).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText("RESET"), { target: { value: "RESET" } });
    await user.click(screen.getByRole("button", { name: "Refresh & Reset All" }));
    await waitFor(() => {
      expect(screen.getByText(/Refreshed "Syntech REST API"/)).toBeInTheDocument();
    });
    expect(onDatasetResetConfirmed).toHaveBeenCalledWith(6, "Supplier connector refreshed");
    expect(onFeedsUpdated).toHaveBeenCalledTimes(1);
  }, 15000);
});
