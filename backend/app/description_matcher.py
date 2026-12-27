from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile
import threading
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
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
_PHRASE_REGEX_CACHE_LOCK = threading.RLock()
_PRE_TOKEN_RE = re.compile(r"[a-z0-9\.\-\+\"]+|[^a-z0-9\.\-\+\"]+")
_UG_DASH_RE = re.compile(r"\bug-(\d+)\b")
_INCH_VARIANT_RE = re.compile(r"(\d+(?:\.\d+)?)(?:\s+|-)?(?:''|inch(?:es)?\b)")
_SPACED_UNIT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s+(mb|gb|tb|m|cm|mm|w|v|mah|ms)\b")
_LEAD_DOT_SIZE_RE = re.compile(r"(?<!\d)\.(\d+(?:mb|gb|tb)\b)")
_LEAD_ZERO_SIZE_RE = re.compile(r"(?<![\d.])\b0+(\d+(?:\.\d+)?(?:mb|gb|tb|m|cm|mm|w|v|mah|\"))")
_RAW_TOKEN_RE = re.compile(r"[a-z0-9\.\-\+\"]+")
_HAS_ALNUM_RE = re.compile(r"[a-z0-9]")
_STARTS_DIGIT_RE = re.compile(r"^\d")
_NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")
_ALNUM_RE = re.compile(r"^(?=.*[a-z])(?=.*\d).+$", re.IGNORECASE)
_DESC_TOKEN_RE = re.compile(r"[a-z0-9\.\-\/]+")
_RES_TOKENS = frozenset({"fhd", "qhd", "4k", "uhd"})
_HUB_DOCK_TOKENS = frozenset({"hub", "dock", "docking"})
_USB_DRIVE_TOKENS = frozenset({"usb", "usb2", "usb3", "usb3.1", "usb-c"})
_CONSUMABLE_TOKENS = frozenset({"ink", "toner", "cartridge", "drum", "maintenance-box"})
_M2_NUM_TOKENS = frozenset({"2230", "2242", "2280"})
_EMPTY_FS: frozenset[Any] = frozenset()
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


@dataclass(frozen=True)
class _PreparedConfig:
    compiled_phrases: tuple[re.Pattern[str], dict[str, str]] | None
    typos: dict[str, str]
    synonyms: dict[str, str]
    ignored: frozenset[str]
    brand_vocab: frozenset[str]
    generic_type_words: frozenset[str]
    type_map: dict[str, int]
    strict_map: dict[str, int]
    category_types: dict[str, str]
    sup_category_types: tuple[tuple[str, str], ...]
    never_pairs: frozenset[tuple[str, str]]
    always_peers: dict[str, tuple[str, ...]]


def _get_compiled_phrases(phrases: dict[str, str]) -> tuple[re.Pattern[str], dict[str, str]] | None:
    if not phrases:
        return None
    key = tuple(sorted((str(k).lower(), str(v).lower()) for k, v in phrases.items() if k))
    if not key:
        return None
    with _PHRASE_REGEX_CACHE_LOCK:
        cached = _PHRASE_REGEX_CACHE.get(key)
        if cached is not None:
            return cached
        ordered_keys = sorted((k for k, _ in key), key=len, reverse=True)
        lookup = dict(key)
        pattern = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(k) for k in ordered_keys) + r")(?![a-z0-9])")
        if len(_PHRASE_REGEX_CACHE) >= _PHRASE_REGEX_CACHE_MAX:
            _PHRASE_REGEX_CACHE.clear()
        cached = (pattern, lookup)
        _PHRASE_REGEX_CACHE[key] = cached
        return cached


def _prepare_config(config: dict[str, Any]) -> _PreparedConfig:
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

    brand_vocab = frozenset(w.lower() for w in config.get("brandTokens", []))
    generic_type_words = frozenset(
        {kw.lower() for g in exclusive_types for kw in g}
        | {kw.lower() for g in strict_types for kw in g}
        | _OMITTABLE_GROUPING_WORDS
        | _GENERIC_DESCRIPTOR_WORDS
    )
    raw_cat_types = config.get("categoryTypes", {})
    category_types: dict[str, str] = {
        str(k).strip().upper(): str(v).strip().lower()
        for k, v in raw_cat_types.items()
        if str(k).strip() and str(v).strip()
    }
    raw_sup_cat_types = config.get("supplierCategoryTypes", {})
    sup_category_types = tuple(
        sorted(
            (
                (str(k).strip().lower(), str(v).strip().lower())
                for k, v in raw_sup_cat_types.items()
                if str(k).strip() and str(v).strip()
            ),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )
    )
    never_pairs = frozenset(_build_never_pairs(config))
    raw_always_peers: dict[str, set[str]] = defaultdict(set)
    for group_list in config.get("alwaysGroup", []):
        norm_codes = [str(c).strip().upper() for c in group_list if str(c).strip()]
        for code in norm_codes:
            for peer in norm_codes:
                if peer != code:
                    raw_always_peers[code].add(peer)
    always_peers = {code: tuple(peers) for code, peers in raw_always_peers.items()}
    return _PreparedConfig(
        compiled_phrases=_get_compiled_phrases(config.get("phraseReplacements", {})),
        typos=config.get("typos", {}),
        synonyms=config.get("synonyms", {}),
        ignored=frozenset(w.lower() for w in config.get("ignoredForGrouping", [])),
        brand_vocab=brand_vocab,
        generic_type_words=generic_type_words,
        type_map=type_map,
        strict_map=strict_map,
        category_types=category_types,
        sup_category_types=sup_category_types,
        never_pairs=never_pairs,
        always_peers=always_peers,
    )


def _apply_phrase_replacements(
    text: str,
    phrases: dict[str, str],
    *,
    _compiled: tuple[re.Pattern[str], dict[str, str]] | None = None,
) -> str:
    lowered = text.lower()
    if _compiled is not None:
        pattern, lookup = _compiled
        return pattern.sub(lambda m: lookup[m.group(0)], lowered)
    compiled = _get_compiled_phrases(phrases)
    if compiled is None:
        return lowered
    pattern, lookup = compiled
    return pattern.sub(lambda m: lookup[m.group(0)], lowered)


