"""Per-category Fincon Accounting description template engine and category inference."""

from __future__ import annotations

import re
from typing import Any

from app.description_matcher import load_dictionary, normalize_for_search

_ASCII_MAP = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u00a0": " ",
        "\u2122": "",
        "\u00ae": "",
        "\u00a9": "",
        "\u00d7": "x",
        "\u2022": " ",
        "\u2026": "...",
    }
)

_TYPE_TO_FINCON_CAT: dict[str, str] = {
    "flashdrive": "FD",
    "microsd": "SD",
    "sdcard": "SD",
    "compactflash": "SD",
    "enclosure": "ENC",
    "ssd": "SSD",
    "hdd": "HDD",
    "ram": "MEM",
    "monitor": "MON",
    "notebook": "LAP",
    "desktop": "DTP",
    "backpack": "BAG",
    "sleeve": "BAG",
    "toploader": "BAG",
    "switch": "NCS",
    "router": "NCR",
    "access-point": "NC",
    "mouse": "MSW",
    "keyboard": "KB",
    "headset": "HS",
    "psu": "PSU",
    "ups": "UPS",
    "ups-battery": "BAT",
    "powerbank": "UPS",
    "toner": "TON",
    "ink": "CHP",
    "printer": "PRC",
    "speaker": "SP",
    "webcam": "CAM",
    "cooler": "FCP",
    "fan": "FAN",
    "gpu": "GRA",
    "motherboard": "MB",
    "cpu": "CPU",
    "case": "CS",
    "hub": "HUB",
    "adapter": "ADA",
    "cable": "CAB",
}

_CAP_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:TB|GB|MB))\b", re.IGNORECASE)
_INCH_RE = re.compile(r'\b(\d{1,2}(?:\.\d+)?)\s*(?:"|\'\'|inch(?:es)?\b)', re.IGNORECASE)
_LEN_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:m|meter|meters|metre|metres)\b", re.IGNORECASE)
_CM_LEN_RE = re.compile(r"\b(\d+)\s*cm\b", re.IGNORECASE)
_WATT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*w\b", re.IGNORECASE)
_VA_MAH_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*(?:k?va|mah|wh|ah|kw))\b", re.IGNORECASE)
_FAN_MM_RE = re.compile(r"\b(80|90|92|120|140|240|280|360|420)\s*mm\b", re.IGNORECASE)
_PORT_RE = re.compile(r"\b0?(\d{1,2})[-\s]?ports?\b", re.IGNORECASE)
_DDR_RE = re.compile(r"\b(ddr[345])\b", re.IGNORECASE)
_RAM_SPEED_RE = re.compile(
    r"\b(1333|1600|2133|2400|2666|3000|3200|3600|4800|5200|5600|6000|6400)\s*(?:mhz|mt/s|hz|mz)?\b", re.IGNORECASE
)
_REFRESH_RE = re.compile(r"\b(\d{2,3})\s*hz\b", re.IGNORECASE)
_RES_RE = re.compile(r"\b(1080p|1440p|2160p|4k|8k|16k|fhd|qhd|uhd|uwqhd|hd\+?|\d{3,4}x\d{3,4})\b", re.IGNORECASE)
_WIFI_RE = re.compile(r"\b((?:ax|ac|be)\d{3,4})\b", re.IGNORECASE)
_CAT_CABLE_RE = re.compile(r"\b(cat\s*[5678][ae]?)\b", re.IGNORECASE)
_CPU_RE = re.compile(
    r"\b((?:core\s*)?(?:i[3579]|r[3579]|ryzen\s*[3579]|u[579]|n\d{3,4})(?:[-\s]?\d{3,5}[a-z]{0,2})?)\b", re.IGNORECASE
)
_GPU_RE = re.compile(r"\b((?:rtx|gtx|rx|arc)\s*[a-z]?\d{3,4}(?:\s*(?:ti|super|xt|xtx|oc))?)\b", re.IGNORECASE)
_CHIPSET_RE = re.compile(r"\b([abxhz]\d{3}m?(?:-[a-z0-9]+)?)\b", re.IGNORECASE)
_SOCKET_RE = re.compile(r"\b(am[45]|lga\s*\d{4})\b", re.IGNORECASE)
_CORES_RE = re.compile(r"\b(\d{1,2}c/\d{1,2}t|\d{1,2}[-\s]?core)\b", re.IGNORECASE)
_CLOCK_RE = re.compile(r"\b(\d(?:\.\d+)?\s*ghz)\b", re.IGNORECASE)
_WEIGHT_KG_RE = re.compile(r"\b(\d+(?:\.\d+)?\s*kg)\b", re.IGNORECASE)

