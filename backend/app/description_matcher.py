from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

from rapidfuzz import fuzz
from rapidfuzz.distance import Levenshtein

from app.attribute_extractor import extract_attribute_key
from app.paths import get_dictionary_overrides_path, get_dictionary_path

logger = logging.getLogger(__name__)

DICTIONARY_PATH = get_dictionary_path()
DICTIONARY_OVERRIDES_PATH = get_dictionary_overrides_path()
LOCKED_SIZE_PATTERN = r'^\.?\d+(?:\.\d+)?(?:[-x]\d+(?:\.\d+)?)?(?:mb|gb|tb|m|cm|mm|w|v|mah|")$'
_SIZE_RE = re.compile(LOCKED_SIZE_PATTERN, re.IGNORECASE)
dictionary_lock = threading.RLock()

_COLOR_SUFFIX_RE = re.compile(
    r"^([a-z0-9]*(?:[a-z]\d|\d[a-z])[a-z0-9]*)-(?:bk|blk|wh|wht|c|m|y)$",
    re.IGNORECASE,
)
_CPU_TIER_RE = re.compile(
    r"(?<![a-z0-9-])"
    r"(?:(?:core[\s-]+)?ultra[\s-]+|core[\s-]+(?:i)?|ryzen(?:\s+ai)?[\s-]+|ci|[ir])"
    r"([3579])"
    r"(?:(-)(?=[a-z0-9])|-(?=$|[^a-z0-9])|(?=$|[^a-z0-9.]))",
    re.IGNORECASE,
)
_SPEC_ALNUM_RE = re.compile(r"^\d+(?:\.\d+)?(?:ghz|mhz|k)$|^\d+-in-\d+$", re.IGNORECASE)
_MS_NON_MOUSE_PREV = frozenset({"mprt", "gtg", "stereo", "mono", "uc"})
_MS_NON_MOUSE_NEXT = frozenset(
    {
        "office",
        "365",
        "microsoft",
        "win",
        "windows",
        "win11pro",
        "win11home",
        "win10pro",
        "w11p",
        "w11h",
        "w10p",
        "11pro",
        "11home",
        "11p",
        "11h",
        "teams",
        "project",
        "visio",
        "dos",
        "sql",
        "server",
        "azure",
        "word",
        "excel",
        "outlook",
    }
)
_PSU_CONTEXT_TOKENS = frozenset(
    {"psu", "atx", "modular", "semi", "semi-mod", "full-mod", "80+", "80plus", "bronze", "platinum", "supply"}
)
_GENERIC_STANDARD_CODES = frozenset(
    {
        "rj45",
        "rj11",
        "cat5",
        "cat5e",
        "cat6",
        "cat6a",
        "cat7",
        "cat8",
        "usb2",
        "usb3",
        "usb-c",
        "usb-a",
        "sata",
        "sata2",
        "sata3",
        "nvme",
        "ddr3",
        "ddr4",
        "ddr5",
        "hdmi",
        "rs232",
        "rs485",
        "1080p",
        "1440p",
        "2160p",
        "ax1500",
        "ax1800",
        "ax3000",
        "ac1200",
        "ac1300",
        "poe+",
    }
)
_PHRASE_REGEX_CACHE: dict[tuple[tuple[str, str], ...], tuple[re.Pattern[str], dict[str, str]]] = {}
_PHRASE_REGEX_CACHE_MAX = 16
_USB3_RE = re.compile(r"\busb\s+3(?:\.0)?(?!\s*(?:in|port|pack|way|\d))", re.IGNORECASE)
_NET_GIGABIT_RE = re.compile(r"(?<![a-z0-9/])10/100/1000(?:\s*mbps)?(?![a-z0-9/])", re.IGNORECASE)
_NET_FAST_RE = re.compile(r"(?<![a-z0-9/])10/100(?:\s*mbps)?(?![a-z0-9/])", re.IGNORECASE)
_NOTEBOOK_SERIES_RE = re.compile(
    r"\b(?:thinkpad|latitude|elitebook|probook|ideapad|vivobook|expertbook|zenbook|macbook)\b",
    re.IGNORECASE,
)
_DESKTOP_SERIES_RE = re.compile(
    r"\b(?:optiplex|thinkcentre|thincentre|expertcenter|expercenter|prodesk|elitedesk)\b",
    re.IGNORECASE,
)
_OMITTABLE_GROUPING_WORDS = frozenset(
    {"ink", "cartridge", "toner", "cable", "mouse", "headset", "ergonomic", "w", "sling", "memory", "ram", "poly"}
)
_GENERIC_DESCRIPTOR_WORDS = frozenset(
    {"to", "for", "with", "mobile", "docking", "station", "memory", "adapter", "supply", "power"}
)


def _read_overrides_file(overrides_path: Path) -> dict[str, Any]:
    if not overrides_path.exists():
        return {}
    try:
        raw = overrides_path.read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Ignoring corrupt dictionary overrides at %s: %s", overrides_path, exc)
        return {}
    if not isinstance(data, dict):
        logger.warning(
            "Ignoring non-object dictionary overrides at %s (got %s)",
            overrides_path,
            type(data).__name__,
        )
        return {}
    return data


def load_dictionary(
    path: Path | None = None,
    overrides_path: Path | None = None,
) -> dict[str, Any]:
    base_file = path or DICTIONARY_PATH
    overrides_file = overrides_path or DICTIONARY_OVERRIDES_PATH
    with dictionary_lock:
        with base_file.open("r", encoding="utf-8") as f:
            base = json.load(f)
        overrides = _read_overrides_file(overrides_file)
        overrides.pop("sizePattern", None)
        merged = {**base, **overrides}
        merged["sizePattern"] = LOCKED_SIZE_PATTERN
        merged.setdefault("neverGroup", [])
        merged.setdefault("alwaysGroup", [])
        return merged