def normalize_for_search(
    text: str,
    config: dict[str, Any],
    *,
    _prepared: _PreparedConfig | None = None,
) -> str:
    """Normalize a description or query using phrase replacements, typos, and synonyms."""
    if not text:
        return ""
    if _prepared is not None:
        typos = _prepared.typos
        synonyms = _prepared.synonyms
        compiled_phrases = _prepared.compiled_phrases
        phrases: dict[str, str] = {}
    else:
        phrases = config.get("phraseReplacements", {})
        typos = config.get("typos", {})
        synonyms = config.get("synonyms", {})
        compiled_phrases = None

    # Fix single-word typos before phrase replacement so phrases like "usb to lightninng" match
    pre_tokens = _PRE_TOKEN_RE.findall(text.lower())
    pre_fixed = "".join(typos.get(t, t) for t in pre_tokens)
    pre_fixed = _UG_DASH_RE.sub(r"ugreen \1", pre_fixed)
    # Normalize inch variants (e.g. 27'', 27 inch, 15.6 inches, 13-inch) -> 27"
    pre_fixed = _INCH_VARIANT_RE.sub(r'\1"', pre_fixed)
    # Normalize spaced units (e.g. "2 m" -> "2m", "15 m" -> "15m", "65 w" -> "65w", "1 ms" -> "1ms")
    pre_fixed = _SPACED_UNIT_RE.sub(r"\1\2", pre_fixed)
    # Normalize stray leading dot on storage sizes (e.g. .500gb -> 500gb) and leading zeros (05m -> 5m, preserving .05m)
    pre_fixed = _LEAD_DOT_SIZE_RE.sub(r"\1", pre_fixed)
    pre_fixed = _LEAD_ZERO_SIZE_RE.sub(r"\1", pre_fixed)
    pre_fixed = pre_fixed.replace("™", "").replace("®", "")

    if _prepared is not None:
        if compiled_phrases is not None:
            pattern, lookup = compiled_phrases
            replaced = pattern.sub(lambda m: lookup[m.group(0)], pre_fixed.lower())
        else:
            replaced = pre_fixed.lower()
    else:
        replaced = _apply_phrase_replacements(pre_fixed, phrases)
    replaced = _NET_GIGABIT_RE.sub("gigabit", replaced)
    replaced = _NET_FAST_RE.sub("fast-ethernet", replaced)
    replaced = _USB3_RE.sub("usb3", replaced)
    replaced = _CPU_TIER_RE.sub(
        lambda m: f"cpu-tier-{m.group(1)}{' ' if m.group(2) else ''}",
        replaced,
    )
    # Keep alphanumeric, dots, hyphens, quotes, plus
    raw_tokens = [t for t in _RAW_TOKEN_RE.findall(replaced) if _HAS_ALNUM_RE.search(t)]

    normalized: list[str] = []
    for idx, tok in enumerate(raw_tokens):
        tok = typos.get(tok, tok)
        m = _COLOR_SUFFIX_RE.match(tok)
        if m:
            tok = typos.get(m.group(1), m.group(1))
        if tok == "ms":
            prev_tok = normalized[-1] if normalized else ""
            next_tok = raw_tokens[idx + 1] if idx + 1 < len(raw_tokens) else ""
            blocked_prev = bool(prev_tok and (_STARTS_DIGIT_RE.match(prev_tok) or prev_tok in _MS_NON_MOUSE_PREV))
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
    normalized_search_text: str,
    config: dict[str, Any],
    *,
    _prepared: _PreparedConfig | None = None,
) -> tuple[str, set[int], set[str], set[str], set[str], set[str], set[int]]:
    """
    Produce a grouping signature by stripping ignored color tokens while keeping
    sizes/capacities/lengths, standalone numbers (e.g. 24 vs 5 port), brands,
    alphanumeric model/spec tokens, and strict spec modifiers so different
    specs or brands never merge.
    """
    if _prepared is not None:
        ignored = _prepared.ignored
        brand_vocab = _prepared.brand_vocab
        type_map = _prepared.type_map
        strict_map = _prepared.strict_map
    else:
        ignored = frozenset(w.lower() for w in config.get("ignoredForGrouping", []))
        brand_vocab = frozenset(w.lower() for w in config.get("brandTokens", []))
        exclusive_types: list[list[str]] = config.get("exclusiveTypes", [])
        strict_types: list[list[str]] = config.get("strictTypes", [])

        type_map = {}
        for type_idx, keywords in enumerate(exclusive_types):
            for kw in keywords:
                type_map[kw.lower()] = type_idx

        strict_map = {}
        for strict_idx, keywords in enumerate(strict_types):
            for kw in keywords:
                strict_map[kw.lower()] = strict_idx

    size_re = _SIZE_RE
    num_re = _NUM_RE
    alnum_re = _ALNUM_RE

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
        t_idx = type_map.get(tok)
        if t_idx is not None:
            found_types.add(t_idx)
        s_idx = strict_map.get(tok)
        if s_idx is not None:
            found_strict.add(s_idx)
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


def _freeze_or_empty(values: Any) -> frozenset[Any]:
    return frozenset(values) if values else _EMPTY_FS


def _compat_profile(
    tokens: list[str] | tuple[str, ...],
) -> tuple[frozenset[str], frozenset[tuple[str, str]], bool, frozenset[str]]:
    conns = _freeze_or_empty(_connector_set(list(tokens)))
    dirs = _freeze_or_empty(_extract_directions(list(tokens)))
    has_cable_or_adapter = any(t == "cable" or t == "adapter" for t in tokens)
    res = _freeze_or_empty(t for t in tokens if t in _RES_TOKENS)
    return conns, dirs, has_cable_or_adapter, res