_COLOR_ALIASES = {
    "black": "BLACK",
    "bk": "BLACK",
    "blk": "BLACK",
    "white": "WHITE",
    "wh": "WHITE",
    "wht": "WHITE",
    "grey": "GREY",
    "gray": "GREY",
    "gry": "GREY",
    "silver": "SILVER",
    "slv": "SILVER",
    "blue": "BLUE",
    "blu": "BLUE",
    "red": "RED",
    "rd": "RED",
    "green": "GREEN",
    "pink": "PINK",
    "gold": "GOLD",
    "orange": "ORANGE",
    "purple": "PURPLE",
    "yellow": "YELLOW",
    "cyan": "CYAN",
    "magenta": "MAGENTA",
    "tri-color": "TRI-COLOR",
    "tri-colour": "TRI-COLOR",
    "colour": "COLOUR",
    "color": "COLOUR",
}

_STOP_MODEL_WORDS = frozenset(
    {
        "WITH",
        "FOR",
        "AND",
        "THE",
        "IN",
        "TO",
        "OF",
        "ON",
        "AT",
        "BY",
        "FROM",
        "INTERNAL",
        "EXTERNAL",
        "PORTABLE",
        "DESKTOP",
        "NOTEBOOK",
        "LAPTOP",
        "DRIVE",
        "DISK",
        "CARD",
        "MEMORY",
        "SOLID",
        "STATE",
        "HARD",
        "MONITOR",
        "SCREEN",
        "DISPLAY",
        "GAMING",
        "WIRELESS",
        "WIRED",
        "CORDED",
        "BLUETOOTH",
        "SWITCH",
        "ROUTER",
        "ACCESS",
        "POINT",
        "CABLE",
        "ADAPTER",
        "ADAPTOR",
        "CHARGER",
        "POWER",
        "SUPPLY",
        "CASE",
        "CHASSIS",
        "COOLER",
        "FAN",
        "KEYBOARD",
        "MOUSE",
        "HEADSET",
        "CARTRIDGE",
        "TONER",
        "INK",
        "PRINTER",
        "BACKPACK",
        "SLEEVE",
        "TOPLOADER",
        "BAG",
        "ENCLOSURE",
        "FILAMENT",
        "ORIGINAL",
        "GENERIC",
        "SERIES",
        "EDITION",
        "PRO",
        "PLUS",
        "GEN",
        "INCH",
        "INCHES",
        "OPTICAL",
    }
)


_FILAMENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("PLA+", re.compile(r"(?<![a-z0-9])pla\+(?![a-z0-9])")),
    ("PLA", re.compile(r"\bpla\b")),
    ("PETG", re.compile(r"\bpetg\b")),
    ("ABS", re.compile(r"\babs\b")),
    ("TPU", re.compile(r"\btpu\b")),
)


def _has_word(text: str, words_pattern: str) -> bool:
    """Return True if any whole-word alternation in words_pattern matches text."""
    return bool(re.search(rf"\b(?:{words_pattern})\b", text))


def sanitize_fincon_ascii(text: str) -> str:
    """Normalize text to clean cp1252-safe ASCII uppercase-ready characters."""
    if not text:
        return ""
    cleaned = text.translate(_ASCII_MAP)
    cleaned = re.sub(r"[\x00-\x1f\x7f]+", " ", cleaned)
    cleaned = cleaned.encode("cp1252", errors="ignore").decode("cp1252")
    return re.sub(r"\s+", " ", cleaned).strip()


