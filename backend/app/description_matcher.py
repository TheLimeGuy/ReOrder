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

    search_texts: list[str] = []
    group_sigs: list[str] = []
    type_sets: list[set[int]] = []
    size_sets: list[set[str]] = []
    brand_sets: list[set[str]] = []
    num_sets: list[set[str]] = []
    alnum_sets: list[set[str]] = []
    strict_sets: list[set[int]] = []
    itemno_to_idx: dict[str, int] = {}

    for idx, item in enumerate(items):
        item_no = str(item.get("itemNo", ""))
        itemno_to_idx[item_no] = idx
        norm_search = normalize_for_search(str(item.get("description", "")), config)
        sig, tset, sset, bset, nset, aset, stset = normalize_for_grouping(
            norm_search, config
        )
        search_texts.append(norm_search)
        group_sigs.append(sig)
        type_sets.append(tset)
        size_sets.append(sset)
        brand_sets.append(bset)
        num_sets.append(nset)
        alnum_sets.append(aset)
        strict_sets.append(stset)
        item["normalizedDescription"] = norm_search

    # Build neverGroup pair set
    never_pairs: set[tuple[str, str]] = set()
    for pair in config.get("neverGroup", []):
        if len(pair) == 2:
            a, b = str(pair[0]), str(pair[1])
            never_pairs.add((min(a, b), max(a, b)))

    def is_forbidden(i: int, j: int) -> bool:
        a, b = str(items[i].get("itemNo", "")), str(items[j].get("itemNo", ""))
        return (min(a, b), max(a, b)) in never_pairs

    brand_vocab = {w.lower() for w in config.get("brandTokens", [])}
    generic_type_words = (
        {kw.lower() for g in config.get("exclusiveTypes", []) for kw in g}
        | {kw.lower() for g in config.get("strictTypes", []) for kw in g}
        | _OMITTABLE_GROUPING_WORDS
        | _GENERIC_DESCRIPTOR_WORDS
    )

    def is_model_alnum(tok: str) -> bool:
        return tok not in generic_type_words and not _SPEC_ALNUM_RE.match(tok)

    # Inverted index blocking on tokens >= 2 chars to keep clustering fast
    token_index: dict[str, list[int]] = defaultdict(list)
    for idx, sig in enumerate(group_sigs):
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
                if size_sets[i] != size_sets[j]:
                    continue
                if num_sets[i] != num_sets[j]:
                    continue

                alnum_compat_subset = False
                if alnum_sets[i] != alnum_sets[j]:
                    if (
                        alnum_sets[i]
                        and alnum_sets[j]
                        and (alnum_sets[i] <= alnum_sets[j] or alnum_sets[j] <= alnum_sets[i])
                    ):
                        adiff = alnum_sets[i] ^ alnum_sets[j]
                        ashared = {t for t in (alnum_sets[i] & alnum_sets[j]) if is_model_alnum(t)}
                        if ashared and all(len(t) >= 5 for t in ashared) and all(len(t) >= 5 for t in adiff):
                            alnum_compat_subset = True
                        else:
                            continue
                    else:
                        continue

                model_alnums = {t for t in (alnum_sets[i] & alnum_sets[j]) if is_model_alnum(t)}
                if strict_sets[i] != strict_sets[j]:
                    if not (model_alnums and (not strict_sets[i] or not strict_sets[j])):
                        continue
                if not _types_compatible(type_sets[i], type_sets[j]):
                    continue

                ti = set(group_sigs[i].split())
                tj = set(group_sigs[j].split())
                if len(ti) < 2 or len(tj) < 2:
                    continue

                if brand_sets[i] != brand_sets[j]:
                    if brand_sets[i] and brand_sets[j]:
                        continue
                    shared = ti & tj
                    distinctive = {
                        t for t in (shared - size_sets[i] - generic_type_words) if not _SPEC_ALNUM_RE.match(t)
                    }
                    ino_i = str(items[i].get("itemNo", "")).strip().lower()
                    ino_j = str(items[j].get("itemNo", "")).strip().lower()
                    same_prefix = len(ino_i) >= 5 and len(ino_j) >= 5 and ino_i[:5] == ino_j[:5]
                    if not (
                        model_alnums
                        or num_sets[i]
                        or len(distinctive) >= 2
                        or (same_prefix and len(distinctive) >= 1)
                    ):
                        continue

                score = fuzz.token_sort_ratio(group_sigs[i], group_sigs[j])
                if score >= threshold:
                    uf.union(i, j)
                else:
                    diff = ti ^ tj
                    if alnum_compat_subset and diff <= (alnum_sets[i] ^ alnum_sets[j]):
                        uf.union(i, j)
                    elif diff and diff <= (_OMITTABLE_GROUPING_WORDS | brand_vocab) and len(ti & tj) >= 2:
                        uf.union(i, j)

    # Always group when one item's ItemNo (>= 4 chars) appears as a token in another's description,
    # unless both have disjoint exclusiveTypes (e.g. printer vs ink bottle / maintenance box / drum).
    raw_descs_lower = [str(it.get("description", "")).lower() for it in items]
    desc_token_sets = [set(re.findall(r"[a-z0-9\.\-\/]+", d)) for d in raw_descs_lower]
    for i, item in enumerate(items):
        ino = str(item.get("itemNo", "")).strip().lower()
        if len(ino) < 4:
            continue
        for j, dtokens in enumerate(desc_token_sets):
            if i == j or ino not in dtokens or is_forbidden(i, j):
                continue
            if type_sets[i] and type_sets[j] and not (type_sets[i] & type_sets[j]):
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
            labels = [group_sigs[m] for m in members if group_sigs[m]]
            label = min(labels, key=len) if labels else search_texts[root]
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