class _FeatureTable:
    """Precomputed normalized descriptions and guardrail token sets for a list of items."""

    def __init__(
        self,
        items: list[dict[str, Any]],
        config: dict[str, Any],
        code_key: str = "itemNo",
        *,
        _prepared: _PreparedConfig | None = None,
    ) -> None:
        prepared = _prepared if _prepared is not None else _prepare_config(config)
        self._brand_vocab = prepared.brand_vocab
        self._generic_type_words = prepared.generic_type_words
        self.items = items
        self.search_texts: list[str] = []
        self.group_sigs: list[str] = []
        self.type_sets: list[frozenset[int]] = []
        self.size_sets: list[frozenset[str]] = []
        self.brand_sets: list[frozenset[str]] = []
        self.num_sets: list[frozenset[str]] = []
        self.alnum_sets: list[frozenset[str]] = []
        self.strict_sets: list[frozenset[int]] = []
        self.codes: list[str] = []
        self.codes_upper: list[str] = []
        self.codes_lower: list[str] = []
        self.desc_token_sets: list[set[str]] = []
        self.attr_keys: list[tuple[Any, ...] | None] = []
        self.sig_token_sets: list[frozenset[str]] = []
        self.size_num_keys: list[tuple[frozenset[str], frozenset[str]]] = []
        self.spec_alnum_sets: list[frozenset[str]] = []
        self.model_alnum_sets: list[frozenset[str]] = []
        self.size_units: list[frozenset[str]] = []
        self.sig_conns: list[frozenset[str]] = []
        self.sig_dirs: list[frozenset[tuple[str, str]]] = []
        self.sig_has_cable_or_adapter: list[bool] = []
        self.sig_res: list[frozenset[str]] = []
        self.laptop_brands: list[frozenset[str]] = []
        self.is_pwr: list[bool] = []
        self.has_hub_dock: list[bool] = []
        self.is_internal_drive_no_usb: list[bool] = []
        self.has_any_usb: list[bool] = []
        self.alt_nb_has_min: list[bool] = []
        self.alt_nb_sets: list[frozenset[str]] = []
        self.alt_nb_joined: list[str] = []
        self.alt_conns: list[frozenset[str]] = []
        self.alt_dirs: list[frozenset[tuple[str, str]]] = []
        self.alt_has_cable_or_adapter: list[bool] = []
        self.alt_res: list[frozenset[str]] = []
        self.is_sku_code_eligible_for_desc: list[bool] = []

        type_map = prepared.type_map
        category_types = prepared.category_types
        sup_category_types = prepared.sup_category_types
        brand_vocab = prepared.brand_vocab
        generic_type_words = prepared.generic_type_words

        for item in items:
            code = str(item.get(code_key, "") or "").strip()
            code_upper = code.upper()
            code_lower = code.lower()
            self.codes.append(code)
            self.codes_upper.append(code_upper)
            self.codes_lower.append(code_lower)
            raw_desc = str(item.get("description", "") or "")
            raw_desc_lower = raw_desc.lower()
            self.desc_token_sets.append(set(_DESC_TOKEN_RE.findall(raw_desc_lower)))
            norm_search = normalize_for_search(raw_desc, config, _prepared=prepared)
            sig, tset, sset, bset, nset, aset, stset = normalize_for_grouping(norm_search, config, _prepared=prepared)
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

            sig_toks = sig.split()
            sig_tok_set = _freeze_or_empty(sig_toks)
            t_fs = _freeze_or_empty(tset)
            s_fs = _freeze_or_empty(sset)
            b_fs = _freeze_or_empty(bset)
            n_fs = _freeze_or_empty(nset)
            a_fs = _freeze_or_empty(aset)
            st_fs = _freeze_or_empty(stset)
            spec_set = _freeze_or_empty(t for t in a_fs if _SPEC_ALNUM_RE.match(t))
            model_set = _freeze_or_empty(t for t in a_fs if t not in generic_type_words and t not in spec_set)
            sc, sd, shca, sres = _compat_profile(sig_toks)
            alt_nb = tuple(
                t for t in sig_toks if t not in brand_vocab and t != code_lower and not _ALT_BOILERPLATE_RE.match(t)
            )
            ac, ad, ahca, ares = _compat_profile(alt_nb)

            self.search_texts.append(norm_search)
            self.group_sigs.append(sig)
            self.type_sets.append(t_fs)
            self.size_sets.append(s_fs)
            self.brand_sets.append(b_fs)
            self.num_sets.append(n_fs)
            self.alnum_sets.append(a_fs)
            self.strict_sets.append(st_fs)
            self.attr_keys.append(extract_attribute_key(item, raw_desc, norm_search, sig, nset, tset, type_map))
            self.sig_token_sets.append(sig_tok_set)
            self.size_num_keys.append((s_fs, n_fs))
            self.spec_alnum_sets.append(spec_set)
            self.model_alnum_sets.append(model_set)
            self.size_units.append(_freeze_or_empty(_size_unit(s) for s in s_fs))
            self.sig_conns.append(sc)
            self.sig_dirs.append(sd)
            self.sig_has_cable_or_adapter.append(shca)
            self.sig_res.append(sres)
            self.laptop_brands.append(_freeze_or_empty(sig_tok_set & _LAPTOP_ADAPTER_BRANDS))
            self.is_pwr.append(bool(sig_tok_set & {"adapter", "charger"}))
            self.has_hub_dock.append(bool(sig_tok_set & _HUB_DOCK_TOKENS))
            self.is_internal_drive_no_usb.append(
                ("hdd" in sig_tok_set or "ssd" in sig_tok_set) and not bool(sig_tok_set & _USB_DRIVE_TOKENS)
            )
            self.has_any_usb.append(any(t.startswith("usb") for t in sig_tok_set))
            self.alt_nb_has_min.append(len(alt_nb) >= 2)
            self.alt_nb_sets.append(_freeze_or_empty(alt_nb))
            self.alt_nb_joined.append(" ".join(alt_nb))
            self.alt_conns.append(ac)
            self.alt_dirs.append(ad)
            self.alt_has_cable_or_adapter.append(ahca)
            self.alt_res.append(ares)
            self.is_sku_code_eligible_for_desc.append(
                len(code_lower) >= 4
                and any(ch.isdigit() for ch in code_lower)
                and code_lower not in _GENERIC_STANDARD_CODES
            )


