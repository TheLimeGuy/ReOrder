from fastapi.testclient import TestClient

from app.main import app
from app.reorder import (
    analyze_stock,
    compute_outlier_adjusted_average,
    export_reorder_csv,
    load_stock_dataframe,
)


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
            }
        ]
    )
    header = csv_out.splitlines()[0]
    assert (
        header
        == "Itemno,Desc,Recommended Qty,In Stock,Average Sales,Supplier,Cat,Cost,Margin,Last Purchased,Last Sold"
    )


def test_api_analyze_and_export() -> None:
    client = TestClient(app)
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
    client = TestClient(app)
    res = client.get("/api/dictionary")
    assert res.status_code == 200
    cfg = res.json()
    assert "synonyms" in cfg
    assert cfg["synonyms"]["bk"] == "black"
