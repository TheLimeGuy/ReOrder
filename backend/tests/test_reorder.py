import io
import zipfile

import pytest

from app.reorder import (
    _percentile,
    _resolve_recommended_qty,
    analyze_stock,
    compute_outlier_adjusted_average,
    export_reorder_csv,
    export_reorder_zip,
    load_stock_dataframe,
)
from tests.auth_helpers import make_authenticated_client


def test_iqr_excludes_high_special_order_spike() -> None:
    avg, outliers = compute_outlier_adjusted_average([1, 0, 10, 1, 2, 0])
    assert outliers == [2]
    assert avg == 1


def test_iqr_excludes_zero_out_of_stock_dip() -> None:
    avg, outliers = compute_outlier_adjusted_average([10, 0, 7, 7, 12, 13])
    assert outliers == [1]
    assert avg == 10


def test_iqr_keeps_normal_variance() -> None:
    avg, outliers = compute_outlier_adjusted_average([18, 6, 6, 14, 12, 9])
    assert outliers == []
    assert avg == 11


def test_stdlib_percentile_linear_interpolation_and_edge_cases() -> None:
    assert _percentile([5.0], 25.0) == 5.0
    assert _percentile([5.0], 75.0) == 5.0
    assert _percentile([0.0, 0.0, 1.0, 1.0, 2.0, 10.0], 25.0) == 0.25
    assert _percentile([0.0, 0.0, 1.0, 1.0, 2.0, 10.0], 75.0) == 1.75
    assert _percentile([2.0, 4.0, 6.0, 8.0], 25.0) == 3.5
    assert _percentile([2.0, 4.0, 6.0, 8.0], 75.0) == 6.5
    assert compute_outlier_adjusted_average([]) == (0, [])
    assert compute_outlier_adjusted_average([7]) == (7, [])
    assert compute_outlier_adjusted_average([4, 4, 4, 4]) == (4, [])


def test_strict_supplier_no_fallback_and_cp1252_decode() -> None:
    # Include Windows-1252 trademark character (encodes to byte 0x99 in cp1252) and blank SUPPLIER
    csv_text = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 15","PERIOD 16","PERIOD 17","PERIOD 18",'
        '"PERIOD 19","PERIOD 20","MARGIN","IN STOCK","COST","SUPPLIER","IMPORT SUPPLIER",'
        '"LAST PURCHASED","LAST SOLD"\n'
        '"A1","WIDGET™ PRO","CAT1",5,5,5,5,5,5,25.0,2,100.0,"","IMPORT ONLY CO","01/01/2026","02/01/2026"\n'
        '"A2","OTHER ITEM","CAT2",5,5,5,5,5,5,25.0,10,100.0,"LOCAL SUP","","01/01/2026","02/01/2026"\n'
    )
    df = load_stock_dataframe(csv_text.encode("cp1252"))
    result = analyze_stock(df, needs_order_only=True, cover_months=1.0)

    assert result["totalCount"] == 2
    assert result["reorderCount"] == 1
    assert result["allItemNos"] == ["A1", "A2"]
    assert len(result["items"]) == 1

    item = result["items"][0]
    assert item["itemNo"] == "A1"
    assert "™" in item["description"]
    # No fallback to IMPORT SUPPLIER
    assert item["supplier"] == "—"
    assert item["averageSales"] == 5
    assert item["inStock"] == 2.0


def test_export_csv_has_requested_columns() -> None:
    csv_out = export_reorder_csv(
        [
            {
                "itemNo": "A1",
                "description": "WIDGET",
                "recommendedQty": 3,
                "inStock": 2.0,
                "averageSales": 5,
                "supplier": "ACME",
                "cat": "CAT1",
                "cost": 10.5,
                "margin": 20.0,
                "lastPurchased": "01/01/2026",
                "lastSold": "02/01/2026",
            },
            {
                "itemNo": "A2",
                "recommendedQty": 0,
                "supplier": "ACME",
                "cost": 25.0,
            },
            {
                "itemNo": "A3",
                "recommendedQty": 2,
                "supplier": "ACME",
                "cost": None,
            },
        ]
    )
    lines = csv_out.splitlines()
    assert lines[0] == "Item Number,Quantity,Unit Price"
    assert lines[1] == "A1,3,10.5"
    assert lines[2] == "A3,2,0.0"
    assert len(lines) == 3


