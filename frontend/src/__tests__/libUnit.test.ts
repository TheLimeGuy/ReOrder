import { beforeEach, describe, expect, it } from "vitest";
import { ApiError, extractApiError, parseApiErrorText } from "../lib/apiError";
import { parseDate } from "../lib/dateUtils";
import { fuzzyMatchScore, normalizeQuery, prepareSearchQuery } from "../lib/fuzzySearch";
import {
  clearQtyOverrides,
  loadQtyOverrides,
  pruneStaleQtyOverrides,
  QTY_OVERRIDES_STORAGE_KEY,
  saveQtyOverrides,
} from "../lib/qtyOverridesStorage";
import {
  buildCardDeck,
  buildCartItemsFromDeck,
  buildNewSupplierEntries,
  buildSupplierTags,
  buildTableEntries,
  computeGroupSalesSeries,
  computeItemOrderState,
  computeRecommendedQty,
  formatNumber,
  getAltOverrideKey,
  getDaysSinceDate,
  getStockBadgeColor,
  getTableEntryKey,
  mergeAndSortEntries,
  pickPrimaryMember,
  reorderEntriesByKeys,
  StockRowItem,
} from "../lib/stockViewHelpers";
import { NewSupplierItem, SupplierMatch } from "../types/stock";
import { EMPTY_DICTIONARY, makeStockItem } from "./testFixtures";

function makeRow(overrides: Partial<StockRowItem> = {}): StockRowItem {
  return {
    ...makeStockItem(overrides),
    recommendedQty: overrides.recommendedQty ?? 4,
    calculatedRecommendedQty: overrides.calculatedRecommendedQty ?? 4,
  };
}

function makeMatch(overrides: Partial<SupplierMatch> = {}): SupplierMatch {
  return {
    supplierName: "Syntech",
    sku: "SYN-1",
    description: "SanDisk 64GB USB Flash Drive",
    price: 100,
    stockQty: 5,
    stockBreakdown: null,
    eta: null,
    url: "https://example.com/item",
    imageUrl: null,
    matchType: "exact",
    matchScore: 100,
    priceRelation: "equal",
    isPrimarySupplier: true,
    ...overrides,
  };
}

describe("dateUtils.parseDate", () => {
  it("parses valid DD/MM/YYYY, YYYY-MM-DD, and leap day dates", () => {
    const dmy = parseDate("15/06/2026");
    expect(dmy?.getFullYear()).toBe(2026);
    expect(dmy?.getMonth()).toBe(5);
    expect(dmy?.getDate()).toBe(15);

    const ymd = parseDate("2026-06-15");
    expect(ymd?.getFullYear()).toBe(2026);
    expect(ymd?.getMonth()).toBe(5);
    expect(ymd?.getDate()).toBe(15);

    const leap = parseDate("29/02/2024");
    expect(leap?.getFullYear()).toBe(2024);
    expect(leap?.getMonth()).toBe(1);
    expect(leap?.getDate()).toBe(29);
  });

  it("rejects non-leap Feb 29, out-of-range, empty, and malformed strings", () => {
    expect(parseDate("29/02/2025")).toBeNull();
    expect(parseDate("2025-02-29")).toBeNull();
    expect(parseDate("32/01/2026")).toBeNull();
    expect(parseDate("00/12/2026")).toBeNull();
    expect(parseDate("15/13/2026")).toBeNull();
    expect(parseDate("")).toBeNull();
    expect(parseDate("   ")).toBeNull();
    expect(parseDate("not-a-date")).toBeNull();
  });
});

