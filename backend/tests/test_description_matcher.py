from app.description_matcher import (
    CatalogMatchContext,
    _FeatureTable,
    assign_similarity_groups,
    load_dictionary,
    match_catalog_to_supplier_items,
    normalize_for_grouping,
    normalize_for_search,
    search_unmatched_supplier_items,
)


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

    # Non-FD USB2 hub does not infer flashdrive
    assert ft.type_sets[3] == set()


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

    # Guardrails: non-CPU SKUs/units must not become cpu-tier-* tokens
    assert normalize_for_search("SANDISK ULTRA 3.0 64GB", cfg) == "sandisk ultra 3 64gb"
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
