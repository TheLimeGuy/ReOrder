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
_RAM_SPEED_RE = re.compile(r"\b(1333|1600|2133|2400|2666|3000|3200|3600|4800|5200|5600|6000|6400)\s*(?:mhz|mt/s|hz|mz)?\b", re.IGNORECASE)
_REFRESH_RE = re.compile(r"\b(\d{2,3})\s*hz\b", re.IGNORECASE)
_RES_RE = re.compile(r"\b(1080p|1440p|2160p|4k|8k|16k|fhd|qhd|uhd|uwqhd|hd\+?|\d{3,4}x\d{3,4})\b", re.IGNORECASE)
_WIFI_RE = re.compile(r"\b((?:ax|ac|be)\d{3,4})\b", re.IGNORECASE)
_CAT_CABLE_RE = re.compile(r"\b(cat\s*[5678][ae]?)\b", re.IGNORECASE)
_CPU_RE = re.compile(r"\b((?:core\s*)?(?:i[3579]|r[3579]|ryzen\s*[3579]|u[579]|n\d{3,4})(?:[-\s]?\d{3,5}[a-z]{0,2})?)\b", re.IGNORECASE)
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
        "WITH", "FOR", "AND", "THE", "IN", "TO", "OF", "ON", "AT", "BY", "FROM",
        "INTERNAL", "EXTERNAL", "PORTABLE", "DESKTOP", "NOTEBOOK", "LAPTOP",
        "DRIVE", "DISK", "CARD", "MEMORY", "SOLID", "STATE", "HARD", "MONITOR",
        "SCREEN", "DISPLAY", "GAMING", "WIRELESS", "WIRED", "CORDED", "BLUETOOTH",
        "SWITCH", "ROUTER", "ACCESS", "POINT", "CABLE", "ADAPTER", "ADAPTOR",
        "CHARGER", "POWER", "SUPPLY", "CASE", "CHASSIS", "COOLER", "FAN",
        "KEYBOARD", "MOUSE", "HEADSET", "CARTRIDGE", "TONER", "INK", "PRINTER",
        "BACKPACK", "SLEEVE", "TOPLOADER", "BAG", "ENCLOSURE", "FILAMENT",
        "ORIGINAL", "GENERIC", "SERIES", "EDITION", "PRO", "PLUS", "GEN",
        "INCH", "INCHES", "OPTICAL",
    }
)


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
                    if mapped == "SSD" and ("external" in desc_l or "portable" in desc_l or "portable-ssd" in sup_cat_l):
                        return "EXT"
                    return mapped

    # Hardware keyword heuristics matching STOCKLEVELINFO.TXT categories
    if "enclosure" in desc_l:
        return "ENC"
    if "flash drive" in desc_l or "flashdrive" in desc_l or "pendrive" in desc_l or "thumbdrive" in desc_l:
        return "FD"
    if "microsd" in desc_l or "micro sd" in desc_l or "sd card" in desc_l or "sdhc" in desc_l or "sdxc" in desc_l:
        return "SD"
    if "nvme" in desc_l or "ssd" in desc_l:
        return "EXT" if ("external" in desc_l or "portable" in desc_l) else "SSD"
    if "hard drive" in desc_l or "hdd" in desc_l:
        return "EXT" if ("external" in desc_l or "portable" in desc_l) else "HDD"
    if _DDR_RE.search(desc_l) and not any(w in desc_l for w in ("gpu", "gddr", "graphics", "notebook", "laptop", "motherboard")):
        return "MEM"
    if "monitor" in desc_l or ("display" in desc_l and _INCH_RE.search(desc_l)):
        return "MON"
    if "notebook" in desc_l or "laptop" in desc_l:
        if "charger" in desc_l or "adapter" in desc_l or "adaptor" in desc_l:
            return "PSL"
        if "backpack" in desc_l or "sleeve" in desc_l or "toploader" in desc_l or "bag" in desc_l:
            return "BAG"
        return "LAP"
    if "backpack" in desc_l or "sleeve" in desc_l or "toploader" in desc_l:
        return "BAG"
    if "switch" in desc_l and ("port" in desc_l or "gigabit" in desc_l or "poe" in desc_l):
        return "NCS"
    if "router" in desc_l:
        return "NCR"
    if "access point" in desc_l or "mesh" in desc_l:
        return "NC"
    if "powerbank" in desc_l or "power bank" in desc_l or "ups" in desc_l:
        return "UPS"
    if "psu" in desc_l or "power supply" in desc_l:
        return "PSU"
    if "cat5" in desc_l or "cat6" in desc_l or "cat7" in desc_l:
        return "CNC"
    if "hdmi" in desc_l and "cable" in desc_l:
        return "CVG"
    if "usb-c to usb-c" in desc_l or "type-c to type-c" in desc_l or "type c to c" in desc_l:
        return "CUC"
    if "cable" in desc_l and "usb" in desc_l:
        return "CUS"
    if "cable" in desc_l:
        return "CAB"
    if "mouse" in desc_l:
        if "gaming" in desc_l:
            return "MSG"
        if "wireless" in desc_l or "bluetooth" in desc_l or "2.4ghz" in desc_l:
            return "MSW"
        return "MS"
    if "keyboard" in desc_l:
        if "mouse" in desc_l or "combo" in desc_l:
            return "KBC"
        if "gaming" in desc_l:
            return "KBG"
        return "KB"
    if "headset" in desc_l or "earphone" in desc_l or "buds" in desc_l:
        return "HSG" if "gaming" in desc_l else "HS"
    if "toner" in desc_l:
        return "TON"
    if "ink" in desc_l or "cartridge" in desc_l:
        return "CHP" if "hp" in desc_l else "CCN" if "canon" in desc_l else "CEP" if "epson" in desc_l else "CHP"
    if "printer" in desc_l:
        return "PRC"
    if "filament" in desc_l:
        return "PR"
    if "motherboard" in desc_l:
        return "MB"
    if "graphics" in desc_l or _GPU_RE.search(desc_l):
        return "GRA"
    if "chassis" in desc_l or "mid tower" in desc_l or "mid-tower" in desc_l:
        return "CS"
    if "liquid cooler" in desc_l or "air cooler" in desc_l or "cpu cooler" in desc_l:
        return "FCP"
    if "fan" in desc_l:
        return "FAN"
    if "webcam" in desc_l:
        return "CAM"
    if "speaker" in desc_l or "soundbar" in desc_l:
        return "SP"
    if "hub" in desc_l:
        return "HUB"
    if "adapter" in desc_l or "adaptor" in desc_l:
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
        left = m.group(1).upper().replace("TYPE-C", "TYPE-C").replace("TYPE C", "TYPE-C").replace("DISPLAYPORT", "DP")
        right = m.group(2).upper().replace("TYPE-C", "TYPE-C").replace("TYPE C", "TYPE-C").replace("DISPLAYPORT", "DP")
        return f"{left} TO {right}"
    for kw, label in (
        ("usb-c", "TYPE-C"),
        ("type-c", "TYPE-C"),
        ("type c", "TYPE-C"),
        ("hdmi", "HDMI"),
        ("displayport", "DP"),
        ("vga", "VGA"),
        ("lightning", "LIGHTNING"),
        ("3.5mm", "3.5MM"),
        ("usb3", "USB3"),
        ("usb 3", "USB3"),
        ("usb", "USB"),
    ):
        if kw in desc_l:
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
    ports = f"{int(port_m.group(1)):02d} PORT" if (port_m and cat == "NCS" and int(port_m.group(1)) < 10) else (f"{port_m.group(1)} PORT" if port_m else "")

    ddr_m = _DDR_RE.search(cleaned)
    ddr_gen = ddr_m.group(1).upper() if ddr_m else ""

    ram_spd_m = _RAM_SPEED_RE.search(cleaned)
    ram_speed = f"{ram_spd_m.group(1)}MHZ" if ram_spd_m else ""

    if "sodimm" in norm or "so-dimm" in desc_l or "laptop" in desc_l or "notebook" in norm:
        ram_form = "NB"
    elif "udimm" in norm or "desktop" in norm or "dimm" in norm:
        ram_form = "DK"
    elif "ecc" in norm or "rdimm" in norm:
        ram_form = "ECC"
    else:
        ram_form = ""

    if "nvme" in desc_l or "m.2" in desc_l:
        ssd_form = "M.2 NVME" if "nvme" in desc_l else "M.2 SATA"
    elif "msata" in desc_l:
        ssd_form = "MSATA"
    elif "2.5" in desc_l:
        ssd_form = '2.5"'
    else:
        ssd_form = ""

    gen_m = re.search(r"\bgen\s*([345])\b", desc_l)
    ssd_gen = f"GEN{gen_m.group(1)}" if gen_m else ""

    hdd_form = '3.5"' if "3.5" in desc_l else ('2.5"' if "2.5" in desc_l else "")
    workload = (
        "SKYHAWK" if "skyhawk" in desc_l else
        "IRONWOLF" if "ironwolf" in desc_l else
        "SURVEILLANCE" if "surveillance" in desc_l else
        "NAS" if "nas" in desc_l else
        "ENTERPRISE" if "enterprise" in desc_l else ""
    )

    usb_ver = "USB3" if ("usb 3" in desc_l or "usb3" in desc_l or "3.2" in desc_l or "3.1" in desc_l) else ("USB2" if ("usb 2" in desc_l or "usb2" in desc_l) else ("USB-C" if ("usb-c" in desc_l or "type-c" in desc_l or "type c" in desc_l) else "USB"))

    card_type = "MICRO SDXC" if "microsdxc" in norm or "micro sdxc" in desc_l else ("MICRO SDHC" if "microsdhc" in norm or "micro sdhc" in desc_l else ("MICRO SD" if "microsd" in norm or "micro sd" in desc_l else "SD CARD"))
    enc_form = "M.2 NVME" if ("m.2" in desc_l or "nvme" in desc_l) else ('3.5"' if "3.5" in desc_l else '2.5"')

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
    curved = "CURVED" if "curved" in desc_l else ""

    bag_type = "BACKPACK" if "backpack" in desc_l else ("SLEEVE" if "sleeve" in desc_l else ("TOPLOADER" if "toploader" in desc_l else "BAG"))

    poe = "POE+" if "poe+" in desc_l else ("POE" if "poe" in desc_l else "")
    net_speed = "GIGABIT" if ("gigabit" in desc_l or "1000" in desc_l) else ("10/100" if "10/100" in desc_l else "")
    wifi_m = _WIFI_RE.search(cleaned)
    wifi_class = wifi_m.group(1).upper() if wifi_m else ""
    nc_type = "ACCESS POINT" if "access point" in desc_l else ("RANGE EXTENDER" if "extender" in desc_l else ("MESH" if "mesh" in desc_l else "ADAPTER"))

    cat_cbl_m = _CAT_CABLE_RE.search(cleaned)
    cat_cable = re.sub(r"\s+", "", cat_cbl_m.group(1).upper()) if cat_cbl_m else ""

    connectivity = (
        "BT/2.4GHZ" if ("bluetooth" in desc_l or "bt" in norm.split()) and "2.4ghz" in norm else
        "BT" if ("bluetooth" in desc_l or "bt" in norm.split()) else
        "2.4GHZ" if "2.4ghz" in norm else
        "WIRELESS" if "wireless" in norm else
        "3.5MM" if "3.5mm" in desc_l else
        "USB" if "usb" in desc_l else
        "WIRED" if "wired" in norm else ""
    )

    if "win 11 pro" in desc_l or "windows 11 pro" in desc_l or "w11p" in desc_l or "11pro" in desc_l:
        os_val = "11PRO"
    elif "win 11 home" in desc_l or "windows 11 home" in desc_l or "w11h" in desc_l or "11h" in desc_l:
        os_val = "11H"
    elif "win 10 pro" in desc_l or "windows 10 pro" in desc_l or "w10p" in desc_l:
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

    mb_form = "M-ATX" if ("m-atx" in desc_l or "matx" in desc_l or "micro-atx" in desc_l) else ("ITX" if "itx" in desc_l else ("E-ATX" if "e-atx" in desc_l else ("ATX" if "atx" in desc_l else "")))
    lighting = "ARGB" if "argb" in desc_l else ("RGB" if "rgb" in desc_l else "")
    cooler_type = "LIQUID COOLER" if "liquid" in desc_l else ("AIR COOLER" if "cooler" in desc_l else "FAN")
    psu_rating = "PLATINUM" if "platinum" in desc_l else ("GOLD" if "gold" in desc_l else ("BRONZE" if "bronze" in desc_l else ""))
    modular = "SEMI MOD" if "semi" in desc_l and "mod" in desc_l else ("MODULAR" if "modular" in desc_l else "")
    ups_type = "POWER BANK" if ("power bank" in desc_l or "powerbank" in desc_l) else ("MINI UPS" if "mini ups" in desc_l else "UPS")
    kb_type = "COMBO" if ("combo" in desc_l or "deskset" in desc_l) else "KB"
    consumable_type = "TONER" if "toner" in desc_l else ("INK" if "ink" in desc_l else "CARTRIDGE")
    printer_type = "3-IN-1" if ("3-in-1" in desc_l or "3 in 1" in desc_l) else ("4-IN-1" if ("4-in-1" in desc_l or "4 in 1" in desc_l) else ("ECOTANK" if "ecotank" in desc_l else "LASER" if "laser" in desc_l else ""))
    filament_mat = next((m for m in ("PLA+", "PLA", "PETG", "ABS", "TPU") if m.lower() in desc_l), "PLA")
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
                brand_val, capacity, ram, storage, screen_size.replace('"', ""),
                length, wattage, va_or_mah, fan_size, ddr_gen, ram_speed,
                resolution, refresh, wifi_class, cat_cable, os_val, color,
                cpu_val, gpu_model, chipset, socket,
            ]
        ).upper().split()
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