def infer_fincon_category(
    item_cat: str | None,
    raw_desc: str,
    xml_category: str | None = None,
    config: dict[str, Any] | None = None,
    default_category: str = "",
) -> str:
    """Resolve a <=3 char Fincon CAT code from item cat, XML category, and description."""
    cat_clean = sanitize_fincon_ascii(item_cat or "").upper()
    if cat_clean and cat_clean not in {"-", "—", "NONE", "N/A"} and len(cat_clean) <= 3:
        return cat_clean

    cfg = config or load_dictionary()
    sup_cat_types = cfg.get("supplierCategoryTypes", {})
    sup_cat_l = sanitize_fincon_ascii(xml_category or "").lower()
    desc_l = sanitize_fincon_ascii(raw_desc).lower()

    if sup_cat_l:
        for pat, canonical_type in sup_cat_types.items():
            if pat.lower() in sup_cat_l:
                mapped = _TYPE_TO_FINCON_CAT.get(canonical_type)
                if mapped:
                    if mapped == "HDD" and ("external" in desc_l or "portable" in desc_l or "external" in sup_cat_l):
                        return "EXT"
                    if mapped == "SSD" and (
                        "external" in desc_l or "portable" in desc_l or "portable-ssd" in sup_cat_l
                    ):
                        return "EXT"
                    return mapped

    # Hardware keyword heuristics matching STOCKLEVELINFO.TXT categories
    if _has_word(desc_l, "enclosures?"):
        return "ENC"
    if _has_word(desc_l, r"flash\s*drives?|pendrives?|thumbdrives?"):
        return "FD"
    if _has_word(desc_l, r"micro\s*sd(?:hc|xc)?|sd\s*cards?|sdhc|sdxc"):
        return "SD"
    if _has_word(desc_l, "nvme|ssd"):
        return "EXT" if _has_word(desc_l, "external|portable") else "SSD"
    if _has_word(desc_l, r"hard\s*drives?|hdd"):
        return "EXT" if _has_word(desc_l, "external|portable") else "HDD"
    if _DDR_RE.search(desc_l) and not _has_word(desc_l, r"gpu|gddr\d*|graphics|notebooks?|laptops?|motherboards?"):
        return "MEM"
    if _has_word(desc_l, "monitors?") or (_has_word(desc_l, "display") and _INCH_RE.search(desc_l)):
        return "MON"
    if _has_word(desc_l, "notebooks?|laptops?"):
        if _has_word(desc_l, "chargers?|adapters?|adaptors?"):
            return "PSL"
        if _has_word(desc_l, "backpacks?|sleeves?|toploaders?|bags?"):
            return "BAG"
        return "LAP"
    if _has_word(desc_l, "backpacks?|sleeves?|toploaders?"):
        return "BAG"
    if _has_word(desc_l, "switch(?:es)?") and (
        _has_word(desc_l, "ports?|gigabit") or bool(re.search(r"\bpoe\+?(?![a-z0-9])", desc_l))
    ):
        return "NCS"
    if _has_word(desc_l, "routers?"):
        return "NCR"
    if _has_word(desc_l, r"access\s+points?|mesh"):
        return "NC"
    if _has_word(desc_l, r"power\s*banks?|powerbanks?|(?:mini[-\s]?)?ups"):
        return "UPS"
    if _has_word(desc_l, r"psu|power\s+supply"):
        return "PSU"
    if _has_word(desc_l, r"cat\s*[567][ae]?"):
        return "CNC"
    if _has_word(desc_l, "hdmi") and _has_word(desc_l, "cables?"):
        return "CVG"
    if _has_word(desc_l, r"usb-c\s+to\s+usb-c|type-c\s+to\s+type-c|type\s+c\s+to\s+c"):
        return "CUC"
    if _has_word(desc_l, "cables?") and _has_word(desc_l, r"usb[-\w]*"):
        return "CUS"
    if _has_word(desc_l, "cables?"):
        return "CAB"
    if _has_word(desc_l, "mouse|mice"):
        if _has_word(desc_l, "gaming"):
            return "MSG"
        if _has_word(desc_l, r"wireless|bluetooth|2\.4ghz"):
            return "MSW"
        return "MS"
    if _has_word(desc_l, "keyboards?"):
        if _has_word(desc_l, "mouse|mice|combo"):
            return "KBC"
        if _has_word(desc_l, "gaming"):
            return "KBG"
        return "KB"
    if _has_word(desc_l, "headsets?|earphones?|earbuds|buds"):
        return "HSG" if _has_word(desc_l, "gaming") else "HS"
    if _has_word(desc_l, "toners?"):
        return "TON"
    if _has_word(desc_l, "ink|cartridges?"):
        return (
            "CHP"
            if _has_word(desc_l, "hp")
            else "CCN"
            if _has_word(desc_l, "canon")
            else "CEP"
            if _has_word(desc_l, "epson")
            else "CHP"
        )
    if _has_word(desc_l, "printers?"):
        return "PRC"
    if _has_word(desc_l, "filaments?"):
        return "PR"
    if _has_word(desc_l, "motherboards?"):
        return "MB"
    if _has_word(desc_l, "graphics") or _GPU_RE.search(desc_l):
        return "GRA"
    if _has_word(desc_l, r"chassis|mid[-\s]?tower"):
        return "CS"
    if _has_word(desc_l, r"(?:liquid|air|cpu)\s+coolers?"):
        return "FCP"
    if _has_word(desc_l, "fans?"):
        return "FAN"
    if _has_word(desc_l, "webcams?"):
        return "CAM"
    if _has_word(desc_l, "speakers?|soundbars?"):
        return "SP"
    if _has_word(desc_l, "hubs?"):
        return "HUB"
    if _has_word(desc_l, "adapters?|adaptors?"):
        return "ADA"

    fallback = sanitize_fincon_ascii(default_category).upper()[:3]
    return fallback


