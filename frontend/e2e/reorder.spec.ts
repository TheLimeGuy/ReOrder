import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { expect, Page, test } from "@playwright/test";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ADMIN_USER = process.env.ADMIN_USERNAME ?? "e2e_admin";
const ADMIN_PASS = process.env.ADMIN_PASSWORD ?? "e2e-local-only-pass";

const SCREENSHOT_DIR =
  process.env.CAPTURE_SCREENSHOTS === "1"
    ? path.resolve(__dirname, "../../docs/screenshots")
    : path.resolve(__dirname, "../test-results/screenshots");

fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });

async function setTheme(page: Page, mode: "light" | "dark"): Promise<void> {
  const isCurrentlyDark = await page.evaluate(() =>
    document.documentElement.classList.contains("dark")
  );
  if ((mode === "dark") !== isCurrentlyDark) {
    const headerBtn = page.locator("nav").getByRole("button", {
      name: /Switch to (light mode|AMOLED dark mode)/i,
    });
    if (await headerBtn.isVisible()) {
      await headerBtn.click();
    } else {
      await page.getByRole("button", { name: /Open menu and options/i }).click();
      await page
        .getByTestId("flowbite-drawer-items")
        .getByRole("button", { name: /Switch to (Light Mode|AMOLED Dark Mode)/i })
        .click();
      await page.keyboard.press("Escape");
    }
  }
  await expect(page.locator("html")).toHaveClass(mode === "dark" ? /\bdark\b/ : /^(?!.*\bdark\b)/);
  // Wait a frame for CSS transitions/background paint to settle.
  await page.waitForTimeout(150);
}

async function saveShot(page: Page, filename: string): Promise<void> {
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, filename), fullPage: false });
}

async function loginViaUi(page: Page, username = ADMIN_USER, password = ADMIN_PASS): Promise<void> {
  await page.goto("/login");
  await expect(page.getByText("Sign in to ReOrder")).toBeVisible();
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/$/);
  await expect(page.getByLabel("Search item number or description")).toBeVisible();
}