describe("fuzzySearch", () => {
  const dict = {
    ...EMPTY_DICTIONARY,
    synonyms: { blk: "black", wl: "wireless" },
    typos: { sandsk: "sandisk", logitechh: "logitech" },
    phraseReplacements: { "solid state drive": "ssd" },
    brandTokens: ["sandisk", "kingston", "asus"],
  };

  it("normalizes CPU tiers, phrase replacements, typos, and synonyms", () => {
    expect(normalizeQuery("Core i5-12400 Solid State Drive™", dict)).toContain("cpu-tier-5");
    expect(normalizeQuery("Core i5-12400 Solid State Drive™", dict)).toContain("ssd");
    expect(normalizeQuery("Ryzen 7 5700G", dict)).toContain("cpu-tier-7");
    expect(normalizeQuery("Core Ultra 9 285K", dict)).toContain("cpu-tier-9");
    expect(normalizeQuery("sandsk blk wl", dict)).toBe("sandisk black wireless");
    expect(normalizeQuery("", dict)).toBe("");
  });

  it("guards CPU tiers and brand tokens from fuzzy typo collisions", () => {
    const cpuPrep = prepareSearchQuery("i5", dict);
    expect(
      fuzzyMatchScore(
        "i5",
        "CPU-1",
        "cpu-tier-7 desktop processor",
        "Ryzen 7 Processor",
        dict,
        cpuPrep
      )
    ).toBe(0);
    expect(
      fuzzyMatchScore(
        "i5",
        "CPU-2",
        "cpu-tier-5 desktop processor",
        "Core i5 Processor",
        dict,
        cpuPrep
      )
    ).toBeGreaterThanOrEqual(90);

    // Brand token 'asus' should not fuzzy-match 'asustek' via edit distance if not substring
    const brandPrep = prepareSearchQuery("asus", dict);
    expect(
      fuzzyMatchScore("asus", "MB-1", "asur motherboard", "ASUR Motherboard", dict, brandPrep)
    ).toBe(0);

    // Exact itemNo or raw description shortcuts return 100
    expect(fuzzyMatchScore("ITEM-99", "ITEM-99", "other", "Other", dict)).toBe(100);
    expect(fuzzyMatchScore("", "ITEM-1", "", "", dict)).toBe(100);
    // Fuzzy typo edit distance for non-brand token (>=4 chars)
    expect(fuzzyMatchScore("wirless", "M1", "wireless mouse", "Mouse", dict)).toBeGreaterThan(0);
    expect(fuzzyMatchScore("zzz", "M1", "", "", dict)).toBe(0);
  });
});

describe("qtyOverridesStorage", () => {
  beforeEach(() => {
    localStorage.clear();
  });

  it("sanitizes invalid numbers, rejects prototype keys, and clears empty saves", () => {
    localStorage.setItem(
      QTY_OVERRIDES_STORAGE_KEY,
      '{"recommended":{"A":2.6,"B":-1,"C":"3","__proto__":9,"constructor":1,"prototype":2},"alt":{"A::S::X":4},"newItem":{"S::N1":1}}'
    );
    const loaded = loadQtyOverrides();
    expect(loaded).toEqual({
      recommended: { A: 3 },
      alt: { "A::S::X": 4 },
      newItem: { "S::N1": 1 },
    });
    expect(Object.prototype.hasOwnProperty.call(loaded.recommended, "__proto__")).toBe(false);

    localStorage.setItem(QTY_OVERRIDES_STORAGE_KEY, "{broken json");
    expect(loadQtyOverrides()).toEqual({ recommended: {}, alt: {}, newItem: {} });

    saveQtyOverrides({ A: 2 }, {}, {});
    expect(localStorage.getItem(QTY_OVERRIDES_STORAGE_KEY)).toContain('"A":2');

    // Empty save removes storage key
    saveQtyOverrides({}, {}, {});
    expect(localStorage.getItem(QTY_OVERRIDES_STORAGE_KEY)).toBeNull();

    saveQtyOverrides({ A: 1 }, {}, {});
    clearQtyOverrides();
    expect(localStorage.getItem(QTY_OVERRIDES_STORAGE_KEY)).toBeNull();
  });

  it("prunes stale overrides and keeps original references when unchanged", () => {
    const rec = { A: 2 };
    const alt = { "A::Sup::S1": 1 };
    const ni = { "SupA::NEW1": 3 };
    const validItems = new Set(["A"]);
    const validFeeds = new Set(["SupA"]);

    const unchanged = pruneStaleQtyOverrides(rec, alt, validItems, ni, validFeeds);
    expect(unchanged.changed).toBe(false);
    expect(unchanged.recommended).toBe(rec);
    expect(unchanged.alt).toBe(alt);
    expect(unchanged.newItem).toBe(ni);

    const pruned = pruneStaleQtyOverrides(
      { A: 2, GONE: 4 },
      { "A::Sup::S1": 1, "GONE::Sup::S2": 5 },
      new Set(["A", "NEW1"]),
      { "SupA::NEW1": 3, "SupGone::NEW2": 2, MALFORMED: 1 },
      validFeeds
    );
    expect(pruned.changed).toBe(true);
    expect(pruned.recommended).toEqual({ A: 2 });
    expect(pruned.alt).toEqual({ "A::Sup::S1": 1 });
    expect(pruned.newItem).toEqual({});
  });
});