def extract_normalized_brand(
    raw_desc: str,
    explicit_brand: str | None = None,
    config: dict[str, Any] | None = None,
) -> str:
    """Return canonical uppercase brand token from explicit_brand or normalized description."""
    cfg = config or load_dictionary()
    brand_tokens = {b.lower() for b in cfg.get("brandTokens", [])}

    if explicit_brand:
        norm_explicit = normalize_for_search(sanitize_fincon_ascii(explicit_brand), cfg)
        for tok in norm_explicit.split():
            if tok in brand_tokens:
                return tok.upper()
        cleaned = sanitize_fincon_ascii(explicit_brand).strip().upper()
        if cleaned:
            return cleaned

    norm_desc = normalize_for_search(sanitize_fincon_ascii(raw_desc), cfg)
    tokens = norm_desc.split()
    for i, tok in enumerate(tokens):
        if tok not in brand_tokens:
            continue
        if tok == "port":
            prev = tokens[i - 1] if i > 0 else ""
            if prev.isdigit() or prev in {"display", "multi", "single", "dual"}:
                continue
        return tok.upper()
    return ""


def _extract_brand(desc_clean: str, explicit_brand: str | None, brand_tokens: set[str]) -> str:
    if explicit_brand and sanitize_fincon_ascii(explicit_brand):
        return sanitize_fincon_ascii(explicit_brand).upper()

    tokens = re.findall(r"[A-Za-z0-9\-]+", desc_clean)
    for i, tok in enumerate(tokens):
        low = tok.lower()
        if low not in brand_tokens:
            continue
        # Guard "port" when used as "<N> port" / "ports" / "displayport" / "portable"
        if low == "port":
            prev = tokens[i - 1].lower() if i > 0 else ""
            if prev.isdigit() or prev in {"display", "multi", "single", "dual"}:
                continue
        return tok.upper()
    return ""


def _extract_connectors(desc_l: str) -> str:
    m = re.search(
        r"\b(usb[-\s]?c|type[-\s]?c|usb[-\s]?a|usb|hdmi|displayport|dp|vga|dvi|lightning|3\.5mm|rca|sata|micro[-\s]?usb|mini[-\s]?dp|mini[-\s]?hdmi)\s*(?:to|/|->|-)\s*(usb[-\s]?c|type[-\s]?c|usb[-\s]?a|usb|hdmi|displayport|dp|vga|dvi|lightning|3\.5mm|rca|sata|micro[-\s]?usb|rj45)\b",
        desc_l,
    )
    if m:
        left = m.group(1).upper().replace("TYPE C", "TYPE-C").replace("DISPLAYPORT", "DP")
        right = m.group(2).upper().replace("TYPE C", "TYPE-C").replace("DISPLAYPORT", "DP")
        return f"{left} TO {right}"
    for kw_pat, label in (
        (r"usb-c", "TYPE-C"),
        (r"type-c", "TYPE-C"),
        (r"type\s+c", "TYPE-C"),
        (r"hdmi", "HDMI"),
        (r"displayport", "DP"),
        (r"vga", "VGA"),
        (r"lightning", "LIGHTNING"),
        (r"3\.5mm", "3.5MM"),
        (r"usb3(?:\.\d+)?", "USB3"),
        (r"usb\s+3(?:\.\d+)?", "USB3"),
        (r"usb\d*", "USB"),
    ):
        if _has_word(desc_l, kw_pat):
            return label
    return ""


