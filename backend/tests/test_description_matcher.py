from app.description_matcher import (
    assign_similarity_groups,
    load_dictionary,
    normalize_for_search,
)


def test_dictionary_normalization_synonyms_and_typos() -> None:
    cfg = load_dictionary()
    norm = normalize_for_search("LOGITEC BK BT ADAPTOR TYPE-C", cfg)
    assert norm == "logitech black bluetooth adapter usb-c"


def test_gb_flash_drives_group_together_but_never_with_sd_cards() -> None:
    cfg = load_dictionary()
    items = [
        {"itemNo": "FD16", "description": "16GB USB FLASH DRIVE"},
        {"itemNo": "FD32", "description": "32GB USB FLASH DRIVE"},
        {"itemNo": "SD16", "description": "16GB SD CARD"},
        {"itemNo": "MSD32", "description": "32GB MICRO SD CARD"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["FD16"]["groupId"] is not None
    assert by_id["FD16"]["groupId"] == by_id["FD32"]["groupId"]
    assert by_id["SD16"]["groupId"] != by_id["FD16"]["groupId"]
    assert by_id["MSD32"]["groupId"] != by_id["FD16"]["groupId"]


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
    cfg["neverGroup"] = [["FD16", "FD32"]]
    cfg["alwaysGroup"] = [["X1", "X2"]]
    items = [
        {"itemNo": "FD16", "description": "16GB USB FLASH DRIVE"},
        {"itemNo": "FD32", "description": "32GB USB FLASH DRIVE"},
        {"itemNo": "X1", "description": "COMPLETELY DIFFERENT ITEM A"},
        {"itemNo": "X2", "description": "UNRELATED PRODUCT B"},
    ]
    grouped = assign_similarity_groups(items, cfg)
    by_id = {it["itemNo"]: it for it in grouped}

    assert by_id["FD16"]["groupId"] is None
    assert by_id["FD32"]["groupId"] is None
    assert by_id["X1"]["groupId"] is not None
    assert by_id["X1"]["groupId"] == by_id["X2"]["groupId"]
