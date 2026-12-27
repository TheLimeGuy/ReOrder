import io
import json
import re

import pytest

from app.csv_feeds import parse_csv_feed
from app.description_matcher import (
    DICTIONARY_PATH,
    CatalogMatchContext,
    _FeatureTable,
    assign_similarity_groups,
    is_out_of_stock_at_primary_supplier,
    load_dictionary,
    match_catalog_to_supplier_items,
    normalize_for_grouping,
    normalize_for_search,
    search_unmatched_supplier_items,
)
from app.reorder import analyze_stock, load_stock_dataframe
from app.xml_feeds import parse_xml_feed


def test_dictionary_normalization_synonyms_and_typos() -> None:
    cfg = load_dictionary()
    norm = normalize_for_search("LOGITEC BK BT ADAPTOR TYPE-C", cfg)
    assert norm == "logitech black bluetooth adapter usb-c"


def test_same_size_flash_drives_group_but_different_sizes_and_sd_cards_never_merge() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "FD8_A", "description": "8GB USB FLASH DRIVE BLACK"},
        {"itemNo": "FD8_B", "description": "8GB FLASH DRIVE BLUE"},
        {"itemNo": "FD16", "description": "16GB USB FLASH DRIVE"},
        {"itemNo": "SD8", "description": "8GB SD CARD"},
        {"itemNo": "CAB1M", "description": "HDMI CABLE 1M BLACK"},
        {"itemNo": "CAB2M", "description": "HDMI CABLE 2M BLACK"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    # Same-size 8GB flash drives (different colors) group together
    assert by_id["FD8_A"]["groupId"] is not None
    assert by_id["FD8_A"]["groupId"] == by_id["FD8_B"]["groupId"]

    # 8GB vs 16GB flash drives never group together
    assert by_id["FD16"]["groupId"] is None

    # 8GB SD card never groups with 8GB flash drive
    assert by_id["SD8"]["groupId"] is None

    # 1M vs 2M cables never group together
    assert by_id["CAB1M"]["groupId"] is None
    assert by_id["CAB2M"]["groupId"] is None


def test_color_variants_group_together() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "M1", "description": "LOGITECH M171 BLUE WIRELESS MICE"},
        {"itemNo": "M2", "description": "LOGITECH M171 RED WIRELESS MOUSE"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    assert grouped[0]["groupId"] is not None
    assert grouped[0]["groupId"] == grouped[1]["groupId"]
    assert grouped[0]["groupSize"] == 2


def test_never_group_and_always_group_overrides() -> None:
    cfg = load_dictionary()
    cfg["neverGroup"] = [["FD8_A", "FD8_B"]]
    cfg["alwaysGroup"] = [["X1", "X2"]]
    items = [
        {"itemNo": "FD8_A", "description": "8GB USB FLASH DRIVE BLACK"},
        {"itemNo": "FD8_B", "description": "8GB USB FLASH DRIVE BLUE"},
        {"itemNo": "X1", "description": "COMPLETELY DIFFERENT ITEM A"},
        {"itemNo": "X2", "description": "UNRELATED PRODUCT B"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["FD8_A"]["groupId"] is None
    assert by_id["FD8_B"]["groupId"] is None
    assert by_id["X1"]["groupId"] is not None
    assert by_id["X1"]["groupId"] == by_id["X2"]["groupId"]


def test_different_brand_chargers_never_group_together() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "PNA0902215", "description": "90W ACER POWER ADAPTOR FSP"},
        {"itemNo": "PNA0902216", "description": "90W ASUS POWER ADAPTOR FSP"},
        {"itemNo": "PNA0902217", "description": "90W DELL POWER ADAPTOR FSP"},
        {"itemNo": "PNA0902218", "description": "90W HP POWER ADAPTOR FSP"},
        {"itemNo": "PNA0902219", "description": "90W LENOVO POWER ADAPTOR FSP"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    for item in grouped:
        assert item["groupId"] is None


def test_24_port_and_5_port_switches_never_group_but_itemno_in_desc_does() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "GS1024", "description": "24 PORT GIGABIT SWITCH CUDY"},
        {"itemNo": "GS105D", "description": "05 PORT GIGABIT SWITCH CUDY"},
        {"itemNo": "GS105D-2", "description": "5 PORT GIGABIT SWITCH CUDY"},
        {"itemNo": "SUP-123", "description": "ALTERNATIVE FOR GS1024 SWITCH"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    # 05 PORT and 5 PORT group together, but never with 24 PORT
    assert by_id["GS105D"]["groupId"] is not None
    assert by_id["GS105D"]["groupId"] == by_id["GS105D-2"]["groupId"]
    assert by_id["GS1024"]["groupId"] != by_id["GS105D"]["groupId"]

    # SUP-123 mentions GS1024 in description, so they always group
    assert by_id["GS1024"]["groupId"] is not None
    assert by_id["GS1024"]["groupId"] == by_id["SUP-123"]["groupId"]


def test_pre_phrase_typos_punctuation_and_color_suffix_stripping() -> None:
    cfg = load_dictionary()
    assert normalize_for_search("1M USB TO LIGHTNINNG UGREEN CAB", cfg) == "1m usb-a to lightning ugreen cable"
    assert normalize_for_search("2.4GHZ + BT RED UGREEN MOUSE", cfg) == "2.4ghz bluetooth red ugreen mouse"
    assert normalize_for_search("CJIC42P-BK C4000 BLACK INK", cfg) == "sjic42p c4000 black ink"
    assert normalize_for_search("SJIC42P-C C4000 CYAN INK", cfg) == "sjic42p c4000 cyan ink"


def test_shade_and_compound_phrase_replacements_avoid_false_brands() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "FIL1", "description": "PLA 1KG BLUE CREALITY FILAMENT"},
        {"itemNo": "FIL2", "description": "PLA 1KG APPLE GREEN CREALITY FILAMENT"},
        {"itemNo": "MDP1", "description": "UGREEN MINI DP TO HDMI 4K"},
        {"itemNo": "MDP2", "description": "MINI DISPLAY PORT TO HDMI 4K UGREEN"},
        {"itemNo": "DD1", "description": "64GB DUAL DRIVE TYPE C GREEN SANDISK"},
        {"itemNo": "DD2", "description": "64GB DUAL DRIVE BLUE SANDISK"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["FIL1"]["groupId"] is not None
    assert by_id["FIL1"]["groupId"] == by_id["FIL2"]["groupId"]
    assert by_id["MDP1"]["groupId"] is not None
    assert by_id["MDP1"]["groupId"] == by_id["MDP2"]["groupId"]
    assert by_id["DD1"]["groupId"] is not None
    assert by_id["DD1"]["groupId"] == by_id["DD2"]["groupId"]


def test_model_sharing_allows_omitted_brand_or_modifier_but_blocks_generic_ram() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "GI490C", "description": "490 CYAN INK BOTTLE"},
        {"itemNo": "CGI490B", "description": "CANON 490 BLK INK BOTTLE"},
        {"itemNo": "CX300B", "description": "ANTEC CX300 ATX BK CHASSIS"},
        {"itemNo": "CX300W", "description": "ANTEC CHASSIS CX300 ATX ARGB WH"},
        {"itemNo": "EXV48C", "description": "CANON IR CYAN C1325IF TONER"},
        {"itemNo": "EXV48K", "description": "CANON IR BLACK TONER C1325IF/C1335IF"},
        {"itemNo": "CPG445_1", "description": "CANON PG-445 XL BLK"},
        {"itemNo": "CPG445_2", "description": "CANON 445 XL BLACK CARTRIDGE"},
        {"itemNo": "RAM_GEN", "description": "DK DDR4 8GB 3200MHZ"},
        {"itemNo": "RAM_ADA", "description": "DK DDR4 8GB 3200MHZ ADATA"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["GI490C"]["groupId"] is not None
    assert by_id["GI490C"]["groupId"] == by_id["CGI490B"]["groupId"]
    assert by_id["CX300B"]["groupId"] is not None
    assert by_id["CX300B"]["groupId"] == by_id["CX300W"]["groupId"]
    assert by_id["EXV48C"]["groupId"] is not None
    assert by_id["EXV48C"]["groupId"] == by_id["EXV48K"]["groupId"]
    assert by_id["CPG445_1"]["groupId"] is not None
    assert by_id["CPG445_1"]["groupId"] == by_id["CPG445_2"]["groupId"]
    assert by_id["RAM_GEN"]["groupId"] is not None
    assert by_id["RAM_GEN"]["groupId"] == by_id["RAM_ADA"]["groupId"]


def test_printer_vs_consumables_itemno_in_desc_and_ug_prefix_hub() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "L15150", "description": "L15150 ECO TANK 4-IN-1 A3/A4 PRINTER"},
        {"itemNo": "C934591", "description": "EPSON L15150 MAINTENANCE BOX"},
        {"itemNo": "T06C14A", "description": "112 BLACK INK BOTTLE EPSON (L15150)"},
        {"itemNo": "T06C24A", "description": "112 CYAN INK BOTTLE EPSON (L15150)"},
        {"itemNo": "HL1210W", "description": "BROTHER SINGLE FUNCTION MONO LASER"},
        {"itemNo": "DR-1000", "description": "DRUM DCP1610W HL1210W MFC1910W"},
        {"itemNo": "MC-G04", "description": "G4000 MAINTENANCE BOX CANON"},
        {"itemNo": "CMC-G04", "description": "CANON MAINTENANCE BOX CARTRIDGE MC-G04"},
        {"itemNo": "UG-USBC-30316", "description": "UG-4 PORT USB-C HUB"},
        {"itemNo": "UG-USBC-70336", "description": "4 PORT USB C HUB UGREEN"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    # L15150 printer and maintenance box stay ungrouped; 112 ink bottles group with each other
    assert by_id["L15150"]["groupId"] is None
    assert by_id["C934591"]["groupId"] is None
    assert by_id["T06C14A"]["groupId"] is not None
    assert by_id["T06C14A"]["groupId"] == by_id["T06C24A"]["groupId"]

    # Brother mono laser printer and drum unit stay ungrouped
    assert by_id["HL1210W"]["groupId"] is None
    assert by_id["DR-1000"]["groupId"] is None

    # Maintenance box sharing itemNo in description still groups when types intersect
    assert by_id["MC-G04"]["groupId"] is not None
    assert by_id["MC-G04"]["groupId"] == by_id["CMC-G04"]["groupId"]

    # UG-4 prefix expands to ugreen 4 so both hubs group together
    assert by_id["UG-USBC-30316"]["groupId"] is not None
    assert by_id["UG-USBC-30316"]["groupId"] == by_id["UG-USBC-70336"]["groupId"]


def test_usb2_normalization_and_category_type_inference() -> None:
    cfg = load_dictionary()
    for variant in ("32GB USB 2.0", "32GB USB 2", "32GB USB2.0", "32GB USB2"):
        norm = normalize_for_search(variant, cfg)
        assert norm == "32gb usb2"
        _, _, _, _, num_tokens, _, _ = normalize_for_grouping(norm, cfg)
        assert num_tokens == set()

    items = [
        {"itemNo": "HS-USB-M200-32G U2", "description": "32GB USB2 HIKISEMI", "cat": "FD"},
        {"itemNo": "SD-MICRO-32", "description": "32GB MICROSD CARD", "cat": "FD"},
        {"itemNo": "LAP-SCR-15", "description": 'GENERIC 15" LAPTOP SCREEN', "cat": "MON"},
        {"itemNo": "HUB-U2-4P", "description": "4 PORT USB 2.0 HUB", "cat": "HUB"},
    ]
    ft = _FeatureTable(items, cfg)
    flash_idx = next(i for i, g in enumerate(cfg["exclusiveTypes"]) if "flashdrive" in g)
    microsd_idx = next(i for i, g in enumerate(cfg["exclusiveTypes"]) if "microsd" in g)
    notebook_idx = next(i for i, g in enumerate(cfg["exclusiveTypes"]) if "notebook" in g)

    # Untyped FD item infers flashdrive in type_sets and canonical token in group_sigs
    assert ft.type_sets[0] == {flash_idx}
    assert "flashdrive" in ft.group_sigs[0].split()

    # Conflicting/existing types in description are preserved and not overwritten by cat
    assert ft.type_sets[1] == {microsd_idx}
    assert ft.type_sets[2] == {notebook_idx}

    # Non-FD USB2 hub does not infer flashdrive (it is typed as hub)
    hub_idx = next(i for i, g in enumerate(cfg["exclusiveTypes"]) if "hub" in g)
    assert ft.type_sets[3] == {hub_idx}


def test_cross_brand_alternative_grouping_cables_and_supplier_categories() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "HD101-10129", "description": "HDMI 2M 4K CABLE UGREEN", "cat": "CVG"},
        {"itemNo": "AX-CBL-HDMI-2", "description": "HDMI 2M 4K CABLE", "cat": "CVG"},
        {"itemNo": "HD101-10115", "description": "HDMI 1M 4K CABLE UGREEN", "cat": "CVG"},
        {"itemNo": "AX-CBL-HDMI-1", "description": "HDMI 1M 4K CABLE", "cat": "CVG"},
        {"itemNo": "GCPHH1", "description": "1M 4K HDMI GIZZU", "cat": "CAB"},
        {"itemNo": "CANON-INK", "description": "CANON BLACK INK BOTTLE", "cat": "INK"},
        {"itemNo": "EPSON-INK", "description": "EPSON BLACK INK BOTTLE", "cat": "INK"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["HD101-10129"]["groupId"] is not None
    assert by_id["HD101-10129"]["groupId"] == by_id["AX-CBL-HDMI-2"]["groupId"]
    assert by_id["HD101-10115"]["groupId"] is not None
    assert by_id["HD101-10115"]["groupId"] == by_id["AX-CBL-HDMI-1"]["groupId"]
    assert by_id["HD101-10115"]["groupId"] == by_id["GCPHH1"]["groupId"]
    assert by_id["HD101-10129"]["groupId"] != by_id["HD101-10115"]["groupId"]
    assert by_id["CANON-INK"]["groupId"] is None
    assert by_id["EPSON-INK"]["groupId"] is None

    sup_items = [
        {
            "sku": "SUP-FD-1",
            "description": "Verbatim 32GB Classic",
            "category": "Computer peripherals, Storage, Flash drives, On promotion",
        }
    ]
    ft_sup = _FeatureTable(sup_items, cfg, code_key="sku")
    flash_idx = next(i for i, g in enumerate(cfg["exclusiveTypes"]) if "flashdrive" in g)
    assert ft_sup.type_sets[0] == {flash_idx}


def test_high_volume_items_above_4_avg_sales_are_not_grouped() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "CAB-A", "description": "2M CAT6 CABLE BLUE", "averageSales": 6},
        {"itemNo": "CAB-B", "description": "2M CAT6 CABLE BLACK", "averageSales": 2},
        {"itemNo": "CAB-C", "description": "2M CAT6 CABLE GREY", "averageSales": 3},
        {"itemNo": "FD-A", "description": "64GB USB2 FLASH DRIVE RED", "averageSales": 5},
        {"itemNo": "FD-B", "description": "64GB USB2 FLASH DRIVE BLUE", "averageSales": 1},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    # CAB-A (avg 6 > 4) stays standalone, while CAB-B & CAB-C (<= 4) group together
    assert by_id["CAB-A"]["groupId"] is None
    assert by_id["CAB-B"]["groupId"] is not None
    assert by_id["CAB-B"]["groupId"] == by_id["CAB-C"]["groupId"]

    # FD-A (avg 5 > 4) stays standalone, leaving FD-B alone
    assert by_id["FD-A"]["groupId"] is None
    assert by_id["FD-B"]["groupId"] is None


def test_ryzen_tier_normalization_and_grouping_isolation() -> None:
    cfg = load_dictionary()

    assert normalize_for_search("LENOVO R7-7730U 16GB", cfg) == "lenovo cpu-tier-7 7730u 16gb"
    assert normalize_for_search("LENOVO Ryzen 7 7730U 16GB", cfg) == "lenovo cpu-tier-7 7730u 16gb"
    assert normalize_for_search("LENOVO Ryzen-7-7730U 16GB", cfg) == "lenovo cpu-tier-7 7730u 16gb"
    assert normalize_for_search("AMD Ryzen™ 7 7800X3D®", cfg) == "amd cpu-tier-7 7800x3d"
    assert normalize_for_search("LENOVO IP 1 R5- 8GB", cfg) == "lenovo ip 1 cpu-tier-5 8gb"
    assert normalize_for_search("PCB-CUBE-R5-3500", cfg) == "pcb-cube-r5-3500"

    items = [
        {"itemNo": "LAP-R7-A", "description": "LENOVO V15 R7-7730U 16GB 512GB W11H"},
        {"itemNo": "LAP-R7-B", "description": "LENOVO V15 RYZEN 7 7730U 16GB 512GB W11H"},
        {"itemNo": "LAP-R5-A", "description": "LENOVO V15 R5-7520U 8GB 512GB W11H"},
        {"itemNo": "LAP-R5-B", "description": "LENOVO V15 RYZEN 5 7520U 8GB 512GB W11H"},
        {"itemNo": "CPU-R3-A", "description": "AMD R3 4100 4C/8T 4.0GHZ"},
        {"itemNo": "CPU-R3-B", "description": "AMD RYZEN 3 4100 4C/8T 4.0GHZ"},
        {"itemNo": "CPU-R9-A", "description": "AMD R9 9950X 16C/32T AM5"},
        {"itemNo": "CPU-R9-B", "description": "AMD RYZEN 9 9950X 16C/32T AM5"},
        # Same specs except Ryzen tier (and even cross-brand) must never merge across tiers
        {"itemNo": "TIER-R5", "description": 'HP 255 R5 16GB 512GB 15.6" W11H'},
        {"itemNo": "TIER-R7", "description": 'HP 255 RYZEN 7 16GB 512GB 15.6" W11H'},
        {"itemNo": "TIER-R3-XB", "description": 'ASUS 255 RYZEN 3 16GB 512GB 15.6" W11H'},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["LAP-R7-A"]["groupId"] is not None
    assert by_id["LAP-R7-A"]["groupId"] == by_id["LAP-R7-B"]["groupId"]

    assert by_id["LAP-R5-A"]["groupId"] is not None
    assert by_id["LAP-R5-A"]["groupId"] == by_id["LAP-R5-B"]["groupId"]

    assert by_id["CPU-R3-A"]["groupId"] is not None
    assert by_id["CPU-R3-A"]["groupId"] == by_id["CPU-R3-B"]["groupId"]

    assert by_id["CPU-R9-A"]["groupId"] is not None
    assert by_id["CPU-R9-A"]["groupId"] == by_id["CPU-R9-B"]["groupId"]

    assert by_id["LAP-R7-A"]["groupId"] != by_id["LAP-R5-A"]["groupId"]
    assert by_id["TIER-R5"]["groupId"] is None
    assert by_id["TIER-R7"]["groupId"] is None
    assert by_id["TIER-R3-XB"]["groupId"] is None


def test_cross_brand_cpu_tier_normalization_all_tiers() -> None:
    cfg = load_dictionary()

    for tier in (3, 5, 7, 9):
        expected = f"cpu-tier-{tier}"
        variants = [
            f"i{tier}",
            f"core i{tier}",
            f"ultra {tier}",
            f"core ultra {tier}",
            f"core {tier}",
            f"ryzen {tier}",
            f"ryzen-{tier}",
            f"ryzen ai {tier}",
            f"r{tier}",
        ]
        for variant in variants:
            assert normalize_for_search(variant, cfg) == expected

        # Hyphenated and spaced model suffixes preserve specific CPU model token
        assert normalize_for_search(f"LENOVO i{tier}-1335U 16GB", cfg) == f"lenovo {expected} 1335u 16gb"
        assert normalize_for_search(f"ASUS Core Ultra {tier}-125U 16GB", cfg) == f"asus {expected} 125u 16gb"
        assert normalize_for_search(f"DELL Core {tier}-120U 16GB", cfg) == f"dell {expected} 120u 16gb"
        assert normalize_for_search(f"HP Ryzen {tier} 7520U 8GB", cfg) == f"hp {expected} 7520u 8gb"
        assert normalize_for_search(f"ACER R{tier}-7520U 8GB", cfg) == f"acer {expected} 7520u 8gb"
        assert normalize_for_search(f"LENOVO Ryzen AI {tier} 340 16GB", cfg) == f"lenovo {expected} 340 16gb"

    # Guardrails: non-CPU SKUs/units must not become cpu-tier-* tokens, and 3.0 stays 3.0 (never standalone "3")
    assert normalize_for_search("SANDISK ULTRA 3.0 64GB", cfg) == "sandisk ultra 3.0 64gb"
    assert normalize_for_search("SANDISK ULTRA 5GB", cfg) == "sandisk ultra 5gb"
    assert normalize_for_search("CORE 500 PSU", cfg) == "core 500 psu"


def test_cross_brand_cpu_tier_supplier_xml_search() -> None:
    cfg = load_dictionary()
    ctx = CatalogMatchContext([], cfg)
    supplier_items = [
        {
            "sku": "SUP-I5",
            "brand": "LENOVO",
            "description": "V15 I5-1335U 16GB 512GB",
            "supplierName": "DistA",
            "stockQty": 5,
        },
        {
            "sku": "SUP-U5",
            "brand": "ASUS",
            "description": "ZENBOOK ULTRA 5-125U 16GB 512GB",
            "supplierName": "DistA",
            "stockQty": 3,
        },
        {
            "sku": "SUP-C5",
            "brand": "DELL",
            "description": "INSPIRON CORE 5 120U 16GB 512GB",
            "supplierName": "DistA",
            "stockQty": 4,
        },
        {
            "sku": "SUP-R5",
            "brand": "HP",
            "description": "255 G10 RYZEN 5 7520U 8GB 512GB",
            "supplierName": "DistA",
            "stockQty": 6,
        },
        {
            "sku": "SUP-I7",
            "brand": "LENOVO",
            "description": "V15 I7-1355U 16GB 512GB",
            "supplierName": "DistA",
            "stockQty": 5,
        },
        {
            "sku": "SUP-R3",
            "brand": "HP",
            "description": "255 G10 R3-7320U 8GB 256GB",
            "supplierName": "DistA",
            "stockQty": 2,
        },
        {
            "sku": "SUP-U9",
            "brand": "ASUS",
            "description": "ROG CORE ULTRA 9 185H 32GB 1TB",
            "supplierName": "DistA",
            "stockQty": 1,
        },
    ]

    # Searching "Ryzen 5", "R5", "i5", or "Ultra 5" returns all Tier 5 laptops and excludes Tier 3/7/9
    for q in ("Ryzen 5", "R5", "i5", "Ultra 5", "Core Ultra 5"):
        res = search_unmatched_supplier_items(q, supplier_items, ctx)
        skus = {it["sku"] for it in res["items"]}
        assert skus == {"SUP-I5", "SUP-U5", "SUP-C5", "SUP-R5"}

    # Searching Tier 7, 3, 9 isolates each tier accurately
    assert {it["sku"] for it in search_unmatched_supplier_items("Ryzen 7", supplier_items, ctx)["items"]} == {"SUP-I7"}
    assert {it["sku"] for it in search_unmatched_supplier_items("i3", supplier_items, ctx)["items"]} == {"SUP-R3"}
    assert {it["sku"] for it in search_unmatched_supplier_items("r9", supplier_items, ctx)["items"]} == {"SUP-U9"}

    # Specific CPU model searches continue to narrow accurately
    assert {it["sku"] for it in search_unmatched_supplier_items("125u", supplier_items, ctx)["items"]} == {"SUP-U5"}
    assert search_unmatched_supplier_items("1335u", supplier_items, ctx)["items"][0]["sku"] == "SUP-I5"
    assert {it["sku"] for it in search_unmatched_supplier_items("i5-1335u", supplier_items, ctx)["items"]} == {"SUP-I5"}
    assert search_unmatched_supplier_items("7520u", supplier_items, ctx)["items"][0]["sku"] == "SUP-R5"
    assert {it["sku"] for it in search_unmatched_supplier_items("r5-7520u", supplier_items, ctx)["items"]} == {"SUP-R5"}


def test_attribute_extractor_usbc_cables_and_word_boundary_negatives() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "CUC-1", "description": "Gizzu 2m USB-C to USB-C 100W Charging Cable", "cat": "CUC"},
        {"itemNo": "CUC-2", "description": "UGREEN 2m Type-C to Type-C 100W Braided Cable", "cat": "CAB"},
        {"itemNo": "CUC-60", "description": "Gizzu 2m USB-C to USB-C 60W Cable", "cat": "CUC"},
        {"itemNo": "CUA-1", "description": "UGREEN 2m USB-A to USB-C 100W Cable", "cat": "CAB"},
        {"itemNo": "HDD-PWR", "description": "Seagate 4TB 3.5 SATA Powered Internal HDD", "cat": "HDD"},
        {"itemNo": "HDD-WRD", "description": "Seagate 4TB 3.5 SATA Wired Internal HDD", "cat": "HDD"},
        {"itemNo": "HDD-NAS", "description": "WD Red 4TB 3.5 SATA Internal HDD", "cat": "HDD"},
        {"itemNo": "RAM-REG", "description": "Kingston 16GB DDR4 3200MHz Regular Desktop DIMM", "cat": "MEM"},
        {"itemNo": "RAM-ECC", "description": "Kingston 16GB DDR4 3200MHz ECC RDIMM", "cat": "MEM"},
        {"itemNo": "SW-MSG108", "description": "Generic 8 Port 10/100 Unmanaged Switch", "cat": "NCS"},
        {"itemNo": "TL-SG108", "description": "TP-Link 8 Port Managed Switch", "cat": "NCS"},
        {"itemNo": "SSD-GEN4", "description": "Kingston 1TB M.2 NVMe SSD 15.0V 19100", "cat": "SSD"},
        {"itemNo": "SSD-GEN5", "description": "Samsung 9100 Pro 1TB M.2 NVMe PCIe 5.0 SSD", "cat": "SSD"},
    ]
    ft = _FeatureTable(items, cfg)
    by_id = {items[i]["itemNo"]: ft.attr_keys[i] for i in range(len(items))}

    # USB-C-to-USB-C cable pairs share attribute key; different wattage or direction does not
    assert by_id["CUC-1"] == ("cable", "usb-c-to-usb-c", "2m", "100w")
    assert by_id["CUC-1"] == by_id["CUC-2"]
    assert by_id["CUC-60"] == ("cable", "usb-c-to-usb-c", "2m", "60w")
    assert by_id["CUA-1"] != by_id["CUC-1"]

    # Grouping via assign_similarity_groups clusters matching USB-C-to-USB-C cables
    grouped = assign_similarity_groups(items[:4], cfg)
    g_by_id = {it["itemNo"]: it for it in grouped}
    assert g_by_id["CUC-1"]["groupId"] is not None
    assert g_by_id["CUC-1"]["groupId"] == g_by_id["CUC-2"]["groupId"]
    assert g_by_id["CUC-60"]["groupId"] != g_by_id["CUC-1"]["groupId"]
    assert g_by_id["CUA-1"]["groupId"] != g_by_id["CUC-1"]["groupId"]

    # "powered" / "wired" HDD != NAS, while WD Red is NAS
    assert by_id["HDD-PWR"] == ("hdd", "internal", "desktop", "4tb")
    assert by_id["HDD-WRD"] == ("hdd", "internal", "desktop", "4tb")
    assert by_id["HDD-NAS"] == ("hdd", "internal", "nas", "4tb")

    # "regular" RAM != ECC RDIMM
    assert by_id["RAM-REG"] == ("ram", "ddr4", "udimm", "16gb", "3200mhz", False)
    assert by_id["RAM-ECC"] == ("ram", "ddr4", "ecc-rdimm", "16gb", "3200mhz", False)

    # Switch SKU "sg" and "managed" vs "unmanaged" word boundaries
    assert by_id["SW-MSG108"] == ("switch", "8", "10/100", False, False)
    assert by_id["TL-SG108"] == ("switch", "8", "gigabit", False, True)

    # SSD "5.0" / "9100" word boundaries
    assert by_id["SSD-GEN4"] == ("ssd", "internal", "m2-2280", "1tb")
    assert by_id["SSD-GEN5"] == ("ssd", "internal", "m2-gen5", "1tb")


def test_lowercase_never_group_suppresses_always_group_across_matchers() -> None:
    cfg = load_dictionary()
    cfg["neverGroup"] = [["cat-1", "sup-1"], ["item-a", "item-b"]]
    cfg["alwaysGroup"] = [["CAT-1", "SUP-1"], ["ITEM-A", "ITEM-B"]]

    catalog = [
        {"itemNo": "CAT-1", "description": "64GB Flash Drive", "supplier": "DistA", "cost": 100.0},
    ]
    supplier_items = [
        {"sku": "SUP-1", "description": "64GB Flash Drive", "supplierName": "DistA", "price": 95.0, "stockQty": 5},
    ]

    ctx = CatalogMatchContext(catalog, cfg)
    assert "SUP-1" not in ctx.always_group_codes
    assert ctx.is_sku_excluded(supplier_items[0]) is False
    assert ctx.find_fuzzy_matched_indices(supplier_items) == set()

    match_catalog_to_supplier_items(catalog, supplier_items, cfg)
    assert catalog[0]["supplierMatches"] == []

    grouped = assign_similarity_groups(
        [
            {"itemNo": "ITEM-A", "description": "Identical Gadget Alpha"},
            {"itemNo": "ITEM-B", "description": "Identical Gadget Alpha"},
        ],
        cfg,
    )
    assert grouped[0]["groupId"] is None
    assert grouped[1]["groupId"] is None


def test_dictionary_structural_integrity() -> None:
    raw = json.loads(DICTIONARY_PATH.read_text(encoding="utf-8"))
    for section in (
        "synonyms",
        "typos",
        "phraseReplacements",
        "ignoredForGrouping",
        "categoryTypes",
        "supplierCategoryTypes",
        "exclusiveTypes",
        "strictTypes",
        "brandTokens",
        "descriptionTemplates",
        "descriptionAbbreviations",
    ):
        assert section in raw, f"Missing dictionary section: {section}"

    # 1. Zero self-mappings, canonical lowercase/trimmed keys & values, and zero multi-hop cycles/chains
    for section in ("synonyms", "typos", "phraseReplacements", "supplierCategoryTypes"):
        mapping: dict[str, str] = raw[section]
        for k, v in mapping.items():
            assert k == k.strip().lower(), f"{section} key not canonical lowercase/trimmed: {k!r}"
            assert v == v.strip().lower(), f"{section} value not canonical lowercase/trimmed: {k!r} -> {v!r}"
            assert k != v, f"Self-mapping in {section}: {k!r} -> {v!r}"

    for section in ("synonyms", "typos", "descriptionAbbreviations"):
        mapping = raw[section]
        for k, v in mapping.items():
            assert k.strip().lower() != v.strip().lower(), f"Self-mapping in {section}: {k!r}"
            assert v not in mapping, f"Multi-hop chain/cycle in {section}: {k!r} -> {v!r} -> {mapping[v]!r}"

    # 2. Zero duplicate keys across normalization sections
    assert not (set(raw["synonyms"]) & set(raw["typos"]))
    assert not (set(raw["synonyms"]) & set(raw["phraseReplacements"]))

    # 3. Zero duplicates inside token lists & canonical lowercase/trimmed form
    for list_key in ("ignoredForGrouping", "brandTokens"):
        seen: set[str] = set()
        for entry in raw[list_key]:
            assert entry == entry.strip().lower(), f"{list_key} entry not canonical: {entry!r}"
            assert entry not in seen, f"Duplicate entry in {list_key}: {entry!r}"
            seen.add(entry)

    token_re = re.compile(r'^[a-z0-9.\-+"]+$')
    exc_map: dict[str, int] = {}
    for idx, group in enumerate(raw["exclusiveTypes"]):
        for kw in group:
            assert kw == kw.strip().lower()
            assert token_re.match(kw), f"Non-tokenizable keyword in exclusiveTypes: {kw!r}"
            assert kw not in exc_map, f"Duplicate keyword in exclusiveTypes: {kw!r}"
            exc_map[kw] = idx

    strict_map: dict[str, int] = {}
    for idx, group in enumerate(raw["strictTypes"]):
        for kw in group:
            assert kw == kw.strip().lower()
            assert token_re.match(kw), f"Non-tokenizable keyword in strictTypes: {kw!r}"
            assert kw not in strict_map, f"Duplicate keyword in strictTypes: {kw!r}"
            strict_map[kw] = idx

    # 4. Zero contradictions between synonyms, ignoredForGrouping, brandTokens, exclusiveTypes, and strictTypes
    ignored = set(raw["ignoredForGrouping"])
    brands = set(raw["brandTokens"])
    assert not (ignored & set(exc_map)), f"ignoredForGrouping overlaps exclusiveTypes: {ignored & set(exc_map)}"
    assert not (ignored & set(strict_map)), f"ignoredForGrouping overlaps strictTypes: {ignored & set(strict_map)}"
    assert not (ignored & brands), f"ignoredForGrouping overlaps brandTokens: {ignored & brands}"
    assert not (brands & set(exc_map)), f"brandTokens overlaps exclusiveTypes: {brands & set(exc_map)}"
    assert not (brands & set(strict_map)), f"brandTokens overlaps strictTypes: {brands & set(strict_map)}"

    for src, dst in raw["synonyms"].items():
        if src in exc_map and dst in exc_map:
            assert exc_map[src] == exc_map[dst], f"Synonym contradicts exclusiveTypes: {src!r} -> {dst!r}"
        if src in strict_map and dst in strict_map:
            assert strict_map[src] == strict_map[dst], f"Synonym contradicts strictTypes: {src!r} -> {dst!r}"
        assert not (src in strict_map and dst in exc_map), f"Synonym maps strictType {src!r} into exclusiveType {dst!r}"
        assert not (src in exc_map and dst in strict_map), f"Synonym maps exclusiveType {src!r} into strictType {dst!r}"

    # 5. Mutually exclusive spec terms occupy distinct strictTypes groups
    disjoint_sets = [
        ("sodimm", "udimm", "rdimm"),
        ("ecc", "nonecc"),
        ("gigabit", "fast-ethernet"),
        ("gold", "platinum", "bronze"),
        ("surveillance", "nas", "enterprise"),
        ("online", "line-interactive", "offline"),
        ("micro-hdmi", "mini-hdmi"),
        ("am4", "am5", "lga1700", "lga1851", "lga1200", "lga1151"),
    ]
    for disjoint_group in disjoint_sets:
        ids = [strict_map[tok] for tok in disjoint_group]
        assert len(set(ids)) == len(disjoint_group), (
            f"Mutually exclusive tokens share strictTypes group: {disjoint_group}"
        )

    # 6. Category mappings resolve to exclusiveTypes (except template-only "cable")
    for cat_code, target in raw["categoryTypes"].items():
        assert target in exc_map, f"categoryTypes[{cat_code!r}] -> {target!r} missing from exclusiveTypes"
    for sup_cat, target in raw["supplierCategoryTypes"].items():
        if target == "cable":
            continue
        assert target in exc_map, f"supplierCategoryTypes[{sup_cat!r}] -> {target!r} missing from exclusiveTypes"


def test_short_token_ink_color_and_normalization_traps() -> None:
    cfg = load_dictionary()

    # MS Office, Windows 11/10 shorthands, 1ms monitor, Stereo MS headset must never rewrite "ms" to "mouse"
    assert normalize_for_search("MS OFFICE 365 FAMILY", cfg) == "ms microsoft 365 family"
    assert normalize_for_search("MS OFFICE HOME 2024", cfg) == "ms office home 2024"
    assert normalize_for_search("MS Windows 11 Pro", cfg) == "ms win11pro"
    assert normalize_for_search("MS Win 11 Pro", cfg) == "ms win11pro"
    assert normalize_for_search("MS Win 11 Home", cfg) == "ms win11home"
    assert normalize_for_search("MS W11P", cfg) == "ms win11pro"
    assert normalize_for_search("MS 11H", cfg) == "ms win11home"
    assert normalize_for_search("KB MS WIN 11 PRO", cfg) == "keyboard mouse win11pro"
    assert normalize_for_search("27 INCH 1 MS MPRT MONITOR", cfg) == '27" 1ms mprt monitor'
    assert normalize_for_search("HEADSET STEREO MS USB", cfg) == "headset stereo ms usb"
    assert normalize_for_search("KB MS COMBO WIRED", cfg) == "keyboard mouse combo wired"

    # Switch speed tokens normalize to tokenizable canonical strictTypes values
    assert normalize_for_search("8 Port 10/100 Switch", cfg) == "8 port fast-ethernet switch"
    assert normalize_for_search("8 Port 10/100Mbps Switch", cfg) == "8 port fast-ethernet switch"
    assert normalize_for_search("8 Port Fast Ethernet Switch", cfg) == "8 port fast-ethernet switch"
    assert normalize_for_search("5 Port 10/100/1000 Switch", cfg) == "5 port gigabit switch"
    assert normalize_for_search("5 Port 10/100/1000Mbps Switch", cfg) == "5 port gigabit switch"
    _, _, _, _, _, _, fast_strict = normalize_for_grouping(normalize_for_search("8 Port 10/100 Switch", cfg), cfg)
    _, _, _, _, _, _, gig_strict = normalize_for_grouping(normalize_for_search("8 Port 10/100/1000 Switch", cfg), cfg)
    assert fast_strict and gig_strict and fast_strict != gig_strict

    # Ink color SKU numbers stay distinct (no collapse to "664")
    assert normalize_for_search("6641 BLACK INK BOTTLE", cfg) == "6641 black ink"
    assert normalize_for_search("6642 CYAN INK BOTTLE", cfg) == "6642 cyan ink"

    # UDIMM never collapses to "desktop" exclusive type
    assert normalize_for_search("16GB DDR4 3200MHZ UDIMM", cfg) == "16gb ddr4 3200mhz udimm"

    # USB 3.0 becomes usb3 (never standalone "3"), 2.4 GHz stays 2.4ghz (never corrupting CPU clock)
    assert normalize_for_search("USB 3.0 2M EXTENSION CABLE", cfg) == "usb3 2m extension cable"
    assert normalize_for_search("USB 3.0 3M CABLE", cfg) == "usb3 3m cable"
    assert normalize_for_search("2.4 GHZ WIRELESS MOUSE", cfg) == "2.4ghz wireless mouse"
    assert normalize_for_search("CPU @2.4 GHZ", cfg) == "cpu 2.4ghz"

    # Standalone RD (brand abbreviation) is not erased into color "red"
    assert normalize_for_search("RD MECH KEYBOARD", cfg) == "rd mech keyboard"

    # Power supply is not rewritten to adapter
    assert normalize_for_search("650W BRONZE POWER SUPPLY", cfg) == "650w bronze power supply"

    # Quoted monitor size replacement works without \b boundary failure
    assert normalize_for_search('23.8" FHD MONITOR', cfg) == '24" fhd monitor'

    # Cable typo "to lighting" normalizes to lightning while real ambient lighting stays untouched
    assert normalize_for_search("2M USB C TO LIGHTING CABLE", cfg) == "2m usb-c to lightning cable"
    assert normalize_for_search("RGB AMBIENT LIGHTING KIT", cfg) == "rgb ambient lighting kit"

    # Dell OP/LAT phrases work without global 2-letter synonym pollution
    assert normalize_for_search("DELL OP 7010 I5", cfg) == "dell optiplex 7010 cpu-tier-5"
    assert normalize_for_search("DELL LAT 5420 I7", cfg) == "dell latitude 5420 cpu-tier-7"
    assert normalize_for_search("OP AMP MODULE", cfg) == "op amp module"

    # Core i-series CI shorthand normalizes cleanly without colliding with chassis C7
    assert normalize_for_search("DELL CI5-1245U 16GB", cfg) == "dell cpu-tier-5 1245u 16gb"
    assert normalize_for_search("ANTEC C7 ARGB CHASSIS", cfg) == "antec c7 argb chassis"

    # Gold-colored USB-C charger is not mistaken for an 80+ Gold PSU
    gold_chg = [{"itemNo": "CHG-GOLD", "description": "65W Gold USB-C Laptop Charger", "cat": "ADA"}]
    assert _FeatureTable(gold_chg, cfg).attr_keys[0] == ("charger", "usb-c", "65w")


@pytest.mark.parametrize(
    ("category", "item_a", "item_b", "should_group"),
    [
        # Storage
        (
            "storage_pos",
            {"itemNo": "ST-1", "description": "1TB M.2 NVME SSD BRAND-A", "cat": "SSD"},
            {"itemNo": "ST-2", "description": "1TB M.2 NVME SSD BRAND-B", "cat": "SSD"},
            True,
        ),
        (
            "storage_neg_ff",
            {"itemNo": "ST-3", "description": "1TB M.2 2280 NVME SSD BRAND-A", "cat": "SSD"},
            {"itemNo": "ST-4", "description": "1TB M.2 2230 NVME SSD BRAND-B", "cat": "SSD"},
            False,
        ),
        (
            "storage_neg_workload",
            {"itemNo": "HD-1", "description": "4TB 3.5 SATA SURVEILLANCE HDD", "cat": "HDD"},
            {"itemNo": "HD-2", "description": "4TB 3.5 SATA NAS HDD", "cat": "HDD"},
            False,
        ),
        # RAM
        (
            "ram_pos",
            {"itemNo": "RM-1", "description": "DK DDR4 16GB 3200MHZ BRAND-A", "cat": "MEM"},
            {"itemNo": "RM-2", "description": "16GB DDR4 3200MHZ UDIMM DESKTOP MEMORY BRAND-B", "cat": "MEM"},
            True,
        ),
        (
            "ram_neg_sodimm_udimm",
            {"itemNo": "RM-3", "description": "NB DDR5 16GB 5600MHZ BRAND-A", "cat": "MEM"},
            {"itemNo": "RM-4", "description": "DK DDR5 16GB 5600MHZ BRAND-A", "cat": "MEM"},
            False,
        ),
        (
            "ram_neg_udimm_desktop_pc",
            {"itemNo": "RM-5", "description": "16GB DDR4 3200MHZ UDIMM", "cat": "MEM"},
            {"itemNo": "PC-1", "description": "DESKTOP PC I5 16GB 512GB W11P", "cat": "DTP"},
            False,
        ),
        # Monitors
        (
            "mon_pos_238_24",
            {"itemNo": "MN-1", "description": '24" FHD 100HZ MONITOR BRAND-A', "cat": "MON"},
            {"itemNo": "MN-2", "description": '23.8" 1080P 100HZ MONITOR BRAND-B', "cat": "MON"},
            True,
        ),
        (
            "mon_neg_1ms_mouse",
            {"itemNo": "MN-3", "description": '27" FHD 1MS MPRT MONITOR', "cat": "MON"},
            {"itemNo": "MS-1", "description": "27G WIRED OPTICAL MOUSE", "cat": "MS"},
            False,
        ),
        # Laptops / Desktops
        (
            "pc_neg_no_ssd",
            {"itemNo": "LP-1", "description": "DELL LAT 5420 I5-11TH 8GB NO SSD 11PRO", "cat": "REF"},
            {"itemNo": "DT-1", "description": "DELL OP I3-8TH 8GB NO SSD 11PRO", "cat": "DTP"},
            False,
        ),
        (
            "pc_neg_no_ssd_vs_ssd",
            {"itemNo": "DT-2", "description": "BRAND-A DESKTOP I5 16GB NO SSD W11P", "cat": "DTP"},
            {"itemNo": "SS-1", "description": '2.5" 16GB SATA SSD', "cat": "SSD"},
            False,
        ),
        (
            "pc_neg_laptop_vs_desktop",
            {"itemNo": "LP-2", "description": "BRAND-A THINKPAD R5 8GB 256GB 11PRO", "cat": "REF"},
            {"itemNo": "DT-3", "description": "BRAND-B THINKCENTRE R5 8GB 256GB 11PRO", "cat": "DTP"},
            False,
        ),
        # Networking
        (
            "net_pos_switch",
            {"itemNo": "SW-1", "description": "05 PORT GIGABIT SWITCH BRAND-A", "cat": "NCS"},
            {"itemNo": "SW-2", "description": "5 PORT 10/100/1000 SWITCH BRAND-B", "cat": "NCS"},
            True,
        ),
        (
            "net_neg_router_vs_extender",
            {"itemNo": "RT-1", "description": "ROUTER AX1500 BRAND-A", "cat": "NCR"},
            {"itemNo": "EX-1", "description": "RANGE EXTENDER AX1500 BRAND-B", "cat": "NCR"},
            False,
        ),
        (
            "net_neg_gigabit_vs_fast",
            {"itemNo": "SW-3", "description": "8 PORT GIGABIT SWITCH BRAND-A", "cat": "NCS"},
            {"itemNo": "SW-4", "description": "8 PORT 10/100 SWITCH BRAND-A", "cat": "NCS"},
            False,
        ),
        # Cables / Adapters
        (
            "cab_pos_hdmi",
            {"itemNo": "CB-1", "description": "HDMI 2M 4K CABLE BRAND-A", "cat": "CVG"},
            {"itemNo": "CB-2", "description": "2M 4K HDMI CABLE BRAND-B", "cat": "CAB"},
            True,
        ),
        (
            "cab_neg_usbc_vs_usba_to_c",
            {"itemNo": "CB-3", "description": "1M USB C TO C CABLE BRAND-A", "cat": "CAB"},
            {"itemNo": "CB-4", "description": "USB 3 TO TYPE C 1M CABLE BRAND-A", "cat": "CAB"},
            False,
        ),
        (
            "cab_neg_usb3_vs_3m",
            {"itemNo": "CB-5", "description": "USB 3.0 EXTENSION CABLE 1M", "cat": "CAB"},
            {"itemNo": "CB-6", "description": "USB 3M EXTENSION CABLE", "cat": "CAB"},
            False,
        ),
        (
            "cab_neg_a_to_a_vs_a_to_mini",
            {"itemNo": "CB-7", "description": "USB 3.0 2M TYPE A TO A CABLE BRAND-A", "cat": "CUS"},
            {"itemNo": "CB-8", "description": "2M USB A TO MINI CABLE BRAND-A", "cat": "CAB"},
            False,
        ),
        (
            "cab_pos_to_lighting",
            {"itemNo": "CB-9", "description": "2M USB C TO LIGHTING CABLE BRAND-A", "cat": "CAB"},
            {"itemNo": "CB-10", "description": "2M USB-C TO LIGHTNING CABLE BRAND-B", "cat": "CUL"},
            True,
        ),
        (
            "cab_neg_mini_dp_vs_mini_usb",
            {"itemNo": "AD-1", "description": "MINI DP TO HDMI 4K ADAPTER", "cat": "ADA"},
            {"itemNo": "CB-11", "description": "MINI USB TO HDMI 4K ADAPTER", "cat": "ADA"},
            False,
        ),
        # Power / UPS / PSU
        (
            "pwr_neg_gold_vs_bronze_psu",
            {"itemNo": "PS-1", "description": "750W GOLD MODULAR PSU BRAND-A", "cat": "PSU"},
            {"itemNo": "PS-2", "description": "750W BRONZE MODULAR PSU BRAND-A", "cat": "PSU"},
            False,
        ),
        (
            "pwr_neg_psu_vs_charger",
            {"itemNo": "PS-3", "description": "650W POWER SUPPLY BRAND-A", "cat": "PSU"},
            {"itemNo": "CH-1", "description": "650W UNIVERSAL LAPTOP CHARGER BRAND-A", "cat": "PSL"},
            False,
        ),
        (
            "pwr_neg_online_vs_line_interactive",
            {"itemNo": "UP-1", "description": "1000VA ONLINE UPS BRAND-A", "cat": "UPS"},
            {"itemNo": "UP-2", "description": "1000VA LINE INTERACTIVE UPS BRAND-A", "cat": "UPS"},
            False,
        ),
        (
            "pwr_neg_cooler_vs_pc",
            {"itemNo": "CL-1", "description": "240MM LIQUID COOLER BRAND-A", "cat": "FCP"},
            {"itemNo": "PC-2", "description": "U7 Z890 32GB 1TB 240MM COOLER", "cat": "DTP"},
            False,
        ),
        # Printers / Consumables
        (
            "ink_neg_6641_vs_6642",
            {"itemNo": "INK-1", "description": "6641 BLACK 70ML INK BOTTLE BRAND-A", "cat": "CEP"},
            {"itemNo": "INK-2", "description": "6642 CYAN 70ML INK BOTTLE BRAND-A", "cat": "CEP"},
            False,
        ),
        (
            "ink_neg_printer_vs_ink_ecotank",
            {"itemNo": "PR-1", "description": "M9900 ECOTANK 3-IN-1 PRINTER BRAND-A", "cat": "PRE"},
            {"itemNo": "INK-3", "description": "103 BLACK INK BOTTLE ECOTANK M9900", "cat": "CEP"},
            False,
        ),
        # Peripherals & Software
        (
            "per_neg_ms_office_vs_mouse",
            {"itemNo": "SW-10", "description": "MS OFFICE 365 FAMILY 6 USER", "cat": "SWM"},
            {"itemNo": "MS-10", "description": "WIRELESS OFFICE MOUSE 6 BUTTON", "cat": "MSW"},
            False,
        ),
        (
            "per_neg_combo_vs_keyboard",
            {"itemNo": "KB-1", "description": "WIRELESS KEYBOARD COMBO BRAND-A", "cat": "KBC"},
            {"itemNo": "KB-2", "description": "WIRELESS KEYBOARD BRAND-A", "cat": "KB"},
            False,
        ),
        # Bags
        (
            "bag_pos_backpack",
            {"itemNo": "BG-1", "description": '15.6" BACKPACK BLACK BRAND-A', "cat": "BAG"},
            {"itemNo": "BG-2", "description": '16" BACKPACK BLUE BRAND-B', "cat": "BAG"},
            True,
        ),
        (
            "bag_neg_backpack_vs_sleeve",
            {"itemNo": "BG-3", "description": '14" BACKPACK BLACK BRAND-A', "cat": "BAG"},
            {"itemNo": "BG-4", "description": '14" SLEEVE BLACK BRAND-A', "cat": "BAG"},
            False,
        ),
    ],
)
def test_golden_grouping_matrix_all_categories(
    category: str,
    item_a: dict[str, str],
    item_b: dict[str, str],
    should_group: bool,
) -> None:
    cfg = load_dictionary()
    grouped = assign_similarity_groups([dict(item_a), dict(item_b)], cfg)
    same_group = grouped[0]["groupId"] is not None and grouped[0]["groupId"] == grouped[1]["groupId"]
    assert same_group is should_group, f"{category}: expected should_group={should_group}, got {grouped}"


def test_golden_backend_search_accuracy_and_traps() -> None:
    cfg = load_dictionary()
    ctx = CatalogMatchContext([], cfg)
    supplier_items = [
        {
            "sku": "SW-MS365",
            "brand": "Microsoft",
            "description": "MS Office 365 Family 6 User",
            "supplierName": "DistA",
            "stockQty": 5,
        },
        {
            "sku": "MOU-OFF-1",
            "brand": "Acme",
            "description": "Acme Office Pro Wireless Mouse",
            "supplierName": "DistA",
            "stockQty": 10,
        },
        {
            "sku": "MON-1MS",
            "brand": "Acme",
            "description": 'Acme 27" QHD 144Hz 1ms MPRT Gaming Monitor',
            "supplierName": "DistA",
            "stockQty": 4,
        },
        {
            "sku": "INK-6641",
            "brand": "PrintCo",
            "description": "PrintCo 6641 Black 70ml Ink Bottle",
            "supplierName": "DistA",
            "stockQty": 8,
        },
        {
            "sku": "INK-6642",
            "brand": "PrintCo",
            "description": "PrintCo 6642 Cyan 70ml Ink Bottle",
            "supplierName": "DistA",
            "stockQty": 8,
        },
        {
            "sku": "PSU-650",
            "brand": "PowerCo",
            "description": "PowerCo 650W 80+ Bronze Power Supply",
            "supplierName": "DistA",
            "stockQty": 6,
        },
        {
            "sku": "PSU-750G",
            "brand": "PowerCo",
            "description": "PowerCo 750W 80+ Gold Modular PSU",
            "supplierName": "DistA",
            "stockQty": 3,
        },
        {
            "sku": "PSU-850G",
            "brand": "PowerCo",
            "description": "PowerCo 850W 80+ Gold Modular PSU",
            "supplierName": "DistA",
            "stockQty": 3,
        },
        {
            "sku": "CHG-65W",
            "brand": "PowerCo",
            "description": "PowerCo 65W USB-C Laptop Charger",
            "supplierName": "DistA",
            "stockQty": 20,
        },
        {
            "sku": "RAM-D4",
            "brand": "MemCo",
            "description": "MemCo 8GB DDR4 3200MHz SODIMM Notebook Memory",
            "supplierName": "DistA",
            "stockQty": 12,
        },
        {
            "sku": "RAM-D5",
            "brand": "MemCo",
            "description": "MemCo 8GB DDR5 5600MHz SODIMM Notebook Memory",
            "supplierName": "DistA",
            "stockQty": 12,
        },
        {
            "sku": "RAM-UD4",
            "brand": "MemCo",
            "description": "MemCo 16GB DDR4 3200MHz UDIMM Desktop Memory",
            "supplierName": "DistA",
            "stockQty": 7,
        },
        {
            "sku": "SSD-1TB",
            "brand": "StoreCo",
            "description": "StoreCo 1TB M.2 NVMe PCIe 4.0 SSD",
            "supplierName": "DistA",
            "stockQty": 9,
        },
        {
            "sku": "HDD-4T",
            "brand": "StoreCo",
            "description": 'StoreCo 4TB 3.5" Surveillance HDD',
            "supplierName": "DistA",
            "stockQty": 5,
        },
        {
            "sku": "CAB-U3",
            "brand": "CableCo",
            "description": "CableCo 2m USB 3.0 Extension Cable",
            "supplierName": "DistA",
            "stockQty": 15,
        },
        {
            "sku": "CAB-N301",
            "brand": "CableCo",
            "description": "CableCo N301 Micro USB Cable 1m",
            "supplierName": "DistA",
            "stockQty": 15,
        },
        {
            "sku": "CAB-LIG",
            "brand": "CableCo",
            "description": "CableCo 2m USB-C to Lightning Cable",
            "supplierName": "DistA",
            "stockQty": 10,
        },
        {
            "sku": "RT-AX18",
            "brand": "NetCo",
            "description": "NetCo AX1800 Dual Band Wi-Fi 6 Router",
            "supplierName": "DistA",
            "stockQty": 4,
        },
        {
            "sku": "RT-AX15",
            "brand": "NetCo",
            "description": "NetCo AX1500 Dual Band Wi-Fi 6 Router",
            "supplierName": "DistA",
            "stockQty": 4,
        },
        {
            "sku": "UPS-1K",
            "brand": "VoltCo",
            "description": "VoltCo 1000VA Line Interactive UPS",
            "supplierName": "DistA",
            "stockQty": 5,
        },
        {
            "sku": "UPS-2K",
            "brand": "VoltCo",
            "description": "VoltCo 2000VA Line Interactive UPS",
            "supplierName": "DistA",
            "stockQty": 5,
        },
        {
            "sku": "BAG-156",
            "brand": "BagCo",
            "description": 'BagCo 15.6" Laptop Backpack Black',
            "supplierName": "DistA",
            "stockQty": 11,
        },
        {
            "sku": "KB-RD",
            "brand": "KeyCo",
            "description": "KeyCo Redragon Mechanical Gaming Keyboard",
            "supplierName": "DistA",
            "stockQty": 6,
        },
        {
            "sku": "INK-M1120",
            "brand": "PrintCo",
            "description": "PrintCo Black Ink Bottle for M1120 Printer",
            "supplierName": "DistA",
            "stockQty": 3,
        },
        {
            "sku": "KBC-MK120",
            "brand": "Logitech",
            "description": "Logitech MK120 Wired Keyboard and Mouse Combo",
            "supplierName": "DistA",
            "stockQty": 10,
        },
        {
            "sku": "LAP-R5",
            "brand": "LapCo",
            "description": 'LapCo 15.6" Ryzen 5 7520U 8GB 512GB Win 11 Home Notebook',
            "supplierName": "DistA",
            "stockQty": 4,
        },
        {
            "sku": "LAP-CI5",
            "brand": "LapCo",
            "description": 'LapCo 14" CI5-1245U 16GB 512GB Win 11 Pro Notebook',
            "supplierName": "DistA",
            "stockQty": 4,
        },
    ]

    cases = [
        ("ms office", {"SW-MS365"}, {"MOU-OFF-1"}),
        ("1ms 27 monitor", {"MON-1MS"}, {"MOU-OFF-1"}),
        ("6641 ink", {"INK-6641"}, {"INK-6642"}),
        ("6642 ink", {"INK-6642"}, {"INK-6641"}),
        ("power supply 650w", {"PSU-650"}, {"CHG-65W"}),
        ("750w gold psu", {"PSU-750G"}, {"PSU-850G"}),
        ("ddr4 8gb sodimm", {"RAM-D4"}, {"RAM-D5", "RAM-UD4"}),
        ("udimm ddr4", {"RAM-UD4"}, {"RAM-D4", "RAM-D5"}),
        ("usb 3.0 cable", {"CAB-U3"}, {"CAB-N301"}),
        ("usb-c to lighting", {"CAB-LIG"}, set()),
        ("ax1800 router", {"RT-AX18"}, {"RT-AX15"}),
        ("1000va ups", {"UPS-1K"}, {"UPS-2K"}),
        ("mk120", {"KBC-MK120"}, {"INK-M1120"}),
        ("27 inch qhd 144hz", {"MON-1MS"}, set()),
        ("15.6 backpack", {"BAG-156"}, set()),
        ("reddragon keyboard", {"KB-RD"}, set()),
        ("i5 16gb", {"LAP-CI5"}, {"LAP-R5"}),
        ("r5 512gb", {"LAP-R5", "LAP-CI5"}, set()),
        ("non-existent-xyz-99999", set(), set()),
    ]
    for query, expected_skus, forbidden_skus in cases:
        res = search_unmatched_supplier_items(query, supplier_items, ctx)
        got = {it["sku"] for it in res["items"]}
        assert got == expected_skus, f"Query {query!r}: expected {expected_skus}, got {got}"
        assert not (got & forbidden_skus), f"Query {query!r}: unexpected distractors {got & forbidden_skus}"


def test_high_volume_in_stock_and_unknown_stay_ungrouped() -> None:
    cfg = load_dictionary()

    # Helper truth table: unknown, alternative-only, non-primary OOS, bool, NaN are never confirmed OOS
    assert is_out_of_stock_at_primary_supplier({"supplierMatches": []}) is False
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": None}]}
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": True, "matchType": "alternative", "stockQty": 0}]}
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": False, "matchType": "exact", "stockQty": 0}]}
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": False}]}
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": float("nan")}]}
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {
                "supplierMatches": [
                    {"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0},
                    {"isPrimarySupplier": True, "matchType": "fuzzy", "stockQty": 5},
                ]
            }
        )
        is True
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {
                "supplierMatches": [
                    {"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0},
                    {"isPrimarySupplier": True, "matchType": "exact", "stockQty": 5},
                ]
            }
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {
                "supplierMatches": [
                    {"isPrimarySupplier": True, "matchType": "exact", "stockQty": None},
                    {"isPrimarySupplier": True, "matchType": "fuzzy", "stockQty": 0},
                ]
            }
        )
        is False
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}]}
        )
        is True
    )
    assert (
        is_out_of_stock_at_primary_supplier(
            {"supplierMatches": [{"isPrimarySupplier": True, "matchType": "fuzzy", "stockQty": -2}]}
        )
        is True
    )

    # Control: two compatible >4 avgSales items both in stock at their primary suppliers stay ungrouped
    in_stock_items = [
        {
            "itemNo": "CAB-HV-A",
            "description": "2M CAT6 CABLE BLUE",
            "supplier": "Syntech",
            "cost": 50.0,
            "averageSales": 6,
        },
        {
            "itemNo": "CAB-HV-B",
            "description": "2M CAT6 CABLE BLACK",
            "supplier": "Pinnacle",
            "cost": 52.0,
            "averageSales": 7,
        },
    ]
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "CAB-HV-A",
            "vendorCode": "CAB-HV-A",
            "description": "2M CAT6 CABLE BLUE",
            "price": 50.0,
            "stockQty": 12,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "CAB-HV-B",
            "vendorCode": "CAB-HV-B",
            "description": "2M CAT6 CABLE BLACK",
            "price": 52.0,
            "stockQty": 8,
        },
    ]
    match_catalog_to_supplier_items(in_stock_items, supplier_items, cfg)
    assign_similarity_groups(in_stock_items, cfg)
    assert in_stock_items[0]["groupId"] is None
    assert in_stock_items[1]["groupId"] is None

    # Unknown stock (no match / None stockQty / non-primary OOS) does NOT trigger OOS grouping
    unknown_items = [
        {
            "itemNo": "UNK-A",
            "description": "64GB USB2 FLASH DRIVE RED",
            "supplier": "Syntech",
            "cost": 80.0,
            "averageSales": 6,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": None}],
        },
        {
            "itemNo": "UNK-B",
            "description": "64GB USB2 FLASH DRIVE BLUE",
            "supplier": "Pinnacle",
            "cost": 82.0,
            "averageSales": 5,
            "supplierMatches": [{"isPrimarySupplier": False, "matchType": "exact", "stockQty": 0}],
        },
    ]
    assign_similarity_groups(unknown_items, cfg)
    assert unknown_items[0]["groupId"] is None
    assert unknown_items[1]["groupId"] is None

    # Boundary: averageSales == 4 is NOT high-volume and still groups even when in stock
    boundary_items = [
        {
            "itemNo": "BND-A",
            "description": "2M CAT6 CABLE BLUE",
            "averageSales": 4,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 10}],
        },
        {
            "itemNo": "BND-B",
            "description": "2M CAT6 CABLE BLACK",
            "averageSales": 4,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 10}],
        },
    ]
    assign_similarity_groups(boundary_items, cfg)
    assert boundary_items[0]["groupId"] is not None
    assert boundary_items[0]["groupId"] == boundary_items[1]["groupId"]