describe("apiError", () => {
  it("parses FastAPI string detail, validation arrays, plain text, and empty fallback", async () => {
    expect(parseApiErrorText('{"detail":"Invalid token"}', "Fallback")).toBe("Invalid token");
    expect(parseApiErrorText('{"detail":[{"msg":"Field required"},"Bad qty"]}', "Fallback")).toBe(
      "Field required; Bad qty"
    );
    expect(parseApiErrorText('"Simple quoted message"', "Fallback")).toBe("Simple quoted message");
    expect(parseApiErrorText("Gateway timeout", "Fallback")).toBe("Gateway timeout");
    expect(parseApiErrorText("   ", "Fallback")).toBe("Fallback");

    const apiErr = await extractApiError(
      new Response(JSON.stringify({ detail: "Forbidden" }), { status: 403 }),
      "Default"
    );
    expect(apiErr).toBeInstanceOf(ApiError);
    expect(apiErr.status).toBe(403);
    expect(apiErr.message).toBe("Forbidden");

    const brokenRes = {
      status: 500,
      text: () => Promise.reject(new Error("read error")),
    } as unknown as Response;
    const fallbackErr = await extractApiError(brokenRes, "Server down");
    expect(fallbackErr.status).toBe(500);
    expect(fallbackErr.message).toBe("Server down");
  });
});