def _passes_compat_precomputed(
    a_conns: frozenset[str],
    a_dirs: frozenset[tuple[str, str]],
    a_has_ca: bool,
    a_res: frozenset[str],
    a_laptop_brands: frozenset[str],
    a_is_pwr: bool,
    a_all: frozenset[str],
    b_conns: frozenset[str],
    b_dirs: frozenset[tuple[str, str]],
    b_has_ca: bool,
    b_res: frozenset[str],
    b_laptop_brands: frozenset[str],
    b_is_pwr: bool,
    b_all: frozenset[str],
) -> bool:
    if (a_conns or ((a_has_ca or b_has_ca) and b_conns)) and a_conns != b_conns:
        return False
    if a_dirs and b_dirs and a_dirs != b_dirs:
        return False
    if a_is_pwr and "universal" not in a_all and "usb-c" not in a_all and a_laptop_brands:
        if b_laptop_brands != a_laptop_brands or "usb-c" in b_all or "gan" in b_all or "universal" in b_all:
            return False
    if b_is_pwr and "universal" not in b_all and "usb-c" not in b_all and b_laptop_brands:
        if a_laptop_brands != b_laptop_brands or "usb-c" in a_all or "gan" in a_all or "universal" in a_all:
            return False
    if a_res and b_res and a_res != b_res:
        return False
    return True


def _pair_match_score(
    ft_a: _FeatureTable,
    i: int,
    ft_b: _FeatureTable,
    j: int,
    threshold: int,
    brand_vocab: set[str] | frozenset[str],
    generic_type_words: set[str] | frozenset[str],
    allow_cross_brand: bool = False,
) -> float | None:
    """
    Return the similarity score (0-100) if item i in ft_a and item j in ft_b
    pass all grouping guardrails and meet the threshold (or omittable-word rule).
    Returns None if incompatible.
    """
    ak_a = ft_a.attr_keys[i]
    ak_b = ft_b.attr_keys[j]
    if ak_a is not None and ak_b is not None:
        if ak_a != ak_b:
            return None
        if allow_cross_brand:
            return 95.0

    size_a = ft_a.size_sets[i]
    size_b = ft_b.size_sets[j]
    if size_a != size_b:
        return None
    brand_a = ft_a.brand_sets[i]
    brand_b = ft_b.brand_sets[j]
    type_a = ft_a.type_sets[i]
    type_b = ft_b.type_sets[j]
    num_a = ft_a.num_sets[i]
    num_b = ft_b.num_sets[j]
    ti = ft_a.sig_token_sets[i]
    tj = ft_b.sig_token_sets[j]

    cross_brand_typed = bool(allow_cross_brand and brand_a != brand_b and type_a and type_b)
    if num_a != num_b:
        if not cross_brand_typed:
            return None
        # Switches / port counts and M.2 form factors (2230/2242/2280) must still match exact numbers
        if "switch" in ti or "switch" in tj or (_M2_NUM_TOKENS & (num_a | num_b)):
            return None

    alnum_a, alnum_b = ft_a.alnum_sets[i], ft_b.alnum_sets[j]
    alnum_compat_subset = False
    use_model_cache = generic_type_words is ft_a._generic_type_words and generic_type_words is ft_b._generic_type_words
    if cross_brand_typed:
        if ft_a.spec_alnum_sets[i] != ft_b.spec_alnum_sets[j]:
            return None
    elif alnum_a != alnum_b:
        if alnum_a and alnum_b and (alnum_a <= alnum_b or alnum_b <= alnum_a):
            adiff = alnum_a ^ alnum_b
            if use_model_cache:
                ashared = ft_a.model_alnum_sets[i] & ft_b.model_alnum_sets[j]
            else:
                ashared = {
                    t for t in (alnum_a & alnum_b) if t not in generic_type_words and not _SPEC_ALNUM_RE.match(t)
                }
            if ashared and all(len(t) >= 5 for t in ashared) and all(len(t) >= 5 for t in adiff):
                alnum_compat_subset = True
            else:
                return None
        else:
            return None

    if use_model_cache:
        model_alnums: set[str] | frozenset[str] = ft_a.model_alnum_sets[i] & ft_b.model_alnum_sets[j]
    else:
        model_alnums = {t for t in (alnum_a & alnum_b) if t not in generic_type_words and not _SPEC_ALNUM_RE.match(t)}
    strict_a = ft_a.strict_sets[i]
    strict_b = ft_b.strict_sets[j]
    if strict_a != strict_b:
        if not (model_alnums and (not strict_a or not strict_b)):
            return None
    if type_a and type_b and type_a != type_b:
        return None

    if len(ti) < 2 or len(tj) < 2:
        return None

    if not _passes_compat_precomputed(
        ft_a.sig_conns[i],
        ft_a.sig_dirs[i],
        ft_a.sig_has_cable_or_adapter[i],
        ft_a.sig_res[i],
        ft_a.laptop_brands[i],
        ft_a.is_pwr[i],
        ti,
        ft_b.sig_conns[j],
        ft_b.sig_dirs[j],
        ft_b.sig_has_cable_or_adapter[j],
        ft_b.sig_res[j],
        ft_b.laptop_brands[j],
        ft_b.is_pwr[j],
        tj,
    ):
        return None

    if brand_a != brand_b:
        if not allow_cross_brand:
            if brand_a and brand_b:
                return None
            shared = ti & tj
            distinctive = {t for t in (shared - size_a - generic_type_words) if not _SPEC_ALNUM_RE.match(t)}
            ino_i = ft_a.codes_lower[i]
            ino_j = ft_b.codes_lower[j]
            same_prefix = len(ino_i) >= 5 and len(ino_j) >= 5 and ino_i[:5] == ino_j[:5]
            if not (model_alnums or num_a or len(distinctive) >= 2 or (same_prefix and len(distinctive) >= 1)):
                return None
        else:
            # Brand-specific printer consumables (ink/toner/cartridge/drum) must not group across brands
            if (_CONSUMABLE_TOKENS & (ti | tj)) and brand_a and brand_b:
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
    if allow_cross_brand and brand_a != brand_b:
        ti_nb = [t for t in ft_a.group_sigs[i].split() if t not in brand_vocab]
        tj_nb = [t for t in ft_b.group_sigs[j].split() if t not in brand_vocab]
        if len(ti_nb) >= 2 and len(tj_nb) >= 2 and len(set(ti_nb) & set(tj_nb)) >= 2:
            nb_score = fuzz.token_sort_ratio(" ".join(ti_nb), " ".join(tj_nb))
            if nb_score >= threshold:
                return float(nb_score)
            nb_diff = set(ti_nb) ^ set(tj_nb)
            if nb_diff and nb_diff <= _OMITTABLE_GROUPING_WORDS:
                return float(max(nb_score, threshold))
            if type_a and type_b and size_a and len(set(ti_nb) & set(tj_nb)) >= 3:
                set_score = fuzz.token_set_ratio(" ".join(ti_nb), " ".join(tj_nb))
                if set_score >= 80:
                    return float(set_score)

    return None