def save_dictionary(
    config: dict[str, Any],
    path: Path | None = None,
    base_path: Path | None = None,
) -> dict[str, Any]:
    target_path = path or DICTIONARY_OVERRIDES_PATH
    base_file = base_path or DICTIONARY_PATH
    to_save = dict(config)
    to_save.pop("sizePattern", None)
    with dictionary_lock:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(
            dir=target_path.parent,
            prefix=f".{target_path.name}.",
            suffix=".tmp",
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                json.dump(to_save, tmp_file, indent=2)
                tmp_file.write("\n")
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_name, target_path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return load_dictionary(path=base_file, overrides_path=target_path)


def _apply_phrase_replacements(text: str, phrases: dict[str, str]) -> str:
    lowered = text.lower()
    if not phrases:
        return lowered
    key = tuple(sorted((str(k).lower(), str(v).lower()) for k, v in phrases.items() if k))
    if not key:
        return lowered
    cached = _PHRASE_REGEX_CACHE.get(key)
    if cached is None:
        ordered_keys = sorted((k for k, _ in key), key=len, reverse=True)
        lookup = dict(key)
        pattern = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(k) for k in ordered_keys) + r")(?![a-z0-9])")
        if len(_PHRASE_REGEX_CACHE) >= _PHRASE_REGEX_CACHE_MAX:
            _PHRASE_REGEX_CACHE.clear()
        cached = (pattern, lookup)
        _PHRASE_REGEX_CACHE[key] = cached
    pattern, lookup = cached
    return pattern.sub(lambda m: lookup[m.group(0)], lowered)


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
    # Normalize spaced units (e.g. "2 m" -> "2m", "15 m" -> "15m", "65 w" -> "65w", "1 ms" -> "1ms")
    pre_fixed = re.sub(r"\b(\d+(?:\.\d+)?)\s+(mb|gb|tb|m|cm|mm|w|v|mah|ms)\b", r"\1\2", pre_fixed)
    # Normalize stray leading dot on storage sizes (e.g. .500gb -> 500gb) and leading zeros (05m -> 5m, preserving .05m)
    pre_fixed = re.sub(r"(?<!\d)\.(\d+(?:mb|gb|tb)\b)", r"\1", pre_fixed)
    pre_fixed = re.sub(r"(?<![\d.])\b0+(\d+(?:\.\d+)?(?:mb|gb|tb|m|cm|mm|w|v|mah|\"))", r"\1", pre_fixed)
    pre_fixed = pre_fixed.replace("™", "").replace("®", "")

    replaced = _apply_phrase_replacements(pre_fixed, phrases)
    replaced = _NET_GIGABIT_RE.sub("gigabit", replaced)
    replaced = _NET_FAST_RE.sub("fast-ethernet", replaced)
    replaced = _USB3_RE.sub("usb3", replaced)
    replaced = _CPU_TIER_RE.sub(
        lambda m: f"cpu-tier-{m.group(1)}{' ' if m.group(2) else ''}",
        replaced,
    )
    # Keep alphanumeric, dots, hyphens, quotes, plus
    raw_tokens = [t for t in re.findall(r"[a-z0-9\.\-\+\"]+", replaced) if re.search(r"[a-z0-9]", t)]

    normalized: list[str] = []
    for idx, tok in enumerate(raw_tokens):
        tok = typos.get(tok, tok)
        m = _COLOR_SUFFIX_RE.match(tok)
        if m:
            tok = typos.get(m.group(1), m.group(1))
        if tok == "ms":
            prev_tok = normalized[-1] if normalized else ""
            next_tok = raw_tokens[idx + 1] if idx + 1 < len(raw_tokens) else ""
            blocked_prev = bool(prev_tok and (re.match(r"^\d", prev_tok) or prev_tok in _MS_NON_MOUSE_PREV))
            blocked_next = next_tok in _MS_NON_MOUSE_NEXT and prev_tok not in ("keyboard", "kb")
            if blocked_prev or blocked_next:
                pass
            else:
                tok = "mouse"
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
    size_re = _SIZE_RE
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
    is_psu_context = bool(set(tokens) & _PSU_CONTEXT_TOKENS)
    kept_tokens: list[str] = []
    found_types: set[int] = set()
    found_strict: set[int] = set()
    size_tokens: set[str] = set()
    brand_tokens: set[str] = set()
    num_tokens: set[str] = set()
    alnum_tokens: set[str] = set()

    for tok in tokens:
        if tok in ignored or (tok == "gold" and not is_psu_context):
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
        self.attr_keys: list[tuple[Any, ...] | None] = []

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
        raw_sup_cat_types = config.get("supplierCategoryTypes", {})
        sup_category_types: list[tuple[str, str]] = sorted(
            (
                (str(k).strip().lower(), str(v).strip().lower())
                for k, v in raw_sup_cat_types.items()
                if str(k).strip() and str(v).strip()
            ),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )

        for item in items:
            code = str(item.get(code_key, "") or "").strip()
            self.codes.append(code)
            raw_desc = str(item.get("description", "") or "")
            self.desc_token_sets.append(set(re.findall(r"[a-z0-9\.\-\/]+", raw_desc.lower())))
            norm_search = normalize_for_search(raw_desc, config)
            sig, tset, sset, bset, nset, aset, stset = normalize_for_grouping(norm_search, config)
            cat = str(item.get("cat", "") or "").strip().upper()
            mapped_type = category_types.get(cat)
            if not mapped_type:
                sup_cat = str(item.get("category", "") or "").strip().lower()
                if sup_cat:
                    for kw, target_type in sup_category_types:
                        if kw in sup_cat:
                            mapped_type = target_type
                            break
            if mapped_type and mapped_type in type_map and not tset:
                tset.add(type_map[mapped_type])
                if mapped_type not in sig.split():
                    sig = f"{sig} {mapped_type}".strip()
            if not tset:
                if _NOTEBOOK_SERIES_RE.search(raw_desc) and "notebook" in type_map:
                    tset.add(type_map["notebook"])
                elif _DESKTOP_SERIES_RE.search(raw_desc) and "desktop" in type_map:
                    tset.add(type_map["desktop"])
            self.search_texts.append(norm_search)
            self.group_sigs.append(sig)
            self.type_sets.append(tset)
            self.size_sets.append(sset)
            self.brand_sets.append(bset)
            self.num_sets.append(nset)
            self.alnum_sets.append(aset)
            self.strict_sets.append(stset)
            self.attr_keys.append(extract_attribute_key(item, raw_desc, norm_search, sig, nset, tset, type_map))