describe("stockViewHelpers", () => {
  it("sorts, reorders, groups catalog entries, and picks primary member", () => {
    const a = makeRow({
      itemNo: "A",
      groupId: "g1",
      groupSize: 2,
      groupLabel: "Flash Group",
      averageSales: 3,
      monthlySales: [3, 3],
      inStock: 0,
      recommendedQty: 3,
      cost: 200,
    });
    const b = makeRow({
      itemNo: "B",
      groupId: "g1",
      groupSize: 2,
      groupLabel: "Flash Group",
      averageSales: 8,
      monthlySales: [8, 8],
      inStock: 2,
      recommendedQty: 6,
      cost: 150,
    });
    const c = makeRow({ itemNo: "C", groupId: null, groupSize: 1, cost: 50, recommendedQty: 2 });
    const newItem: NewSupplierItem = {
      supplierName: "Pinnacle",
      supplierKey: "pinnacle",
      sku: "NEW-1",
      description: "New Widget",
      price: 25,
      stockQty: 10,
      stockBreakdown: null,
      eta: null,
      url: null,
      imageUrl: null,
      matchScore: 95,
    };

    expect(pickPrimaryMember([a, b]).itemNo).toBe("B");

    const grouped = buildTableEntries([c, a, b], true, "groups-first");
    expect(grouped).toHaveLength(2);
    expect(grouped[0].kind).toBe("group");
    if (grouped[0].kind === "group") {
      expect(grouped[0].primary.itemNo).toBe("B");
      expect(grouped[0].totalRecommended).toBe(9);
      expect(grouped[0].totalStock).toBe(2);
    }

    const sorted = mergeAndSortEntries(grouped, [newItem], {
      hasExplicitSort: true,
      sortKey: "cost",
      sortDir: "asc",
    });
    expect(getTableEntryKey(sorted[0])).toBe(
      getTableEntryKey(buildNewSupplierEntries([newItem])[0])
    );

    const reordered = reorderEntriesByKeys(sorted, [
      getTableEntryKey(grouped[1]),
      getTableEntryKey(grouped[0]),
    ]);
    expect(getTableEntryKey(reordered[0])).toBe(getTableEntryKey(grouped[1]));

    const series = computeGroupSalesSeries([a, b]);
    expect(series.monthlySales).toEqual([11, 11]);
    expect(series.averageSales).toBe(11);
    expect(formatNumber(4)).toBe("4");
    expect(formatNumber(4.567)).toBe("4.57");
    expect(getStockBadgeColor(0)).toBe("failure");
    expect(getStockBadgeColor(3)).toBe("success");
    expect(getDaysSinceDate("invalid")).toBeNull();
  });

  it("builds supplier tags, auto-assigns OOS alternatives, and constructs card decks", () => {
    const oosPrimary = makeMatch({
      supplierName: "Syntech",
      sku: "PRI-1",
      stockQty: 0,
      price: 120,
      priceRelation: "higher",
      isPrimarySupplier: true,
      matchType: "exact",
    });
    const cheapAlt = makeMatch({
      supplierName: "Pinnacle",
      sku: "ALT-CHEAP",
      stockQty: 8,
      price: 90,
      isPrimarySupplier: false,
      matchType: "alternative",
    });
    const priceyAlt = makeMatch({
      supplierName: "Rectron",
      sku: "ALT-HIGH",
      stockQty: 5,
      price: 110,
      isPrimarySupplier: false,
      matchType: "alternative",
    });

    const tagRes = buildSupplierTags([oosPrimary, priceyAlt, cheapAlt], 100);
    expect(tagRes.isOutOfStockAtSupplier).toBe(true);
    expect(tagRes.tags.map((t) => t.key)).toEqual([
      "sup-oos",
      "sup-price-increase",
      "sup-alternatives",
    ]);
    expect(tagRes.sortedAlternatives[0].sku).toBe("ALT-CHEAP");

    const row = makeRow({
      itemNo: "PRI-1",
      cost: 100,
      recommendedQty: 5,
      calculatedRecommendedQty: 5,
      supplierMatches: [oosPrimary, priceyAlt, cheapAlt],
    });
    const orderState = computeItemOrderState(row, {});
    expect(orderState.hasAutoAlternativeOrder).toBe(true);
    expect(orderState.bestAlternative?.sku).toBe("ALT-CHEAP");
    expect(orderState.getEffectiveAltQty(cheapAlt)).toBe(5);
    expect(orderState.getEffectiveAltQty(priceyAlt)).toBe(0);

    // Explicit override replaces auto-assigned qty
    const overrideKey = getAltOverrideKey("PRI-1", cheapAlt);
    const overriddenState = computeItemOrderState(row, { [overrideKey]: 2 });
    expect(overriddenState.getEffectiveAltQty(cheapAlt)).toBe(2);

    const deck = buildCardDeck({ kind: "single", item: row }, {});
    expect(deck.slides.length).toBeGreaterThanOrEqual(2);
    const cartItems = buildCartItemsFromDeck(deck, {});
    expect(cartItems.some((ci) => ci.sku === "ALT-CHEAP" && ci.orderedQty === 5)).toBe(true);
  });

  it("prefers available variants over higher-volume OOS variants and handles negative stockQty", () => {
    const oosHigh = makeRow({
      itemNo: "HV-OOS",
      groupId: "grp-hv",
      groupSize: 2,
      averageSales: 10,
      monthlySales: [10, 10],
      inStock: 1,
      recommendedQty: 0,
      supplierMatches: [
        makeMatch({
          supplierName: "Syntech",
          sku: "HV-OOS",
          stockQty: 0,
          isPrimarySupplier: true,
          matchType: "exact",
        }),
      ],
    });
    const inStockPeer = makeRow({
      itemNo: "HV-OK",
      groupId: "grp-hv",
      groupSize: 2,
      averageSales: 6,
      monthlySales: [6, 6],
      inStock: 2,
      recommendedQty: 13,
      supplierMatches: [
        makeMatch({
          supplierName: "Syntech",
          sku: "HV-OK",
          stockQty: 15,
          isPrimarySupplier: true,
          matchType: "exact",
        }),
      ],
    });

    expect(pickPrimaryMember([oosHigh, inStockPeer]).itemNo).toBe("HV-OK");
    const grouped = buildTableEntries([oosHigh, inStockPeer], true, "groups-first");
    expect(grouped).toHaveLength(1);
    expect(grouped[0].kind).toBe("group");
    if (grouped[0].kind === "group") {
      expect(grouped[0].primary.itemNo).toBe("HV-OK");
      expect(grouped[0].members[0].itemNo).toBe("HV-OK");
      expect(grouped[0].members[1].itemNo).toBe("HV-OOS");
    }

    // When all members are OOS, fall back to highest averageSales
    const oosLow = makeRow({
      itemNo: "HV-OOS-LOW",
      averageSales: 5,
      monthlySales: [5, 5],
      supplierMatches: [
        makeMatch({
          supplierName: "Syntech",
          sku: "HV-OOS-LOW",
          stockQty: -1,
          isPrimarySupplier: true,
          matchType: "exact",
        }),
      ],
    });
    expect(buildSupplierTags(oosLow.supplierMatches, oosLow.cost).isOutOfStockAtSupplier).toBe(
      true
    );
    expect(pickPrimaryMember([oosLow, oosHigh]).itemNo).toBe("HV-OOS");

    // Exact OOS match from primary supplier is not masked by a fuzzy sibling match at the same supplier
    const exactOosWithFuzzySibling = makeRow({
      itemNo: "HV-EXACT-OOS",
      cost: 50,
      supplierMatches: [
        makeMatch({
          supplierName: "Syntech",
          sku: "HV-EXACT-OOS",
          stockQty: 0,
          isPrimarySupplier: true,
          matchType: "exact",
        }),
        makeMatch({
          supplierName: "Syntech",
          sku: "HV-SIBLING",
          stockQty: 10,
          isPrimarySupplier: true,
          matchType: "fuzzy",
        }),
      ],
    });
    expect(
      buildSupplierTags(exactOosWithFuzzySibling.supplierMatches, exactOosWithFuzzySibling.cost)
        .isOutOfStockAtSupplier
    ).toBe(true);
  });
});