def _norm_pair_upper(na: str, nb: str) -> tuple[str, str]:
    return (na, nb) if na <= nb else (nb, na)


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
    *,
    _ft: _FeatureTable | None = None,
    _prepared: _PreparedConfig | None = None,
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

    prepared = _prepared if _prepared is not None else _prepare_config(config)
    ft = _ft if _ft is not None else _FeatureTable(items, config, code_key="itemNo", _prepared=prepared)
    itemno_to_idx: dict[str, int] = {}
    for idx, item in enumerate(items):
        code_norm = ft.codes_upper[idx]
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
        (ft.codes_upper[idx] in normalized_oos)
        if normalized_oos is not None
        else is_out_of_stock_at_primary_supplier(items[idx])
        for idx in range(n)
    ]

    def is_blocked_by_volume(i: int, j: int) -> bool:
        if not (high_volume_flags[i] or high_volume_flags[j]):
            return False
        return not (oos_flags[i] or oos_flags[j])

    # Build neverGroup pair set
    never_pairs = prepared.never_pairs
    has_never = bool(never_pairs)
    codes_upper = ft.codes_upper

    def is_forbidden(i: int, j: int) -> bool:
        return has_never and _norm_pair_upper(codes_upper[i], codes_upper[j]) in never_pairs

    brand_vocab = prepared.brand_vocab
    generic_type_words = prepared.generic_type_words

    # Inverted index blocking on tokens >= 2 chars to keep clustering fast
    token_index: dict[str, list[int]] = defaultdict(list)
    for idx, sig_toks in enumerate(ft.sig_token_sets):
        for tok in sig_toks:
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
    eligible_codes_lower = {c for c in ft.codes_lower if len(c) >= 4}
    if eligible_codes_lower:
        desc_tok_to_indices: dict[str, list[int]] = defaultdict(list)
        for j, dtokens in enumerate(ft.desc_token_sets):
            for dtok in dtokens:
                if dtok in eligible_codes_lower:
                    desc_tok_to_indices[dtok].append(j)
        for i, ino in enumerate(ft.codes_lower):
            if len(ino) < 4:
                continue
            matches = desc_tok_to_indices.get(ino)
            if not matches:
                continue
            t_i = ft.type_sets[i]
            for j in matches:
                if i == j or is_blocked_by_volume(i, j) or is_forbidden(i, j):
                    continue
                t_j = ft.type_sets[j]
                if t_i and t_j and not (t_i & t_j):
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
    brand_vocab: set[str] | frozenset[str],
    threshold: int = 72,
) -> float | None:
    """
    Score a cross-brand supplier alternative (e.g. Winx/FSP/Lenovo 65W USB-C adapter
    for Port 65W USB-C adapter, or AOC 27" FHD monitor for Dell 27" FHD monitor)
    while blocking mismatched product types, conflicting wattages/capacities,
    mismatched connector sets, and reversed conversion directions.
    """
    cat_ak = ft_cat.attr_keys[i]
    sup_ak = ft_sup.attr_keys[j]
    if cat_ak is not None and sup_ak is not None:
        if cat_ak == sup_ak:
            return 95.0
        # An HDMI-to-VGA adapter with audio is a valid superset alternative for a no-audio adapter
        if cat_ak == ("adapter-dir", "hdmi-to-vga", False) and sup_ak == ("adapter-dir", "hdmi-to-vga", True):
            return 90.0
        # A higher-refresh monitor of matching size/resolution/panel is a valid OOS upgrade alternative
        if (
            len(cat_ak) == 6
            and len(sup_ak) == 6
            and cat_ak[0] == "monitor"
            and cat_ak[:5] == sup_ak[:5]
            and cat_ak[5] == "std-hz"
            and sup_ak[5] == "high-hz"
        ):
            return 90.0
        return None

    cat_type = ft_cat.type_sets[i]
    sup_type = ft_sup.type_sets[j]
    if cat_type and sup_type and cat_type != sup_type:
        return None
    if sup_type and not cat_type:
        # Don't suggest a typed item (e.g. monitor/printer) for an untyped item
        return None
    if ft_cat.strict_sets[i] != ft_sup.strict_sets[j]:
        return None
    cat_num = ft_cat.num_sets[i]
    sup_num = ft_sup.num_sets[j]
    if cat_num and not (cat_num <= sup_num):
        return None

    cat_specs = ft_cat.spec_alnum_sets[i]
    sup_specs = ft_sup.spec_alnum_sets[j]
    if cat_specs and sup_specs and cat_specs != sup_specs:
        return None

    # All catalog sizes (e.g. 65w, 27", 1tb) must appear in supplier sizes, without conflicting same-unit sizes
    cat_sizes = ft_cat.size_sets[i]
    sup_sizes = ft_sup.size_sets[j]
    if cat_sizes and not (cat_sizes <= sup_sizes):
        return None
    if cat_sizes and sup_sizes:
        extra_sizes = sup_sizes - cat_sizes
        if extra_sizes:
            cat_units = ft_cat.size_units[i]
            if any(_size_unit(s) in cat_units for s in extra_sizes):
                return None

    cat_all = ft_cat.sig_token_sets[i]
    sup_all = ft_sup.sig_token_sets[j]

    if brand_vocab is ft_cat._brand_vocab and brand_vocab is ft_sup._brand_vocab:
        cat_nb_set = ft_cat.alt_nb_sets[i]
        sup_nb_set = ft_sup.alt_nb_sets[j]
        if not ft_cat.alt_nb_has_min[i] or not ft_sup.alt_nb_has_min[j]:
            return None
        shared_nb = cat_nb_set & sup_nb_set
        if len(shared_nb) < 2:
            return None
        if not _passes_compat_precomputed(
            ft_cat.alt_conns[i],
            ft_cat.alt_dirs[i],
            ft_cat.alt_has_cable_or_adapter[i],
            ft_cat.alt_res[i],
            ft_cat.laptop_brands[i],
            ft_cat.is_pwr[i],
            cat_all,
            ft_sup.alt_conns[j],
            ft_sup.alt_dirs[j],
            ft_sup.alt_has_cable_or_adapter[j],
            ft_sup.alt_res[j],
            ft_sup.laptop_brands[j],
            ft_sup.is_pwr[j],
            sup_all,
        ):
            return None
        cat_res = ft_cat.alt_res[i]
        sup_res = ft_sup.alt_res[j]
        cat_nb_joined = ft_cat.alt_nb_joined[i]
        sup_nb_joined = ft_sup.alt_nb_joined[j]
    else:
        cat_code = ft_cat.codes_lower[i]
        sup_code = ft_sup.codes_lower[j]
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
        cat_nb_set = frozenset(cat_nb)
        sup_nb_set = frozenset(sup_nb)
        shared_nb = cat_nb_set & sup_nb_set
        if len(shared_nb) < 2:
            return None
        if not _passes_compatibility_guards(cat_nb, sup_nb, set(cat_all), set(sup_all)):
            return None
        cat_res = cat_nb_set & _RES_TOKENS
        sup_res = sup_nb_set & _RES_TOKENS
        cat_nb_joined = " ".join(cat_nb)
        sup_nb_joined = " ".join(sup_nb)

    # Internal drives (HDD/SSD) without USB must not match external USB drives
    if ft_cat.is_internal_drive_no_usb[i] and ft_sup.has_any_usb[j]:
        return None

    if ("monitor" in cat_all or "monitor" in sup_all) and ((cat_res and not sup_res) or (sup_res and not cat_res)):
        return None

    if ft_cat.has_hub_dock[i] != ft_sup.has_hub_dock[j]:
        if "adapter" in cat_all or "cable" in cat_all or "adapter" in sup_all or "cable" in sup_all:
            return None

    set_score = float(fuzz.token_set_ratio(cat_nb_joined, sup_nb_joined))
    coverage = 100.0 * len(shared_nb) / len(cat_nb_set)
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


