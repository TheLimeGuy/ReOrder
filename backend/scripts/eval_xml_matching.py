"""Evaluate cross-catalog XML matching accuracy (recall & false positives)."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from rapidfuzz import fuzz  # noqa: E402

from app.description_matcher import (  # noqa: E402
    _FeatureTable,
    _shared_vocab,
    load_dictionary,
    match_catalog_to_supplier_items,
)
from app.reorder import analyze_stock, load_stock_dataframe  # noqa: E402
from app.xml_feeds import xml_registry  # noqa: E402


def main() -> None:
    t0 = time.time()
    df = load_stock_dataframe((ROOT / "STOCKLEVELINFO.TXT").read_bytes())
    result = analyze_stock(df, needs_order_only=True, cover_months=1.0)
    items = result["items"]
    config = load_dictionary()
    xml_registry.sync_local_directory(ROOT)
    sup_items = xml_registry.all_items()

    t1 = time.time()
    match_catalog_to_supplier_items(items, sup_items, config)
    match_time = time.time() - t1

    exact_items = sum(1 for it in items if any(m["matchType"] == "exact" for m in it["supplierMatches"]))
    fuzzy_items = sum(1 for it in items if any(m["matchType"] == "fuzzy" for m in it["supplierMatches"]))
    any_match = sum(1 for it in items if it["supplierMatches"])

    fuzzy_pairs: list[tuple[int, str, str, str, str, str]] = []
    for it in items:
        for m in it["supplierMatches"]:
            if m["matchType"] == "fuzzy":
                fuzzy_pairs.append(
                    (
                        m["matchScore"],
                        it["itemNo"],
                        it["description"],
                        m["supplierName"],
                        m["sku"],
                        m["description"],
                    )
                )

    # Check near-misses: items with NO match where normalized search tokens have high overlap
    # with a supplier item of matching size/num sets
    ft_cat = _FeatureTable(items, config, code_key="itemNo")
    ft_sup = _FeatureTable(sup_items, config, code_key="sku")
    _, generic_words = _shared_vocab(config)

    # Build quick token index for supplier items
    from collections import defaultdict

    sup_tok = defaultdict(list)
    for j, sig in enumerate(ft_sup.group_sigs):
        for tok in set(sig.split()):
            if len(tok) >= 3 and tok not in generic_words:
                sup_tok[tok].append(j)

    near_misses: list[tuple[int, str, str, str, str, str]] = []
    for i, it in enumerate(items):
        if it["supplierMatches"]:
            continue
        cands: dict[int, int] = defaultdict(int)
        for tok in set(ft_cat.group_sigs[i].split()):
            if len(tok) >= 3 and tok not in generic_words:
                for j in sup_tok.get(tok, []):
                    if len(sup_tok[tok]) <= 200:
                        cands[j] += 1
        best_j = -1
        best_score = 0
        for j, cnt in cands.items():
            if cnt < 2:
                continue
            if ft_cat.size_sets[i] != ft_sup.size_sets[j] or ft_cat.num_sets[i] != ft_sup.num_sets[j]:
                continue
            sc = fuzz.token_sort_ratio(ft_cat.group_sigs[i], ft_sup.group_sigs[j])
            if 78 <= sc < 89 and sc > best_score:
                best_score = sc
                best_j = j
        if best_j >= 0:
            near_misses.append(
                (
                    best_score,
                    it["itemNo"],
                    it["description"],
                    sup_items[best_j]["supplierName"],
                    sup_items[best_j]["sku"],
                    sup_items[best_j]["description"],
                )
            )

    fuzzy_pairs.sort(key=lambda x: x[0])
    near_misses.sort(key=lambda x: -x[0])

    print(f"Catalog items (needs_order): {len(items)}")
    print(f"Supplier XML items: {len(sup_items)}")
    print(f"Matching time: {match_time:.2f}s (total {time.time() - t0:.2f}s)")
    print(f"Items with any match: {any_match} (exact: {exact_items}, fuzzy: {fuzzy_items})")
    print(f"Total fuzzy pairs: {len(fuzzy_pairs)}")
    print(f"Near-miss unmatched candidates (score 78-88, same size/num): {len(near_misses)}")
    print("\n--- LOWEST-SCORING FUZZY MATCHES (sample up to 40) ---")
    for row in fuzzy_pairs[:40]:
        print(f"[{row[0]}] {row[1]}: {row[2]!r}  <==>  ({row[3]}) {row[4]}: {row[5]!r}")
    print("\n--- TOP NEAR-MISS UNMATCHED (sample up to 40) ---")
    for row in near_misses[:40]:
        print(f"[{row[0]}] {row[1]}: {row[2]!r}  <==>  ({row[3]}) {row[4]}: {row[5]!r}")


if __name__ == "__main__":
    main()