describe("computeRecommendedQty coverMonths scaling (#176)", () => {
  it("scales single item recommended quantities at 0.25, 0.5, 0.75, and 1.0", () => {
    // Concrete issue examples
    expect(computeRecommendedQty(1, 0, 0.25)).toBe(0);
    expect(computeRecommendedQty(3, 0, 0.75)).toBe(2);

    // General single-item progression
    expect(computeRecommendedQty(10, 1, 0.25)).toBe(2); // 2.5 - 1 = 1.5 -> 2
    expect(computeRecommendedQty(10, 1, 0.5)).toBe(4); // 5 - 1 = 4
    expect(computeRecommendedQty(10, 1, 0.75)).toBe(7); // 7.5 - 1 = 6.5 -> 7
    expect(computeRecommendedQty(10, 1, 1.0)).toBe(9); // 10 - 1 = 9
  });

  it("scales grouped totalAvg and totalStock across coverMonths values", () => {
    // Issue example: GROUP AVG 18, Stk 12 at cover=0.5 -> 0
    expect(computeRecommendedQty(18, 12, 0.5)).toBe(0);
    expect(computeRecommendedQty(18, 12, 0.25)).toBe(0);
    expect(computeRecommendedQty(18, 12, 0.75)).toBe(2); // 13.5 - 12 = 1.5 -> 2
    expect(computeRecommendedQty(18, 12, 1.0)).toBe(6); // 18 - 12 = 6
  });

  it("guards against non-finite or non-positive coverMonths and never returns negative qty", () => {
    expect(computeRecommendedQty(4, 10, 1)).toBe(0);
    expect(computeRecommendedQty(4, 0, 0)).toBe(4);
    expect(computeRecommendedQty(4, 0, -0.5)).toBe(4);
    expect(computeRecommendedQty(4, 0, Number.NaN)).toBe(4);
  });
});
