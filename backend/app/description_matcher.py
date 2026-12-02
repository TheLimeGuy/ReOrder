from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz

DICTIONARY_PATH = Path(__file__).resolve().parent / "dictionary.json"

_COLOR_SUFFIX_RE = re.compile(
    r"^([a-z0-9]*(?:[a-z]\d|\d[a-z])[a-z0-9]*)-(?:bk|blk|wh|wht|c|m|y)$",
    re.IGNORECASE,
)
_SPEC_ALNUM_RE = re.compile(r"^\d+(?:\.\d+)?(?:ghz|mhz|k)$|^\d+-in-\d+$", re.IGNORECASE)
_OMITTABLE_GROUPING_WORDS = frozenset(
    {"ink", "cartridge", "toner", "cable", "mouse", "headset", "ergonomic", "w", "sling"}
)
_GENERIC_DESCRIPTOR_WORDS = frozenset(
    {"to", "for", "with", "mobile", "docking", "station", "memory", "adapter", "supply", "power"}
)


def load_dictionary(path: Path = DICTIONARY_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_dictionary(config: dict[str, Any], path: Path = DICTIONARY_PATH) -> dict[str, Any]:
    with path.open("w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    return config


def _apply_phrase_replacements(text: str, phrases: dict[str, str]) -> str:
    lowered = text.lower()
    # Replace longer phrases first to avoid partial overlap
    for src in sorted(phrases.keys(), key=len, reverse=True):
        dst = phrases[src]
        lowered = re.sub(rf"\b{re.escape(src.lower())}\b", dst.lower(), lowered)
    return lowered


def normalize_for_search(text: str, config: dict[str, Any]) -> str:
    """Normalize a description or query using phrase replacements, typos, and synonyms."""
    if not text:
        return ""
    phrases = config.get("phraseReplacements", {})
    typos = config.get("typos", {})
    synonyms = config.get("synonyms", {})

    # Fix single-word typos before phrase replacement so phrases like "usb to lightninng" match
    pre_tokens = re.findall(r"[a-z0-9\.\-\+\"]+|[^a-z0-9\.\-\+\"]+", text.lower())
    pre_fixed = "".join(typos.get(t, t) for t in pre_tokens)
    pre_fixed = re.sub(r"\bug-(\d+)\b", r"ugreen \1", pre_fixed)
    # Normalize inch variants (e.g. 27'', 27 inch, 15.6 inches, 13-inch) -> 27"
    pre_fixed = re.sub(r"(\d+(?:\.\d+)?)(?:\s+|-)?(?:''|inch(?:es)?\b)", r'\1"', pre_fixed)
    # Normalize spaced units (e.g. "2 m" -> "2m", "15 m" -> "15m", "65 w" -> "65w")
    pre_fixed = re.sub(r"\b(\d+(?:\.\d+)?)\s+(mb|gb|tb|m|cm|mm|w|v|mah)\b", r"\1\2", pre_fixed)
    # Normalize stray leading dot on storage sizes (e.g. .500gb -> 500gb) and leading zeros (05m -> 5m, preserving .05m)
    pre_fixed = re.sub(r"(?<!\d)\.(\d+(?:mb|gb|tb)\b)", r"\1", pre_fixed)
    pre_fixed = re.sub(r"(?<![\d.])\b0+(\d+(?:\.\d+)?(?:mb|gb|tb|m|cm|mm|w|v|mah|\"))", r"\1", pre_fixed)

    replaced = _apply_phrase_replacements(pre_fixed, phrases)
    # Keep alphanumeric, dots, hyphens, quotes, plus
    raw_tokens = re.findall(r"[a-z0-9\.\-\+\"]+", replaced)

    normalized: list[str] = []
    for tok in raw_tokens:
        if not re.search(r"[a-z0-9]", tok):
            continue
        tok = typos.get(tok, tok)
        m = _COLOR_SUFFIX_RE.match(tok)
        if m:
            tok = typos.get(m.group(1), m.group(1))
        # Guard "ms" -> "mouse" when preceded by a number or "mprt" (milliseconds, e.g. 1 (MPRT)ms)
        if tok == "ms" and normalized and (re.match(r"^\d", normalized[-1]) or normalized[-1] == "mprt"):
            pass
        else:
            tok = synonyms.get(tok, tok)
        normalized.append(tok)

    return " ".join(normalized)


def normalize_for_grouping(
    normalized_search_text: str, config: dict[str, Any]
) -> tuple[str, set[int], set[str], set[str], set[str], set[str], set[int]]:
    """
    Produce a grouping signature by stripping ignored color tokens while keeping
    sizes/capacities/lengths, standalone numbers (e.g. 24 vs 5 port), brands,
    alphanumeric model/spec tokens, and strict spec modifiers so different
    specs or brands never merge.
    """
    ignored = set(w.lower() for w in config.get("ignoredForGrouping", []))
    brand_vocab = set(w.lower() for w in config.get("brandTokens", []))
    size_re = re.compile(
        config.get(
            "sizePattern",
            r'^\d+(?:\.\d+)?(?:[-x]\d+(?:\.\d+)?)?(?:mb|gb|tb|m|cm|mm|w|v|mah|")$',
        ),
        re.IGNORECASE,
    )
    num_re = re.compile(r"^\d+(?:\.\d+)?$")
    alnum_re = re.compile(r"^(?=.*[a-z])(?=.*\d).+$", re.IGNORECASE)
    exclusive_types: list[list[str]] = config.get("exclusiveTypes", [])
    strict_types: list[list[str]] = config.get("strictTypes", [])

    type_map: dict[str, int] = {}
    for type_idx, keywords in enumerate(exclusive_types):
        for kw in keywords:
            type_map[kw.lower()] = type_idx

    strict_map: dict[str, int] = {}
    for strict_idx, keywords in enumerate(strict_types):
        for kw in keywords:
            strict_map[kw.lower()] = strict_idx

    tokens = normalized_search_text.split()
    kept_tokens: list[str] = []
    found_types: set[int] = set()
    found_strict: set[int] = set()
    size_tokens: set[str] = set()
    brand_tokens: set[str] = set()
    num_tokens: set[str] = set()
    alnum_tokens: set[str] = set()

    for tok in tokens:
        if tok in ignored:
            continue
        if tok in type_map:
            found_types.add(type_map[tok])
        if tok in strict_map:
            found_strict.add(strict_map[tok])
        if size_re.match(tok):
            size_tokens.add(tok.lower())
        elif num_re.match(tok):
            # Normalize leading zeros (e.g. "05" -> "5")
            num_norm = tok.lstrip("0") or "0"
            num_tokens.add(num_norm)
            tok = num_norm
        elif alnum_re.match(tok):
            alnum_tokens.add(tok.lower())
        if tok in brand_vocab:
            brand_tokens.add(tok.lower())
        kept_tokens.append(tok)

    return (
        " ".join(kept_tokens),
        found_types,
        size_tokens,
        brand_tokens,
        num_tokens,
        alnum_tokens,
        found_strict,
    )


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _types_compatible(t1: set[int], t2: set[int]) -> bool:
    if not t1 or not t2:
        return True
    # If both have exclusive type tags, they must match exactly
    return t1 == t2


class _FeatureTable:
    """Precomputed normalized descriptions and guardrail token sets for a list of items."""

    def __init__(
        self,
        items: list[dict[str, Any]],
        config: dict[str, Any],
        code_key: str = "itemNo",
    ) -> None:
        self.items = items
        self.search_texts: list[str] = []
        self.group_sigs: list[str] = []
        self.type_sets: list[set[int]] = []
        self.size_sets: list[set[str]] = []
        self.brand_sets: list[set[str]] = []
        self.num_sets: list[set[str]] = []
        self.alnum_sets: list[set[str]] = []
        self.strict_sets: list[set[int]] = []
        self.codes: list[str] = []
        self.desc_token_sets: list[set[str]] = []

        exclusive_types: list[list[str]] = config.get("exclusiveTypes", [])
        type_map: dict[str, int] = {}
        for type_idx, keywords in enumerate(exclusive_types):
            for kw in keywords:
                type_map[kw.lower()] = type_idx

        raw_cat_types = config.get("categoryTypes", {})
        category_types: dict[str, str] = {
            str(k).strip().upper(): str(v).strip().lower()
            for k, v in raw_cat_types.items()
            if str(k).strip() and str(v).strip()
        }

        for item in items:
            code = str(item.get(code_key, "") or "").strip()
            self.codes.append(code)
            raw_desc = str(item.get("description", "") or "")
            self.desc_token_sets.append(set(re.findall(r"[a-z0-9\.\-\/]+", raw_desc.lower())))
            norm_search = normalize_for_search(raw_desc, config)
            sig, tset, sset, bset, nset, aset, stset = normalize_for_grouping(
                norm_search, config
            )
            cat = str(item.get("cat", "") or "").strip().upper()
            mapped_type = category_types.get(cat)
            if mapped_type and mapped_type in type_map and not tset:
                tset.add(type_map[mapped_type])
                if mapped_type not in sig.split():
                    sig = f"{sig} {mapped_type}".strip()
            self.search_texts.append(norm_search)
            self.group_sigs.append(sig)
            self.type_sets.append(tset)
            self.size_sets.append(sset)
            self.brand_sets.append(bset)
            self.num_sets.append(nset)
            self.alnum_sets.append(aset)
            self.strict_sets.append(stset)


def _pair_match_score(
    ft_a: _FeatureTable,
    i: int,
    ft_b: _FeatureTable,
    j: int,
    threshold: int,
    brand_vocab: set[str],
    generic_type_words: set[str],
) -> float | None:
    """
    Return the similarity score (0-100) if item i in ft_a and item j in ft_b
    pass all grouping guardrails and meet the threshold (or omittable-word rule).
    Returns None if incompatible.
    """
    if ft_a.size_sets[i] != ft_b.size_sets[j]:
        return None
    if ft_a.num_sets[i] != ft_b.num_sets[j]:
        return None

    def is_model_alnum(tok: str) -> bool:
        return tok not in generic_type_words and not _SPEC_ALNUM_RE.match(tok)

    alnum_a, alnum_b = ft_a.alnum_sets[i], ft_b.alnum_sets[j]
    alnum_compat_subset = False
    if alnum_a != alnum_b:
        if alnum_a and alnum_b and (alnum_a <= alnum_b or alnum_b <= alnum_a):
            adiff = alnum_a ^ alnum_b
            ashared = {t for t in (alnum_a & alnum_b) if is_model_alnum(t)}
            if ashared and all(len(t) >= 5 for t in ashared) and all(len(t) >= 5 for t in adiff):
                alnum_compat_subset = True
            else:
                return None
        else:
            return None

    model_alnums = {t for t in (alnum_a & alnum_b) if is_model_alnum(t)}
    if ft_a.strict_sets[i] != ft_b.strict_sets[j]:
        if not (model_alnums and (not ft_a.strict_sets[i] or not ft_b.strict_sets[j])):
            return None
    if not _types_compatible(ft_a.type_sets[i], ft_b.type_sets[j]):
        return None

    ti = set(ft_a.group_sigs[i].split())
    tj = set(ft_b.group_sigs[j].split())
    if len(ti) < 2 or len(tj) < 2:
        return None

    if ft_a.brand_sets[i] != ft_b.brand_sets[j]:
        if ft_a.brand_sets[i] and ft_b.brand_sets[j]:
            return None
        shared = ti & tj
        distinctive = {
            t for t in (shared - ft_a.size_sets[i] - generic_type_words) if not _SPEC_ALNUM_RE.match(t)
        }
        ino_i = ft_a.codes[i].lower()
        ino_j = ft_b.codes[j].lower()
        same_prefix = len(ino_i) >= 5 and len(ino_j) >= 5 and ino_i[:5] == ino_j[:5]
        if not (
            model_alnums
            or ft_a.num_sets[i]
            or len(distinctive) >= 2
            or (same_prefix and len(distinctive) >= 1)
        ):
            return None

    score = fuzz.token_sort_ratio(ft_a.group_sigs[i], ft_b.group_sigs[j])
    if score >= threshold:
        return float(score)

    diff = ti ^ tj
    if alnum_compat_subset and diff <= (alnum_a ^ alnum_b):
        return float(score)
    if diff and diff <= (_OMITTABLE_GROUPING_WORDS | brand_vocab) and len(ti & tj) >= 2:
        return float(max(score, threshold))
    return None


def _shared_vocab(config: dict[str, Any]) -> tuple[set[str], set[str]]:
    brand_vocab = {w.lower() for w in config.get("brandTokens", [])}
    generic_type_words = (
        {kw.lower() for g in config.get("exclusiveTypes", []) for kw in g}
        | {kw.lower() for g in config.get("strictTypes", []) for kw in g}
        | _OMITTABLE_GROUPING_WORDS
        | _GENERIC_DESCRIPTOR_WORDS
    )
    return brand_vocab, generic_type_words


def assign_similarity_groups(
    items: list[dict[str, Any]],
    config: dict[str, Any],
    threshold: int = 89,
) -> list[dict[str, Any]]:
    """
    Normalize item descriptions and cluster likely-same items using RapidFuzz
    with capacity/color stripping, product-type guardrails, and manual rules.
    """
    n = len(items)
    if n == 0:
        return items

    ft = _FeatureTable(items, config, code_key="itemNo")
    itemno_to_idx: dict[str, int] = {}
    for idx, item in enumerate(items):
        itemno_to_idx[ft.codes[idx]] = idx
        item["normalizedDescription"] = ft.search_texts[idx]

    # Build neverGroup pair set
    never_pairs: set[tuple[str, str]] = set()
    for pair in config.get("neverGroup", []):
        if len(pair) == 2:
            a, b = str(pair[0]), str(pair[1])
            never_pairs.add((min(a, b), max(a, b)))

    def is_forbidden(i: int, j: int) -> bool:
        a, b = ft.codes[i], ft.codes[j]
        return (min(a, b), max(a, b)) in never_pairs

    brand_vocab, generic_type_words = _shared_vocab(config)

    # Inverted index blocking on tokens >= 2 chars to keep clustering fast
    token_index: dict[str, list[int]] = defaultdict(list)
    for idx, sig in enumerate(ft.group_sigs):
        for tok in set(sig.split()):
            if len(tok) >= 2:
                token_index[tok].append(idx)

    # Ignore ultra-common tokens (>25% of catalog) as sole blocking keys
    max_bucket = max(40, int(n * 0.25))
    uf = _UnionFind(n)

    checked_pairs: set[tuple[int, int]] = set()
    for tok, bucket in token_index.items():
        if len(bucket) < 2 or len(bucket) > max_bucket:
            continue
        for bi in range(len(bucket)):
            i = bucket[bi]
            for bj in range(bi + 1, len(bucket)):
                j = bucket[bj]
                pair = (i, j) if i < j else (j, i)
                if pair in checked_pairs:
                    continue
                checked_pairs.add(pair)

                if is_forbidden(i, j):
                    continue
                if (
                    _pair_match_score(
                        ft, i, ft, j, threshold, brand_vocab, generic_type_words
                    )
                    is not None
                ):
                    uf.union(i, j)

    # Always group when one item's ItemNo (>= 4 chars) appears as a token in another's description,
    # unless both have disjoint exclusiveTypes (e.g. printer vs ink bottle / maintenance box / drum).
    for i in range(n):
        ino = ft.codes[i].lower()
        if len(ino) < 4:
            continue
        for j, dtokens in enumerate(ft.desc_token_sets):
            if i == j or ino not in dtokens or is_forbidden(i, j):
                continue
            if ft.type_sets[i] and ft.type_sets[j] and not (ft.type_sets[i] & ft.type_sets[j]):
                continue
            uf.union(i, j)

    # Apply manual alwaysGroup overrides
    for group_list in config.get("alwaysGroup", []):
        indices = [itemno_to_idx[ino] for ino in group_list if ino in itemno_to_idx]
        for k in range(1, len(indices)):
            if not is_forbidden(indices[0], indices[k]):
                uf.union(indices[0], indices[k])

    # Collect clusters
    clusters: dict[int, list[int]] = defaultdict(list)
    for idx in range(n):
        clusters[uf.find(idx)].append(idx)

    for root, members in clusters.items():
        size = len(members)
        if size > 1:
            # Pick shortest non-empty grouping signature as clean group label
            labels = [ft.group_sigs[m] for m in members if ft.group_sigs[m]]
            label = min(labels, key=len) if labels else ft.search_texts[root]
            group_id = f"grp-{items[root]['itemNo']}"
            for m in members:
                items[m]["groupId"] = group_id
                items[m]["groupLabel"] = label.upper()
                items[m]["groupSize"] = size
        else:
            m = members[0]
            items[m]["groupId"] = None
            items[m]["groupLabel"] = None
            items[m]["groupSize"] = 1

    return items


def _is_primary_supplier(item_supplier: str, feed_supplier: str) -> bool:
    """Return True if our item's supplier string corresponds to the XML feed's supplier."""
    a = item_supplier.strip().lower()
    b = feed_supplier.strip().lower()
    if not a or not b:
        return False
    return b in a or a in b


_SKU_SEP_RE = re.compile(r"[-/\s]+")
_TP_PREFIX_RE = re.compile(r"^(?:TL|TP)[-\s]+(.+)$")
_UG_CAT_5D_RE = re.compile(r"^UG-[A-Z0-9]+-(\d{5})$")
_UG_SUP_5D_RE = re.compile(r"^[A-Z0-9]+-(\d{5})$")


def _is_alnum_sku(code: str) -> bool:
    return len(code) >= 5 and any(c.isalpha() for c in code) and any(c.isdigit() for c in code)


def _normalized_sku_variants(code: str, is_catalog: bool = False) -> list[str]:
    """Return safe normalized SKU variants (stripped separators, TP-Link prefix, Apple ZA prefix)."""
    variants: list[str] = []
    compact = _SKU_SEP_RE.sub("", code)
    if _is_alnum_sku(compact):
        variants.append(compact)
    m_tp = _TP_PREFIX_RE.match(code)
    if m_tp:
        tp_compact = _SKU_SEP_RE.sub("", m_tp.group(1))
        if _is_alnum_sku(tp_compact) and tp_compact not in variants:
            variants.append(tp_compact)
    if is_catalog and code.startswith("ZA") and len(compact) >= 8:
        za_stripped = compact[2:]
        if _is_alnum_sku(za_stripped) and za_stripped not in variants:
            variants.append(za_stripped)
    return variants


_SIZE_UNIT_RE = re.compile(r"([a-z\"]+)$", re.IGNORECASE)
_CONNECTOR_TOKENS = frozenset(
    {
        "hdmi",
        "displayport",
        "vga",
        "dvi",
        "dvi-d",
        "usb-c",
        "usb-a",
        "usb-b",
        "usb",
        "usb2",
        "usb3",
        "lightning",
        "rj45",
        "ethernet",
        "rca",
        "3.5mm",
        "aux",
        "sata",
        "nvme",
        "m.2",
        "ps2",
    }
)
_LAPTOP_ADAPTER_BRANDS = frozenset({"hp", "dell", "lenovo", "asus", "acer", "toshiba", "apple"})


def _norm_conn(tok: str) -> str:
    if tok in {"usb-a", "usb2", "usb3"}:
        return "usb"
    if tok == "dvi-d":
        return "dvi"
    return tok


def _connector_set(tokens: list[str]) -> set[str]:
    conns = {_norm_conn(t) for t in tokens if t in _CONNECTOR_TOKENS}
    # "USB Type-C" / "USB-C" both mean usb-c; drop generic "usb" when usb-c or usb-b is present
    if "usb-c" in conns or "usb-b" in conns:
        conns.discard("usb")
    return conns


def _extract_directions(tokens: list[str]) -> set[tuple[str, str]]:
    """Extract ordered (<src_connector>, <dst_connector>) pairs around 'to'."""
    dirs: set[tuple[str, str]] = set()
    for idx, tok in enumerate(tokens):
        if tok != "to":
            continue
        src = None
        for back in range(idx - 1, max(-1, idx - 4), -1):
            if tokens[back] in _CONNECTOR_TOKENS:
                src = _norm_conn(tokens[back])
                break
        dst = None
        for fwd in range(idx + 1, min(len(tokens), idx + 4)):
            if tokens[fwd] in _CONNECTOR_TOKENS:
                dst = _norm_conn(tokens[fwd])
                break
        if src and dst and src != dst:
            dirs.add((src, dst))
    return dirs


def _size_unit(tok: str) -> str:
    m = _SIZE_UNIT_RE.search(tok.lower())
    return m.group(1) if m else ""


_ALT_BOILERPLATE_RE = re.compile(
    r"^(?:\d+y[r]?|\d+r|warranty|psu|mprt|gtg|nits|internal|external)$",
    re.IGNORECASE,
)


def _alternative_match_score(
    ft_cat: _FeatureTable,
    i: int,
    ft_sup: _FeatureTable,
    j: int,
    brand_vocab: set[str],
    threshold: int = 72,
) -> float | None:
    """
    Score a cross-brand supplier alternative (e.g. Winx/FSP/Lenovo 65W USB-C adapter
    for Port 65W USB-C adapter, or AOC 27" FHD monitor for Dell 27" FHD monitor)
    while blocking mismatched product types, conflicting wattages/capacities,
    mismatched connector sets, and reversed conversion directions.
    """
    if not _types_compatible(ft_cat.type_sets[i], ft_sup.type_sets[j]):
        return None
    if ft_sup.type_sets[j] and not ft_cat.type_sets[i]:
        # Don't suggest a typed item (e.g. monitor/printer) for an untyped item
        return None
    if ft_cat.strict_sets[i] != ft_sup.strict_sets[j]:
        return None
    if not (ft_cat.num_sets[i] <= ft_sup.num_sets[j]):
        return None

    # All catalog sizes (e.g. 65w, 27", 1tb) must appear in supplier sizes, without conflicting same-unit sizes
    if not (ft_cat.size_sets[i] <= ft_sup.size_sets[j]):
        return None
    cat_units = {_size_unit(s) for s in ft_cat.size_sets[i]}
    extra_sizes = ft_sup.size_sets[j] - ft_cat.size_sets[i]
    if any(_size_unit(s) in cat_units for s in extra_sizes):
        return None

    cat_code = ft_cat.codes[i].lower()
    sup_code = ft_sup.codes[j].lower()
    cat_nb = [
        t
        for t in ft_cat.group_sigs[i].split()
        if t not in brand_vocab and t != cat_code and not _ALT_BOILERPLATE_RE.match(t)
    ]
    sup_nb = [
        t
        for t in ft_sup.group_sigs[j].split()
        if t not in brand_vocab and t != sup_code and not _ALT_BOILERPLATE_RE.match(t)
    ]
    if len(cat_nb) < 2 or len(sup_nb) < 2:
        return None

    # Connector / interface sets must match when catalog specifies connectors or item is a cable/adapter
    cat_conns = _connector_set(cat_nb)
    sup_conns = _connector_set(sup_nb)
    is_cable_or_adapter = bool({"cable", "adapter"} & (set(cat_nb) | set(sup_nb)))
    if (cat_conns or (is_cable_or_adapter and sup_conns)) and cat_conns != sup_conns:
        return None

    # Directional conversions must match (e.g. HDMI to VGA != VGA to HDMI)
    cat_dirs = _extract_directions(cat_nb)
    sup_dirs = _extract_directions(sup_nb)
    if cat_dirs and sup_dirs and cat_dirs != sup_dirs:
        return None

    # Laptop-brand-specific barrel power adapters (e.g. HP/Dell/Acer 65W adapter) must match the same laptop brand
    # and must not match USB-C / GaN wall chargers (in either direction)
    cat_all = set(ft_cat.group_sigs[i].split())
    sup_all = set(ft_sup.group_sigs[j].split())
    cat_laptop_brands = cat_all & _LAPTOP_ADAPTER_BRANDS
    sup_laptop_brands = sup_all & _LAPTOP_ADAPTER_BRANDS
    if "adapter" in cat_all and "universal" not in cat_all and "usb-c" not in cat_all and cat_laptop_brands:
        if sup_laptop_brands != cat_laptop_brands or "usb-c" in sup_all or "gan" in sup_all:
            return None
    if "adapter" in sup_all and "universal" not in sup_all and "usb-c" not in sup_all and sup_laptop_brands:
        if cat_laptop_brands != sup_laptop_brands or "usb-c" in cat_all or "gan" in cat_all:
            return None

    # Internal drives (HDD/SSD) without USB must not match external USB drives
    if ("hdd" in cat_all or "ssd" in cat_all) and not ({"usb", "usb2", "usb3", "usb3.1", "usb-c"} & cat_all):
        if any(t == "usb" or t.startswith("usb") for t in sup_all):
            return None

    # Conflicting display resolutions (e.g. FHD != QHD != 4K) must not match
    _RES_TOKENS = {"fhd", "qhd", "4k", "uhd"}
    cat_res = set(cat_nb) & _RES_TOKENS
    sup_res = set(sup_nb) & _RES_TOKENS
    if cat_res and sup_res and cat_res != sup_res:
        return None

    shared_nb = set(cat_nb) & set(sup_nb)
    if len(shared_nb) < 2:
        return None

    set_score = float(fuzz.token_set_ratio(" ".join(cat_nb), " ".join(sup_nb)))
    coverage = 100.0 * len(shared_nb) / len(set(cat_nb))
    score = max(set_score, coverage)
    if score < threshold:
        return None
    return score


def match_catalog_to_supplier_items(
    catalog_items: list[dict[str, Any]],
    supplier_items: list[dict[str, Any]],
    config: dict[str, Any],
    threshold: int = 89,
    max_matches_per_item: int = 25,
) -> list[dict[str, Any]]:
    """
    Match our catalog items against loaded supplier XML products using:
      1) Exact SKU / vendorCode matches
      2) Fuzzy description matches using the same guardrails as assign_similarity_groups
      3) ItemNo-in-description / SKU-in-description matches
    Attaches `supplierMatches` to each catalog item.
    """
    if not catalog_items:
        return catalog_items
    if not supplier_items:
        for item in catalog_items:
            item["supplierMatches"] = []
        return catalog_items

    brand_vocab, generic_type_words = _shared_vocab(config)
    ft_cat = _FeatureTable(catalog_items, config, code_key="itemNo")
    ft_sup = _FeatureTable(supplier_items, config, code_key="sku")

    # Build exact and normalized SKU / vendorCode lookups on supplier items
    sku_index: dict[str, list[int]] = defaultdict(list)
    norm_sku_index: dict[str, list[int]] = defaultdict(list)
    ugreen_5d_index: dict[str, list[int]] = defaultdict(list)
    sup_token_index: dict[str, list[int]] = defaultdict(list)
    for j, s_item in enumerate(supplier_items):
        sku = str(s_item.get("sku", "") or "").strip().upper()
        vcode = str(s_item.get("vendorCode", "") or "").strip().upper()
        s_desc_lower = str(s_item.get("description", "") or "").lower()
        s_sup_lower = str(s_item.get("supplierName", "") or "").lower()
        is_ugreen_sup = "ugreen" in s_desc_lower or "syntech" in s_sup_lower

        for raw_code in (sku, vcode) if vcode != sku else (sku,):
            if len(raw_code) >= 3:
                sku_index[raw_code].append(j)
            for var in _normalized_sku_variants(raw_code, is_catalog=False):
                norm_sku_index[var].append(j)
            if is_ugreen_sup:
                m_ug = _UG_SUP_5D_RE.match(raw_code)
                if m_ug:
                    ugreen_5d_index[m_ug.group(1)].append(j)

        for tok in set(ft_sup.group_sigs[j].split()):
            if len(tok) >= 2:
                sup_token_index[tok].append(j)

    max_bucket = max(80, int(len(supplier_items) * 0.20))

    # Build neverGroup pairs so manual splits can also suppress false cross-catalog links
    never_pairs: set[tuple[str, str]] = set()
    for pair in config.get("neverGroup", []):
        if len(pair) == 2:
            a, b = str(pair[0]), str(pair[1])
            never_pairs.add((min(a, b), max(a, b)))

    # Build alwaysGroup lookup so manual SKU mappings link catalog <-> supplier items
    always_peers: dict[str, set[str]] = defaultdict(set)
    for group_list in config.get("alwaysGroup", []):
        norm_codes = [str(c).strip().upper() for c in group_list if str(c).strip()]
        for code in norm_codes:
            for peer in norm_codes:
                if peer != code:
                    always_peers[code].add(peer)

    for i, c_item in enumerate(catalog_items):
        c_code = ft_cat.codes[i].strip().upper()
        c_cost = float(c_item.get("cost") or 0.0)
        c_supplier = str(c_item.get("supplier", "") or "")
        matched_map: dict[int, tuple[str, int]] = {}  # sup_idx -> (matchType, score)

        # 1) Exact SKU / vendorCode match + normalized SKU, UGREEN 5-digit ID, and alwaysGroup match
        if len(c_code) >= 3 and c_code in sku_index:
            for j in sku_index[c_code]:
                matched_map[j] = ("exact", 100)
        for var in _normalized_sku_variants(c_code, is_catalog=True):
            for j in norm_sku_index.get(var, []):
                matched_map.setdefault(j, ("exact", 100))
        m_ug_cat = _UG_CAT_5D_RE.match(c_code)
        if m_ug_cat:
            for j in ugreen_5d_index.get(m_ug_cat.group(1), []):
                matched_map.setdefault(j, ("exact", 100))
        for peer_code in always_peers.get(c_code, ()):
            for j in sku_index.get(peer_code, []):
                s_code = ft_sup.codes[j]
                if (min(ft_cat.codes[i], s_code), max(ft_cat.codes[i], s_code)) not in never_pairs:
                    matched_map.setdefault(j, ("exact", 100))

        # 2) Fuzzy description match via supplier inverted index
        cand_indices: set[int] = set()
        for tok in set(ft_cat.group_sigs[i].split()):
            if len(tok) < 2:
                continue
            bucket = sup_token_index.get(tok)
            if bucket and len(bucket) <= max_bucket:
                cand_indices.update(bucket)

        for j in cand_indices:
            if j in matched_map:
                continue
            s_code = ft_sup.codes[j]
            if (min(ft_cat.codes[i], s_code), max(ft_cat.codes[i], s_code)) in never_pairs:
                continue
            score = _pair_match_score(
                ft_cat, i, ft_sup, j, threshold, brand_vocab, generic_type_words
            )
            if score is not None:
                matched_map[j] = ("fuzzy", round(score))

        # 3) ItemNo-in-supplier-description (for >= 4-char model/SKU codes containing a digit)
        c_code_lower = ft_cat.codes[i].lower()
        if len(c_code_lower) >= 4 and any(ch.isdigit() for ch in c_code_lower):
            for j in sku_index.get(c_code, []):
                matched_map.setdefault(j, ("exact", 100))
            for j in cand_indices:
                if j in matched_map:
                    continue
                if c_code_lower in ft_sup.desc_token_sets[j]:
                    if (
                        ft_cat.type_sets[i]
                        and ft_sup.type_sets[j]
                        and not (ft_cat.type_sets[i] & ft_sup.type_sets[j])
                    ):
                        continue
                    matched_map[j] = ("fuzzy", 95)

        # 4) Cross-brand in-stock alternatives (same product type & specs, different brand)
        alt_candidates: list[tuple[int, float]] = []
        for j in cand_indices:
            if j in matched_map:
                continue
            s_qty = supplier_items[j].get("stockQty")
            if s_qty is None or s_qty <= 0:
                continue
            s_code = ft_sup.codes[j]
            if (min(ft_cat.codes[i], s_code), max(ft_cat.codes[i], s_code)) in never_pairs:
                continue
            alt_score = _alternative_match_score(ft_cat, i, ft_sup, j, brand_vocab)
            if alt_score is not None:
                alt_candidates.append((j, alt_score))

        # Keep up to 10 best-priced in-stock alternatives per item
        alt_candidates.sort(
            key=lambda pair: (
                supplier_items[pair[0]].get("price")
                if supplier_items[pair[0]].get("price") is not None
                else float("inf"),
                -pair[1],
            )
        )
        for j, alt_score in alt_candidates[:10]:
            matched_map[j] = ("alternative", round(alt_score))

        matches: list[dict[str, Any]] = []
        for j, (mtype, mscore) in matched_map.items():
            s = supplier_items[j]
            s_price = s.get("price")
            s_qty = s.get("stockQty")
            if s_price is None or c_cost <= 0:
                price_rel = "unknown"
            elif s_price < c_cost - 0.01:
                price_rel = "cheaper"
            elif s_price > c_cost + 0.01:
                price_rel = "higher"
            else:
                price_rel = "equal"

            matches.append(
                {
                    "supplierName": s["supplierName"],
                    "sku": s["sku"],
                    "description": s["description"],
                    "price": s_price,
                    "stockQty": s_qty,
                    "stockBreakdown": s.get("stockBreakdown"),
                    "eta": s.get("eta"),
                    "url": s.get("url"),
                    "matchType": mtype,
                    "matchScore": mscore,
                    "priceRelation": price_rel,
                    "isPrimarySupplier": _is_primary_supplier(
                        c_supplier, s["supplierName"]
                    ),
                }
            )

        # Sort: exact first, then fuzzy, then alternative; in-stock (>0), primary supplier, lowest price
        matches.sort(
            key=lambda m: (
                0 if m["matchType"] == "exact" else (1 if m["matchType"] == "fuzzy" else 2),
                0 if (m["stockQty"] is not None and m["stockQty"] > 0) else 1,
                0 if m["isPrimarySupplier"] else 1,
                m["price"] if m["price"] is not None else float("inf"),
                -m["matchScore"],
            )
        )
        c_item["supplierMatches"] = matches[:max_matches_per_item]

    return catalog_items