def test_export_zip_groups_by_supplier_and_excludes_zero_qty() -> None:
    payload = [
        {"itemNo": "A1", "recommendedQty": 3, "supplier": "ACME", "cost": 10.5},
        {"itemNo": "A2", "recommendedQty": 0, "supplier": "ZERO ONLY SUP", "cost": 5.0},
        {"itemNo": "ALT-1", "recommendedQty": 4, "supplier": "Syntech/Alt", "cost": 0},
    ]
    zip_bytes = export_reorder_zip(payload)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = sorted(zf.namelist())
        assert names == ["ACME.csv", "Syntech_Alt.csv"]
        acme_lines = zf.read("ACME.csv").decode("utf-8").splitlines()
        assert acme_lines == ["Item Number,Quantity,Unit Price", "A1,3,10.5"]
        alt_lines = zf.read("Syntech_Alt.csv").decode("utf-8").splitlines()
        assert alt_lines == ["Item Number,Quantity,Unit Price", "ALT-1,4,0"]

    client = make_authenticated_client()
    res = client.post("/api/export", json={"items": payload})
    assert res.status_code == 200
    assert res.headers["content-type"] == "application/zip"
    assert 'filename="reorder-export.zip"' in res.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(res.content), "r") as zf:
        assert sorted(zf.namelist()) == ["ACME.csv", "Syntech_Alt.csv"]


def test_export_zip_groups_like_suppliers() -> None:
    payload = [
        {"itemNo": "S1", "recommendedQty": 1, "supplier": "SYNTECH DISTRIBUTION (PTY) LTD", "cost": 10},
        {"itemNo": "S2", "recommendedQty": 2, "supplier": "SYNTECH DISTRIBUTION CONSIGNMENT", "cost": 20},
        {"itemNo": "S3", "recommendedQty": 3, "supplier": "Syntech", "cost": 30},
        {"itemNo": "N1", "recommendedQty": 1, "supplier": "SONIC INFORMED (PTY) LTD", "cost": 15},
        {"itemNo": "N2", "recommendedQty": 2, "supplier": "SONIC INFORMED", "cost": 25},
        {"itemNo": "T1", "recommendedQty": 1, "supplier": "TUDOR TECH", "cost": 5},
        {"itemNo": "T2", "recommendedQty": 1, "supplier": "TUDORTECH", "cost": 6},
    ]
    zip_bytes = export_reorder_zip(payload)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = sorted(zf.namelist())
        assert names == ["SONIC INFORMED.csv", "SYNTECH.csv", "TUDORTECH.csv"]
        syntech_lines = zf.read("SYNTECH.csv").decode("utf-8").splitlines()
        assert syntech_lines == [
            "Item Number,Quantity,Unit Price",
            "S1,1,10.0",
            "S2,2,20.0",
            "S3,3,30.0",
        ]
        sonic_lines = zf.read("SONIC INFORMED.csv").decode("utf-8").splitlines()
        assert sonic_lines == [
            "Item Number,Quantity,Unit Price",
            "N1,1,15.0",
            "N2,2,25.0",
        ]
        tudor_lines = zf.read("TUDORTECH.csv").decode("utf-8").splitlines()
        assert tudor_lines == [
            "Item Number,Quantity,Unit Price",
            "T1,1,5.0",
            "T2,1,6.0",
        ]