def test_high_volume_groups_when_primary_supplier_oos_xml_and_csv() -> None:
    cfg = load_dictionary()

    # 1) XML feed with one high-volume item OOS (0) and its compatible equivalent in stock (10)
    xml_bytes = (
        b"<syntechstock><stock>"
        b"<product><sku>HV-XML-A</sku><name>2M CAT6 CABLE BLUE</name><price>50</price>"
        b"<cptstock>0</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock></product>"
        b"<product><sku>HV-XML-B</sku><name>2M CAT6 CABLE BLACK</name><price>52</price>"
        b"<cptstock>10</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock></product>"
        b"</stock></syntechstock>"
    )
    _sup_name, xml_items = parse_xml_feed(io.BytesIO(xml_bytes), filename="syntech.xml")
    cat_xml = [
        {
            "itemNo": "HV-XML-A",
            "description": "2M CAT6 CABLE BLUE",
            "supplier": "Syntech",
            "cost": 50.0,
            "averageSales": 8,
            "inStock": 1.0,
        },
        {
            "itemNo": "HV-XML-B",
            "description": "2M CAT6 CABLE BLACK",
            "supplier": "Syntech",
            "cost": 52.0,
            "averageSales": 6,
            "inStock": 2.0,
        },
    ]
    match_catalog_to_supplier_items(cat_xml, xml_items, cfg)
    assert is_out_of_stock_at_primary_supplier(cat_xml[0]) is True
    assert is_out_of_stock_at_primary_supplier(cat_xml[1]) is False
    assign_similarity_groups(cat_xml, cfg)
    assert cat_xml[0]["groupId"] is not None
    assert cat_xml[0]["groupId"] == cat_xml[1]["groupId"]
    assert cat_xml[0]["groupSize"] == 2
    assert cat_xml[1]["groupSize"] == 2

    # 2) CSV feed with textual "Out of Stock" status
    csv_bytes = (
        b"SKU,Description,Price,Stock\n"
        b"HV-CSV-A,64GB USB2 FLASH DRIVE RED,75.00,Out of Stock\n"
        b"HV-CSV-B,64GB USB2 FLASH DRIVE BLUE,79.00,15\n"
    )
    _csv_sup, csv_items, _cols = parse_csv_feed(io.BytesIO(csv_bytes), filename="acme_stock.csv")
    cat_csv = [
        {
            "itemNo": "HV-CSV-A",
            "description": "64GB USB2 FLASH DRIVE RED",
            "supplier": "acme",
            "cost": 75.0,
            "averageSales": 9,
            "inStock": 0.0,
        },
        {
            "itemNo": "HV-CSV-B",
            "description": "64GB USB2 FLASH DRIVE BLUE",
            "supplier": "acme",
            "cost": 79.0,
            "averageSales": 5,
            "inStock": 1.0,
        },
    ]
    match_catalog_to_supplier_items(cat_csv, csv_items, cfg)
    assert is_out_of_stock_at_primary_supplier(cat_csv[0]) is True
    assert is_out_of_stock_at_primary_supplier(cat_csv[1]) is False
    assign_similarity_groups(cat_csv, cfg)
    assert cat_csv[0]["groupId"] is not None
    assert cat_csv[0]["groupId"] == cat_csv[1]["groupId"]
    assert cat_csv[0]["groupSize"] == 2

    # 3) Explicit oos_item_nos override and OOS low-volume pairing with in-stock high-volume
    override_items = [
        {"itemNo": "OV-A", "description": "2M CAT6 CABLE BLUE", "averageSales": 2},
        {"itemNo": "OV-B", "description": "2M CAT6 CABLE BLACK", "averageSales": 7},
    ]
    assign_similarity_groups(override_items, cfg, oos_item_nos={"ov-a"})
    assert override_items[0]["groupId"] is not None
    assert override_items[0]["groupId"] == override_items[1]["groupId"]

    # 4) Duplicate itemNo rows: OOS status stays scoped per row (does not bleed across suppliers)
    dup_items = [
        {
            "itemNo": "DUP-HV",
            "description": "2M CAT6 CABLE BLUE",
            "averageSales": 6,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {
            "itemNo": "DUP-HV",
            "description": "2M CAT6 CABLE BLUE",
            "averageSales": 6,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 10}],
        },
        {
            "itemNo": "DUP-OTHER",
            "description": "2M CAT6 CABLE BLACK",
            "averageSales": 6,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 10}],
        },
    ]
    assign_similarity_groups(dup_items, cfg)
    # Row 0 (OOS) pairs with Row 1 and Row 2
    assert dup_items[0]["groupId"] is not None
    assert dup_items[0]["groupId"] == dup_items[2]["groupId"]

    # Without the OOS row, two identical in-stock >4 rows stay standalone
    dup_in_stock = [dict(dup_items[1]), dict(dup_items[2])]
    assign_similarity_groups(dup_in_stock, cfg)
    assert dup_in_stock[0]["groupId"] is None
    assert dup_in_stock[1]["groupId"] is None


