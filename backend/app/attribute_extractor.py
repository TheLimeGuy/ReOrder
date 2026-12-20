"""
Structured attribute extraction for catalog and supplier items.

Extracts canonical attribute keys (category, capacity, form factor, interface,
resolution, size, port count, etc.) so equivalent items across terse catalog
descriptions and verbose supplier XML feeds can be grouped and matched
reliably without marketing-word dilution.
"""

from __future__ import annotations

import re
from typing import Any

_CAP_RE = re.compile(r"\b(\d+(?:gb|tb))\b", re.IGNORECASE)
_INCH_RE = re.compile(
    r'\b(21\.5|22|23\.8|24|27|31\.5|32|34|14|15\.6|16|17\.3|17)(?:"|\'\'|\s*inch(?:es)?\b)(?![a-z0-9])',
    re.IGNORECASE,
)
_LEN_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:m|meter|meters|metre|metres)\b", re.IGNORECASE)
_PORT_RE = re.compile(r"\b(\d{1,2})\s*[-\s]?ports?\b", re.IGNORECASE)
_RAM_SPEED_RE = re.compile(
    r"\b(1333|1600|2133|2400|2666|3000|3200|3600|4800|5200|5600|6000|6400)\s*(?:mhz|mt/s|hz|mz)?\b", re.IGNORECASE
)
_KIT_RE = re.compile(r"\b(?:2\s*x\s*\d+gb|kit)\b", re.IGNORECASE)

_CAP_TIER = {
    "240gb": "256gb",
    "250gb": "256gb",
    "480gb": "512gb",
    "500gb": "512gb",
    "960gb": "1tb",
    "1000gb": "1tb",
    "1024gb": "1tb",
    "2000gb": "2tb",
    "2048gb": "2tb",
    "4000gb": "4tb",
}


def _norm_cap(cap: str) -> str:
    c = cap.lower()
    return _CAP_TIER.get(c, c)


def _norm_inch(val: str) -> str:
    v = val.lower()
    if v in ("23.8",):
        return '24"'
    if v in ("21.5",):
        return '22"'
    if v in ("31.5",):
        return '32"'
    return f'{v}"'


def _has_word(text: str, words_pattern: str) -> bool:
    """Return True if any whole-word alternation in words_pattern matches text."""
    return bool(re.search(rf"\b(?:{words_pattern})\b", text))