def test_api_analyze_and_export() -> None:
    client = make_authenticated_client()
    csv_bytes = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 15","PERIOD 16","PERIOD 17","PERIOD 18",'
        '"PERIOD 19","PERIOD 20","MARGIN","IN STOCK","COST","SUPPLIER","IMPORT SUPPLIER",'
        '"LAST PURCHASED","LAST SOLD"\n'
        '"X1","TEST ITEM","CAT1",4,4,4,4,4,20,30.0,1,50.0,"SUP A","","01/05/2026","10/05/2026"\n'
    ).encode("cp1252")

    res = client.post(
        "/api/analyze",
        files={"file": ("STOCKLEVELINFO.TXT", csv_bytes, "text/plain")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["reorderCount"] == 1
    assert data["items"][0]["averageSales"] == 4
    assert data["items"][0]["outlierIndices"] == [5]
    assert "normalizedDescription" in data["items"][0]
    assert "dictionary" in data


def test_api_dictionary_endpoints() -> None:
    client = make_authenticated_client()
    res = client.get("/api/dictionary")
    assert res.status_code == 200
    cfg = res.json()
    assert "synonyms" in cfg
    assert cfg["synonyms"]["bk"] == "black"


def test_dynamic_period_columns_shifted_and_variable_counts() -> None:
    # Shifted 6 periods (PERIOD 16..PERIOD 21)
    shifted_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 16","PERIOD 17","PERIOD 18",'
        '"PERIOD 19","PERIOD 20","PERIOD 21","MARGIN","IN STOCK","COST","SUPPLIER","IMPORT SUPPLIER",'
        '"LAST PURCHASED","LAST SOLD"\n'
        '"P1","SHIFTED ITEM","CAT1",2,2,2,2,2,12,25.0,1,10.0,"SUP A","","01/06/2026","10/06/2026"\n'
    ).encode("cp1252")
    res_shifted = analyze_stock(load_stock_dataframe(shifted_csv), needs_order_only=True)
    assert res_shifted["periodLabels"] == ["P16", "P17", "P18", "P19", "P20", "P21"]
    assert res_shifted["items"][0]["monthlySales"] == [2.0, 2.0, 2.0, 2.0, 2.0, 12.0]
    assert res_shifted["items"][0]["averageSales"] == 2
    assert res_shifted["items"][0]["outlierIndices"] == [5]

    # Variable count: 3 periods
    three_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","PERIOD 3","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"P3","THREE PERIODS","CAT1",3,6,9,20.0,1,10.0,"SUP A"\n'
    ).encode("cp1252")
    res_three = analyze_stock(load_stock_dataframe(three_csv), needs_order_only=True)
    assert res_three["periodLabels"] == ["P1", "P2", "P3"]
    assert res_three["items"][0]["monthlySales"] == [3.0, 6.0, 9.0]
    assert res_three["items"][0]["averageSales"] == 6

    # Variable count: 8 periods
    eight_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","PERIOD 3","PERIOD 4",'
        '"PERIOD 5","PERIOD 6","PERIOD 7","PERIOD 8","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"P8","EIGHT PERIODS","CAT1",4,4,4,4,4,4,4,20,20.0,1,10.0,"SUP A"\n'
    ).encode("cp1252")
    res_eight = analyze_stock(load_stock_dataframe(eight_csv), needs_order_only=True)
    assert res_eight["periodLabels"] == ["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8"]
    assert res_eight["items"][0]["monthlySales"] == [4.0, 4.0, 4.0, 4.0, 4.0, 4.0, 4.0, 20.0]
    assert res_eight["items"][0]["averageSales"] == 4
    assert res_eight["items"][0]["outlierIndices"] == [7]


