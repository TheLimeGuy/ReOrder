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
_INCH_RE = re.compile(r'\b(21\.5|22|23\.8|24|27|31\.5|32|34|14|15\.6|16|17\.3|17)(?:"|\'\'|\s*inch)\b', re.IGNORECASE)
_LEN_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(?:m|meter|meters|metre|metres)\b", re.IGNORECASE)
_PORT_RE = re.compile(r"\b(\d{1,2})\s*[-\s]?ports?\b", re.IGNORECASE)
_RAM_SPEED_RE = re.compile(r"\b(2400|2666|3000|3200|3600|4800|5200|5600|6000|6400)\s*(?:mhz|mt/s|hz|mz)?\b", re.IGNORECASE)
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


def extract_attribute_key(
    item: dict[str, Any],
    raw_desc: str,
    norm_search: str,
    sig: str,
    size_sets: set[str],
    num_sets: set[str],
    strict_sets: set[int],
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
        if has_type("microsd") or has_type("sdcard") or has_type("compactflash") or "compactflash" in toks or "ssd" in toks:
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        is_dual = "dual-drive" in toks or "dual" in toks or ("usb-a" in toks and "usb-c" in toks)
        is_usbc_only = ("usb-c" in toks) and not is_dual and ("usb-a" not in toks) and ("usb2" not in toks)
        return ("flashdrive", caps[0], is_dual, is_usbc_only)

    # 2. MicroSD / SD Cards
    if has_type("microsd") or has_type("sdcard"):
        if "express" in raw_l:
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        card_kind = "microsd" if has_type("microsd") else "sdcard"
        return (card_kind, caps[0])

    # 2b. HDD/SSD Enclosures (must run before SSD/HDD checks)
    if "enclosure" in raw_l or cat == "ENC":
        if "3.5" in raw_l:
            return ("enclosure", "3.5-sata")
        if "m.2" in raw_l or "nvme" in toks:
            return ("enclosure", "m2")
        if "2.5" in raw_l or "sata" in toks:
            return ("enclosure", "2.5-sata")

    # 3. SSDs (Internal SATA, Internal M.2 NVMe, Enterprise 2.5" SATA, External)
    if has_type("ssd") or cat == "SSD":
        if any(w in raw_l for w in ("caddy", "carrier", "boss", "u.2", "u.3", "imac", "enclosure")):
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        is_ent = any(
            w in raw_l
            for w in ("thinksystem", "poweredge", "proliant", "read intensive", "mixed use", "enterprise", "datacenter", "dc600", "5400 pro")
        )
        if is_ent:
            if "nvme" in toks or "m.2" in toks or "m.2" in raw_l:
                return None
            return ("ssd", "enterprise", "2.5-sata", caps[0])
        is_ext = (
            "external" in toks
            or "portable" in toks
            or "pocket" in toks
            or "essd" in raw_l
            or "external" in sup_cat
            or "portable-ssd" in sup_cat
        )
        if is_ext:
            return ("ssd", "external", caps[0])
        if "2230" in num_sets or "2230" in raw_l:
            ff = "m2-2230"
        elif "2242" in num_sets or "2242" in raw_l:
            ff = "m2-2242"
        elif "22110" in num_sets or "22110" in raw_l:
            ff = "m2-22110"
        elif "m.sata" in raw_l or "msata" in raw_l:
            ff = "msata"
        elif "nvme" in toks or "m.2" in toks or "m.2" in raw_l:
            if "sata" in toks and "nvme" not in toks:
                ff = "m2-sata"
            else:
                gm = re.search(r"\bgen\.?\s*([345])(?:x\d)?\b", raw_l)
                is_gen5 = (gm and gm.group(1) == "5") or "pcie 5" in raw_l or "5.0" in raw_l or "9100" in raw_l
                ff = "m2-gen5" if is_gen5 else "m2-2280"
        else:
            ff = "2.5-sata"
        return ("ssd", "internal", ff, caps[0])

    # 4. HDDs (External 2.5", External 3.5" Desktop, Internal Surveillance/NAS/Enterprise/Desktop)
    if has_type("hdd") or cat == "HDD":
        if any(w in raw_l for w in ("caddy", "carrier", "hot-plug", "sas", "enclosure")):
            return None
        caps = [_norm_cap(m) for m in _CAP_RE.findall(norm_search)]
        if len(set(caps)) != 1:
            return None
        is_ext = (
            "external" in toks
            or "portable" in toks
            or "external" in sup_cat
            or any(w in raw_l for w in ("passport", "elements", "canvio", "one touch", "expansion", "lacie"))
        )
        if is_ext:
            ext_ff = "3.5" if ("desktop" in raw_l or "hub" in raw_l or '3.5"' in raw_l) else "2.5"
            return ("hdd", f"external-{ext_ff}", caps[0])
        if "surveillance" in toks or "skyhawk" in raw_l or "purple" in raw_l:
            workload = "surveillance"
        elif "nas" in toks or "ironwolf" in raw_l or "red" in raw_l:
            workload = "nas"
        elif "enterprise" in toks or "exos" in raw_l or "ultrastar" in raw_l:
            workload = "enterprise"
        else:
            workload = "desktop"
        return ("hdd", "internal", workload, caps[0])

    # 5. RAM (DDR3/DDR4/DDR5, SODIMM/UDIMM/RDIMM, capacity, speed)
    ddr_match = re.search(r"\b(ddr[345])\b", norm_search)
    if ddr_match and "gpu" not in raw_l and "gddr" not in raw_l and "graphics" not in raw_l:
        ddr_gen = ddr_match.group(1)
        caps = [m.lower() for m in _CAP_RE.findall(norm_search)]
        spd_m = _RAM_SPEED_RE.search(norm_search)
        if len(set(caps)) == 1 and spd_m:
            speed = f"{spd_m.group(1)}mhz"
            if "ecc" in toks or "rdimm" in toks or "reg" in raw_l or "synology" in raw_l or "thinksys" in raw_l or "2rx4" in raw_l:
                ff = "ecc-rdimm"
            elif "sodimm" in toks or "so-dimm" in raw_l or "laptop" in raw_l or "notebook" in toks:
                ff = "sodimm"
            elif "udimm" in toks or "dimm" in toks or "desktop" in toks or "gaming" in raw_l:
                ff = "udimm"
            else:
                ff = None
            if ff:
                is_kit = bool(_KIT_RE.search(raw_l))
                return ("ram", ddr_gen, ff, caps[0], speed, is_kit)

    # 6. Monitors (size in inches, resolution tier, curved vs flat)
    if has_type("monitor") or cat == "MON":
        if "notebook" in toks or "laptop" in raw_l or "ac-adapter" in toks or "adapter" in toks:
            return None
        inch_m = _INCH_RE.search(raw_desc) or _INCH_RE.search(norm_search)
        if not inch_m:
            return None
        size_in = _norm_inch(inch_m.group(1))
        if "5k" in toks or "5120x2880" in raw_l:
            res = "5k"
        elif "uwqhd" in toks or "3440x1440" in raw_l:
            res = "uwqhd"
        elif "4k" in toks or "uhd" in toks or "3840x2160" in raw_l:
            res = "4k"
        elif "qhd" in toks or "1440p" in raw_l or "2560x1440" in raw_l:
            res = "qhd"
        elif "fhd" in toks or "1080p" in raw_l or "1920x1080" in raw_l or "1920*1080" in raw_l:
            res = "fhd"
        else:
            return None
        is_curved = "curved" in toks or "curve" in raw_l
        is_oled = "oled" in raw_l
        hz_m = re.search(r"\b(\d{2,3})\s*hz\b", raw_l)
        hz_tier = "high-hz" if (hz_m and int(hz_m.group(1)) >= 144) else "std-hz"
        return ("monitor", size_in, res, is_curved, is_oled, hz_tier)

    # 7. Switches (port count, gigabit vs 10/100, PoE, managed)
    if has_type("switch") or cat == "NCS":
        if "kvm" in raw_l or "usb" in toks:
            return None
        pm = _PORT_RE.search(raw_desc) or _PORT_RE.search(norm_search)
        if not pm:
            return None
        ports = str(int(pm.group(1)))
        is_gigabit = "gigabit" in toks or "10/100/1000" in raw_l or "sg" in str(item.get("itemNo", "") or item.get("sku", "")).lower()
        speed = "gigabit" if is_gigabit else "10/100"
        is_poe = "poe" in toks or "poe" in raw_l
        is_managed = "smart" in toks or "managed" in raw_l and "unmanaged" not in raw_l
        return ("switch", ports, speed, is_poe, is_managed)

    # 8. HDMI & Cat6/Cat5e Cables
    if ("cable" in toks or "ethernet" in toks or "patch" in toks or cat in ("CAB", "CVG")) and "adapter" not in toks and "to" not in toks:
        len_m = _LEN_RE.search(norm_search)
        if len_m:
            length = f"{len_m.group(1).lower()}m"
            if "hdmi" in toks and "micro-hdmi" not in toks and "mini-hdmi" not in toks and "displayport" not in toks and "vga" not in toks and "dvi" not in toks:
                res = "8k" if ("8k" in toks or "2.1" in raw_l) else "4k"
                return ("cable", "hdmi", length, res)
            if "cat6" in toks or "cat5e" in toks:
                std = "cat6" if "cat6" in toks else "cat5e"
                return ("cable", std, length)
            if "usb-c to usb-c" in norm_search:
                wm = re.search(r"\b(\d{2,3})w\b", norm_search)
                if wm:
                    return ("cable", "usb-c-to-usb-c", length, f"{wm.group(1)}w")

    # 9. Routers (Wi-Fi speed class: AX3000, AC1200, BE3600, etc.)
    if has_type("router") or cat == "NCR":
        if "extender" not in toks and "mesh" not in raw_l and "4g" not in toks and "lte" not in toks:
            wm = re.search(r"\b(ax\d{4}|ac\d{4}|be\d{4})\b", raw_l)
            if wm:
                return ("router", wm.group(1).lower())

    # 10. Universal, Laptop-Brand, & USB-C Power Adapters / Chargers
    if (has_type("adapter") or has_type("charger") or "charger" in raw_l or "adapter" in toks or "adaptor" in raw_l or cat == "ADA") and not any(
        w in toks for w in ("hub", "dock", "monitor", "enclosure", "switch")
    ) and not ("cable" in toks and "charger" not in raw_l and "adapter" not in toks):
        wm = re.search(r"\b(\d{2,3})w\b", norm_search)
        if wm:
            watts = f"{wm.group(1)}w"
            laptop_brands = toks & {"hp", "dell", "acer", "lenovo", "asus", "toshiba", "mecer", "dynabook"}
            if "usb-c" in toks or ("gan" in toks and watts in ("20w", "30w", "45w", "65w")) or (watts == "20w" and "wall" in raw_l):
                return ("charger", "usb-c", watts)
            if laptop_brands and len(laptop_brands) == 1:
                return ("charger", next(iter(laptop_brands)), watts)
            if "universal" in toks and not laptop_brands:
                return ("charger", "universal", watts)

    # 11. Laptop Bags (Backpack / Sleeve / Toploader + inch size)
    for bag_type in ("backpack", "sleeve", "toploader"):
        if has_type(bag_type) or bag_type in raw_l:
            inch_m = _INCH_RE.search(raw_desc) or _INCH_RE.search(norm_search)
            if inch_m:
                sz = _norm_inch(inch_m.group(1))
                if sz in ('15.6"', '16"'):
                    sz = '15.6-16"'
                return (bag_type, sz)

    # 13. Power Banks (mAh capacity)
    if has_type("powerbank") or "powerbank" in toks or "power bank" in raw_l or cat == "PB":
        mah_m = re.search(r"\b(\d{4,5})\s*mah\b", raw_l)
        if mah_m:
            return ("powerbank", f"{mah_m.group(1)}mah")

    # 14. Directional DisplayPort -> HDMI & HDMI -> VGA Adapters (no length, not mini-DP)
    if ("dp" in raw_l or "displayport" in toks) and "hdmi" in toks and ("adapter" in toks or "adaptor" in raw_l):
        if "mini" not in raw_l and re.search(r"\b(?:dp|displayport)\s+to\s+hdmi\b", norm_search) and not _LEN_RE.search(norm_search):
            return ("adapter-dir", "dp-to-hdmi")
    if "hdmi" in toks and "vga" in toks and ("adapter" in toks or "adaptor" in raw_l or "no audio" in raw_l or "no aud" in raw_l):
        if re.search(r"\bhdmi\s+(?:m\s+)?to\s+vga\b", norm_search) and not _LEN_RE.search(norm_search):
            has_aud = "with audio" in raw_l or ("audio" in raw_l and "no audio" not in raw_l and "no aud" not in raw_l)
            return ("adapter-dir", "hdmi-to-vga", has_aud)

    # 15. AIO Liquid CPU Coolers (radiator size: 120mm, 240mm, 280mm, 360mm)
    if has_type("cooler") or "liquid" in raw_l:
        rad_m = re.search(r"\b(120|240|280|360|420)\s*mm\b", raw_l)
        if rad_m:
            return ("cooler", "aio", f"{rad_m.group(1)}mm")

    # 16. ATX Power Supplies (PSU: wattage + 80+ efficiency + modularity)
    if has_type("psu") or "psu" in toks or "power supply" in raw_l or cat == "PSU":
        wm = re.search(r"\b(\d{3,4})w\b", norm_search)
        if wm:
            watts = f"{wm.group(1)}w"
            eff = "platinum" if "platinum" in toks else ("gold" if "gold" in toks else ("bronze" if "bronze" in toks else None))
            if eff:
                mod = "modular" if "modular" in raw_l else "non-modular"
                return ("psu", watts, eff, mod)

    return None