def extract_attribute_key(
    item: dict[str, Any],
    raw_desc: str,
    norm_search: str,
    sig: str,
    num_sets: set[str],
    type_sets: set[int],
    type_map: dict[str, int],
) -> tuple[Any, ...] | None:
    """Return a canonical attribute tuple for structured categories, or None."""
    raw_l = raw_desc.lower()
    toks = set(norm_search.split()) | set(sig.split())
    cat = str(item.get("cat", "") or "").strip().upper()
    sup_cat = str(item.get("category", "") or "").strip().lower()

    def has_type(kw: str) -> bool:
        idx = type_map.get(kw)
        return idx is not None and idx in type_sets

    # 1. Flash Drives
    if has_type("flashdrive") or cat == "FD":
        if (
            has_type("microsd")
            or has_type("sdcard")
            or has_type("compactflash")
            or "compactflash" in toks
            or "ssd" in toks
        ):
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        is_dual = "dual-drive" in toks or "dual" in toks or ("usb-a" in toks and "usb-c" in toks)
        is_usbc_only = ("usb-c" in toks) and not is_dual and ("usb-a" not in toks) and ("usb2" not in toks)
        return ("flashdrive", caps[0], is_dual, is_usbc_only)

    # 2. MicroSD / SD Cards
    if has_type("microsd") or has_type("sdcard"):
        if _has_word(raw_l, "express"):
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        card_kind = "microsd" if has_type("microsd") else "sdcard"
        return (card_kind, caps[0])

    # 2b. HDD/SSD Enclosures (must run before SSD/HDD checks)
    if _has_word(raw_l, "enclosures?") or cat == "ENC":
        if re.search(r"(?<![\d.])3\.5(?![\da-z])", raw_l):
            return ("enclosure", "3.5-sata")
        if _has_word(raw_l, r"m\.2") or "nvme" in toks:
            return ("enclosure", "m2")
        if re.search(r"(?<![\d.])2\.5(?![\da-z])", raw_l) or "sata" in toks:
            return ("enclosure", "2.5-sata")

    # 3. SSDs (Internal SATA, Internal M.2 NVMe, Enterprise 2.5" SATA, External)
    if has_type("ssd") or cat == "SSD":
        if (
            has_type("notebook")
            or has_type("desktop")
            or cat in ("LAP", "DTP", "REF", "PBB", "SER")
            or _has_word(
                raw_l,
                r"caddy|carrier|boss|u\.[23]|imac|enclosures?|no\s+ssd|laptop|notebook|desktop|optiplex|latitude|thinkpad|thinkcentre|elitebook|probook|ideapad|vivobook|expertbook|expertcenter|pcbuilder|chassis|tower|sff",
            )
        ):
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        is_ent = _has_word(
            raw_l,
            r"thinksystem|poweredge|proliant|read[\s-]+intensive|mixed[\s-]+use|enterprise|datacenter|dc600\w*|5400\s+pro",
        )
        if is_ent:
            if "nvme" in toks or "m.2" in toks or _has_word(raw_l, r"m\.2"):
                return None
            return ("ssd", "enterprise", "2.5-sata", caps[0])
        is_ext = (
            "external" in toks
            or "portable" in toks
            or "pocket" in toks
            or "essd" in toks
            or _has_word(raw_l, "essd")
            or "external" in sup_cat
            or "portable-ssd" in sup_cat
        )
        if is_ext:
            return ("ssd", "external", caps[0])
        if "2230" in num_sets or _has_word(raw_l, "2230"):
            ff = "m2-2230"
        elif "2242" in num_sets or _has_word(raw_l, "2242"):
            ff = "m2-2242"
        elif "22110" in num_sets or _has_word(raw_l, "22110"):
            ff = "m2-22110"
        elif _has_word(raw_l, r"m\.?sata"):
            ff = "msata"
        elif "nvme" in toks or "m.2" in toks or _has_word(raw_l, r"m\.2"):
            if "sata" in toks and "nvme" not in toks:
                ff = "m2-sata"
            else:
                gm = re.search(r"\bgen\.?\s*([345])(?:x\d)?\b", raw_l)
                is_gen5 = (
                    (gm and gm.group(1) == "5")
                    or "gen5" in toks
                    or _has_word(raw_l, r"pcie\s*(?:gen\.?\s*)?5(?:\.0|x\d)?|9100")
                    or bool(re.search(r"(?<![\d.a-z])5\.0(?![\d.a-z])", raw_l))
                )
                ff = "m2-gen5" if is_gen5 else "m2-2280"
        else:
            ff = "2.5-sata"
        return ("ssd", "internal", ff, caps[0])

    # 4. HDDs (External 2.5", External 3.5" Desktop, Internal Surveillance/NAS/Enterprise/Desktop)
    if has_type("hdd") or cat == "HDD":
        if (
            has_type("notebook")
            or cat in ("LAP", "DTP", "REF", "PBB", "SER")
            or _has_word(
                raw_l,
                r"caddy|carrier|hot-plug|sas|enclosures?|no\s+hdd|laptop|notebook|optiplex|latitude|thinkpad|thinkcentre|elitebook|probook|ideapad|vivobook|expertbook|expertcenter|pcbuilder|chassis|tower|sff",
            )
        ):
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        is_ext = (
            "external" in toks
            or "portable" in toks
            or "external" in sup_cat
            or _has_word(raw_l, r"passport|elements|canvio|one\s+touch|expansion|lacie")
        )
        is_pc_desc = _has_word(
            raw_l,
            r"desktop\s+pc|mini\s*pc|all[-\s]in[-\s]one|aio\s+pc|\bi[3579]\b|ryzen|win\s*1[01]",
        )
        if (has_type("desktop") or _has_word(raw_l, r"desktop")) and (
            is_pc_desc or (cat not in ("HDD", "EXT") and not is_ext)
        ):
            return None
        if is_ext:
            ext_ff = "3.5" if (_has_word(raw_l, "desktop|hub") or re.search(r'(?<![\d.])3\.5"', raw_l)) else "2.5"
            return ("hdd", f"external-{ext_ff}", caps[0])
        if "surveillance" in toks or _has_word(raw_l, "skyhawk|purple"):
            workload = "surveillance"
        elif "nas" in toks or _has_word(raw_l, "ironwolf|red"):
            workload = "nas"
        elif "enterprise" in toks or _has_word(raw_l, "exos|ultrastar"):
            workload = "enterprise"
        else:
            workload = "desktop"
        return ("hdd", "internal", workload, caps[0])

    # 5. RAM (DDR3/DDR4/DDR5, SODIMM/UDIMM/RDIMM, capacity, speed)
    ddr_match = re.search(r"\b(ddr[345])\b", norm_search)
    if ddr_match and not _has_word(raw_l, r"gpu|gddr\d*|graphics"):
        ddr_gen = ddr_match.group(1)
        caps = [m.lower() for m in _CAP_RE.findall(norm_search)]
        spd_m = _RAM_SPEED_RE.search(norm_search)
        if len(set(caps)) == 1 and spd_m:
            speed = f"{spd_m.group(1)}mhz"
            if "ecc" in toks or "rdimm" in toks or _has_word(raw_l, r"reg|registered|synology|thinksys(?:tem)?|2rx4"):
                ff = "ecc-rdimm"
            elif "sodimm" in toks or _has_word(raw_l, "so-dimm|laptop") or "notebook" in toks:
                ff = "sodimm"
            elif "udimm" in toks or "dimm" in toks or "desktop" in toks or _has_word(raw_l, "gaming"):
                ff = "udimm"
            else:
                ff = None
            if ff:
                is_kit = bool(_KIT_RE.search(raw_l))
                return ("ram", ddr_gen, ff, caps[0], speed, is_kit)

    # 6. Monitors (size in inches, resolution tier, curved vs flat)
    if has_type("monitor") or cat == "MON":
        if "notebook" in toks or _has_word(raw_l, "laptop") or "ac-adapter" in toks or "adapter" in toks:
            return None
        inch_m = _INCH_RE.search(raw_desc) or _INCH_RE.search(norm_search)
        if not inch_m:
            return None
        size_in = _norm_inch(inch_m.group(1))
        if "5k" in toks or _has_word(raw_l, "5120x2880"):
            res = "5k"
        elif "uwqhd" in toks or _has_word(raw_l, "3440x1440"):
            res = "uwqhd"
        elif "4k" in toks or "uhd" in toks or _has_word(raw_l, "3840x2160"):
            res = "4k"
        elif "qhd" in toks or _has_word(raw_l, "1440p|2560x1440"):
            res = "qhd"
        elif "fhd" in toks or _has_word(raw_l, r"1080p|1920[x*]1080"):
            res = "fhd"
        else:
            return None
        is_curved = "curved" in toks or _has_word(raw_l, "curved?")
        is_oled = _has_word(raw_l, "oled")
        hz_m = re.search(r"\b(\d{2,3})\s*hz\b", raw_l)
        hz_tier = "high-hz" if (hz_m and int(hz_m.group(1)) >= 144) else "std-hz"
        return ("monitor", size_in, res, is_curved, is_oled, hz_tier)

    # 7. Switches (port count, gigabit vs 10/100, PoE, managed)
    if has_type("switch") or cat == "NCS":
        if _has_word(raw_l, "kvm") or "usb" in toks:
            return None
        pm = _PORT_RE.search(raw_desc) or _PORT_RE.search(norm_search)
        if not pm:
            return None
        ports = str(int(pm.group(1)))
        sku_text = f"{item.get('itemNo', '') or ''} {item.get('sku', '') or ''}".lower()
        is_gigabit = (
            "gigabit" in toks or _has_word(raw_l, "10/100/1000") or bool(re.search(r"\bsg(?:\d|-|$)", sku_text))
        )
        speed = "gigabit" if is_gigabit else "10/100"
        is_poe = "poe" in toks or bool(re.search(r"\bpoe\+?(?![a-z0-9])", raw_l))
        is_managed = (
            ("smart" in toks or "managed" in toks or _has_word(raw_l, "managed"))
            and "unmanaged" not in toks
            and not _has_word(raw_l, "unmanaged|non-managed")
        )
        return ("switch", ports, speed, is_poe, is_managed)

    # 8. HDMI, Cat6/Cat5e, & USB-C-to-USB-C Cables
    is_usbc_to_usbc = ("usb-c to usb-c" in norm_search or "usb-c-to-usb-c" in toks) and not bool(
        re.search(r"\b(?:usb-a|usb2|usb3)\s+to\s+usb-c\b", norm_search)
    )
    if (
        "cable" in toks or "ethernet" in toks or "patch" in toks or cat in ("CAB", "CVG", "CUC") or is_usbc_to_usbc
    ) and not any(
        w in toks for w in ("adapter", "powerbank", "hub", "dock", "docking", "monitor", "enclosure", "switch")
    ):
        len_m = _LEN_RE.search(norm_search)
        if len_m:
            length = f"{len_m.group(1).lower()}m"
            if is_usbc_to_usbc:
                wm = re.search(r"\b(\d{2,3})w\b", norm_search)
                if wm:
                    return ("cable", "usb-c-to-usb-c", length, f"{wm.group(1)}w")
            if "to" not in toks:
                if (
                    "hdmi" in toks
                    and "micro-hdmi" not in toks
                    and "mini-hdmi" not in toks
                    and "displayport" not in toks
                    and "vga" not in toks
                    and "dvi" not in toks
                ):
                    res = "8k" if ("8k" in toks or bool(re.search(r"(?<![\d.])2\.1(?![\d.])", raw_l))) else "4k"
                    return ("cable", "hdmi", length, res)
                if "cat6" in toks or "cat5e" in toks:
                    std = "cat6" if "cat6" in toks else "cat5e"
                    return ("cable", std, length)

    # 9. Routers (Wi-Fi speed class: AX3000, AC1200, BE3600, etc.)
    if has_type("router") or cat == "NCR":
        if (
            not has_type("extender")
            and not ({"extender", "range-extender"} & toks)
            and not _has_word(raw_l, r"extenders?|mesh")
            and "4g" not in toks
            and "lte" not in toks
        ):
            wm = re.search(r"\b(ax\d{4}|ac\d{4}|be\d{4})\b", raw_l)
            if wm:
                return ("router", wm.group(1).lower())

    # 10. Universal, Laptop-Brand, & USB-C Power Adapters / Chargers
    if (
        (
            has_type("adapter")
            or has_type("charger")
            or _has_word(raw_l, "chargers?|adaptors?")
            or "adapter" in toks
            or cat == "ADA"
        )
        and not any(w in toks for w in ("hub", "dock", "monitor", "enclosure", "switch", "psu"))
        and not _has_word(
            raw_l,
            r"power\s+supply|psu|80\s*plus|80\+|bronze|platinum|modular|80\+?\s*(?:plus\s*)?gold|gold\s+(?:modular|rated|certified)",
        )
        and not ("cable" in toks and not _has_word(raw_l, "chargers?") and "adapter" not in toks)
    ):
        wm = re.search(r"\b(\d{2,3})w\b", norm_search)
        if wm:
            watts = f"{wm.group(1)}w"
            laptop_brands = toks & {"hp", "dell", "acer", "lenovo", "asus", "toshiba", "mecer", "dynabook"}
            if (
                "usb-c" in toks
                or ("gan" in toks and watts in ("20w", "30w", "45w", "65w"))
                or (watts == "20w" and _has_word(raw_l, "wall"))
            ):
                return ("charger", "usb-c", watts)
            if laptop_brands and len(laptop_brands) == 1:
                return ("charger", next(iter(laptop_brands)), watts)
            if "universal" in toks and not laptop_brands:
                return ("charger", "universal", watts)

    # 11. Laptop Bags (Backpack / Sleeve / Toploader + inch size)
    for bag_type in ("backpack", "sleeve", "toploader"):
        if has_type(bag_type) or _has_word(raw_l, f"{bag_type}s?"):
            inch_m = _INCH_RE.search(raw_desc) or _INCH_RE.search(norm_search)
            if inch_m:
                sz = _norm_inch(inch_m.group(1))
                if sz in ('15.6"', '16"'):
                    sz = '15.6-16"'
                return (bag_type, sz)

    # 13. Power Banks (mAh capacity)
    if has_type("powerbank") or "powerbank" in toks or _has_word(raw_l, r"power\s*banks?") or cat == "PB":
        mah_m = re.search(r"\b(\d{4,5})\s*mah\b", raw_l)
        if mah_m:
            return ("powerbank", f"{mah_m.group(1)}mah")

    # 14. Directional DisplayPort -> HDMI & HDMI -> VGA Adapters (no length, not mini-DP)
    if (
        (_has_word(raw_l, "dp") or "displayport" in toks)
        and "hdmi" in toks
        and ("adapter" in toks or _has_word(raw_l, "adaptors?"))
    ):
        if (
            not _has_word(raw_l, r"mini(?:dp|displayport)?")
            and re.search(r"\b(?:dp|displayport)\s+to\s+hdmi\b", norm_search)
            and not _LEN_RE.search(norm_search)
        ):
            return ("adapter-dir", "dp-to-hdmi")
    if "hdmi" in toks and "vga" in toks and ("adapter" in toks or _has_word(raw_l, r"adaptors?|no\s+aud(?:io)?")):
        if re.search(r"\bhdmi\s+(?:m\s+)?to\s+vga\b", norm_search) and not _LEN_RE.search(norm_search):
            has_aud = _has_word(raw_l, r"with\s+audio") or (
                _has_word(raw_l, "audio") and not _has_word(raw_l, r"no\s+aud(?:io)?")
            )
            return ("adapter-dir", "hdmi-to-vga", has_aud)

    # 15. AIO Liquid CPU Coolers (radiator size: 120mm, 240mm, 280mm, 360mm)
    if (
        cat not in ("DTP", "LAP", "REF", "PBB", "CS", "BF")
        and not has_type("desktop")
        and not has_type("notebook")
        and not _has_word(raw_l, r"pcbuilder|upgrade\s+kit|desktop|laptop|notebook|z890|z790|b650|b760|x870|x670")
        and _has_word(raw_l, r"liquid|aio")
    ):
        rad_m = re.search(r"\b(120|240|280|360|420)\s*mm\b", raw_l)
        if rad_m:
            return ("cooler", "aio", f"{rad_m.group(1)}mm")

    # 16. ATX Power Supplies (PSU: wattage + 80+ efficiency + modularity)
    if has_type("psu") or "psu" in toks or _has_word(raw_l, r"power\s+supply") or cat == "PSU":
        wm = re.search(r"\b(\d{3,4})w\b", norm_search)
        if wm:
            watts = f"{wm.group(1)}w"
            eff = (
                "platinum"
                if "platinum" in toks
                else ("gold" if "gold" in toks else ("bronze" if "bronze" in toks else None))
            )
            if eff:
                is_non_mod = _has_word(raw_l, r"non[-\s]?modular")
                mod = "modular" if (_has_word(raw_l, "modular") and not is_non_mod) else "non-modular"
                return ("psu", watts, eff, mod)

    return None