def test_reorder_edge_cases_single_month_zero_negative_duplicate_and_missing_cols() -> None:
    import sys

    assert "pandas" not in sys.modules
    assert "numpy" not in sys.modules

    # Single-month period CSV
    single_csv = (
        '"ITEMNO","DESCRIPTION","PERIOD 1","IN STOCK","COST","SUPPLIER"\n"S1","ONE MONTH",6,2,50,"SUP1"\n'.encode(
            "cp1252"
        )
    )
    res_single = analyze_stock(load_stock_dataframe(single_csv), needs_order_only=True)
    assert res_single["periodLabels"] == ["P1"]
    assert res_single["items"][0]["averageSales"] == 6
    assert res_single["items"][0]["needsOrder"] is True

    # All-zero sales
    zero_csv = (
        '"ITEMNO","DESCRIPTION","PERIOD 1","PERIOD 2","PERIOD 3","IN STOCK","COST","SUPPLIER"\n'
        '"Z1","ZERO SALES",0,0,0,0,100,"SUP1"\n'
    ).encode("cp1252")
    res_zero = analyze_stock(load_stock_dataframe(zero_csv), needs_order_only=False)
    assert res_zero["reorderCount"] == 0
    assert res_zero["items"][0]["averageSales"] == 0
    assert res_zero["items"][0]["needsOrder"] is False

    # Negative stock triggers needsOrder even with 0 sales and boosts export recommended qty
    neg_csv = (
        '"ITEMNO","DESCRIPTION","PERIOD 1","PERIOD 2","IN STOCK","COST","SUPPLIER"\n'
        '"N1","NEGATIVE STOCK ZERO",0,0,-2,10,"SUP1"\n'
        '"N2","NEGATIVE STOCK ACTIVE",4,4,-3,10,"SUP1"\n'
    ).encode("cp1252")
    res_neg = analyze_stock(load_stock_dataframe(neg_csv), needs_order_only=True)
    by_no = {it["itemNo"]: it for it in res_neg["items"]}
    assert by_no["N1"]["needsOrder"] is True
    assert by_no["N1"]["inStock"] == -2.0
    assert by_no["N2"]["needsOrder"] is True
    exported = export_reorder_csv([by_no["N1"], by_no["N2"]]).splitlines()
    assert exported == ["Item Number,Quantity,Unit Price", "N1,2,10.0", "N2,7,10.0"]

    # Duplicate ITEMNO rows are preserved cleanly
    dup_csv = (
        '"ITEMNO","DESCRIPTION","PERIOD 1","IN STOCK","COST","SUPPLIER"\n'
        '"D1","DUP ALPHA",5,1,20,"SUP1"\n'
        '"D1","DUP BETA",4,0,25,"SUP2"\n'
    ).encode("cp1252")
    res_dup = analyze_stock(load_stock_dataframe(dup_csv), needs_order_only=False)
    assert res_dup["totalCount"] == 2
    assert res_dup["allItemNos"] == ["D1", "D1"]

    # Missing columns (only ITEMNO and DESCRIPTION) populate clean defaults
    minimal_csv = '"ITEMNO","DESCRIPTION"\n"M1","MINIMAL ITEM"\n'.encode("cp1252")
    res_min = analyze_stock(load_stock_dataframe(minimal_csv), needs_order_only=False)
    assert res_min["periodLabels"] == []
    assert res_min["items"][0]["supplier"] == "—"
    assert res_min["items"][0]["cat"] == "—"
    assert res_min["items"][0]["inStock"] == 0.0
    assert res_min["items"][0]["averageSales"] == 0
    assert res_min["items"][0]["cost"] == 0.0
    assert res_min["items"][0]["margin"] == 0.0


