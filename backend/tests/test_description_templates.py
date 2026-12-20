from __future__ import annotations

import csv
from pathlib import Path

import pytest

from app.description_matcher import load_dictionary
from app.description_templates import (
    extract_description_slots,
    format_fincon_description,
    infer_fincon_category,
)


def test_dictionary_covers_all_stocklevelinfo_categories() -> None:
    cfg = load_dictionary()
    templates = cfg.get("descriptionTemplates", {})
    assert "DEFAULT" in templates

    stock_path = Path(__file__).resolve().parents[2] / "STOCKLEVELINFO.TXT"
    if stock_path.exists():
        with stock_path.open("r", encoding="cp1252", newline="") as f:
            reader = csv.DictReader(f)
            cats = {str(row.get("CAT") or "").strip() for row in reader if str(row.get("CAT") or "").strip()}
        missing = sorted(c for c in cats if c not in templates)
        assert missing == [], f"Missing descriptionTemplates for categories: {missing}"


@pytest.mark.parametrize(
    ("cat", "raw_desc", "brand", "expected_tokens"),
    [
        (
            "MEM",
            "ADATA Premier 16GB DDR5 5600MHz SODIMM Notebook Memory",
            "ADATA",
            ["NB", "DDR5", "16GB", "5600MHZ", "ADATA"],
        ),
        (
            "SSD",
            "Crucial P3 Plus 1TB M.2 NVMe PCIe Gen4 Internal SSD",
            "Crucial",
            ["M.2", "NVME", "1TB", "CRUCIAL", "SSD"],
        ),
        (
            "HDD",
            "Seagate SkyHawk 6TB 3.5 inch Surveillance Internal Hard Drive",
            "Seagate",
            ['3.5"', "6TB", "SEAGATE", "SKYHAWK", "HDD"],
        ),
        (
            "EXT",
            "Toshiba Canvio Basics 2TB 2.5 inch External USB3 Hard Drive",
            "Toshiba",
            ["2TB", '2.5"', "TOSHIBA", "EXT"],
        ),
        ("FD", "SanDisk Ultra Flair 128GB USB 3.0 Flash Drive", "SanDisk", ["128GB", "USB3", "SANDISK"]),
        ("SD", "Hiksemi Neo 64GB Micro SDXC V30 Memory Card", "Hiksemi", ["64GB", "MICRO", "HIKSEMI"]),
        (
            "MON",
            'Samsung Odyssey G5 32" QHD 165Hz Curved Gaming Monitor',
            "Samsung",
            ['32"', "QHD", "165HZ", "CURVED", "SAMSUNG", "MON"],
        ),
        (
            "LAP",
            'Lenovo ThinkPad E16 Intel Core i7-1355U 16GB 512GB 16" Win 11 Pro',
            "Lenovo",
            ["LENOVO", "16GB", "512GB", '16"', "11PRO"],
        ),
        ("BAG", 'Port Designs Courchevel Black 15.6" Laptop Backpack', "Port", ['15.6"', "BACKPACK", "PORT"]),
        ("PSL", "Lenovo 65W Type-C Original Laptop Power Adapter Charger", "Lenovo", ["65W", "LENOVO", "TYPE-C"]),
        ("PSU", "Antec 750W 80+ Gold Fully Modular Power Supply", "Antec", ["750W", "ANTEC", "GOLD", "PSU"]),
        ("UPS", "APC Back-UPS 750VA Pure Sinewave UPS", "APC", ["750VA", "APC", "UPS"]),
        ("NCS", "TP-Link 8 Port Gigabit Unmanaged Switch", "TP-Link", ["08 PORT", "GIGABIT", "SWITCH", "TP-LINK"]),
        ("NCR", "Asus RT-AX3000 Dual Band WiFi 6 Router", "Asus", ["ROUTER", "AX3000", "ASUS"]),
        ("CNC", "Generic 50m Cat5e Network Patch Cable", None, ["50M", "CAT5E", "NETWORK"]),
        ("CVG", "UGREEN HDMI 2.0 3m 4K Braided Cable", "UGREEN", ["HDMI", "3M", "4K", "UGREEN"]),
        ("CUC", "Gizzu 2m USB-C to USB-C 100W Charging Cable", "Gizzu", ["2M", "100W", "GIZZU"]),
        ("MSW", "Logitech M171 Wireless Optical Mouse Black", "Logitech", ["WIRELESS", "LOGITECH", "M171"]),
        ("KBC", "Logitech MK270 Wireless Keyboard and Mouse Combo", "Logitech", ["WIRELESS", "LOGITECH", "MK270"]),
        ("HS", "Logitech H390 USB Noise Cancelling Headset Black", "Logitech", ["USB", "LOGITECH"]),
        ("GRA", "Asus Dual GeForce RTX 5060 OC 8GB Graphics Card", "Asus", ["RTX", "8GB", "ASUS"]),
        ("CPU", "AMD Ryzen 5 5500 6C/12T 4.2GHz AM4 Processor", "AMD", ["AMD", "6C/12T", "4.2GHZ", "AM4"]),
        ("MB", "ASRock B550M Phantom Gaming AM4 M-ATX Motherboard", "ASRock", ["ASROCK", "B550M", "AM4", "M-ATX"]),
        ("CS", "Antec AX27 Elite ATX RGB Mid-Tower Chassis Black", "Antec", ["ANTEC", "ATX", "RGB", "BLACK"]),
        ("FCP", "DeepCool AG200 120mm CPU Air Cooler", "DeepCool", ["120MM", "DEEPCOOL"]),
        ("TON", "Canon 047 Black Laser Toner Cartridge", "Canon", ["CANON", "047", "BLACK", "TONER"]),
        ("CHP", "HP 305 Black Original Ink Cartridge", "HP", ["HP", "305", "BLACK", "INK"]),
        ("PR", "Creality PLA 1kg Orange 3D Printer Filament", "Creality", ["PLA", "1KG", "ORANGE", "CREALITY"]),
    ],
)
def test_format_fincon_description_per_category(
    cat: str, raw_desc: str, brand: str | None, expected_tokens: list[str]
) -> None:
    cfg = load_dictionary()
    out = format_fincon_description(raw_desc, cat=cat, brand=brand, config=cfg)
    assert out == out.upper()
    assert 1 <= len(out) <= 40
    # Must encode cleanly in cp1252
    out.encode("cp1252")
    for tok in expected_tokens:
        assert tok in out, f"Expected '{tok}' in '{out}' for cat={cat}"