class SupplierMatchIndex:
    """Reusable precomputed feature table and inverted indexes for supplier feed items."""

    def __init__(
        self,
        supplier_items: list[dict[str, Any]],
        config: dict[str, Any],
        *,
        _prepared: _PreparedConfig | None = None,
    ) -> None:
        prepared = _prepared if _prepared is not None else _prepare_config(config)
        self.supplier_items = supplier_items
        self.prepared = prepared
        self.ft_sup = _FeatureTable(supplier_items, config, code_key="sku", _prepared=prepared)
        self.sku_index: dict[str, list[int]] = defaultdict(list)
        self.norm_sku_index: dict[str, list[int]] = defaultdict(list)
        self.ugreen_5d_index: dict[str, list[int]] = defaultdict(list)
        self.sup_token_index: dict[str, list[int]] = defaultdict(list)
        self.sup_attr_index: dict[tuple[Any, ...], list[int]] = defaultdict(list)
        self.sup_size_num_index: dict[tuple[frozenset[str], frozenset[str]], list[int]] = defaultdict(list)
        self.sup_desc_token_index: dict[str, list[int]] = defaultdict(list)
        self.sup_in_stock_mask: list[bool] = []
        self.sup_sort_prices: list[float] = []
        self.max_bucket = max(80, int(len(supplier_items) * 0.20))

        ft_sup = self.ft_sup
        for j, s_item in enumerate(supplier_items):
            sku = str(s_item.get("sku", "") or "").strip().upper()
            vcode = str(s_item.get("vendorCode", "") or "").strip().upper()
            s_desc_lower = str(s_item.get("description", "") or "").lower()
            s_brand_lower = str(s_item.get("brand", "") or "").lower()
            is_ugreen_sup = (
                "ugreen" in s_desc_lower or "ugreen" in s_brand_lower or sku.startswith("UG") or vcode.startswith("UG")
            )

            for raw_code in (sku, vcode) if vcode != sku else (sku,):
                if len(raw_code) >= 3:
                    self.sku_index[raw_code].append(j)
                for var in _normalized_sku_variants(raw_code, is_catalog=False):
                    self.norm_sku_index[var].append(j)
                if is_ugreen_sup:
                    m_ug = _UG_SUP_5D_RE.match(raw_code)
                    if m_ug:
                        self.ugreen_5d_index[m_ug.group(1)].append(j)

            for tok in ft_sup.sig_token_sets[j]:
                if len(tok) >= 2:
                    self.sup_token_index[tok].append(j)
            ak = ft_sup.attr_keys[j]
            if ak is not None:
                self.sup_attr_index[ak].append(j)
            self.sup_size_num_index[ft_sup.size_num_keys[j]].append(j)
            for dtok in ft_sup.desc_token_sets[j]:
                if len(dtok) >= 4 and any(ch.isdigit() for ch in dtok) and dtok not in _GENERIC_STANDARD_CODES:
                    self.sup_desc_token_index[dtok].append(j)

            s_qty = s_item.get("stockQty")
            self.sup_in_stock_mask.append(s_qty is not None and s_qty > 0)
            s_price = s_item.get("price")
            self.sup_sort_prices.append(float(s_price) if s_price is not None else float("inf"))

        # Release temporary per-item structures already folded into inverted indexes
        ft_sup.desc_token_sets.clear()
        ft_sup.size_num_keys.clear()


_SUPPLIER_INDEX_CACHE_MAX = 4
_SUPPLIER_INDEX_CACHE_LOCK = threading.RLock()
_SUPPLIER_INDEX_CACHE: OrderedDict[tuple[Any, ...], SupplierMatchIndex] = OrderedDict()


def invalidate_supplier_index_cache() -> None:
    """Clear cached cross-request supplier matching indexes."""
    with _SUPPLIER_INDEX_CACHE_LOCK:
        _SUPPLIER_INDEX_CACHE.clear()