def test_load_stock_dataframe_utf8_bom_preserves_itemno_and_cost() -> None:
    raw_csv = (
        '"ITEMNO","DESCRIPTION","CAT","PERIOD 1","PERIOD 2","MARGIN","IN STOCK","COST","SUPPLIER"\n'
        '"BOM-001","UTF-8 BOM TEST ITEM","CAT1",4,6,25.0,1,199.95,"SUP A"\n'
        '"BOM-002","SECOND ITEM — DASH","CAT2",2,2,30.0,0,49.50,"SUP B"\n'
    )
    bom_bytes = b"\xef\xbb\xbf" + raw_csv.encode("utf-8")
    plain_bytes = raw_csv.encode("cp1252", errors="replace")

    table_bom = load_stock_dataframe(bom_bytes)
    table_plain = load_stock_dataframe(plain_bytes)

    assert len(table_bom.rows) == len(table_plain.rows) == 2
    assert [r["ITEMNO"] for r in table_bom.rows] == ["BOM-001", "BOM-002"]
    assert [r["COST"] for r in table_bom.rows] == [199.95, 49.5]

    client = make_authenticated_client()
    res = client.post(
        "/api/analyze?needs_order_only=false",
        files={"file": ("STOCKLEVELINFO.TXT", bom_bytes, "text/plain")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["totalCount"] == 2
    assert data["allItemNos"] == ["BOM-001", "BOM-002"]
    assert data["items"][0]["cost"] == 199.95


def test_resolve_recommended_qty_and_analyze_stock_scale_with_cover_months() -> None:
    # Concrete examples from #176
    assert _resolve_recommended_qty({"averageSales": 1, "inStock": 0}, cover_months=0.25) == 0
    assert _resolve_recommended_qty({"averageSales": 3, "inStock": 0}, cover_months=0.75) == 2
    assert _resolve_recommended_qty({"averageSales": 18, "inStock": 12}, cover_months=0.5) == 0

    # Scaling across cover_months values
    item = {"averageSales": 10, "inStock": 1}
    assert _resolve_recommended_qty(item, cover_months=0.25) == 2  # 2.5 - 1 = 1.5 -> 2
    assert _resolve_recommended_qty(item, cover_months=0.5) == 4  # 5 - 1 = 4
    assert _resolve_recommended_qty(item, cover_months=0.75) == 6  # 7.5 - 1 = 6.5 -> 6 (banker's rounding)
    assert _resolve_recommended_qty(item, cover_months=1.0) == 9  # 10 - 1 = 9

    # Explicit recommendedQty takes precedence over cover_months fallback
    assert _resolve_recommended_qty({"recommendedQty": 5, "averageSales": 10, "inStock": 1}, cover_months=0.25) == 5

    # Invalid cover_months rejected when fallback is used
    for bad in (0.0, -0.5, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="cover_months"):
            _resolve_recommended_qty({"averageSales": 10, "inStock": 0}, cover_months=bad)  # type: ignore[arg-type]

    # analyze_stock with cover_months != 1.0
    csv_text = (
        '"ITEMNO","DESCRIPTION","PERIOD 1","PERIOD 2","IN STOCK","COST","SUPPLIER"\n'
        '"C1","LOW COVER ITEM",4,4,2,10,"SUP1"\n'
        '"C2","NEEDED AT HALF",4,4,1,10,"SUP1"\n'
    )
    df = load_stock_dataframe(csv_text.encode("cp1252"))
    res_half = analyze_stock(df, needs_order_only=False, cover_months=0.5)
    by_no = {it["itemNo"]: it for it in res_half["items"]}
    assert by_no["C1"]["needsOrder"] is False  # 2 < 4 * 0.5 (2.0) is False
    assert by_no["C2"]["needsOrder"] is True  # 1 < 4 * 0.5 (2.0) is True
    assert _resolve_recommended_qty(by_no["C1"], cover_months=0.5) == 0
    assert _resolve_recommended_qty(by_no["C2"], cover_months=0.5) == 1
    assert res_half["reorderCount"] == 1

    res_full = analyze_stock(df, needs_order_only=False, cover_months=1.0)
    by_no_full = {it["itemNo"]: it for it in res_full["items"]}
    assert by_no_full["C1"]["needsOrder"] is True
    assert by_no_full["C2"]["needsOrder"] is True
    assert _resolve_recommended_qty(by_no_full["C1"], cover_months=1.0) == 2
    assert _resolve_recommended_qty(by_no_full["C2"], cover_months=1.0) == 3
    assert res_full["reorderCount"] == 2
