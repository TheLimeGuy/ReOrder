"""Reproducible stdlib-only evaluation harness for grouping, XML/CSV matching, and search.

Uses only Python stdlib plus packages in backend/requirements.txt (rapidfuzz, app).
Reports are written to --output-dir (never committed) so maintainers can review
before/after precision, recall, and ranking changes on real local datasets.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from rapidfuzz import fuzz  # noqa: E402

from app.description_matcher import (  # noqa: E402
    CatalogMatchContext,
    _FeatureTable,
    _shared_vocab,
    assign_similarity_groups,
    load_dictionary,
    match_catalog_to_supplier_items,
    search_unmatched_supplier_items,
)
from app.reorder import analyze_stock, load_stock_dataframe  # noqa: E402
from app.xml_feeds import XmlFeedRegistry  # noqa: E402

DEFAULT_QUERIES_PATH = Path(__file__).resolve().parent / "eval_search_queries.json"


def _load_catalog(
    stock_file: Path, config: dict[str, Any], needs_order_only: bool, cover_months: float
) -> list[dict[str, Any]]:
    df = load_stock_dataframe(stock_file.read_bytes())
    result = analyze_stock(df, needs_order_only=needs_order_only, cover_months=cover_months)
    items = result["items"]
    # Re-run grouping explicitly with our chosen config (e.g. base dictionary without local overrides).
    assign_similarity_groups(items, config)
    return items


def _eval_grouping(
    items: list[dict[str, Any]], config: dict[str, Any], threshold: int, sample_limit: int
) -> dict[str, Any]:
    ft = _FeatureTable(items, config, code_key="itemNo")
    _, generic_words = _shared_vocab(config)
    groups: dict[str, list[int]] = defaultdict(list)
    for idx, it in enumerate(items):
        gid = it.get("groupId")
        if gid:
            groups[gid].append(idx)

    size_hist = Counter(len(m) for m in groups.values())
    large_groups: list[dict[str, Any]] = []
    cross_cat_groups: list[dict[str, Any]] = []
    cross_brand_groups: list[dict[str, Any]] = []
    fuzzy_only_groups: list[dict[str, Any]] = []
    suspicious_groups: list[dict[str, Any]] = []
    all_groups_summary: list[dict[str, Any]] = []

    trap_patterns = ("6641", "6642", "6643", "6644", "office", "udimm", "1ms", "usb 3.0", "3.0")

    for gid, members in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        cats = sorted({str(items[m].get("cat") or "").strip().upper() for m in members if items[m].get("cat")})
        brands = sorted({b for m in members for b in ft.brand_sets[m]})
        attr_keys = {ft.attr_keys[m] for m in members}
        has_shared_attr = len(attr_keys) == 1 and next(iter(attr_keys)) is not None
        member_rows = [
            {
                "itemNo": items[m]["itemNo"],
                "cat": items[m].get("cat") or "",
                "desc": items[m]["description"],
                "norm": ft.search_texts[m],
                "attrKey": str(ft.attr_keys[m]) if ft.attr_keys[m] is not None else None,
            }
            for m in members
        ]
        gobj = {
            "groupId": gid,
            "size": len(members),
            "label": items[members[0]].get("groupLabel"),
            "cats": cats,
            "brands": brands,
            "hasSharedAttr": has_shared_attr,
            "members": member_rows,
        }
        all_groups_summary.append(gobj)
        if len(members) >= 4:
            large_groups.append(gobj)
        if len(cats) > 1:
            cross_cat_groups.append(gobj)
        if len(brands) > 1:
            cross_brand_groups.append(gobj)
        if not has_shared_attr:
            fuzzy_only_groups.append(gobj)
        joined_l = " ".join(r["desc"].lower() for r in member_rows)
        if any(pat in joined_l for pat in trap_patterns) and (
            ("6641" in joined_l and any(x in joined_l for x in ("6642", "6643", "6644")))
            or ("office" in joined_l and "mouse" in joined_l)
            or ("udimm" in joined_l and any(x in joined_l for x in ("desktop", "pc", "dtp")))
            or (len(cats) > 1 and ("3.0" in joined_l or "1ms" in joined_l or "office" in joined_l))
        ):
            suspicious_groups.append(gobj)

    # High-similarity ungrouped near-misses (same size/num sets, score 75..threshold-1)
    tok_idx: dict[str, list[int]] = defaultdict(list)
    for i, sig in enumerate(ft.group_sigs):
        for tok in set(sig.split()):
            if len(tok) >= 3 and tok not in generic_words:
                tok_idx[tok].append(i)

    near_misses: list[dict[str, Any]] = []
    seen_pairs: set[tuple[int, int]] = set()
    for tok, bucket in tok_idx.items():
        if len(bucket) < 2 or len(bucket) > 150:
            continue
        for bi in range(len(bucket)):
            i = bucket[bi]
            for bj in range(bi + 1, len(bucket)):
                j = bucket[bj]
                if items[i].get("groupId") and items[i].get("groupId") == items[j].get("groupId"):
                    continue
                pair = (i, j) if i < j else (j, i)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                if ft.size_sets[i] != ft.size_sets[j] or ft.num_sets[i] != ft.num_sets[j]:
                    continue
                if ft.type_sets[i] and ft.type_sets[j] and ft.type_sets[i] != ft.type_sets[j]:
                    continue
                sc = fuzz.token_sort_ratio(ft.group_sigs[i], ft.group_sigs[j])
                if 75 <= sc < threshold:
                    near_misses.append(
                        {
                            "score": round(sc),
                            "aItemNo": items[i]["itemNo"],
                            "aCat": items[i].get("cat") or "",
                            "aDesc": items[i]["description"],
                            "bItemNo": items[j]["itemNo"],
                            "bCat": items[j].get("cat") or "",
                            "bDesc": items[j]["description"],
                        }
                    )
    near_misses.sort(key=lambda r: -r["score"])

    # Type-confusion audit: items whose raw text contains trap terms paired with unexpected exclusive types
    type_names = {idx: grp[0] for idx, grp in enumerate(config.get("exclusiveTypes", [])) if grp}
    trap_hits: dict[str, list[dict[str, str]]] = defaultdict(list)
    for i, it in enumerate(items):
        raw_l = it["description"].lower()
        norm = ft.search_texts[i]
        ntoks = set(norm.split())
        tnames = sorted(type_names[t] for t in ft.type_sets[i] if t in type_names)
        if "ms " in f"{raw_l} " and "office" in raw_l and "mouse" in ntoks:
            trap_hits["ms_office_as_mouse"].append({"itemNo": it["itemNo"], "desc": it["description"], "norm": norm})
        if "1ms" in raw_l and "mouse" in ntoks:
            trap_hits["1ms_as_mouse"].append({"itemNo": it["itemNo"], "desc": it["description"], "norm": norm})
        if "udimm" in raw_l and "desktop" in ntoks:
            trap_hits["udimm_as_desktop"].append(
                {"itemNo": it["itemNo"], "desc": it["description"], "norm": norm, "types": ",".join(tnames)}
            )
        if any(x in raw_l for x in ("6641", "6642", "6643", "6644")) and "664" in ntoks:
            trap_hits["epson_664x_collapsed"].append({"itemNo": it["itemNo"], "desc": it["description"], "norm": norm})
        if "usb 3.0" in raw_l and "3" in ntoks:
            trap_hits["usb_3_0_as_3"].append({"itemNo": it["itemNo"], "desc": it["description"], "norm": norm})
        if "power supply" in raw_l and "adapter" in ntoks:
            trap_hits["power_supply_as_adapter"].append(
                {"itemNo": it["itemNo"], "desc": it["description"], "norm": norm, "types": ",".join(tnames)}
            )
        if "charger" in raw_l and "adapter" in ntoks:
            trap_hits["charger_as_adapter"].append({"itemNo": it["itemNo"], "desc": it["description"], "norm": norm})

    return {
        "metrics": {
            "totalItems": len(items),
            "totalGroups": len(groups),
            "groupedItems": sum(len(m) for m in groups.values()),
            "ungroupedItems": len(items) - sum(len(m) for m in groups.values()),
            "maxGroupSize": max(size_hist.keys(), default=0),
            "avgGroupSize": round(sum(len(m) for m in groups.values()) / len(groups), 2) if groups else 0.0,
            "largeGroupsCount": len(large_groups),
            "crossCategoryGroupsCount": len(cross_cat_groups),
            "crossBrandGroupsCount": len(cross_brand_groups),
            "fuzzyOnlyGroupsCount": len(fuzzy_only_groups),
            "suspiciousGroupsCount": len(suspicious_groups),
            "nearMissPairsCount": len(near_misses),
            "trapCounts": {k: len(v) for k, v in sorted(trap_hits.items())},
        },
        "sizeDistribution": dict(sorted(size_hist.items())),
        "suspiciousGroups": suspicious_groups[:sample_limit],
        "crossCategoryGroups": cross_cat_groups[:sample_limit],
        "largeGroups": large_groups[:sample_limit],
        "crossBrandGroups": cross_brand_groups[:sample_limit],
        "fuzzyOnlyGroups": fuzzy_only_groups[:sample_limit],
        "nearMisses": near_misses[:sample_limit],
        "trapSamples": {k: v[:10] for k, v in sorted(trap_hits.items())},
        "allGroupsCount": len(all_groups_summary),
    }


def _eval_supplier_matching(
    items: list[dict[str, Any]],
    sup_items: list[dict[str, Any]],
    feed_summaries: list[dict[str, Any]],
    config: dict[str, Any],
    threshold: int,
    sample_limit: int,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    match_catalog_to_supplier_items(items, sup_items, config, threshold=threshold)
    elapsed = time.perf_counter() - t0

    exact_items = sum(1 for it in items if any(m["matchType"] == "exact" for m in it["supplierMatches"]))
    fuzzy_items = sum(1 for it in items if any(m["matchType"] == "fuzzy" for m in it["supplierMatches"]))
    alt_items = sum(1 for it in items if any(m["matchType"] == "alternative" for m in it["supplierMatches"]))
    any_match = sum(1 for it in items if it["supplierMatches"])

    fuzzy_pairs: list[dict[str, Any]] = []
    alt_pairs: list[dict[str, Any]] = []
    for it in items:
        for m in it["supplierMatches"]:
            row = {
                "score": m["matchScore"],
                "itemNo": it["itemNo"],
                "cat": it.get("cat") or "",
                "desc": it["description"],
                "supplier": m["supplierName"],
                "sku": m["sku"],
                "supDesc": m["description"],
                "stockQty": m["stockQty"],
            }
            if m["matchType"] == "fuzzy":
                fuzzy_pairs.append(row)
            elif m["matchType"] == "alternative":
                alt_pairs.append(row)

    fuzzy_pairs.sort(key=lambda r: (r["score"], r["itemNo"]))
    alt_pairs.sort(key=lambda r: (r["score"], r["itemNo"]))

    # Cross-brand alternatives where catalog is OOS (stock <= 0)
    oos_alt_pairs = [
        {
            "score": m["matchScore"],
            "itemNo": it["itemNo"],
            "cat": it.get("cat") or "",
            "desc": it["description"],
            "inStock": it.get("inStock"),
            "supplier": m["supplierName"],
            "sku": m["sku"],
            "supDesc": m["description"],
            "supStock": m["stockQty"],
        }
        for it in items
        if (it.get("inStock") or 0) <= 0
        for m in it["supplierMatches"]
        if m["matchType"] == "alternative"
    ]
    oos_alt_pairs.sort(key=lambda r: (r["score"], r["itemNo"]))

    # Unmatched near-misses
    ft_cat = _FeatureTable(items, config, code_key="itemNo")
    ft_sup = _FeatureTable(sup_items, config, code_key="sku")
    _, generic_words = _shared_vocab(config)
    sup_tok: dict[str, list[int]] = defaultdict(list)
    for j, sig in enumerate(ft_sup.group_sigs):
        for tok in set(sig.split()):
            if len(tok) >= 3 and tok not in generic_words:
                sup_tok[tok].append(j)

    near_misses: list[dict[str, Any]] = []
    for i, it in enumerate(items):
        if it["supplierMatches"]:
            continue
        cands: dict[int, int] = defaultdict(int)
        for tok in set(ft_cat.group_sigs[i].split()):
            if len(tok) >= 3 and tok not in generic_words:
                bucket = sup_tok.get(tok, [])
                if len(bucket) <= 200:
                    for j in bucket:
                        cands[j] += 1
        best_j = -1
        best_score = 0.0
        for j, cnt in cands.items():
            if cnt < 2:
                continue
            if ft_cat.size_sets[i] != ft_sup.size_sets[j] or ft_cat.num_sets[i] != ft_sup.num_sets[j]:
                continue
            sc = fuzz.token_sort_ratio(ft_cat.group_sigs[i], ft_sup.group_sigs[j])
            if 75 <= sc < threshold and sc > best_score:
                best_score = sc
                best_j = j
        if best_j >= 0:
            near_misses.append(
                {
                    "score": round(best_score),
                    "itemNo": it["itemNo"],
                    "cat": it.get("cat") or "",
                    "desc": it["description"],
                    "supplier": sup_items[best_j]["supplierName"],
                    "sku": sup_items[best_j]["sku"],
                    "supDesc": sup_items[best_j]["description"],
                }
            )
    near_misses.sort(key=lambda r: -r["score"])

    return {
        "metrics": {
            "catalogItems": len(items),
            "supplierItems": len(sup_items),
            "feedsCount": len(feed_summaries),
            "matchingSeconds": round(elapsed, 2),
            "itemsWithAnyMatch": any_match,
            "itemsWithExactMatch": exact_items,
            "itemsWithFuzzyMatch": fuzzy_items,
            "itemsWithAltMatch": alt_items,
            "totalFuzzyPairs": len(fuzzy_pairs),
            "totalAlternativePairs": len(alt_pairs),
            "oosAlternativePairs": len(oos_alt_pairs),
            "nearMissUnmatchedCount": len(near_misses),
        },
        "feeds": [
            {"name": f["name"], "supplier": f["supplierName"], "format": f.get("format"), "itemCount": f["itemCount"]}
            for f in feed_summaries
        ],
        "lowestFuzzyMatches": fuzzy_pairs[:sample_limit],
        "lowestAlternatives": alt_pairs[:sample_limit],
        "oosAlternativesSample": oos_alt_pairs[:sample_limit],
        "nearMissUnmatched": near_misses[:sample_limit],
    }


def _score_search_hits(hits: list[dict[str, Any]], spec: dict[str, Any], top_k: int = 10) -> dict[str, Any]:
    top = hits[:top_k]
    must_any = [p.lower() for p in spec.get("mustMatchAny", [])]
    must_not = [p.lower() for p in spec.get("mustNotMatchAny", [])]
    relevant = 0
    distractors = 0
    for h in top:
        blob = f"{h.get('sku', '')} {h.get('brand') or ''} {h.get('description', '')}".lower()
        is_bad = any(p in blob for p in must_not)
        is_good = (not must_any) or any(p in blob for p in must_any)
        if is_bad:
            distractors += 1
        elif is_good:
            relevant += 1
    precision_at_k = round(relevant / len(top), 3) if top else (1.0 if spec.get("kind") == "negative" else 0.0)
    distractor_rate = round(distractors / len(top), 3) if top else 0.0
    if spec.get("kind") == "negative":
        passed = len(top) == 0
    else:
        passed = len(top) > 0 and distractors == 0 and relevant == len(top)
    return {
        "evaluated": len(top),
        "relevant": relevant,
        "distractors": distractors,
        "precisionAtK": precision_at_k,
        "distractorRate": distractor_rate,
        "passed": passed,
    }


def _eval_backend_search(
    items: list[dict[str, Any]],
    sup_items: list[dict[str, Any]],
    config: dict[str, Any],
    queries: list[dict[str, Any]],
    threshold: int,
    top_k: int = 10,
) -> dict[str, Any]:
    ctx = CatalogMatchContext(items, config)
    results: list[dict[str, Any]] = []
    t_total = 0.0
    for spec in queries:
        t0 = time.perf_counter()
        res = search_unmatched_supplier_items(spec["query"], sup_items, ctx, limit=top_k, threshold=threshold)
        dt_ms = round((time.perf_counter() - t0) * 1000, 1)
        t_total += dt_ms
        scored = _score_search_hits(res["items"], spec, top_k=top_k)
        results.append(
            {
                "category": spec["category"],
                "kind": spec.get("kind", "positive"),
                "query": spec["query"],
                "totalMatches": res["totalMatches"],
                "latencyMs": dt_ms,
                **scored,
                "topHits": [
                    {
                        "score": h["matchScore"],
                        "supplier": h["supplierName"],
                        "sku": h["sku"],
                        "desc": h["description"],
                        "stockQty": h["stockQty"],
                    }
                    for h in res["items"][:5]
                ],
            }
        )

    pos_results = [r for r in results if r["kind"] != "negative"]
    neg_results = [r for r in results if r["kind"] == "negative"]
    mean_p_at_k = round(sum(r["precisionAtK"] for r in pos_results) / len(pos_results), 3) if pos_results else 0.0
    zero_hit_pos = sum(1 for r in pos_results if r["totalMatches"] == 0)
    queries_with_distractors = sum(1 for r in pos_results if r["distractors"] > 0)
    return {
        "metrics": {
            "totalQueries": len(results),
            "positiveQueries": len(pos_results),
            "negativeQueries": len(neg_results),
            "passedQueries": sum(1 for r in results if r["passed"]),
            "meanPrecisionAtK": mean_p_at_k,
            "zeroHitPositiveQueries": zero_hit_pos,
            "queriesWithDistractors": queries_with_distractors,
            "totalLatencyMs": round(t_total, 1),
            "topK": top_k,
        },
        "results": results,
    }


def _write_grouping_md(path: Path, label: str, data: dict[str, Any]) -> None:
    m = data["metrics"]
    lines = [
        f"# Catalog Grouping Evaluation ({label})",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Total items | {m['totalItems']} |",
        f"| Groups formed | {m['totalGroups']} |",
        f"| Grouped items | {m['groupedItems']} |",
        f"| Ungrouped items | {m['ungroupedItems']} |",
        f"| Max / Avg group size | {m['maxGroupSize']} / {m['avgGroupSize']} |",
        f"| Large groups (>=4) | {m['largeGroupsCount']} |",
        f"| Cross-category groups | {m['crossCategoryGroupsCount']} |",
        f"| Cross-brand groups | {m['crossBrandGroupsCount']} |",
        f"| Fuzzy-only groups | {m['fuzzyOnlyGroupsCount']} |",
        f"| Suspicious trap groups | {m['suspiciousGroupsCount']} |",
        f"| Near-miss pairs (75..th-1) | {m['nearMissPairsCount']} |",
        "",
        "## Trap Normalization Audit",
    ]
    for k, cnt in m["trapCounts"].items():
        lines.append(f"- **{k}**: {cnt}")
        for sample in data["trapSamples"].get(k, [])[:5]:
            lines.append(f"  - `{sample['itemNo']}`: {sample['desc']} → `{sample['norm']}`")
    if not m["trapCounts"]:
        lines.append("- None detected.")

    def _emit_groups(title: str, rows: list[dict[str, Any]]) -> None:
        lines.extend(["", f"## {title} (showing {len(rows)})"])
        if not rows:
            lines.append("- None.")
            return
        for g in rows:
            cats = ",".join(g["cats"]) or "-"
            brands = ",".join(g["brands"]) or "-"
            lines.append(
                f"- **{g['groupId']}** (size={g['size']}, cats={cats}, brands={brands}, attr={g['hasSharedAttr']})"
            )
            for mem in g["members"][:8]:
                lines.append(f"  - `{mem['itemNo']}` [{mem['cat']}]: {mem['desc']}")
            if len(g["members"]) > 8:
                lines.append(f"  - ... (+{len(g['members']) - 8} more)")

    _emit_groups("Suspicious Trap Groups", data["suspiciousGroups"])
    _emit_groups("Cross-Category Groups", data["crossCategoryGroups"])
    _emit_groups("Large Groups (>=4)", data["largeGroups"])
    _emit_groups("Fuzzy-Only Groups", data["fuzzyOnlyGroups"])
    _emit_groups("Cross-Brand Groups", data["crossBrandGroups"])

    lines.extend(["", f"## High-Similarity Ungrouped Near-Misses (showing {len(data['nearMisses'])})"])
    for nm in data["nearMisses"]:
        lines.append(
            f"- [{nm['score']}] `{nm['aItemNo']}` [{nm['aCat']}]: {nm['aDesc']}  <==>  `{nm['bItemNo']}` [{nm['bCat']}]: {nm['bDesc']}"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_matching_md(path: Path, label: str, data: dict[str, Any]) -> None:
    m = data["metrics"]
    lines = [
        f"# Supplier Matching Evaluation ({label})",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Catalog items | {m['catalogItems']} |",
        f"| Supplier items | {m['supplierItems']} |",
        f"| Feeds loaded | {m['feedsCount']} |",
        f"| Match time (s) | {m['matchingSeconds']} |",
        f"| Items with any match | {m['itemsWithAnyMatch']} |",
        f"| Items with exact match | {m['itemsWithExactMatch']} |",
        f"| Items with fuzzy match | {m['itemsWithFuzzyMatch']} |",
        f"| Items with alt match | {m['itemsWithAltMatch']} |",
        f"| Total fuzzy pairs | {m['totalFuzzyPairs']} |",
        f"| Total alternative pairs | {m['totalAlternativePairs']} |",
        f"| OOS alternative pairs | {m['oosAlternativePairs']} |",
        f"| Near-miss unmatched | {m['nearMissUnmatchedCount']} |",
        "",
        "## Loaded Feeds",
    ]
    for f in data["feeds"]:
        lines.append(f"- `{f['name']}` ({f['supplier']}, {f['format']}): {f['itemCount']} items")

    lines.extend(["", f"## Lowest-Scoring Fuzzy Matches (showing {len(data['lowestFuzzyMatches'])})"])
    for r in data["lowestFuzzyMatches"]:
        lines.append(
            f"- [{r['score']}] `{r['itemNo']}` [{r['cat']}]: {r['desc']}  <==>  ({r['supplier']}) `{r['sku']}`: {r['supDesc']}"
        )

    lines.extend(["", f"## Cross-Brand OOS Alternatives Sample (showing {len(data['oosAlternativesSample'])})"])
    for r in data["oosAlternativesSample"]:
        lines.append(
            f"- [{r['score']}] `{r['itemNo']}` (stk={r['inStock']}): {r['desc']}  <==>  ({r['supplier']}, stk={r['supStock']}) `{r['sku']}`: {r['supDesc']}"
        )

    lines.extend(["", f"## Near-Miss Unmatched (showing {len(data['nearMissUnmatched'])})"])
    for r in data["nearMissUnmatched"]:
        lines.append(
            f"- [{r['score']}] `{r['itemNo']}` [{r['cat']}]: {r['desc']}  <==>  ({r['supplier']}) `{r['sku']}`: {r['supDesc']}"
        )

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_search_md(path: Path, label: str, data: dict[str, Any]) -> None:
    m = data["metrics"]
    lines = [
        f"# Backend Search Benchmark ({label})",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Queries | {m['totalQueries']} ({m['positiveQueries']} pos / {m['negativeQueries']} neg) |",
        f"| Strict pass count | {m['passedQueries']}/{m['totalQueries']} |",
        f"| Mean Precision@{m['topK']} | {m['meanPrecisionAtK']} |",
        f"| Zero-hit positive queries | {m['zeroHitPositiveQueries']} |",
        f"| Queries with distractors | {m['queriesWithDistractors']} |",
        f"| Total latency (ms) | {m['totalLatencyMs']} |",
        "",
        "## Per-Query Results",
    ]
    for r in data["results"]:
        status = "PASS" if r["passed"] else "CHECK"
        lines.append(
            f"- [{status}] ({r['category']}) `{r['query']}`: hits={r['totalMatches']}, P@{m['topK']}={r['precisionAtK']}, distractors={r['distractors']}, {r['latencyMs']}ms"
        )
        for h in r["topHits"][:3]:
            lines.append(f"  - [{h['score']}] ({h['supplier']}, stk={h['stockQty']}) `{h['sku']}`: {h['desc']}")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Evaluate catalog grouping, supplier matching, and search accuracy.")
    parser.add_argument(
        "--stock-file", type=Path, default=ROOT / "STOCKLEVELINFO.TXT", help="Path to STOCKLEVELINFO.TXT"
    )
    parser.add_argument(
        "--feeds-dir",
        type=Path,
        default=ROOT / "backend" / "data" / "feeds",
        help="Directory containing supplier XML/CSV/TSV feeds",
    )
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory to write markdown/JSON reports")
    parser.add_argument("--queries-file", type=Path, default=DEFAULT_QUERIES_PATH, help="Curated search queries JSON")
    parser.add_argument("--label", type=str, default="run", help="Label for report headers (e.g. before, after)")
    parser.add_argument("--threshold", type=int, default=89, help="Fuzzy match threshold")
    parser.add_argument("--cover-months", type=float, default=1.0, help="Reorder cover months")
    parser.add_argument("--needs-order-only", action="store_true", help="Restrict catalog to needs-order items")
    parser.add_argument(
        "--include-overrides", action="store_true", help="Load local dictionary_overrides.json if present"
    )
    parser.add_argument("--sample-limit", type=int, default=40, help="Max sample entries per report section")
    parser.add_argument("--top-k", type=int, default=10, help="Top-K cutoff for search precision metrics")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.stock_file.exists():
        raise SystemExit(f"Stock file not found: {args.stock_file}")
    if not args.feeds_dir.exists():
        raise SystemExit(f"Feeds directory not found: {args.feeds_dir}")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    if args.include_overrides:
        config = load_dictionary()
    else:
        config = load_dictionary(overrides_path=args.output_dir / ".no_overrides.json")

    items = _load_catalog(
        args.stock_file, config, needs_order_only=args.needs_order_only, cover_months=args.cover_months
    )

    registry = XmlFeedRegistry()
    feed_summaries = registry.sync_local_directory(args.feeds_dir)
    sup_items = registry.all_items()

    queries = json.loads(args.queries_file.read_text(encoding="utf-8"))

    grouping = _eval_grouping(items, config, threshold=args.threshold, sample_limit=args.sample_limit)
    matching = _eval_supplier_matching(
        items, sup_items, feed_summaries, config, threshold=args.threshold, sample_limit=args.sample_limit
    )
    backend_search = _eval_backend_search(items, sup_items, config, queries, threshold=args.threshold, top_k=args.top_k)

    _write_grouping_md(args.output_dir / "grouping_report.md", args.label, grouping)
    _write_matching_md(args.output_dir / "matching_report.md", args.label, matching)
    _write_search_md(args.output_dir / "search_report.md", args.label, backend_search)

    summary = {
        "label": args.label,
        "threshold": args.threshold,
        "grouping": grouping["metrics"],
        "matching": matching["metrics"],
        "backendSearch": backend_search["metrics"],
    }
    (args.output_dir / "eval_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    # Export minimal catalog input for frontend fuzzySearch.ts evaluation script
    fe_payload = {
        "label": args.label,
        "topK": args.top_k,
        "dictionary": config,
        "queries": queries,
        "items": [
            {
                "itemNo": it["itemNo"],
                "description": it["description"],
                "normalizedDescription": it.get("normalizedDescription") or "",
                "cat": it.get("cat") or "",
            }
            for it in items
        ],
    }
    (args.output_dir / "frontend_search_input.json").write_text(json.dumps(fe_payload) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