def get_or_build_supplier_match_index(
    supplier_items: list[dict[str, Any]],
    config: dict[str, Any],
    *,
    cache_key: tuple[Any, ...] | None = None,
    _prepared: _PreparedConfig | None = None,
) -> SupplierMatchIndex:
    """Return a cached SupplierMatchIndex for cache_key, or build a fresh one when unkeyed."""
    if cache_key is not None:
        with _SUPPLIER_INDEX_CACHE_LOCK:
            cached = _SUPPLIER_INDEX_CACHE.get(cache_key)
            if cached is not None:
                _SUPPLIER_INDEX_CACHE.move_to_end(cache_key)
                return cached
    index = SupplierMatchIndex(supplier_items, config, _prepared=_prepared)
    if cache_key is not None:
        with _SUPPLIER_INDEX_CACHE_LOCK:
            _SUPPLIER_INDEX_CACHE[cache_key] = index
            _SUPPLIER_INDEX_CACHE.move_to_end(cache_key)
            while len(_SUPPLIER_INDEX_CACHE) > _SUPPLIER_INDEX_CACHE_MAX:
                _SUPPLIER_INDEX_CACHE.popitem(last=False)
    return index


def _finalize_item_matches(
    c_item: dict[str, Any],
    c_cost: float,
    c_supplier: str,
    supplier_items: list[dict[str, Any]],
    matched_map: dict[int, tuple[str, int]],
    exact_spec_sup_indices: set[int],
    max_matches_per_item: int,
) -> None:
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


def _find_and_attach_alternatives(
    c_item: dict[str, Any],
    i: int,
    c_cost: float,
    c_supplier: str,
    ft_cat: _FeatureTable,
    sup_idx: SupplierMatchIndex,
    matched_map: dict[int, tuple[str, int]],
    exact_spec_sup_indices: set[int],
    cand_indices: set[int],
    max_matches_per_item: int,
    *,
    always_finalize: bool,
) -> None:
    ft_sup = sup_idx.ft_sup
    supplier_items = sup_idx.supplier_items
    sup_in_stock_mask = sup_idx.sup_in_stock_mask
    sup_sort_prices = sup_idx.sup_sort_prices
    sup_codes_upper = ft_sup.codes_upper
    never_pairs = sup_idx.prepared.never_pairs
    has_never = bool(never_pairs)
    brand_vocab = sup_idx.prepared.brand_vocab
    c_code = ft_cat.codes_upper[i]

    alt_candidates: list[tuple[int, float]] = []
    for j in cand_indices:
        if not sup_in_stock_mask[j] or j in matched_map:
            continue
        if has_never and _norm_pair_upper(c_code, sup_codes_upper[j]) in never_pairs:
            continue
        alt_score = _alternative_match_score(ft_cat, i, ft_sup, j, brand_vocab)
        if alt_score is not None:
            alt_candidates.append((j, alt_score))

    if alt_candidates:
        # Keep up to 25 best-priced in-stock alternatives per item
        alt_candidates.sort(key=lambda pair: (sup_sort_prices[pair[0]], -pair[1]))
        for j, alt_score in alt_candidates[:25]:
            matched_map[j] = ("alternative", round(alt_score))
        _finalize_item_matches(
            c_item,
            c_cost,
            c_supplier,
            supplier_items,
            matched_map,
            exact_spec_sup_indices,
            max_matches_per_item,
        )
    elif always_finalize:
        _finalize_item_matches(
            c_item,
            c_cost,
            c_supplier,
            supplier_items,
            matched_map,
            exact_spec_sup_indices,
            max_matches_per_item,
        )


def populate_alternatives_for_items(
    catalog_items: list[dict[str, Any]],
    item_indices: list[int],
    ft_cat: _FeatureTable,
    sup_idx: SupplierMatchIndex,
    match_states: list[tuple[dict[int, tuple[str, int]], set[int], set[int]]],
    *,
    max_matches_per_item: int = 25,
) -> None:
    """Attach cross-brand alternatives for selected catalog items reusing Pass 1 match state."""
    for i in item_indices:
        c_item = catalog_items[i]
        c_cost = float(c_item.get("cost") or 0.0)
        c_supplier = str(c_item.get("supplier", "") or "")
        matched_map, exact_spec_sup_indices, cand_indices = match_states[i]
        _find_and_attach_alternatives(
            c_item,
            i,
            c_cost,
            c_supplier,
            ft_cat,
            sup_idx,
            matched_map,
            exact_spec_sup_indices,
            cand_indices,
            max_matches_per_item,
            always_finalize=False,
        )