def test_port_count_not_confused_with_port_brand() -> None:
    cfg = load_dictionary()
    out = format_fincon_description("Cudy 8 Port Gigabit PoE+ 30W Switch", cat="NCS", config=cfg)
    assert "08 PORT" in out
    assert "CUDY" in out
    # "PORT" should only appear once as part of "08 PORT", not duplicated as brand
    assert out.count("PORT") == 1


def test_non_cp1252_characters_are_sanitized() -> None:
    cfg = load_dictionary()
    out = format_fincon_description(
        "AMD Ryzen™ 7 7800X3D® — 4.2GHz AM5",
        cat="CPU",
        brand="AMD",
        config=cfg,
    )
    assert "™" not in out
    assert "®" not in out
    assert "—" not in out
    out.encode("cp1252")
    assert len(out) <= 40


def test_infer_fincon_category_from_xml_and_description() -> None:
    cfg = load_dictionary()
    assert infer_fincon_category("—", "ADATA 16GB DDR5 5600 SODIMM", "Memory", cfg) == "MEM"
    assert infer_fincon_category("—", "Port 15.6 inch Toploader Bag", "computing/bags-sleeves/toploaders", cfg) == "BAG"
    assert infer_fincon_category("SSD", "Inherited cat", None, cfg) == "SSD"
    assert infer_fincon_category("—", "Unknown Widget XYZ", None, cfg, default_category="UNI") == "UNI"


def test_category_inference_rdimm_and_word_boundaries() -> None:
    cfg = load_dictionary()

    # RDIMM / ECC DIMM classifies as Server (ECC), not Desktop (DK)
    assert infer_fincon_category("—", "16GB DDR4 ECC RDIMM", None, cfg) == "MEM"
    rdimm_slots = extract_description_slots("16GB DDR4 ECC RDIMM", cat="MEM", config=cfg)
    assert rdimm_slots["ramForm"] == "ECC"
    ecc_dimm_slots = extract_description_slots("16GB DDR4 ECC DIMM", cat="MEM", config=cfg)
    assert ecc_dimm_slots["ramForm"] == "ECC"
    rdimm_desc = format_fincon_description("16GB DDR4 ECC RDIMM", cat="MEM", config=cfg)
    assert "ECC" in rdimm_desc
    assert "DK" not in rdimm_desc

    nonecc_slots = extract_description_slots("16GB DDR4 Non-ECC UDIMM", cat="MEM", config=cfg)
    assert nonecc_slots["ramForm"] == "DK"

    # Word boundary guards on fan / ups / 11h / abs
    assert infer_fincon_category("—", "fanless switch", None, cfg) != "FAN"
    assert infer_fincon_category("—", "Fanless 8 Port Gigabit Switch", None, cfg) == "NCS"

    assert infer_fincon_category("—", "cloud backup", None, cfg) != "UPS"
    assert infer_fincon_category("—", "cloud backups", None, cfg) != "UPS"
    assert infer_fincon_category("—", "quick setup guide", None, cfg) != "UPS"
    assert infer_fincon_category("—", "team group widget", None, cfg) != "UPS"

    assert infer_fincon_category("—", "network cables", None, cfg) == "CAB"
    assert extract_description_slots("network cables", config=cfg)["filamentMat"] != "ABS"
    assert extract_description_slots("Network Cabs and Labs", config=cfg)["filamentMat"] != "ABS"
    assert extract_description_slots("Creality ABS 1kg Filament", cat="PR", config=cfg)["filamentMat"] == "ABS"

    assert extract_description_slots('27" 111Hz Monitor', cat="MON", config=cfg)["os"] == ""
    assert extract_description_slots('Lenovo 15.6" Win 11 Home', cat="LAP", config=cfg)["os"] == "11H"