def test_oos_high_volume_preserves_all_grouping_guardrails() -> None:
    cfg = load_dictionary()
    cfg["neverGroup"] = [["ng-a", "ng-b"]]

    items = [
        # exclusiveTypes: 8GB flash drive (OOS) vs 8GB SD card
        {
            "itemNo": "FD8-OOS",
            "description": "8GB USB FLASH DRIVE BLACK",
            "averageSales": 9,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {"itemNo": "SD8-STK", "description": "8GB SD CARD", "averageSales": 7},
        # size/capacity mismatch: 64GB vs 128GB flash drive
        {
            "itemNo": "FD64-OOS",
            "description": "64GB USB2 FLASH DRIVE RED",
            "averageSales": 9,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {"itemNo": "FD128-STK", "description": "128GB USB2 FLASH DRIVE RED", "averageSales": 8},
        # strictTypes: gigabit vs fast-ethernet switch
        {
            "itemNo": "SW-GIG-OOS",
            "description": "8 PORT GIGABIT SWITCH BRAND-A",
            "cat": "NCS",
            "averageSales": 8,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {"itemNo": "SW-FE-STK", "description": "8 PORT 10/100 SWITCH BRAND-A", "cat": "NCS", "averageSales": 8},
        # structured attribute keys: 100W vs 60W USB-C cable, and USB-C-to-C vs USB-A-to-C
        {
            "itemNo": "CUC-100-OOS",
            "description": "Gizzu 2m USB-C to USB-C 100W Cable",
            "cat": "CUC",
            "averageSales": 10,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {"itemNo": "CUC-60-STK", "description": "Gizzu 2m USB-C to USB-C 60W Cable", "cat": "CUC", "averageSales": 6},
        {
            "itemNo": "CUA-100-STK",
            "description": "UGREEN 2m USB-A to USB-C 100W Cable",
            "cat": "CAB",
            "averageSales": 6,
        },
        # neverGroup override (case-insensitive)
        {
            "itemNo": "NG-A",
            "description": "3M CAT6 CABLE BLUE",
            "averageSales": 10,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {"itemNo": "NG-B", "description": "3M CAT6 CABLE BLACK", "averageSales": 8},
        # itemNo-in-description with disjoint exclusiveTypes (printer vs ink bottle)
        {
            "itemNo": "PR9900",
            "description": "PR9900 ECOTANK 3-IN-1 PRINTER",
            "averageSales": 7,
            "supplierMatches": [{"isPrimarySupplier": True, "matchType": "exact", "stockQty": 0}],
        },
        {"itemNo": "INK9900", "description": "103 BLACK INK BOTTLE PR9900", "averageSales": 9},
    ]

    assign_similarity_groups(items, cfg)
    for item in items:
        assert item["groupId"] is None, f"Expected guardrail to keep {item['itemNo']} ungrouped, got {item}"


def test_analyze_stock_groups_oos_high_volume_with_non_reorder_in_stock_peer() -> None:
    csv_bytes = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","PERIOD 3","IN STOCK","COST","SUPPLIER"\n'
        '"HV-OOS","UGREEN 2M CAT6 CABLE BLUE","CAB",8,8,8,1,50,"Syntech"\n'
        '"HV-OK","UGREEN 2M CAT6 CABLE BLACK","CAB",6,6,6,8,52,"Syntech"\n'
    ).encode("cp1252")
    supplier_items = [
        {
            "supplierName": "Syntech",
            "sku": "HV-OOS",
            "vendorCode": "HV-OOS",
            "description": "UGREEN 2M CAT6 CABLE BLUE",
            "price": 50.0,
            "stockQty": 0,
        },
        {
            "supplierName": "Syntech",
            "sku": "HV-OK",
            "vendorCode": "HV-OK",
            "description": "UGREEN 2M CAT6 CABLE BLACK",
            "price": 52.0,
            "stockQty": 12,
        },
        {
            "supplierName": "Pinnacle",
            "sku": "ALT-CAT6-2M",
            "vendorCode": "ALT-CAT6-2M",
            "description": "GIZZU 2M CAT6 CABLE GREY",
            "price": 45.0,
            "stockQty": 20,
        },
    ]
    df = load_stock_dataframe(csv_bytes)

    # needs_order_only=True still evaluates supplier stock on all_items before grouping,
    # so HV-OOS (needsOrder=True) groups with HV-OK (needsOrder=False) and retains full matches
    result = analyze_stock(df, needs_order_only=True, cover_months=1.0, supplier_items=supplier_items)
    by_id = {it["itemNo"]: it for it in result["items"]}
    assert set(by_id) == {"HV-OOS", "HV-OK"}
    assert by_id["HV-OOS"]["groupId"] is not None
    assert by_id["HV-OOS"]["groupId"] == by_id["HV-OK"]["groupId"]
    assert by_id["HV-OOS"]["groupSize"] == 2
    assert any(m["matchType"] == "alternative" for m in by_id["HV-OOS"]["supplierMatches"])

    # Empty supplier_items list attaches empty matches and keeps high-volume items ungrouped
    empty_res = analyze_stock(df, needs_order_only=False, cover_months=1.0, supplier_items=[])
    empty_by_id = {it["itemNo"]: it for it in empty_res["items"]}
    assert empty_by_id["HV-OOS"]["groupId"] is None
    assert empty_by_id["HV-OK"]["groupId"] is None
    assert empty_by_id["HV-OOS"]["supplierMatches"] == []

    # needs_order_only=False single-pass path with supplier_items groups identically
    full_res = analyze_stock(df, needs_order_only=False, cover_months=1.0, supplier_items=supplier_items)
    full_by_id = {it["itemNo"]: it for it in full_res["items"]}
    assert full_by_id["HV-OOS"]["groupId"] is not None
    assert full_by_id["HV-OOS"]["groupId"] == full_by_id["HV-OK"]["groupId"]


def test_search_unmatched_supplier_items_chunks_past_fuzzy_excluded_rows() -> None:
    cfg = load_dictionary()
    limit = 10  # chunk_size = max(10 * 3, 150) = 150

    # Catalog items that fuzzy-match (via itemNo-in-description) the first 160 supplier rows
    catalog_items = [
        {"itemNo": f"CATMOD{idx:03d}", "description": f"QUARTZ UNIT {idx:03d}", "cat": ""} for idx in range(160)
    ]
    ctx = CatalogMatchContext(catalog_items, cfg)

    supplier_items: list[dict[str, object]] = []
    # First 160 rows rank ahead (in stock, lower price) and will be fuzzy-excluded across chunk boundary
    for idx in range(160):
        supplier_items.append(
            {
                "supplierName": "DistA",
                "sku": f"SUP-EX-{idx:03d}",
                "vendorCode": f"V-EX-{idx:03d}",
                "description": f"ZIRCONWIDGET REF CATMOD{idx:03d}",
                "price": 10.0 + idx * 0.01,
                "stockQty": 10,
            }
        )
    # 12 genuinely unmatched rows ranked after the excluded rows
    for idx in range(12):
        supplier_items.append(
            {
                "supplierName": "DistA",
                "sku": f"SUP-NEW-{idx:03d}",
                "vendorCode": f"V-NEW-{idx:03d}",
                "description": f"ZIRCONWIDGET MODEL UNMATCHED{idx:03d}",
                "price": 100.0 + idx,
                "stockQty": 10,
            }
        )

    res = search_unmatched_supplier_items("ZIRCONWIDGET", supplier_items, ctx, limit=limit)
    assert len(res["items"]) == limit
    assert res["totalMatches"] == 12
    assert res["truncated"] is True
    assert all(it["sku"].startswith("SUP-NEW-") for it in res["items"])

    # With fewer unmatched items than limit, totalMatches is exact and truncated is False
    res_fewer = search_unmatched_supplier_items("ZIRCONWIDGET", supplier_items[:165], ctx, limit=limit)
    assert len(res_fewer["items"]) == 5
    assert res_fewer["totalMatches"] == 5
    assert res_fewer["truncated"] is False