def extract_description_slots(
    raw_desc: str,
    brand: str | None = None,
    cat: str = "",
    config: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Extract normalized specification slots from a product description."""
    cfg = config or load_dictionary()
    cleaned = sanitize_fincon_ascii(raw_desc)
    norm = normalize_for_search(cleaned, cfg)
    norm_tokens = set(norm.split())
    desc_l = cleaned.lower()
    brand_tokens = {b.lower() for b in cfg.get("brandTokens", [])}

    brand_val = _extract_brand(cleaned, brand, brand_tokens)

    # Capacities (separate RAM vs storage when both appear on laptops/desktops)
    caps = [re.sub(r"\s+", "", m.upper()) for m in _CAP_RE.findall(cleaned)]
    capacity = caps[0] if caps else ""
    ram = ""
    storage = ""
    if len(caps) >= 2:
        ram = caps[0]
        storage = caps[1]
    elif len(caps) == 1:
        if cat in {"LAP", "DTP", "REF", "PBB"}:
            ram = caps[0]
        else:
            capacity = caps[0]

    inch_m = _INCH_RE.search(cleaned)
    screen_size = f'{inch_m.group(1)}"' if inch_m else ""

    len_m = _LEN_RE.search(cleaned)
    cm_m = _CM_LEN_RE.search(cleaned) if not len_m else None
    length = f"{len_m.group(1).upper()}M" if len_m else (f"{cm_m.group(1)}CM" if cm_m else "")

    watt_m = _WATT_RE.search(cleaned)
    wattage = f"{watt_m.group(1)}W" if watt_m else ""

    va_m = _VA_MAH_RE.search(cleaned)
    va_or_mah = re.sub(r"\s+", "", va_m.group(1).upper()) if va_m else ""

    fan_m = _FAN_MM_RE.search(cleaned)
    fan_size = f"{fan_m.group(1)}MM" if fan_m else ""

    port_m = _PORT_RE.search(cleaned)
    ports = (
        f"{int(port_m.group(1)):02d} PORT"
        if (port_m and cat == "NCS" and int(port_m.group(1)) < 10)
        else (f"{port_m.group(1)} PORT" if port_m else "")
    )

    ddr_m = _DDR_RE.search(cleaned)
    ddr_gen = ddr_m.group(1).upper() if ddr_m else ""

    ram_spd_m = _RAM_SPEED_RE.search(cleaned)
    ram_speed = f"{ram_spd_m.group(1)}MHZ" if ram_spd_m else ""

    is_non_ecc = "nonecc" in norm_tokens or _has_word(desc_l, r"non[-\s]?ecc")
    if "sodimm" in norm_tokens or "notebook" in norm_tokens or _has_word(desc_l, r"so-dimm|laptop|notebook"):
        ram_form = "NB"
    elif (
        "rdimm" in norm_tokens
        or "lrdimm" in norm_tokens
        or _has_word(desc_l, r"rdimm|lrdimm|registered|server")
        or (("ecc" in norm_tokens or _has_word(desc_l, "ecc")) and not is_non_ecc)
    ):
        ram_form = "ECC"
    elif (
        "udimm" in norm_tokens
        or "desktop" in norm_tokens
        or "dimm" in norm_tokens
        or _has_word(desc_l, r"u-?dimm|dimm|desktop")
    ):
        ram_form = "DK"
    else:
        ram_form = ""

    if _has_word(desc_l, r"nvme|m\.2"):
        ssd_form = "M.2 NVME" if _has_word(desc_l, "nvme") else "M.2 SATA"
    elif _has_word(desc_l, r"m\.?sata"):
        ssd_form = "MSATA"
    elif re.search(r"(?<![\d.])2\.5(?![\da-z])", desc_l):
        ssd_form = '2.5"'
    else:
        ssd_form = ""

    gen_m = re.search(r"\bgen\s*([345])\b", desc_l)
    ssd_gen = f"GEN{gen_m.group(1)}" if gen_m else ""

    hdd_form = (
        '3.5"'
        if re.search(r"(?<![\d.])3\.5(?![\da-z])", desc_l)
        else ('2.5"' if re.search(r"(?<![\d.])2\.5(?![\da-z])", desc_l) else "")
    )
    workload = (
        "SKYHAWK"
        if _has_word(desc_l, "skyhawk")
        else "IRONWOLF"
        if _has_word(desc_l, "ironwolf")
        else "SURVEILLANCE"
        if _has_word(desc_l, "surveillance")
        else "NAS"
        if _has_word(desc_l, "nas")
        else "ENTERPRISE"
        if _has_word(desc_l, "enterprise")
        else ""
    )

    usb_ver = (
        "USB3"
        if (_has_word(desc_l, r"usb\s*3(?:\.\d+)?") or re.search(r"(?<![\d.])3\.[12](?![\d.])", desc_l))
        else (
            "USB2"
            if _has_word(desc_l, r"usb\s*2(?:\.0)?")
            else ("USB-C" if _has_word(desc_l, r"usb-c|type-c|type\s+c") else "USB")
        )
    )

    card_type = (
        "MICRO SDXC"
        if ("microsdxc" in norm_tokens or _has_word(desc_l, r"micro\s*sdxc"))
        else (
            "MICRO SDHC"
            if ("microsdhc" in norm_tokens or _has_word(desc_l, r"micro\s*sdhc"))
            else ("MICRO SD" if ("microsd" in norm_tokens or _has_word(desc_l, r"micro\s*sd")) else "SD CARD")
        )
    )
    enc_form = (
        "M.2 NVME"
        if _has_word(desc_l, r"m\.2|nvme")
        else ('3.5"' if re.search(r"(?<![\d.])3\.5(?![\da-z])", desc_l) else '2.5"')
    )

    res_m = _RES_RE.search(cleaned)
    resolution = res_m.group(1).upper() if res_m else ""
    if resolution == "1080P":
        resolution = "FHD"
    elif resolution == "1440P":
        resolution = "QHD"
    elif resolution == "2160P":
        resolution = "4K"

    ref_m = _REFRESH_RE.search(cleaned)
    refresh = f"{ref_m.group(1)}HZ" if ref_m else ""
    curved = "CURVED" if _has_word(desc_l, "curved") else ""

    bag_type = (
        "BACKPACK"
        if _has_word(desc_l, "backpacks?")
        else (
            "SLEEVE" if _has_word(desc_l, "sleeves?") else ("TOPLOADER" if _has_word(desc_l, "toploaders?") else "BAG")
        )
    )

    poe = (
        "POE+" if re.search(r"(?<![a-z0-9])poe\+(?![a-z0-9])", desc_l) else ("POE" if _has_word(desc_l, "poe") else "")
    )
    net_speed = "GIGABIT" if _has_word(desc_l, "gigabit|1000") else ("10/100" if _has_word(desc_l, "10/100") else "")
    wifi_m = _WIFI_RE.search(cleaned)
    wifi_class = wifi_m.group(1).upper() if wifi_m else ""
    nc_type = (
        "ACCESS POINT"
        if _has_word(desc_l, r"access\s+points?")
        else (
            "RANGE EXTENDER"
            if _has_word(desc_l, "extenders?")
            else ("MESH" if _has_word(desc_l, "mesh") else "ADAPTER")
        )
    )

    cat_cbl_m = _CAT_CABLE_RE.search(cleaned)
    cat_cable = re.sub(r"\s+", "", cat_cbl_m.group(1).upper()) if cat_cbl_m else ""

    connectivity = (
        "BT/2.4GHZ"
        if (_has_word(desc_l, "bluetooth") or "bt" in norm_tokens) and "2.4ghz" in norm_tokens
        else "BT"
        if (_has_word(desc_l, "bluetooth") or "bt" in norm_tokens)
        else "2.4GHZ"
        if "2.4ghz" in norm_tokens
        else "WIRELESS"
        if "wireless" in norm_tokens
        else "3.5MM"
        if _has_word(desc_l, r"3\.5mm")
        else "USB"
        if _has_word(desc_l, r"usb[-\w]*")
        else "WIRED"
        if "wired" in norm_tokens
        else ""
    )

    if _has_word(desc_l, r"win(?:dows)?\s*11\s*pro|w11p|win11p|11pro"):
        os_val = "11PRO"
    elif _has_word(desc_l, r"win(?:dows)?\s*11\s*home|w11h|win11h|11h(?:ome)?"):
        os_val = "11H"
    elif _has_word(desc_l, r"win(?:dows)?\s*10\s*pro|w10p|win10p"):
        os_val = "W10P"
    else:
        os_val = ""

    cpu_m = _CPU_RE.search(cleaned)
    cpu_val = re.sub(r"\s+", " ", cpu_m.group(1).upper()).replace("RYZEN ", "R").replace("CORE ", "") if cpu_m else ""
    gpu_m = _GPU_RE.search(cleaned)
    gpu_model = re.sub(r"\s+", " ", gpu_m.group(1).upper()) if gpu_m else ""
    chip_m = _CHIPSET_RE.search(cleaned)
    chipset = chip_m.group(1).upper() if chip_m else ""
    sock_m = _SOCKET_RE.search(cleaned)
    socket = re.sub(r"\s+", "", sock_m.group(1).upper()) if sock_m else ""
    cores_m = _CORES_RE.search(cleaned)
    cores = cores_m.group(1).upper() if cores_m else ""
    clock_m = _CLOCK_RE.search(cleaned)
    clock = re.sub(r"\s+", "", clock_m.group(1).upper()) if clock_m else ""

    mb_form = (
        "M-ATX"
        if _has_word(desc_l, r"m-?atx|micro-atx")
        else (
            "ITX"
            if _has_word(desc_l, r"(?:mini-)?itx")
            else ("E-ATX" if _has_word(desc_l, "e-atx") else ("ATX" if _has_word(desc_l, "atx") else ""))
        )
    )
    lighting = "ARGB" if _has_word(desc_l, "argb") else ("RGB" if _has_word(desc_l, "rgb") else "")
    cooler_type = (
        "LIQUID COOLER" if _has_word(desc_l, "liquid") else ("AIR COOLER" if _has_word(desc_l, "coolers?") else "FAN")
    )
    psu_rating = (
        "PLATINUM"
        if _has_word(desc_l, "platinum")
        else ("GOLD" if _has_word(desc_l, "gold") else ("BRONZE" if _has_word(desc_l, "bronze") else ""))
    )
    modular = (
        "SEMI MOD"
        if _has_word(desc_l, r"semi[-\s]?mod(?:ular)?")
        else ("MODULAR" if (_has_word(desc_l, "modular") and not _has_word(desc_l, r"non[-\s]?modular")) else "")
    )
    ups_type = (
        "POWER BANK"
        if _has_word(desc_l, r"power\s*banks?|powerbanks?")
        else ("MINI UPS" if _has_word(desc_l, r"mini[-\s]?ups") else "UPS")
    )
    kb_type = "COMBO" if _has_word(desc_l, "combo|deskset") else "KB"
    consumable_type = "TONER" if _has_word(desc_l, "toners?") else ("INK" if _has_word(desc_l, "ink") else "CARTRIDGE")
    printer_type = (
        "3-IN-1"
        if _has_word(desc_l, r"3-in-1|3\s+in\s+1")
        else (
            "4-IN-1"
            if _has_word(desc_l, r"4-in-1|4\s+in\s+1")
            else ("ECOTANK" if _has_word(desc_l, "ecotank") else "LASER" if _has_word(desc_l, "laser") else "")
        )
    )
    filament_mat = next(
        (name for name, pat in _FILAMENT_PATTERNS if pat.search(desc_l)),
        "PLA" if (cat == "PR" or _has_word(desc_l, "filaments?")) else "",
    )
    wt_m = _WEIGHT_KG_RE.search(cleaned)
    weight_kg = re.sub(r"\s+", "", wt_m.group(1).upper()) if wt_m else ""

    color = ""
    for tok in reversed(re.findall(r"[a-zA-Z\-]+", cleaned)):
        if tok.lower() in _COLOR_ALIASES:
            color = _COLOR_ALIASES[tok.lower()]
            break

    # Extract concise model/spec tokens not already captured
    captured_words = set(
        " ".join(
            [
                brand_val,
                capacity,
                ram,
                storage,
                screen_size.replace('"', ""),
                length,
                wattage,
                va_or_mah,
                fan_size,
                ddr_gen,
                ram_speed,
                resolution,
                refresh,
                wifi_class,
                cat_cable,
                os_val,
                color,
                cpu_val,
                gpu_model,
                chipset,
                socket,
            ]
        )
        .upper()
        .split()
    )
    model_tokens: list[str] = []
    for tok in re.findall(r"[A-Za-z0-9\-\./]+", cleaned):
        up = tok.upper().strip(".,-/")
        if not up or up in captured_words or up in _STOP_MODEL_WORDS:
            continue
        if len(up) <= 1:
            continue
        model_tokens.append(up)
        if len(model_tokens) >= 4:
            break

    model = " ".join(model_tokens[:3])
    specs = " ".join(model_tokens[:4])

    return {
        "brand": brand_val,
        "model": model,
        "specs": specs,
        "capacity": capacity,
        "ram": ram,
        "storage": storage,
        "cpu": cpu_val,
        "os": os_val,
        "ramForm": ram_form,
        "ddrGen": ddr_gen,
        "ramSpeed": ram_speed,
        "ssdForm": ssd_form,
        "ssdGen": ssd_gen,
        "hddForm": hdd_form,
        "workload": workload,
        "usbVer": usb_ver,
        "cardType": card_type,
        "encForm": enc_form,
        "screenSize": screen_size,
        "resolution": resolution,
        "curved": curved,
        "refresh": refresh,
        "bagType": bag_type,
        "wattage": wattage,
        "vaOrMah": va_or_mah,
        "upsType": ups_type,
        "psuRating": psu_rating,
        "modular": modular,
        "connector": _extract_connectors(desc_l),
        "length": length,
        "catCable": cat_cable,
        "ports": ports,
        "poe": poe,
        "netSpeed": net_speed,
        "wifiClass": wifi_class,
        "ncType": nc_type,
        "connectivity": connectivity,
        "kbType": kb_type,
        "color": color,
        "gpuModel": gpu_model,
        "cores": cores,
        "clock": clock,
        "socket": socket,
        "chipset": chipset,
        "mbForm": mb_form,
        "fanSize": fan_size,
        "lighting": lighting,
        "coolerType": cooler_type,
        "consumableType": consumable_type,
        "printerType": printer_type,
        "filamentMat": filament_mat,
        "weightKg": weight_kg,
    }


def _dedupe_words(text: str) -> str:
    seen: set[str] = set()
    out: list[str] = []
    for tok in text.split():
        key = tok.upper()
        if key in seen:
            continue
        seen.add(key)
        out.append(key)
    return " ".join(out)


def _apply_abbreviations(text: str, abbrevs: dict[str, str]) -> str:
    out = text.upper()
    for src in sorted(abbrevs.keys(), key=len, reverse=True):
        dst = abbrevs[src].upper()
        out = re.sub(rf"\b{re.escape(src.upper())}\b", lambda _, rep=dst: rep, out)
    return re.sub(r"\s+", " ", out).strip()


def format_fincon_description(
    raw_desc: str,
    cat: str = "",
    brand: str | None = None,
    config: dict[str, Any] | None = None,
    max_len: int = 40,
) -> str:
    """Format a product description using its category template, capped to <= 40 chars."""
    cfg = config or load_dictionary()
    templates: dict[str, str] = cfg.get("descriptionTemplates", {})
    abbrevs: dict[str, str] = cfg.get("descriptionAbbreviations", {})

    cat_key = sanitize_fincon_ascii(cat).upper()
    template = templates.get(cat_key) or templates.get("DEFAULT") or "{brand} {model} {specs} {color}"
    slots = extract_description_slots(raw_desc, brand=brand, cat=cat_key, config=cfg)

    def _render(slot_overrides: dict[str, str] | None = None) -> str:
        merged = {**slots, **(slot_overrides or {})}
        rendered = re.sub(r"\{([a-zA-Z0-9_]+)\}", lambda m: merged.get(m.group(1), ""), template)
        rendered = sanitize_fincon_ascii(rendered).upper()
        return _dedupe_words(rendered)

    result = _render()
    if not result:
        result = sanitize_fincon_ascii(raw_desc).upper()

    if len(result) > max_len and abbrevs:
        result = _dedupe_words(_apply_abbreviations(result, abbrevs))

    # Drop lowest-priority optional slots (color, then trim model words) before hard truncation
    if len(result) > max_len and slots.get("color"):
        result = _render({"color": ""})
        if len(result) > max_len and abbrevs:
            result = _dedupe_words(_apply_abbreviations(result, abbrevs))

    if len(result) > max_len and slots.get("model"):
        model_words = slots["model"].split()
        while len(result) > max_len and model_words:
            model_words.pop()
            result = _render({"color": "", "model": " ".join(model_words)})
            if len(result) > max_len and abbrevs:
                result = _dedupe_words(_apply_abbreviations(result, abbrevs))

    if len(result) > max_len:
        cut = result[:max_len]
        if " " in cut and len(cut.rsplit(" ", 1)[0]) >= max_len // 2:
            cut = cut.rsplit(" ", 1)[0]
        result = cut.strip()

    if not result:
        result = sanitize_fincon_ascii(raw_desc).upper()[:max_len].strip()

    return result