def _pair_match_score(
    ft_a: _FeatureTable,
    i: int,
    ft_b: _FeatureTable,
    j: int,
    threshold: int,
    brand_vocab: set[str],
    generic_type_words: set[str],
    allow_cross_brand: bool = False,
) -> float | None:
    """
    Return the similarity score (0-100) if item i in ft_a and item j in ft_b
    pass all grouping guardrails and meet the threshold (or omittable-word rule).
    Returns None if incompatible.
    """
    if ft_a.attr_keys[i] is not None and ft_b.attr_keys[j] is not None:
        if ft_a.attr_keys[i] != ft_b.attr_keys[j]:
            return None
        if allow_cross_brand:
            return 95.0

    if ft_a.size_sets[i] != ft_b.size_sets[j]:
        return None
    cross_brand_typed = bool(
        allow_cross_brand and ft_a.brand_sets[i] != ft_b.brand_sets[j] and ft_a.type_sets[i] and ft_b.type_sets[j]
    )
    if not cross_brand_typed and ft_a.num_sets[i] != ft_b.num_sets[j]:
        return None
    if cross_brand_typed and ft_a.num_sets[i] != ft_b.num_sets[j]:
        # Switches / port counts and M.2 form factors (2230/2242/2280) must still match exact numbers
        both_toks = set(ft_a.group_sigs[i].split()) | set(ft_b.group_sigs[j].split())
        if "switch" in both_toks or ({"2230", "2242", "2280"} & (ft_a.num_sets[i] | ft_b.num_sets[j])):
            return None

    def is_model_alnum(tok: str) -> bool:
        return tok not in generic_type_words and not _SPEC_ALNUM_RE.match(tok)

    alnum_a, alnum_b = ft_a.alnum_sets[i], ft_b.alnum_sets[j]
    alnum_compat_subset = False
    if cross_brand_typed:
        spec_a = {t for t in alnum_a if _SPEC_ALNUM_RE.match(t)}
        spec_b = {t for t in alnum_b if _SPEC_ALNUM_RE.match(t)}
        if spec_a != spec_b:
            return None
    elif alnum_a != alnum_b:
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

    ti_tokens = ft_a.group_sigs[i].split()
    tj_tokens = ft_b.group_sigs[j].split()
    ti = set(ti_tokens)
    tj = set(tj_tokens)
    if len(ti) < 2 or len(tj) < 2:
        return None

    if not _passes_compatibility_guards(ti_tokens, tj_tokens, ti, tj):
        return None

    if ft_a.brand_sets[i] != ft_b.brand_sets[j]:
        if not allow_cross_brand:
            if ft_a.brand_sets[i] and ft_b.brand_sets[j]:
                return None
            shared = ti & tj
            distinctive = {t for t in (shared - ft_a.size_sets[i] - generic_type_words) if not _SPEC_ALNUM_RE.match(t)}
            ino_i = ft_a.codes[i].lower()
            ino_j = ft_b.codes[j].lower()
            same_prefix = len(ino_i) >= 5 and len(ino_j) >= 5 and ino_i[:5] == ino_j[:5]
            if not (
                model_alnums or ft_a.num_sets[i] or len(distinctive) >= 2 or (same_prefix and len(distinctive) >= 1)
            ):
                return None
        else:
            # Brand-specific printer consumables (ink/toner/cartridge/drum) must not group across brands
            if {"ink", "toner", "cartridge", "drum", "maintenance-box"} & (ti | tj):
                if ft_a.brand_sets[i] and ft_b.brand_sets[j]:
                    return None

    score = fuzz.token_sort_ratio(ft_a.group_sigs[i], ft_b.group_sigs[j])
    if score >= threshold:
        return float(score)

    diff = ti ^ tj
    if alnum_compat_subset and diff <= (alnum_a ^ alnum_b):
        return float(score)
    if diff and diff <= (_OMITTABLE_GROUPING_WORDS | brand_vocab) and len(ti & tj) >= 2:
        return float(max(score, threshold))

    # Cross-brand alternative grouping: compare non-brand tokens
    if allow_cross_brand and ft_a.brand_sets[i] != ft_b.brand_sets[j]:
        ti_nb = [t for t in ti_tokens if t not in brand_vocab]
        tj_nb = [t for t in tj_tokens if t not in brand_vocab]
        if len(ti_nb) >= 2 and len(tj_nb) >= 2 and len(set(ti_nb) & set(tj_nb)) >= 2:
            nb_score = fuzz.token_sort_ratio(" ".join(ti_nb), " ".join(tj_nb))
            if nb_score >= threshold:
                return float(nb_score)
            nb_diff = set(ti_nb) ^ set(tj_nb)
            if nb_diff and nb_diff <= _OMITTABLE_GROUPING_WORDS:
                return float(max(nb_score, threshold))
            if ft_a.type_sets[i] and ft_b.type_sets[j] and ft_a.size_sets[i] and len(set(ti_nb) & set(tj_nb)) >= 3:
                set_score = fuzz.token_set_ratio(" ".join(ti_nb), " ".join(tj_nb))
                if set_score >= 80:
                    return float(set_score)

    return None


def _norm_pair(a: str, b: str) -> tuple[str, str]:
    na, nb = a.strip().upper(), b.strip().upper()
    return (na, nb) if na <= nb else (nb, na)


