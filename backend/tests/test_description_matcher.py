from app.description_matcher import (
    assign_similarity_groups,
    load_dictionary,
    normalize_for_search,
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