def match_catalog_to_supplier_items(
    catalog_items: list[dict[str, Any]],
    supplier_items: list[dict[str, Any]],
    config: dict[str, Any],
    threshold: int = 89,
    max_matches_per_item: int = 25,
    include_alternatives: bool = True,
    *,
    _ft_cat: _FeatureTable | None = None,
    _supplier_index: SupplierMatchIndex | None = None,
    _prepared: _PreparedConfig | None = None,
    _match_state_out: list[tuple[dict[int, tuple[str, int]], set[int], set[int]]] | None = None,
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

    sup_idx = (
        _supplier_index
        if _supplier_index is not None
        else SupplierMatchIndex(supplier_items, config, _prepared=_prepared)
    )
    prepared = sup_idx.prepared if _prepared is None else _prepared
    ft_cat = (
        _ft_cat if _ft_cat is not None else _FeatureTable(catalog_items, config, code_key="itemNo", _prepared=prepared)
    )
    ft_sup = sup_idx.ft_sup
    sup_items = sup_idx.supplier_items
    brand_vocab = prepared.brand_vocab
    generic_type_words = prepared.generic_type_words
    sku_index = sup_idx.sku_index
    norm_sku_index = sup_idx.norm_sku_index
    ugreen_5d_index = sup_idx.ugreen_5d_index
    sup_token_index = sup_idx.sup_token_index
    sup_attr_index = sup_idx.sup_attr_index
    sup_size_num_index = sup_idx.sup_size_num_index
    sup_desc_token_index = sup_idx.sup_desc_token_index
    sup_codes_upper = ft_sup.codes_upper
    max_bucket = sup_idx.max_bucket
    never_pairs = prepared.never_pairs
    has_never = bool(never_pairs)
    always_peers = prepared.always_peers

    for i, c_item in enumerate(catalog_items):
        c_code = ft_cat.codes_upper[i]
        c_cost = float(c_item.get("cost") or 0.0)
        c_supplier = str(c_item.get("supplier", "") or "")
        matched_map: dict[int, tuple[str, int]] = {}  # sup_idx -> (matchType, score)
        exact_spec_sup_indices: set[int] = set()

        # 1) Exact SKU / vendorCode match + normalized SKU, UGREEN 5-digit ID, and alwaysGroup match
        if len(c_code) >= 3:
            exact_hits = sku_index.get(c_code)
            if exact_hits:
                for j in exact_hits:
                    matched_map[j] = ("exact", 100)
        for var in _normalized_sku_variants(c_code, is_catalog=True):
            norm_hits = norm_sku_index.get(var)
            if norm_hits:
                for j in norm_hits:
                    matched_map.setdefault(j, ("exact", 100))
        m_ug_cat = _UG_CAT_5D_RE.match(c_code)
        if m_ug_cat:
            ug_hits = ugreen_5d_index.get(m_ug_cat.group(1))
            if ug_hits:
                for j in ug_hits:
                    matched_map.setdefault(j, ("exact", 100))
        peers = always_peers.get(c_code)
        if peers:
            for peer_code in peers:
                peer_hits = sku_index.get(peer_code)
                if not peer_hits:
                    continue
                for j in peer_hits:
                    if not has_never or _norm_pair_upper(c_code, sup_codes_upper[j]) not in never_pairs:
                        matched_map.setdefault(j, ("exact", 100))

        # 2) Fuzzy description match via supplier inverted index
        cand_indices: set[int] = set()
        cat_ak = ft_cat.attr_keys[i]
        if cat_ak is not None:
            ak_bucket = sup_attr_index.get(cat_ak)
            if ak_bucket:
                cand_indices.update(ak_bucket)
        for tok in ft_cat.sig_token_sets[i]:
            if len(tok) < 2:
                continue
            bucket = sup_token_index.get(tok)
            if bucket and len(bucket) <= max_bucket:
                cand_indices.update(bucket)

        # Exact (size_set, num_set) match is mandatory when allow_cross_brand=False
        sn_bucket = sup_size_num_index.get(ft_cat.size_num_keys[i])
        if sn_bucket and cand_indices:
            if len(sn_bucket) <= len(cand_indices):
                for j in sn_bucket:
                    if j not in cand_indices or j in matched_map:
                        continue
                    if has_never and _norm_pair_upper(c_code, sup_codes_upper[j]) in never_pairs:
                        continue
                    score = _pair_match_score(ft_cat, i, ft_sup, j, threshold, brand_vocab, generic_type_words)
                    if score is not None:
                        matched_map[j] = ("fuzzy", round(score))
                        if _is_exact_brand_and_spec_match(ft_cat, i, ft_sup, j, score):
                            exact_spec_sup_indices.add(j)
            else:
                sn_set = set(sn_bucket)
                for j in cand_indices:
                    if j not in sn_set or j in matched_map:
                        continue
                    if has_never and _norm_pair_upper(c_code, sup_codes_upper[j]) in never_pairs:
                        continue
                    score = _pair_match_score(ft_cat, i, ft_sup, j, threshold, brand_vocab, generic_type_words)
                    if score is not None:
                        matched_map[j] = ("fuzzy", round(score))
                        if _is_exact_brand_and_spec_match(ft_cat, i, ft_sup, j, score):
                            exact_spec_sup_indices.add(j)

        # 3) ItemNo-in-supplier-description (for >= 4-char model/SKU codes containing a digit, excluding generic standards)
        if ft_cat.is_sku_code_eligible_for_desc[i]:
            desc_bucket = sup_desc_token_index.get(ft_cat.codes_lower[i])
            if desc_bucket:
                cat_type = ft_cat.type_sets[i]
                for j in desc_bucket:
                    if j in matched_map:
                        continue
                    if has_never and _norm_pair_upper(c_code, sup_codes_upper[j]) in never_pairs:
                        continue
                    sup_type = ft_sup.type_sets[j]
                    if cat_type and sup_type and not (cat_type & sup_type):
                        continue
                    matched_map[j] = ("fuzzy", 95)
                    if _is_exact_brand_and_spec_match(ft_cat, i, ft_sup, j, 95.0, via_itemno_in_desc=True):
                        exact_spec_sup_indices.add(j)

        if _match_state_out is not None:
            _match_state_out.append((matched_map, exact_spec_sup_indices, cand_indices))

        # 4) Cross-brand in-stock alternatives (same product type & specs, different brand)
        if include_alternatives:
            _find_and_attach_alternatives(
                c_item,
                i,
                c_cost,
                c_supplier,
                ft_cat,
                sup_idx,
                matched_map,
                exact_spec_sup_indices,
                cand_indices,
                max_matches_per_item,
                always_finalize=True,
            )
        else:
            _finalize_item_matches(
                c_item,
                c_cost,
                c_supplier,
                sup_items,
                matched_map,
                exact_spec_sup_indices,
                max_matches_per_item,
            )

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
        self._prepared = _prepare_config(config)
        self.ft_cat = _FeatureTable(catalog_items, config, code_key="itemNo", _prepared=self._prepared)
        self.brand_vocab = self._prepared.brand_vocab
        self.generic_type_words = self._prepared.generic_type_words

        self.never_pairs = self._prepared.never_pairs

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
        brand_lower = str(sup_item.get("brand", "") or "").lower()
        is_ugreen_sup = (
            "ugreen" in desc_lower or "ugreen" in brand_lower or sku.startswith("UG") or vcode.startswith("UG")
        )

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
        ft_cand = _FeatureTable(candidates, self.config, code_key="sku", _prepared=self._prepared)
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

    chunk_size = max(limit * 3, 150)
    kept_pool: list[tuple[int, str, dict[str, Any]]] = []
    for start in range(0, len(stage1), chunk_size):
        chunk = stage1[start : start + chunk_size]
        fuzzy_excluded = ctx.find_fuzzy_matched_indices([it for _, _, it in chunk], threshold=threshold)
        for idx, entry in enumerate(chunk):
            if idx not in fuzzy_excluded:
                kept_pool.append(entry)

    total_matches = len(kept_pool)
    truncated = total_matches > limit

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