test.describe.serial("ReOrder full-stack E2E against SERVE_FRONTEND=true", () => {
  test("1. Auth flow: redirect, error alert, login, session persistence, CSRF guard", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByText("Sign in to ReOrder")).toBeVisible();

    // Capture Light login screenshot
    await page.evaluate(() => {
      document.documentElement.classList.remove("dark");
      document.documentElement.style.colorScheme = "light";
    });
    await page.waitForTimeout(100);
    await saveShot(page, "login-light-desktop.png");

    // Capture AMOLED Dark login screenshot
    await page.evaluate(() => {
      document.documentElement.classList.add("dark");
      document.documentElement.style.colorScheme = "dark";
    });
    await page.waitForTimeout(100);
    await saveShot(page, "login-dark-desktop.png");

    // Reject invalid credentials
    await page.getByLabel("Username").fill(ADMIN_USER);
    await page.getByLabel("Password").fill("wrong-password-123");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page.getByRole("alert")).toContainText(/invalid/i);

    // Valid login succeeds and persists across reload
    await page.getByLabel("Password").fill(ADMIN_PASS);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("SYN-SSD1T")).toBeVisible();

    await page.reload();
    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByText("SYN-SSD1T")).toBeVisible();

    // CSRF protection rejects state-changing requests without X-Requested-With
    const csrfStatus = await page.evaluate(async () => {
      const res = await fetch("/api/cart/clear", { method: "POST" });
      return res.status;
    });
    expect(csrfStatus).toBe(403);
  });

  test("2. Reorder page: Table, Cards, Mobile Feed, Light/AMOLED Dark, Search, Filters, Grouping & Reset Modal", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginViaUi(page);
    await expect(page.getByText("SYN-SSD1T")).toBeVisible();

    // Table Light & AMOLED Dark screenshots + <main> & closed drawer a11y checks
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByRole("dialog", { name: /menu & options/i })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Filter Supplier" })).toHaveCount(1);

    // Confirm all 13 columns including LAST PURCHASED, LAST SOLD & Add to Cart fit at 1440x900
    const tableMetrics = await page.evaluate(() => {
      const tbl = document.querySelector('[data-testid="table-element"]');
      if (!tbl || !tbl.parentElement) return { scrollWidth: 9999, clientWidth: 0, tableWidth: 9999 };
      const scroller = tbl.parentElement;
      const innerTable = tbl.querySelector("table");
      return {
        scrollWidth: scroller.scrollWidth,
        clientWidth: scroller.clientWidth,
        tableWidth: innerTable ? Math.ceil(innerTable.getBoundingClientRect().width) : 0,
      };
    });
    expect(tableMetrics.scrollWidth).toBeLessThanOrEqual(tableMetrics.clientWidth + 2);
    await expect(page.getByRole("columnheader", { name: /Last Purchased/i })).toBeInViewport();
    await expect(page.getByRole("columnheader", { name: /Last Sold/i })).toBeInViewport();
    await expect(page.getByRole("button", { name: "Add to Cart" }).first()).toBeInViewport();

    await setTheme(page, "light");
    await page.mouse.move(0, 0);
    await page.waitForTimeout(100);
    await saveShot(page, "reorder-table-light-desktop.png");

    await setTheme(page, "dark");
    const darkBg = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    expect(darkBg).toBe("rgb(0, 0, 0)");
    await saveShot(page, "reorder-table-dark-desktop.png");

    // Search catalog + new supplier item from XML feed
    const searchInput = page.getByLabel("Search item number or description");
    await searchInput.fill("Wireless Mechanical Keyboard");
    await expect(page.getByText("SYN-NEW-KB")).toBeVisible();
    await searchInput.fill("HDMI");
    await expect(page.getByText("RCT-HDMI2M")).toBeVisible();
    await page.getByRole("button", { name: "Clear search" }).click();

    // Column filter Popover (Supplier) inside table header
    await page
      .getByTestId("table-element")
      .getByRole("button", { name: "Filter Supplier" })
      .click();
    const filterDialog = page.getByRole("dialog", { name: "Filter Supplier" });
    await filterDialog.getByLabel("Pinnacle").check();
    await expect(page.getByText("PIN-SW8")).toBeVisible();
    await expect(page.getByText("RCT-HDMI2M")).toHaveCount(0);
    await filterDialog.getByRole("button", { name: "Clear", exact: true }).click();
    await page.keyboard.press("Escape");

    // Group expand & split ("Not the same")
    const groupBtn = page.getByRole("button", { name: /2 catalog variants/i });
    if ((await groupBtn.count()) > 0) {
      await groupBtn.first().click();
      await expect(page.getByText("KIN-FD64-SL")).toBeVisible();
      await page
        .getByRole("button", { name: /Not the same/i })
        .first()
        .click();
      await page.waitForTimeout(300);
    }

    // Qty override + ResetQuantitiesModal via OptionsDrawer
    const qtyInput = page
      .locator('input[aria-label*="Recommended quantity for RCT-HDMI2M"]')
      .first();
    if ((await qtyInput.count()) > 0) {
      await qtyInput.fill("9");
      await qtyInput.blur();
      await page.getByRole("button", { name: /Open menu and options/i }).click();
      const drawer = page.getByTestId("flowbite-drawer-items");
      const resetBtn = drawer.getByRole("button", { name: /Reset.*Quantit/i });
      if ((await resetBtn.count()) > 0) {
        await resetBtn.click();
        await page.getByPlaceholder("CLEAR").fill("CLEAR");
        await page.getByRole("button", { name: "Reset All Quantities" }).click();
      } else {
        await page.keyboard.press("Escape");
      }
    }

    // Desktop Card Deck screenshots (Light + AMOLED Dark)
    await page.getByRole("button", { name: "Cards view" }).click();
    await page.waitForTimeout(250);

    // Verify carousel arrows clear the card border and exact-match cards align with adjacent cards
    const cardMetrics = await page.evaluate(() => {
      const prevBtn = document.querySelector('[aria-label="Previous card in group"]');
      const nextBtn = document.querySelector('[aria-label="Next card in group"]');
      const card = prevBtn?.closest('[data-testid="flowbite-card"]');
      const costLabels = Array.from(document.querySelectorAll("div")).filter(
        (el) => el.childNodes.length === 1 && el.textContent?.trim() === "Cost"
      );
      const firstRowCostTops = costLabels.slice(0, 4).map((el) => el.getBoundingClientRect().top);
      if (!prevBtn || !nextBtn || !card) {
        return { arrowsClear: false, costTopSpread: 999 };
      }
      const cr = card.getBoundingClientRect();
      const pr = prevBtn.getBoundingClientRect();
      const nr = nextBtn.getBoundingClientRect();
      const arrowsClear = pr.right <= cr.left + 1 && nr.left >= cr.right - 1;
      const costTopSpread =
        firstRowCostTops.length >= 2
          ? Math.max(...firstRowCostTops) - Math.min(...firstRowCostTops)
          : 0;
      return { arrowsClear, costTopSpread };
    });
    expect(cardMetrics.arrowsClear).toBe(true);
    expect(cardMetrics.costTopSpread).toBeLessThanOrEqual(2);

    await setTheme(page, "light");
    await saveShot(page, "reorder-cards-light-desktop.png");
    await setTheme(page, "dark");
    await saveShot(page, "reorder-cards-dark-desktop.png");

    // Mobile vertical feed (<768px) zero horizontal overflow + spacious search + visible auth + screenshots
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(300);
    const hasOverflow = await page.evaluate(
      () => document.documentElement.scrollWidth > window.innerWidth + 1
    );
    expect(hasOverflow).toBe(false);
    const mobileSearchBox = await page
      .getByLabel("Search item number or description")
      .boundingBox();
    expect(mobileSearchBox?.width ?? 0).toBeGreaterThanOrEqual(180);
    await expect(page.getByRole("button", { name: "Log out" })).toBeVisible();
    await expect(page.getByText(ADMIN_USER)).toBeVisible();

    await setTheme(page, "light");
    await saveShot(page, "reorder-mobile-light.png");
    await setTheme(page, "dark");
    await saveShot(page, "reorder-mobile-dark.png");

    // Restore desktop table view
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("button", { name: "Table view" }).click();
  });

  test("3. Cart + UndoToast + Double-Order CONFIRM + hidePendingItems", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginViaUi(page);
    await setTheme(page, "light");

    // Locate row for RCT-HDMI2M and click its Add to Cart button
    const hdmiRow = page.locator("tr", { hasText: "RCT-HDMI2M" }).first();
    await hdmiRow.getByRole("button", { name: /Add/i }).click();

    // Verify UndoToast appears and click Undo
    const toast = page.getByRole("status");
    await expect(toast).toBeVisible();
    await toast.getByRole("button", { name: "Undo" }).click();
    await expect(page.getByRole("status")).toHaveCount(0);

    // Re-add item to cart (hidePendingItems defaults to true so the row hides immediately)
    await hdmiRow.getByRole("button", { name: /Add/i }).click();
    await expect(page.getByRole("status")).toBeVisible();
    await page.getByRole("button", { name: "Dismiss notification" }).click();
    await expect(page.locator("tr", { hasText: "RCT-HDMI2M" })).toHaveCount(0);

    // Disable hidePendingItems in OptionsDrawer so the pending item reappears
    await page.getByRole("button", { name: /Open menu and options/i }).click();
    const hideToggle = page
      .getByTestId("flowbite-drawer-items")
      .getByLabel("Hide In-Cart & On-Order Items");
    await hideToggle.click();
    await page.keyboard.press("Escape");
    await expect(page.locator("tr", { hasText: "RCT-HDMI2M" })).toHaveCount(1);

    // Trigger Double-Order confirmation modal by adding the same item again
    await hdmiRow.getByRole("button", { name: /Add/i }).click();
    await expect(page.getByText("Double-Order Confirmation Required")).toBeVisible();
    await page.getByPlaceholder("CONFIRM").fill("CONFIRM");
    await page.getByRole("button", { name: /Confirm Double Order/i }).click();
    await expect(page.getByText("Double-Order Confirmation Required")).toHaveCount(0);

    // Add Syntech & Pinnacle items for checkout tests
    const mouRow = page.locator("tr", { hasText: "SYN-MOU-WL" }).first();
    await mouRow.getByRole("button", { name: /Add/i }).click();
    const swRow = page.locator("tr", { hasText: "PIN-SW8" }).first();
    await swRow.getByRole("button", { name: /Add/i }).click();
    await page.waitForTimeout(200);

    // Re-enable hidePendingItems and verify pending items are hidden
    await page.getByRole("button", { name: /Open menu and options/i }).click();
    await hideToggle.click();
    await page.keyboard.press("Escape");
    await expect(page.locator("tr", { hasText: "RCT-HDMI2M" })).toHaveCount(0);
    await page.getByRole("button", { name: /Open menu and options/i }).click();
    await hideToggle.click();
    await page.keyboard.press("Escape");
  });

  test("4. Checkout: edit qty, remove, Stock Import Defaults, ZIP export, Checkout Supplier, Add to Pending PO, Clear Cart", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginViaUi(page);

    await page.getByRole("link", { name: /Checkout/i }).click();
    await expect(page).toHaveURL(/\/checkout/);
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByText("SYN-MOU-WL")).toBeVisible();

    // Verify right-aligned Qty and Action headers align with QtyStepper and Remove button
    const checkoutAlignment = await page.evaluate(() => {
      const card = Array.from(document.querySelectorAll('[data-testid="flowbite-card"]')).find(
        (c) => c.textContent?.includes("SYN-MOU-WL")
      );
      if (!card) return { qtyDiff: 999, actionDiff: 999 };
      const headers = Array.from(card.querySelectorAll("th"));
      const qtyTh = headers.find((h) => h.textContent?.trim().toLowerCase() === "qty");
      const actionTh = headers.find((h) => h.textContent?.trim().toLowerCase() === "action");
      const row = Array.from(card.querySelectorAll("tbody tr")).find((r) =>
        r.textContent?.includes("SYN-MOU-WL")
      );
      const qtyGroup = row?.querySelector('[role="group"]');
      const removeBtn = Array.from(row?.querySelectorAll("button") ?? []).find((b) =>
        /Remove/i.test(b.textContent ?? "")
      );
      if (!qtyTh || !actionTh || !qtyGroup || !removeBtn) {
        return { qtyDiff: 999, actionDiff: 999 };
      }
      const getTextRight = (el: Element) => {
        const range = document.createRange();
        range.selectNodeContents(el);
        return range.getBoundingClientRect().right;
      };
      return {
        qtyDiff: Math.abs(getTextRight(qtyTh) - qtyGroup.getBoundingClientRect().right),
        actionDiff: Math.abs(getTextRight(actionTh) - removeBtn.getBoundingClientRect().right),
      };
    });
    expect(checkoutAlignment.qtyDiff).toBeLessThanOrEqual(2);
    expect(checkoutAlignment.actionDiff).toBeLessThanOrEqual(2);

    await setTheme(page, "light");
    await saveShot(page, "checkout-light-desktop.png");
    await setTheme(page, "dark");
    await saveShot(page, "checkout-dark-desktop.png");

    // Open Stock Import Defaults modal and save (closed drawer is unmounted, so single button exists)
    await page.getByRole("button", { name: "Import Defaults" }).click();
    await expect(page.getByText("Fincon Stock Import Defaults")).toBeVisible();
    const unitInput = page.getByLabel(/UNIT/i).first();
    await unitInput.fill("EA");
    await page.getByRole("button", { name: "Save Defaults" }).click();
    await expect(page.getByText("Saved Fincon Stock Import defaults.")).toBeVisible();

    // Verify success Alert dismiss button uses dark styling in AMOLED Dark mode (not bright green-200)
    const savedAlert = page
      .getByRole("alert")
      .filter({ hasText: "Saved Fincon Stock Import defaults." });
    const dismissBg = await savedAlert
      .getByRole("button", { name: "Dismiss" })
      .evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(dismissBg).not.toBe("rgb(188, 240, 218)");
    expect(dismissBg).not.toBe("rgb(222, 247, 236)");
    await savedAlert.screenshot({
      path: path.resolve(__dirname, "../test-results/alert-success-dark.png"),
    });

    await page.getByRole("button", { name: "Close", exact: true }).last().click();
    await expect(page.getByText("Saved Fincon Stock Import defaults.")).toHaveCount(0);

    // Export All PO ZIP download
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Export All CSVs (ZIP)" }).click();
    const download = await downloadPromise;
    expect(download.suggestedFilename().toLowerCase()).toMatch(/\.zip$/);

    // Checkout Syntech supplier -> creates Pending PO ticket
    const syntechSection = page
      .locator('[data-testid="flowbite-card"]')
      .filter({ hasText: "SYN-MOU-WL" })
      .first();
    const coDownloadPromise = page.waitForEvent("download");
    await syntechSection.getByRole("button", { name: "Checkout & Download PO" }).click();
    await coDownloadPromise;
    await expect(page.getByText(/(?:DRAFT|ORD|PO)-\d+/).first()).toBeVisible();

    // Add another Syntech item from / and merge into existing Pending PO via /checkout
    await page.goto("/");
    const fdRow = page.locator("tr", { hasText: "SYN-FD64-BK" }).first();
    await fdRow.getByRole("button", { name: /Add/i }).click();
    await page.getByRole("link", { name: /Checkout/i }).click();
    await expect(page).toHaveURL(/\/checkout/);

    const addToExistingBtn = page.getByRole("button", { name: "Add to Existing Order" }).first();
    await expect(addToExistingBtn).toBeVisible();
    await addToExistingBtn.click();
    await expect(page.getByText(/Added|merged/i).first()).toBeVisible();

    // Clear remaining cart items via Clear Cart modal
    const clearCartBtn = page.getByRole("button", { name: "Clear Cart" });
    if ((await clearCartBtn.count()) > 0 && (await clearCartBtn.isEnabled())) {
      await clearCartBtn.click();
      await page.getByPlaceholder("CLEAR").fill("CLEAR");
      await page.getByRole("button", { name: "Clear Shared Cart" }).click();
    }
  });

  test("5. Orders lifecycle: dashboard, detail, aggregate pages, PO->Quote->SO->GRV shortfall, Action Required, Cancel/Delete", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await loginViaUi(page);

    await page.getByRole("link", { name: /^Orders/i }).click();
    await expect(page).toHaveURL(/\/orders$/);
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByText(/Syntech/i).first()).toBeVisible();

    await setTheme(page, "light");
    await saveShot(page, "orders-light-desktop.png");
    await setTheme(page, "dark");
    await saveShot(page, "orders-dark-desktop.png");

    // Aggregate routes
    await page.goto("/orders/all");
    await expect(page.getByText("SYN-MOU-WL")).toBeVisible();
    await page.goto("/orders/supplier/syntech");
    await expect(page.getByText("SYN-MOU-WL")).toBeVisible();

    // Open Syntech ticket detail page
    await page.goto("/orders");
    await page
      .getByText(/(?:DRAFT|ORD|PO)-\d+/)
      .first()
      .click();
    await expect(page).toHaveURL(/\/orders\/\d+/);
    await expect(page.getByRole("main")).toBeVisible();
    const ticketId = /\/orders\/(\d+)/.exec(page.url())![1];

    // Capture initial Pending PO detail view
    await setTheme(page, "light");
    await saveShot(page, "order-detail-light-desktop.png");
    await setTheme(page, "dark");
    await saveShot(page, "order-detail-dark-desktop.png");
    await setTheme(page, "light");

    // Fetch first ticket item details for synthetic CSV payloads
    const firstItem = await page.evaluate(async (tid) => {
      const t = await (await fetch(`/api/orders/${tid}`)).json();
      return t.items[0] as { id: number; sku: string; description: string; currentQty: number };
    }, ticketId);

    // 1. Upload PO via UI modal
    await page.getByRole("button", { name: /Upload PO PDF/i }).click();
    await page.getByLabel(/PO Number/i).fill("PO-E2E-100");
    await page.getByLabel(/Document File/i).setInputFiles({
      name: "po.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from(
        [
          "%PDF-1.4",
          "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj",
          "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj",
          "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >> endobj",
          "xref",
          "0 4",
          "0000000000 65535 f ",
          "0000000009 00000 n ",
          "0000000058 00000 n ",
          "0000000115 00000 n ",
          "trailer << /Size 4 /Root 1 0 R >>",
          "startxref",
          "190",
          "%%EOF",
          "",
        ].join("\n"),
        "ascii"
      ),
    });
    await page.getByRole("button", { name: "Upload Document" }).click();
    await expect(page.getByRole("heading", { name: "PO-E2E-100" })).toBeVisible();

    // 2. Upload Quote CSV with price increase discrepancy via UI modal (exercises parse-preview!)
    await page.getByRole("button", { name: /Upload Quote/i }).click();
    const quoteCsv = `SKU,Description,Qty,Unit Price,Line Total\n${firstItem.sku},${firstItem.description},${firstItem.currentQty},225.00,${firstItem.currentQty * 225}\n`;
    await page.getByLabel(/Document File/i).setInputFiles({
      name: "quote.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(quoteCsv, "utf-8"),
    });
    const uploadQuoteSubmit = page.getByRole("button", { name: "Upload Document" });
    await expect(uploadQuoteSubmit).toBeEnabled();
    await uploadQuoteSubmit.click();
    await expect(page.getByRole("button", { name: "Acknowledge All" })).toBeVisible();

    // Acknowledge discrepancy via UI
    await page.getByRole("button", { name: "Acknowledge All" }).click();
    await expect(page.getByText(/Acknowledged/i).first()).toBeVisible();

    // 3. Drive Sales Order -> GRV (shortfall) via CSRF-authenticated API calls
    const detail = await page.evaluate(
      async ({ tid, item }) => {
        const headers = { "X-Requested-With": "XMLHttpRequest" };
        const soForm = new FormData();
        soForm.append("doc_type", "sales_order");
        soForm.append(
          "reconciliation_json",
          JSON.stringify([{ itemId: item.id, salesOrderQty: item.currentQty, unitPrice: 225.0 }])
        );
        soForm.append(
          "files",
          new File(
            [
              `SKU,Description,Qty,Unit Price,Line Total\n${item.sku},${item.description},${item.currentQty},225.00,${item.currentQty * 225}\n`,
            ],
            "so.csv",
            { type: "text/csv" }
          )
        );
        await fetch(`/api/orders/${tid}/documents`, { method: "POST", headers, body: soForm });

        const recvQty = Math.max(0, item.currentQty - 1);
        const grvForm = new FormData();
        grvForm.append("doc_type", "grv");
        grvForm.append(
          "reconciliation_json",
          JSON.stringify([{ itemId: item.id, receivedQty: recvQty, unitPrice: 225.0 }])
        );
        grvForm.append(
          "files",
          new File(
            [
              `SKU,Description,Qty,Unit Price,Line Total\n${item.sku},${item.description},${recvQty},225.00,${recvQty * 225}\n`,
            ],
            "grv.csv",
            { type: "text/csv" }
          )
        );
        await fetch(`/api/orders/${tid}/documents`, { method: "POST", headers, body: grvForm });

        const dashRes = await fetch("/api/orders");
        return dashRes.json();
      },
      { tid: ticketId, item: firstItem }
    );

    expect(detail.actionRequired.length).toBeGreaterThanOrEqual(1);

    // On /orders verify Action Required appears, re-add shortfall, and resolve it
    await page.goto("/orders");
    await expect(page.getByText(/Action Required/i).first()).toBeVisible();
    await page.getByRole("button", { name: "Re-add to Cart" }).first().click();
    await page.waitForTimeout(300);
    await page.getByRole("button", { name: "Mark Resolved" }).first().click();
    await page.waitForTimeout(300);

    // Create a fresh ticket then cancel & permanently delete via Flowbite modals
    const cancelTicketId = await page.evaluate(async () => {
      const headers = { "X-Requested-With": "XMLHttpRequest", "Content-Type": "application/json" };
      await fetch("/api/cart/clear", { method: "POST", headers });
      await fetch("/api/cart/items", {
        method: "POST",
        headers,
        body: JSON.stringify({
          items: [
            {
              itemNo: "RCT-PB20K",
              sku: "RCT-PB20K",
              isAlternative: false,
              description: "Romoss 20000mAh Power Bank",
              supplierRaw: "Rectron",
              cat: "PB",
              unitPrice: 280,
              inStock: 1,
              averageSales: 5,
              monthlySales: [5, 5, 5, 5, 5, 5],
              outlierIndices: [],
              margin: 29,
              lastPurchased: "18/10/2026",
              lastSold: "07/12/2026",
              orderedQty: 4,
              calculatedRecommendedQty: 4,
            },
          ],
        }),
      });
      const co = await fetch("/api/cart/checkout/rectron", { method: "POST", headers });
      const body = await co.json();
      return body.ticket.id as number;
    });

    await page.goto(`/orders/${cancelTicketId}`);
    await page.getByRole("button", { name: "Cancel Ticket" }).click();
    await page.getByLabel("Reason (optional)").fill("E2E cancel check");
    await page.getByRole("button", { name: "Confirm Cancel Ticket" }).click();
    await expect(page.getByText(/Cancelled/i).first()).toBeVisible();

    await page.goto("/orders");
    await page.getByRole("button", { name: "Delete" }).first().click();
    await page.getByPlaceholder("DELETE").fill("DELETE");
    await page.getByRole("button", { name: "Permanently Delete" }).click();
    await expect(page.getByText("Delete Cancelled Ticket")).toHaveCount(0);
  });

  test("6. Multi-tab SSE real-time sync across two browser contexts + logout", async ({
    browser,
  }) => {
    const ctxA = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    const ctxB = await browser.newContext({ viewport: { width: 1440, height: 900 } });
    try {
      const pageA = await ctxA.newPage();
      const pageB = await ctxB.newPage();

      await loginViaUi(pageA);
      await loginViaUi(pageB);

      // Reset cart cleanly from A
      await pageA.evaluate(async () => {
        await fetch("/api/cart/clear", {
          method: "POST",
          headers: { "X-Requested-With": "XMLHttpRequest" },
        });
      });
      await pageB.waitForTimeout(300);

      // Add an item in Tab A -> Tab B's Checkout link updates via live SSE without reload
      const pbRowA = pageA.locator("tr", { hasText: "RCT-PB20K" }).first();
      await pbRowA.getByRole("button", { name: /Add/i }).click();
      await expect(pageB.getByRole("link", { name: /Checkout/i })).toContainText(/1/, {
        timeout: 10_000,
      });

      // Verify /pricing also renders a <main> landmark
      await pageA.goto("/pricing");
      await expect(pageA.getByRole("main")).toBeVisible();
      await pageA.goto("/");

      // Log out from Tab A -> redirects to /login
      await pageA.getByRole("button", { name: "Log out" }).click();
      await expect(pageA).toHaveURL(/\/login/);
    } finally {
      await ctxA.close();
      await ctxB.close();
    }
  });
});