def _build_never_pairs(config: dict[str, Any]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for pair in config.get("neverGroup", []):
        if isinstance(pair, (list, tuple)) and len(pair) == 2:
            a, b = str(pair[0]).strip().upper(), str(pair[1]).strip().upper()
            if a and b:
                pairs.add((a, b) if a <= b else (b, a))
    return pairs


def _shared_vocab(config: dict[str, Any]) -> tuple[set[str], set[str]]:
    brand_vocab = {w.lower() for w in config.get("brandTokens", [])}
    generic_type_words = (
        {kw.lower() for g in config.get("exclusiveTypes", []) for kw in g}
        | {kw.lower() for g in config.get("strictTypes", []) for kw in g}
        | _OMITTABLE_GROUPING_WORDS
        | _GENERIC_DESCRIPTOR_WORDS
    )
    return brand_vocab, generic_type_words


def is_out_of_stock_at_primary_supplier(item: dict[str, Any]) -> bool:
    """
    Return True when supplierMatches confirm the item is out of stock at its
    primary distributor/supplier.

    When exact SKU match(es) from the primary supplier exist, only those exact
    match(es) are authoritative so a fuzzy match to a different in-stock
    sibling SKU at the same supplier does not mask an exact out-of-stock SKU.
    Otherwise, primary fuzzy match(es) are evaluated.

    Returns False when there are no primary exact/fuzzy matches, only
    cross-brand alternatives, or only unknown (None) stock quantities — unknown
    stock status is never treated as confirmed out of stock.
    """
    matches = item.get("supplierMatches")
    if not matches:
        return False
    primary_matches = [
        match
        for match in matches
        if isinstance(match, dict) and match.get("isPrimarySupplier") and match.get("matchType") != "alternative"
    ]
    if not primary_matches:
        return False
    primary_exact = [match for match in primary_matches if match.get("matchType") == "exact"]
    authoritative = primary_exact if primary_exact else primary_matches
    has_in_stock = False
    has_out_of_stock = False
    for match in authoritative:
        qty = match.get("stockQty")
        if qty is None or isinstance(qty, bool):
            continue
        if isinstance(qty, (int, float)) and math.isfinite(qty):
            if qty > 0:
                has_in_stock = True
                break
            has_out_of_stock = True
    return not has_in_stock and has_out_of_stock


def assign_similarity_groups(
    items: list[dict[str, Any]],
    config: dict[str, Any],
    threshold: int = 89,
    max_group_avg_sales: float | None = 4,
    oos_item_nos: set[str] | frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Normalize item descriptions and cluster likely-same items using RapidFuzz
    with capacity/color stripping, product-type guardrails, and manual rules.

    High-volume threshold semantics:
    - Applies strictly to ``averageSales > max_group_avg_sales`` (default ``4``),
      so items with ``averageSales == 4`` remain eligible for grouping even when
      in stock at their supplier.
    - Exception (#57): when at least one item in a candidate pair is confirmed
      out of stock at its primary distributor/supplier, the high-volume exclusion
      is waived for that pair so its demand can roll into a compatible available
      equivalent. OOS status is taken from ``oos_item_nos`` when provided, or
      derived per item from ``item["supplierMatches"]`` via
      ``is_out_of_stock_at_primary_supplier`` (unknown/unmatched items are NOT
      treated as OOS). All safety guardrails (``exclusiveTypes``, ``strictTypes``,
      ``neverGroup``, size/capacity/spec mismatches, structured attribute keys,
      and brand rules) remain strictly enforced.
    - ``recommendedQty`` interaction: ``analyze_stock()`` does not emit a
      per-item ``recommendedQty`` (CSV export fallback ``_resolve_recommended_qty``
      uses ``max(0, round(averageSales - inStock))``). When multiple variants
      are grouped in the UI (``frontend/src/App.tsx`` and
      ``frontend/src/lib/stockViewHelpers.ts``), consolidated demand
      ``max(0, round(sum(averageSales) - sum(inStock)))`` is assigned to the
      group's primary available (not OOS at primary supplier) member and ``0``
      to the remaining members.
    """
    n = len(items)
    if n == 0:
        return items

    ft = _FeatureTable(items, config, code_key="itemNo")
    itemno_to_idx: dict[str, int] = {}
    for idx, item in enumerate(items):
        code_norm = ft.codes[idx].strip().upper()
        if code_norm and code_norm not in itemno_to_idx:
            itemno_to_idx[code_norm] = idx
        item["normalizedDescription"] = ft.search_texts[idx]

    def _compute_is_high_volume(idx: int) -> bool:
        if max_group_avg_sales is None:
            return False
        raw = items[idx].get("averageSales")
        if raw is None:
            return False
        try:
            return float(raw) > max_group_avg_sales
        except (TypeError, ValueError):
            return False

    high_volume_flags = [_compute_is_high_volume(idx) for idx in range(n)]
    normalized_oos = (
        {str(code).strip().upper() for code in oos_item_nos if str(code).strip()} if oos_item_nos is not None else None
    )
    oos_flags = [
        (ft.codes[idx].strip().upper() in normalized_oos)
        if normalized_oos is not None
        else is_out_of_stock_at_primary_supplier(items[idx])
        for idx in range(n)
    ]

    def is_blocked_by_volume(i: int, j: int) -> bool:
        if not (high_volume_flags[i] or high_volume_flags[j]):
            return False
        return not (oos_flags[i] or oos_flags[j])

    # Build neverGroup pair set
    never_pairs = _build_never_pairs(config)

    def is_forbidden(i: int, j: int) -> bool:
        return _norm_pair(ft.codes[i], ft.codes[j]) in never_pairs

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

    # Structured attribute-key grouping (exact canonical attribute match)
    attr_buckets: dict[tuple[Any, ...], list[int]] = defaultdict(list)
    for idx, ak in enumerate(ft.attr_keys):
        if ak is not None:
            attr_buckets[ak].append(idx)
    for bucket in attr_buckets.values():
        if len(bucket) < 2:
            continue
        for bi in range(len(bucket)):
            i = bucket[bi]
            for bj in range(bi + 1, len(bucket)):
                j = bucket[bj]
                if is_blocked_by_volume(i, j):
                    continue
                if not is_forbidden(i, j):
                    uf.union(i, j)

    checked_pairs: set[tuple[int, int]] = set()
    for tok, bucket in token_index.items():
        if len(bucket) < 2 or len(bucket) > max_bucket:
            continue
        for bi in range(len(bucket)):
            i = bucket[bi]
            for bj in range(bi + 1, len(bucket)):
                j = bucket[bj]
                if is_blocked_by_volume(i, j):
                    continue
                pair = (i, j) if i < j else (j, i)
                if pair in checked_pairs:
                    continue
                checked_pairs.add(pair)

                if is_forbidden(i, j):
                    continue
                if (
                    _pair_match_score(
                        ft,
                        i,
                        ft,
                        j,
                        threshold,
                        brand_vocab,
                        generic_type_words,
                        allow_cross_brand=True,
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
            if i == j or is_blocked_by_volume(i, j) or ino not in dtokens or is_forbidden(i, j):
                continue
            if ft.type_sets[i] and ft.type_sets[j] and not (ft.type_sets[i] & ft.type_sets[j]):
                continue
            uf.union(i, j)

    # Apply manual alwaysGroup overrides
    for group_list in config.get("alwaysGroup", []):
        indices: list[int] = []
        for ino in group_list:
            key = str(ino).strip().upper()
            if key in itemno_to_idx:
                indices.append(itemno_to_idx[key])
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
_TP_PREFIX_RE = re.compile(r"^(?:TL|TP)[-\s]+(.+)$", re.IGNORECASE)
_UG_CAT_5D_RE = re.compile(r"^UG-[A-Z0-9]+-(\d{5})$")
_UG_SUP_5D_RE = re.compile(r"^[A-Z0-9]+-(\d{5})$")


def _is_alnum_sku(code: str) -> bool:
    return len(code) >= 5 and any(c.isalpha() for c in code) and any(c.isdigit() for c in code)


def _normalized_sku_variants(code: str, is_catalog: bool = False) -> list[str]:
    """Return safe normalized SKU variants (stripped separators, TP-Link prefix, Apple ZA prefix)."""
    norm_code = (code or "").strip().upper()
    if not norm_code:
        return []
    variants: list[str] = []
    compact = _SKU_SEP_RE.sub("", norm_code)
    if _is_alnum_sku(compact):
        variants.append(compact)
    m_tp = _TP_PREFIX_RE.match(norm_code)
    if m_tp:
        tp_compact = _SKU_SEP_RE.sub("", m_tp.group(1))
        if _is_alnum_sku(tp_compact) and tp_compact not in variants:
            variants.append(tp_compact)
    if is_catalog and norm_code.startswith("ZA") and len(compact) >= 8:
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
_LAPTOP_ADAPTER_BRANDS = frozenset({"hp", "dell", "lenovo", "asus", "acer", "toshiba", "apple", "mecer", "dynabook"})


def _norm_conn(tok: str) -> str:
    if tok in {"usb-a", "usb2", "usb3"}:
        return "usb"
    if tok == "dvi-d":
        return "dvi"
    return tok


def _connector_set(tokens: list[str]) -> set[str]:
    conns = {_norm_conn(t) for t in tokens if t in _CONNECTOR_TOKENS}
    # "USB Type-C" / "USB-C" both mean usb-c; drop generic "usb" unless "to" links it to usb-c/usb-b
    if "usb-c" in conns or "usb-b" in conns:
        dirs = _extract_directions(tokens)
        if not any("usb" in d for d in dirs):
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


def _passes_compatibility_guards(
    a_nb: list[str],
    b_nb: list[str],
    a_all: set[str],
    b_all: set[str],
) -> bool:
    """Shared connector, conversion-direction, laptop-barrel-adapter, and display-resolution guards."""
    a_conns = _connector_set(a_nb)
    b_conns = _connector_set(b_nb)
    is_cable_or_adapter = bool({"cable", "adapter"} & (set(a_nb) | set(b_nb)))
    if (a_conns or (is_cable_or_adapter and b_conns)) and a_conns != b_conns:
        return False

    a_dirs = _extract_directions(a_nb)
    b_dirs = _extract_directions(b_nb)
    if a_dirs and b_dirs and a_dirs != b_dirs:
        return False

    a_laptop_brands = a_all & _LAPTOP_ADAPTER_BRANDS
    b_laptop_brands = b_all & _LAPTOP_ADAPTER_BRANDS
    a_is_pwr = bool({"adapter", "charger"} & a_all)
    b_is_pwr = bool({"adapter", "charger"} & b_all)
    if a_is_pwr and "universal" not in a_all and "usb-c" not in a_all and a_laptop_brands:
        if b_laptop_brands != a_laptop_brands or "usb-c" in b_all or "gan" in b_all or "universal" in b_all:
            return False
    if b_is_pwr and "universal" not in b_all and "usb-c" not in b_all and b_laptop_brands:
        if a_laptop_brands != b_laptop_brands or "usb-c" in a_all or "gan" in a_all or "universal" in a_all:
            return False

    _RES_TOKENS = {"fhd", "qhd", "4k", "uhd"}
    a_res = set(a_nb) & _RES_TOKENS
    b_res = set(b_nb) & _RES_TOKENS
    if a_res and b_res and a_res != b_res:
        return False

    return True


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
    if ft_cat.attr_keys[i] is not None and ft_sup.attr_keys[j] is not None:
        if ft_cat.attr_keys[i] == ft_sup.attr_keys[j]:
            return 95.0
        # An HDMI-to-VGA adapter with audio is a valid superset alternative for a no-audio adapter
        if ft_cat.attr_keys[i] == ("adapter-dir", "hdmi-to-vga", False) and ft_sup.attr_keys[j] == (
            "adapter-dir",
            "hdmi-to-vga",
            True,
        ):
            return 90.0
        # A higher-refresh monitor of matching size/resolution/panel is a valid OOS upgrade alternative
        if (
            len(ft_cat.attr_keys[i]) == 6
            and len(ft_sup.attr_keys[j]) == 6
            and ft_cat.attr_keys[i][0] == "monitor"
            and ft_cat.attr_keys[i][:5] == ft_sup.attr_keys[j][:5]
            and ft_cat.attr_keys[i][5] == "std-hz"
            and ft_sup.attr_keys[j][5] == "high-hz"
        ):
            return 90.0
        return None

    if not _types_compatible(ft_cat.type_sets[i], ft_sup.type_sets[j]):
        return None
    if ft_sup.type_sets[j] and not ft_cat.type_sets[i]:
        # Don't suggest a typed item (e.g. monitor/printer) for an untyped item
        return None
    if ft_cat.strict_sets[i] != ft_sup.strict_sets[j]:
        return None
    if not (ft_cat.num_sets[i] <= ft_sup.num_sets[j]):
        return None

    cat_specs = {t for t in ft_cat.alnum_sets[i] if _SPEC_ALNUM_RE.match(t)}
    sup_specs = {t for t in ft_sup.alnum_sets[j] if _SPEC_ALNUM_RE.match(t)}
    if cat_specs and sup_specs and cat_specs != sup_specs:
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

    cat_all = set(ft_cat.group_sigs[i].split())
    sup_all = set(ft_sup.group_sigs[j].split())
    if not _passes_compatibility_guards(cat_nb, sup_nb, cat_all, sup_all):
        return None

    # Internal drives (HDD/SSD) without USB must not match external USB drives
    if ("hdd" in cat_all or "ssd" in cat_all) and not ({"usb", "usb2", "usb3", "usb3.1", "usb-c"} & cat_all):
        if any(t == "usb" or t.startswith("usb") for t in sup_all):
            return None

    _RES_TOKENS = {"fhd", "qhd", "4k", "uhd"}
    cat_res = set(cat_nb) & _RES_TOKENS
    sup_res = set(sup_nb) & _RES_TOKENS
    if "monitor" in (cat_all | sup_all) and ((cat_res and not sup_res) or (sup_res and not cat_res)):
        return None

    _HUB_DOCK_TOKENS = {"hub", "dock", "docking"}
    if bool(cat_all & _HUB_DOCK_TOKENS) != bool(sup_all & _HUB_DOCK_TOKENS):
        if {"adapter", "cable"} & (cat_all | sup_all):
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


def _is_exact_brand_and_spec_match(
    ft_cat: _FeatureTable,
    i: int,
    ft_sup: _FeatureTable,
    j: int,
    score: float,
    via_itemno_in_desc: bool = False,
) -> bool:
    """Return True if a non-exact-SKU match still shares exact brand and full spec."""
    if score < 95:
        return False
    if via_itemno_in_desc:
        if ft_cat.brand_sets[i] and ft_sup.brand_sets[j] and ft_cat.brand_sets[i] != ft_sup.brand_sets[j]:
            return False
        return True
    return (
        bool(ft_cat.brand_sets[i])
        and ft_cat.brand_sets[i] == ft_sup.brand_sets[j]
        and ft_cat.size_sets[i] == ft_sup.size_sets[j]
        and ft_cat.num_sets[i] == ft_sup.num_sets[j]
        and ft_cat.strict_sets[i] == ft_sup.strict_sets[j]
        and ft_cat.alnum_sets[i] == ft_sup.alnum_sets[j]
    )


def match_catalog_to_supplier_items(
    catalog_items: list[dict[str, Any]],
    supplier_items: list[dict[str, Any]],
    config: dict[str, Any],
    threshold: int = 89,
    max_matches_per_item: int = 25,
    include_alternatives: bool = True,
) -> list[dict[str, Any]]:
    """
    Match our catalog items against loaded supplier XML products using:
      1) Exact SKU / vendorCode matches
      2) Fuzzy description matches using the same guardrails as assign_similarity_groups
      3) ItemNo-in-description / SKU-in-description matches
    Attaches `supplierMatches` and strict exact-match `imageUrl` to each catalog item.
    """
    if not catalog_items:
        return catalog_items
    if not supplier_items:
        for item in catalog_items:
            item["supplierMatches"] = []
            item["imageUrl"] = None
        return catalog_items

    brand_vocab, generic_type_words = _shared_vocab(config)
    ft_cat = _FeatureTable(catalog_items, config, code_key="itemNo")
    ft_sup = _FeatureTable(supplier_items, config, code_key="sku")

    # Build exact and normalized SKU / vendorCode lookups on supplier items
    sku_index: dict[str, list[int]] = defaultdict(list)
    norm_sku_index: dict[str, list[int]] = defaultdict(list)
    ugreen_5d_index: dict[str, list[int]] = defaultdict(list)
    sup_token_index: dict[str, list[int]] = defaultdict(list)
    sup_attr_index: dict[tuple[Any, ...], list[int]] = defaultdict(list)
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
        if ft_sup.attr_keys[j] is not None:
            sup_attr_index[ft_sup.attr_keys[j]].append(j)

    max_bucket = max(80, int(len(supplier_items) * 0.20))

    # Build neverGroup pairs so manual splits can also suppress false cross-catalog links
    never_pairs = _build_never_pairs(config)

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
        exact_spec_sup_indices: set[int] = set()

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
                if _norm_pair(ft_cat.codes[i], s_code) not in never_pairs:
                    matched_map.setdefault(j, ("exact", 100))

        # 2) Fuzzy description match via supplier inverted index
        cand_indices: set[int] = set()
        if ft_cat.attr_keys[i] is not None:
            cand_indices.update(sup_attr_index.get(ft_cat.attr_keys[i], ()))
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
            if _norm_pair(ft_cat.codes[i], s_code) in never_pairs:
                continue
            score = _pair_match_score(ft_cat, i, ft_sup, j, threshold, brand_vocab, generic_type_words)
            if score is not None:
                matched_map[j] = ("fuzzy", round(score))
                if _is_exact_brand_and_spec_match(ft_cat, i, ft_sup, j, score):
                    exact_spec_sup_indices.add(j)

        # 3) ItemNo-in-supplier-description (for >= 4-char model/SKU codes containing a digit, excluding generic standards)
        c_code_lower = ft_cat.codes[i].lower()
        if (
            len(c_code_lower) >= 4
            and any(ch.isdigit() for ch in c_code_lower)
            and c_code_lower not in _GENERIC_STANDARD_CODES
        ):
            for j in cand_indices:
                if j in matched_map:
                    continue
                if _norm_pair(ft_cat.codes[i], ft_sup.codes[j]) in never_pairs:
                    continue
                if c_code_lower in ft_sup.desc_token_sets[j]:
                    if ft_cat.type_sets[i] and ft_sup.type_sets[j] and not (ft_cat.type_sets[i] & ft_sup.type_sets[j]):
                        continue
                    matched_map[j] = ("fuzzy", 95)
                    if _is_exact_brand_and_spec_match(ft_cat, i, ft_sup, j, 95.0, via_itemno_in_desc=True):
                        exact_spec_sup_indices.add(j)

        # 4) Cross-brand in-stock alternatives (same product type & specs, different brand)
        if include_alternatives:
            alt_candidates: list[tuple[int, float]] = []
            for j in cand_indices:
                if j in matched_map:
                    continue
                s_qty = supplier_items[j].get("stockQty")
                if s_qty is None or s_qty <= 0:
                    continue
                s_code = ft_sup.codes[j]
                if _norm_pair(ft_cat.codes[i], s_code) in never_pairs:
                    continue
                alt_score = _alternative_match_score(ft_cat, i, ft_sup, j, brand_vocab)
                if alt_score is not None:
                    alt_candidates.append((j, alt_score))

            # Keep up to 25 best-priced in-stock alternatives per item
            alt_candidates.sort(
                key=lambda pair: (
                    supplier_items[pair[0]].get("price")
                    if supplier_items[pair[0]].get("price") is not None
                    else float("inf"),
                    -pair[1],
                )
            )
            for j, alt_score in alt_candidates[:25]:
                matched_map[j] = ("alternative", round(alt_score))

        match_entries: list[tuple[dict[str, Any], bool]] = []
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

            is_image_eligible = (mtype == "exact") or (j in exact_spec_sup_indices)
            match_entries.append(
                (
                    {
                        "supplierName": s["supplierName"],
                        "sku": s["sku"],
                        "description": s["description"],
                        "price": s_price,
                        "stockQty": s_qty,
                        "stockBreakdown": s.get("stockBreakdown"),
                        "eta": s.get("eta"),
                        "url": s.get("url"),
                        "imageUrl": s.get("imageUrl"),
                        "matchType": mtype,
                        "matchScore": mscore,
                        "priceRelation": price_rel,
                        "isPrimarySupplier": _is_primary_supplier(c_supplier, s["supplierName"]),
                    },
                    is_image_eligible,
                )
            )

        # Sort: exact first, then fuzzy, then alternative; in-stock (>0), primary supplier, lowest price
        match_entries.sort(
            key=lambda pair: (
                0 if pair[0]["matchType"] == "exact" else (1 if pair[0]["matchType"] == "fuzzy" else 2),
                0 if (pair[0]["stockQty"] is not None and pair[0]["stockQty"] > 0) else 1,
                0 if pair[0]["isPrimarySupplier"] else 1,
                pair[0]["price"] if pair[0]["price"] is not None else float("inf"),
                -pair[0]["matchScore"],
            )
        )
        resolved_image = next(
            (m["imageUrl"] for m, _ in match_entries if m["matchType"] == "exact" and m.get("imageUrl")),
            None,
        ) or next(
            (m["imageUrl"] for m, elig in match_entries if elig and m.get("imageUrl")),
            None,
        )
        c_item["supplierMatches"] = [m for m, _ in match_entries[:max_matches_per_item]]
        c_item["imageUrl"] = resolved_image

    return catalog_items


class CatalogMatchContext:
    """
    Precomputed catalog lookup & feature context used to quickly exclude XML
    items that already match an existing STOCKLEVELINFO item and to expand
    search queries using dictionary synonyms/phrases.
    """

    def __init__(
        self,
        catalog_items: list[dict[str, Any]],
        config: dict[str, Any],
    ) -> None:
        self.config = config
        self.ft_cat = _FeatureTable(catalog_items, config, code_key="itemNo")
        self.brand_vocab, self.generic_type_words = _shared_vocab(config)

        self.never_pairs = _build_never_pairs(config)

        self.exact_codes: set[str] = set()
        self.norm_sku_variants: set[str] = set()
        self.ugreen_5d_codes: set[str] = set()
        self.cat_token_index: dict[str, list[int]] = defaultdict(list)
        self.cat_attr_index: dict[tuple[Any, ...], list[int]] = defaultdict(list)
        self.cat_code_in_desc: dict[str, list[int]] = defaultdict(list)

        for i in range(len(catalog_items)):
            c_code = self.ft_cat.codes[i].strip().upper()
            if len(c_code) >= 3:
                self.exact_codes.add(c_code)
            for var in _normalized_sku_variants(c_code, is_catalog=True):
                self.norm_sku_variants.add(var)
            m_ug = _UG_CAT_5D_RE.match(c_code)
            if m_ug:
                self.ugreen_5d_codes.add(m_ug.group(1))

            for tok in set(self.ft_cat.group_sigs[i].split()):
                if len(tok) >= 2:
                    self.cat_token_index[tok].append(i)
            ak = self.ft_cat.attr_keys[i]
            if ak is not None:
                self.cat_attr_index[ak].append(i)

            c_lower = self.ft_cat.codes[i].lower()
            if len(c_lower) >= 4 and any(ch.isdigit() for ch in c_lower):
                self.cat_code_in_desc[c_lower].append(i)

        self.max_cat_bucket = max(80, int(len(catalog_items) * 0.20))

        self.always_group_codes: set[str] = set()
        for group_list in config.get("alwaysGroup", []):
            norm_codes = [str(c).strip().upper() for c in group_list if str(c).strip()]
            cat_members = [c for c in norm_codes if c in self.exact_codes]
            if not cat_members:
                continue
            for peer in norm_codes:
                if peer in self.exact_codes:
                    continue
                if any(_norm_pair(cm, peer) not in self.never_pairs for cm in cat_members):
                    self.always_group_codes.add(peer)

        self.token_aliases: dict[str, set[str]] = defaultdict(set)
        for mapping_key in ("synonyms", "phraseReplacements"):
            mapping = config.get(mapping_key, {})
            if not isinstance(mapping, dict):
                continue
            for src, dst in mapping.items():
                src_l = str(src).strip().lower()
                dst_l = str(dst).strip().lower()
                if not dst_l:
                    continue
                self.token_aliases[dst_l].add(dst_l)
                if len(src_l) >= 2:
                    self.token_aliases[dst_l].add(src_l)

    def is_sku_excluded(self, sup_item: dict[str, Any]) -> bool:
        sku = str(sup_item.get("sku", "") or "").strip().upper()
        vcode = str(sup_item.get("vendorCode", "") or "").strip().upper()
        desc_lower = str(sup_item.get("description", "") or "").lower()
        sup_lower = str(sup_item.get("supplierName", "") or "").lower()
        is_ugreen_sup = "ugreen" in desc_lower or "syntech" in sup_lower

        codes = (sku, vcode) if vcode and vcode != sku else (sku,)
        for raw_code in codes:
            if not raw_code:
                continue
            if len(raw_code) >= 3 and (raw_code in self.exact_codes or raw_code in self.always_group_codes):
                return True
            for var in _normalized_sku_variants(raw_code, is_catalog=False):
                if var in self.norm_sku_variants:
                    return True
            if is_ugreen_sup:
                m_ug = _UG_SUP_5D_RE.match(raw_code)
                if m_ug and m_ug.group(1) in self.ugreen_5d_codes:
                    return True
        return False

    def find_fuzzy_matched_indices(self, candidates: list[dict[str, Any]], threshold: int = 89) -> set[int]:
        if not candidates or not self.ft_cat.items:
            return set()
        ft_cand = _FeatureTable(candidates, self.config, code_key="sku")
        matched: set[int] = set()

        for j in range(len(candidates)):
            s_code = ft_cand.codes[j]
            cat_indices: set[int] = set()
            ak = ft_cand.attr_keys[j]
            if ak is not None:
                cat_indices.update(self.cat_attr_index.get(ak, ()))
            for tok in set(ft_cand.group_sigs[j].split()):
                if len(tok) < 2:
                    continue
                bucket = self.cat_token_index.get(tok)
                if bucket and len(bucket) <= self.max_cat_bucket:
                    cat_indices.update(bucket)
            for dtok in ft_cand.desc_token_sets[j]:
                if dtok in self.cat_code_in_desc:
                    cat_indices.update(self.cat_code_in_desc[dtok])

            for ci in cat_indices:
                c_code_raw = self.ft_cat.codes[ci]
                if _norm_pair(c_code_raw, s_code) in self.never_pairs:
                    continue
                c_lower = c_code_raw.lower()
                if (
                    len(c_lower) >= 4
                    and any(ch.isdigit() for ch in c_lower)
                    and c_lower not in _GENERIC_STANDARD_CODES
                    and c_lower in ft_cand.desc_token_sets[j]
                ):
                    if not (
                        self.ft_cat.type_sets[ci]
                        and ft_cand.type_sets[j]
                        and not (self.ft_cat.type_sets[ci] & ft_cand.type_sets[j])
                    ):
                        matched.add(j)
                        break

                score = _pair_match_score(
                    self.ft_cat,
                    ci,
                    ft_cand,
                    j,
                    threshold,
                    self.brand_vocab,
                    self.generic_type_words,
                    allow_cross_brand=False,
                )
                if score is not None:
                    matched.add(j)
                    break

        return matched


_HAYSTACK_TOKEN_RE = re.compile(r"[a-z0-9.\-+\"]+")


def search_unmatched_supplier_items(
    query: str,
    supplier_items: list[dict[str, Any]],
    ctx: CatalogMatchContext,
    allowed_supplier_keys: set[str] | None = None,
    limit: int = 50,
    threshold: int = 89,
    sort_key: str | None = None,
    sort_dir: str = "desc",
    in_stock_only: bool = False,
) -> dict[str, Any]:
    """
    Search loaded supplier XML items by SKU/vendorCode/description/brand,
    excluding any item that matches an existing item in the local catalog.
    """
    from app.reorder import _normalize_supplier_for_export

    raw_q = query.strip().lower()
    if len(raw_q) < 2 or not supplier_items:
        return {"items": [], "totalMatches": 0, "truncated": False}

    compact_q = _SKU_SEP_RE.sub("", raw_q)
    norm_q = normalize_for_search(raw_q, ctx.config)
    query_tokens = [t for t in norm_q.split() if t]

    token_alias_matchers: list[tuple[str, bool, list[str], list[re.Pattern[str]]]] = []
    for qt in query_tokens:
        aliases = set(ctx.token_aliases.get(qt, {qt}))
        aliases.add(qt)
        if qt.endswith('"') and len(qt) > 1:
            inch_num = qt[:-1]
            aliases.add(f"{inch_num} inch")
            aliases.add(f"{inch_num}-inch")
            aliases.add(f"{inch_num}''")
        substr_aliases: list[str] = []
        regex_aliases: list[re.Pattern[str]] = []
        for alias in aliases:
            if len(alias) <= 3 or alias.isdigit() or alias.startswith("cpu-tier-"):
                regex_aliases.append(re.compile(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])"))
            else:
                substr_aliases.append(alias)
        has_digit = any(c.isdigit() for c in qt)
        token_alias_matchers.append((qt, has_digit, substr_aliases, regex_aliases))

    deduped: dict[tuple[str, str], tuple[int, str, dict[str, Any]]] = {}

    for s in supplier_items:
        sku_raw = str(s.get("sku", "") or "").strip()
        desc_raw = str(s.get("description", "") or "").strip()
        if not sku_raw and not desc_raw:
            continue

        sup_name = str(s.get("supplierName") or "").strip()
        sup_key, _ = _normalize_supplier_for_export(sup_name)
        if allowed_supplier_keys is not None and sup_key not in allowed_supplier_keys:
            continue

        if in_stock_only:
            stock_qty = s.get("stockQty")
            if stock_qty is None or stock_qty <= 0:
                continue

        if ctx.is_sku_excluded(s):
            continue

        sku_lower = sku_raw.lower()
        sku_compact = _SKU_SEP_RE.sub("", sku_lower)
        vcode_raw = str(s.get("vendorCode") or "").strip()
        vcode_lower = vcode_raw.lower()
        brand_raw = str(s.get("brand") or "").strip()
        brand_lower = brand_raw.lower()
        desc_lower = desc_raw.lower()
        brand_desc_lower = f"{brand_lower} {desc_lower}".strip()

        score = 0
        if (
            raw_q == sku_lower
            or (vcode_lower and raw_q == vcode_lower)
            or (len(compact_q) >= 4 and compact_q == sku_compact)
        ):
            score = 100
        elif sku_lower.startswith(raw_q) or (vcode_lower and vcode_lower.startswith(raw_q)):
            score = 98
        elif (
            raw_q in sku_lower
            or (vcode_lower and raw_q in vcode_lower)
            or (len(compact_q) >= 4 and compact_q in sku_compact)
        ):
            score = 96
        elif raw_q in brand_desc_lower:
            score = 92
        elif token_alias_matchers:
            norm_brand_desc = normalize_for_search(brand_desc_lower, ctx.config)
            haystack = f"{brand_desc_lower} {norm_brand_desc} {sku_lower} {vcode_lower}".strip()
            haystack_tokens: list[str] | None = None
            total_token_score = 0
            all_matched = True

            for qt, has_digit, substr_aliases, regex_aliases in token_alias_matchers:
                if any(alias in haystack for alias in substr_aliases) or any(
                    rx.search(haystack) for rx in regex_aliases
                ):
                    total_token_score += 90
                    continue
                if len(qt) >= 4 and not has_digit and not qt.startswith("cpu-tier-") and qt not in ctx.brand_vocab:
                    if haystack_tokens is None:
                        haystack_tokens = _HAYSTACK_TOKEN_RE.findall(haystack)
                    max_dist = 2 if len(qt) >= 7 else 1
                    best_dist: int | None = None
                    for dt in haystack_tokens:
                        if abs(len(dt) - len(qt)) > max_dist:
                            continue
                        d = Levenshtein.distance(qt, dt, score_cutoff=max_dist)
                        if d <= max_dist and (best_dist is None or d < best_dist):
                            best_dist = d
                    if best_dist is not None:
                        total_token_score += round(((len(qt) - best_dist) / len(qt)) * 85)
                        continue
                all_matched = False
                break

            if all_matched:
                avg_score = round(total_token_score / len(token_alias_matchers))
                if avg_score >= 65:
                    score = avg_score

        if score <= 0:
            continue

        dedupe_key = (sup_key, sku_raw.upper())
        existing = deduped.get(dedupe_key)
        if existing is None:
            deduped[dedupe_key] = (score, sup_key, s)
        else:
            prev_score, _, prev_item = existing
            cur_stock = s.get("stockQty")
            prev_stock = prev_item.get("stockQty")
            cur_rank = (
                score,
                1 if (cur_stock is not None and cur_stock > 0) else 0,
                1 if s.get("price") is not None else 0,
            )
            prev_rank = (
                prev_score,
                1 if (prev_stock is not None and prev_stock > 0) else 0,
                1 if prev_item.get("price") is not None else 0,
            )
            if cur_rank > prev_rank:
                deduped[dedupe_key] = (score, sup_key, s)

    if not deduped:
        return {"items": [], "totalMatches": 0, "truncated": False}

    def _sort_key(entry: tuple[int, str, dict[str, Any]]) -> tuple[int, int, float, str, str]:
        sc, _sk, it = entry
        qty = it.get("stockQty")
        stock_rank = 0 if (qty is not None and qty > 0) else (1 if qty is None else 2)
        price = it.get("price")
        price_rank = float(price) if price is not None else float("inf")
        return (
            -sc,
            stock_rank,
            price_rank,
            str(it.get("supplierName") or "").lower(),
            str(it.get("sku") or "").upper(),
        )

    stage1 = sorted(deduped.values(), key=_sort_key)
    if sort_key in {"cost", "inStock", "itemNo", "description", "supplier", "cat"}:
        reverse = (sort_dir or "desc").lower() != "asc"

        def _extract_sort_val(entry: tuple[int, str, dict[str, Any]]) -> Any:
            it = entry[2]
            if sort_key == "cost":
                return it.get("price")
            if sort_key == "inStock":
                return it.get("stockQty")
            if sort_key == "itemNo":
                return str(it.get("sku") or "").strip().lower() or None
            if sort_key == "description":
                return str(it.get("description") or "").strip().lower() or None
            if sort_key == "supplier":
                return str(it.get("supplierName") or "").strip().lower() or None
            if sort_key == "cat":
                return str(it.get("category") or "").strip().lower() or None
            return None

        present: list[tuple[Any, tuple[int, str, dict[str, Any]]]] = []
        missing: list[tuple[int, str, dict[str, Any]]] = []
        for entry in stage1:
            val = _extract_sort_val(entry)
            if val is None:
                missing.append(entry)
            else:
                present.append((val, entry))
        present.sort(key=lambda pair: pair[0], reverse=reverse)
        stage1 = [entry for _, entry in present] + missing

    pool_size = max(limit * 3, 150)
    pool = stage1[:pool_size]

    fuzzy_excluded = ctx.find_fuzzy_matched_indices([it for _, _, it in pool], threshold=threshold)
    kept_pool = [(sc, sk, it) for idx, (sc, sk, it) in enumerate(pool) if idx not in fuzzy_excluded]
    remaining_unscreened = max(0, len(stage1) - len(pool))
    total_matches = len(kept_pool) + remaining_unscreened
    truncated = len(kept_pool) > limit or remaining_unscreened > 0

    serialized = [
        {
            "supplierName": it["supplierName"],
            "supplierKey": sk,
            "sku": it["sku"],
            "vendorCode": it.get("vendorCode"),
            "brand": it.get("brand"),
            "description": it["description"],
            "price": it.get("price"),
            "stockQty": it.get("stockQty"),
            "stockBreakdown": it.get("stockBreakdown"),
            "eta": it.get("eta"),
            "url": it.get("url"),
            "imageUrl": it.get("imageUrl"),
            "category": it.get("category"),
            "matchScore": sc,
        }
        for sc, sk, it in kept_pool[:limit]
    ]

    return {
        "items": serialized,
        "totalMatches": total_matches,
        "truncated": truncated,
    }
