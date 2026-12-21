from __future__ import annotations

import csv
import io
import socket
import zipfile
import zlib
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.errors import DeprecationError

import app.db as db_module
import app.main as main_module
import app.xml_feeds as xml_feeds_module
from app import order_service, stock_import
from app.doc_parser import _read_xlsx_stdlib, parse_document_lines
from app.main import read_upload_limited
from app.models import OrderTicket, TicketDocument
from app.reorder import export_reorder_csv, export_reorder_zip
from app.security import DocumentSecurityError, fetch_public_url_bytes, sanitize_csv_cell
from app.session_store import DEVICE_COOKIE_NAME, session_store
from app.xml_feeds import XmlFeedRegistry, parse_xml_feed, xml_registry
from tests.auth_helpers import make_authenticated_client
from tests.pdf_helpers import MINIMAL_PDF_BYTES, make_minimal_pdf


def _syntech_xml(sku: str, name: str, *, url: str = "", image: str = "") -> bytes:
    return (
        f"<syntechstock><stock><product>"
        f"<sku>{sku}</sku><name>{name}</name><price>100</price>"
        f"<cptstock>5</cptstock><jhbstock>0</jhbstock><dbnstock>0</dbnstock>"
        f"<url>{url}</url><featured_image>{image}</featured_image>"
        f"</product></stock></syntechstock>"
    ).encode("utf-8")


def _build_xlsx_with_cells(sheet_xml: str, shared_strings_xml: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="xml" ContentType="application/xml"/>'
            "</Types>",
        )
        if shared_strings_xml is not None:
            zf.writestr("xl/sharedStrings.xml", shared_strings_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


def _build_valid_xlsx_bytes(rows: list[list[str]]) -> bytes:
    row_xml: list[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cells: list[str] = []
        for c_idx, val in enumerate(row):
            col = chr(ord("A") + c_idx)
            if val.replace(".", "", 1).isdigit():
                cells.append(f'<c r="{col}{r_idx}"><v>{val}</v></c>')
            else:
                cells.append(f'<c r="{col}{r_idx}" t="inlineStr"><is><t>{val}</t></is></c>')
        row_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xml)}</sheetData></worksheet>"
    )
    return _build_xlsx_with_cells(sheet_xml)


def _create_po_ticket(client: TestClient, supplier: str = "Syntech") -> dict:
    client.post(
        "/api/cart/items",
        json={
            "items": [
                {
                    "itemNo": "SEC-1",
                    "sku": "SEC-1",
                    "isAlternative": False,
                    "isNewItem": True,
                    "description": "Security Test Widget",
                    "supplierRaw": supplier,
                    "cat": "NET",
                    "unitPrice": 125.0,
                    "orderedQty": 3,
                    "calculatedRecommendedQty": 3,
                }
            ]
        },
    )
    ticket = client.post(f"/api/cart/checkout/{supplier.lower()}").json()["ticket"]
    po_res = client.post(
        f"/api/orders/{ticket['id']}/documents",
        data={"doc_type": "po", "po_number": f"PO-SEC-{ticket['id']}"},
        files={"file": ("po.pdf", MINIMAL_PDF_BYTES, "application/pdf")},
    )
    assert po_res.status_code == 200
    return po_res.json()


@pytest.fixture(autouse=True)
def _isolated_security_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data dir with spaces"
    docs_dir = data_dir / "documents"
    feeds_dir = data_dir / "feeds"
    docs_dir.mkdir(parents=True, exist_ok=True)
    feeds_dir.mkdir(parents=True, exist_ok=True)
    db_module.configure_database(f"sqlite:///{data_dir / 'sec_test.db'}", docs_dir)

    monkeypatch.setattr(main_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main_module, "FEEDS_DIR", feeds_dir)
    monkeypatch.setattr(main_module, "DEFAULT_STOCK_FILE", tmp_path / "MISSING_STOCK.TXT")

    orig_feeds = dict(xml_registry._feeds)
    orig_path = session_store.state_path
    orig_epoch = session_store.dataset_epoch
    orig_devices = dict(session_store.devices)
    orig_bytes = session_store.active_stock_bytes
    orig_name = session_store.active_stock_filename

    xml_registry._feeds.clear()
    session_store.state_path = data_dir / "device_state.json"
    session_store.dataset_epoch = 1
    session_store.devices.clear()
    session_store.clear_active_stock()

    yield tmp_path

    xml_registry._feeds.clear()
    xml_registry._feeds.update(orig_feeds)
    session_store.state_path = orig_path
    session_store.dataset_epoch = orig_epoch
    session_store.devices = orig_devices
    session_store.active_stock_bytes = orig_bytes
    session_store.active_stock_filename = orig_name


# ---------------------------------------------------------------------------
# 1. SSRF tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "blocked_url",
    [
        "http://127.0.0.1/feed.xml",
        "http://localhost/feed.xml",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/feed.xml",
        "http://172.16.0.1/feed.xml",
        "http://192.168.1.1/feed.xml",
        "http://[::1]/feed.xml",
        "http://[::ffff:127.0.0.1]/feed.xml",
        "http://0.0.0.0/feed.xml",
        "http://100.64.0.1/feed.xml",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "ftp://example.com/feed.xml",
    ],
)
def test_ssrf_blocks_disallowed_urls_and_schemes(blocked_url: str) -> None:
    client = make_authenticated_client()
    res = client.post("/api/xml/url", json={"url": blocked_url})
    assert res.status_code == 400
    detail = res.json()["detail"].lower()
    assert "traceback" not in detail
    assert "errno" not in detail


def test_ssrf_blocks_redirect_to_loopback_and_excessive_redirects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_getaddrinfo = socket.getaddrinfo

    def fake_getaddrinfo(host, port, *args, **kwargs):
        if host == "public.example.test":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
        return real_getaddrinfo(host, port, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)

    @asynccontextmanager
    async def mock_stream_redirect_loopback(self, method, url, **kwargs):
        yield httpx.Response(
            status_code=302,
            headers={"location": "http://127.0.0.1:8000/internal.xml"},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "stream", mock_stream_redirect_loopback)

    client = make_authenticated_client()
    res = client.post("/api/xml/url", json={"url": "https://public.example.test/feed.xml"})
    assert res.status_code == 400

    # Also test exceeding redirect hop limit (> 3 hops)
    @asynccontextmanager
    async def mock_stream_hop_loop(self, method, url, **kwargs):
        yield httpx.Response(
            status_code=302,
            headers={"location": "https://public.example.test/next"},
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "stream", mock_stream_hop_loop)
    hop_res = client.post("/api/xml/url", json={"url": "https://public.example.test/start"})
    assert hop_res.status_code == 400


def test_ssrf_aborts_responses_exceeding_byte_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )
    monkeypatch.setattr(
        "app.security.DEFAULT_REMOTE_FETCH_MAX_BYTES",
        1024,
    )

    @asynccontextmanager
    async def mock_stream_large(self, method, url, **kwargs):
        yield httpx.Response(
            status_code=200,
            content=b"A" * 4096,
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(httpx.AsyncClient, "stream", mock_stream_large)
    client = make_authenticated_client()
    res = client.post("/api/xml/url", json={"url": "https://public.example.test/huge.xml"})
    assert res.status_code == 413


@pytest.mark.anyio
async def test_reusable_fetch_helper_supports_mock_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda host, port, *args, **kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))],
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/redir":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(200, content=b"<ok/>", headers={"content-type": "application/xml"})

    fetched = await fetch_public_url_bytes(
        "https://public.example.test/redir",
        transport=httpx.MockTransport(handler),
    )
    assert fetched.data == b"<ok/>"
    assert fetched.final_url == "https://public.example.test/final"


# ---------------------------------------------------------------------------
# 2. Document upload/download XSS & Content-Disposition tests
# ---------------------------------------------------------------------------


def test_document_upload_rejects_html_svg_and_spoofed_magic_bytes() -> None:
    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]

    # Spoofed .html and .svg with application/pdf Content-Type must be rejected with 400
    for name, content in [
        ("xss.html", b"<html><script>alert(1)</script></html>"),
        ("xss.svg", b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'),
    ]:
        res = client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": "quote", "is_revision": "false"},
            files={"file": (name, content, "application/pdf")},
        )
        assert res.status_code == 400

    # .pdf extension with HTML body (invalid magic bytes) must be rejected with 400
    bad_pdf = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("spoof.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
    )
    assert bad_pdf.status_code == 400

    # Valid PDF with dangerous declared MIME type text/html must be rejected with 400
    bad_mime = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("quote.pdf", MINIMAL_PDF_BYTES, "text/html")},
    )
    assert bad_mime.status_code == 400


def test_document_download_headers_safe_types_and_content_disposition_sanitization() -> None:
    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]

    # Upload a valid PDF with nasty characters in filename
    unsafe_name = 'quote "evil";\r\nX-Inject: 1.pdf'
    up_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": (unsafe_name, MINIMAL_PDF_BYTES, "application/pdf")},
    )
    assert up_res.status_code == 200
    quote_doc = next(d for d in up_res.json()["documents"] if d["docType"] == "quote")

    dl = client.get(quote_doc["downloadUrl"])
    assert dl.status_code == 200
    assert dl.headers["content-type"].startswith("application/pdf")
    assert dl.headers["x-content-type-options"] == "nosniff"
    assert dl.headers["content-security-policy"] == "default-src 'none'; sandbox"
    cd = dl.headers["content-disposition"]
    assert cd.startswith("inline; ")
    assert "\r" not in cd and "\n" not in cd
    assert "filename*=UTF-8''" in cd
    # Quotes only wrap the ASCII filename parameter; inner quote/semicolon were stripped
    ascii_part = cd.split(";")[1].strip()
    assert ascii_part.startswith('filename="') and ascii_part.endswith('"')
    inner_name = ascii_part[len('filename="') : -1]
    assert '"' not in inner_name and ";" not in inner_name

    # Force a legacy non-safe .html file record in DB and verify download forces attachment + octet-stream
    with db_module.SessionLocal() as db:
        legacy_path = db_module.DOCUMENTS_DIR / str(tid) / "legacy_xss.html"
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        legacy_path.write_text("<script>alert(1)</script>", encoding="utf-8")
        legacy_doc = TicketDocument(
            ticket_id=tid,
            doc_type="quote",
            version=99,
            is_revision=False,
            original_filename="legacy.html",
            stored_filename="legacy_xss.html",
            content_type="text/html",
            file_size=29,
        )
        db.add(legacy_doc)
        db.commit()
        db.refresh(legacy_doc)
        legacy_id = legacy_doc.id

    legacy_dl = client.get(f"/api/orders/{tid}/documents/{legacy_id}")
    assert legacy_dl.status_code == 200
    assert legacy_dl.headers["content-type"] == "application/octet-stream"
    assert legacy_dl.headers["content-disposition"].startswith("attachment; ")
    assert legacy_dl.headers["x-content-type-options"] == "nosniff"
    assert legacy_dl.headers["content-security-policy"] == "default-src 'none'; sandbox"

    # Also verify export_ticket_po_csv and export_ticket_stock_import_csv sanitize Content-Disposition
    with db_module.SessionLocal() as db:
        t_row = db.get(OrderTicket, tid)
        assert t_row is not None
        t_row.po_number = 'PO-1";\r\nEvil: 1'
        db.commit()

    po_export = client.get(f"/api/orders/{tid}/export-po")
    assert po_export.status_code == 200
    assert "\r" not in po_export.headers["content-disposition"]
    assert "\n" not in po_export.headers["content-disposition"]
    assert "filename*=UTF-8''" in po_export.headers["content-disposition"]

    si_export = client.get(f"/api/orders/{tid}/export-stock-import")
    assert si_export.status_code == 200
    assert "\r" not in si_export.headers["content-disposition"]
    assert "\n" not in si_export.headers["content-disposition"]
    assert "filename*=UTF-8''" in si_export.headers["content-disposition"]


# ---------------------------------------------------------------------------
# 3. Supplier URL XSS tests
# ---------------------------------------------------------------------------


def test_supplier_url_xss_stripped_in_xml_csv_and_cart() -> None:
    xml_bytes = _syntech_xml(
        "XSS-XML-1",
        "Unsafe URL Item",
        url="javascript:alert(1)",
        image="data:text/html,<script>alert(1)</script>",
    )
    _, xml_items = parse_xml_feed(io.BytesIO(xml_bytes), filename="syntech.xml")
    assert len(xml_items) == 1
    assert xml_items[0]["url"] is None
    assert xml_items[0]["imageUrl"] is None

    # Also test Pinnacle, Asbis, and Generic XML feeds strip unsafe URLs
    pinnacle_xml = (
        b"<Pinnacle><PTH_XaltPL_Feed_SPMRH001>"
        b"<StockCode>PIN-1</StockCode><ProdName>Pinnacle Item</ProdName>"
        b"<ProdExternalURL>javascript:alert(1)</ProdExternalURL>"
        b"<ProdImg>vbscript:msgbox(1)</ProdImg>"
        b"</PTH_XaltPL_Feed_SPMRH001></Pinnacle>"
    )
    _, pin_items = parse_xml_feed(io.BytesIO(pinnacle_xml), filename="pinnacle.xml")
    assert pin_items[0]["url"] is None
    assert pin_items[0]["imageUrl"] is None

    csv_bytes = (
        "SKU,Description,Qty,Price,URL,ImageURL\n"
        "XSS-CSV-1,Widget,5,100.00,javascript:alert(1),vbscript:msgbox(1)\n"
        "SAFE-CSV-2,Safe Widget,3,50.00,https://supplier.example.com/item,https://supplier.example.com/img.png\n"
    ).encode("utf-8")
    _, csv_items, _, _ = xml_feeds_module.parse_supplier_feed(csv_bytes, filename="supplier.csv")
    assert csv_items[0]["url"] is None
    assert csv_items[0]["imageUrl"] is None
    assert csv_items[1]["url"] == "https://supplier.example.com/item"
    assert csv_items[1]["imageUrl"] == "https://supplier.example.com/img.png"

    client = make_authenticated_client()
    res = client.post(
        "/api/cart/items",
        json={
            "items": [
                {
                    "itemNo": "CART-XSS",
                    "sku": "CART-XSS",
                    "description": "Unsafe image URL",
                    "supplierRaw": "Syntech",
                    "cat": "NET",
                    "unitPrice": 100.0,
                    "orderedQty": 2,
                    "calculatedRecommendedQty": 2,
                    "imageUrl": "javascript:alert(1)",
                }
            ]
        },
    )
    assert res.status_code == 200
    assert res.json()["cart"]["items"][0]["imageUrl"] is None


# ---------------------------------------------------------------------------
# 4. DoS & XLSX bomb tests
# ---------------------------------------------------------------------------


def test_xlsx_stdlib_handles_valid_types_and_rejects_oom_bombs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Shared strings + inline strings + numeric + boolean
    shared_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<si><t>SKU</t></si><si><t>Description</t></si><si><t>Qty</t></si>"
        "<si><r><t>ITEM-</t></r><r><t>1</t></r></si>"
        "</sst>"
    )
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData>"
        '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c><c r="D1" t="b"><v>1</v></c></row>'
        '<row r="2"><c r="A2" t="s"><v>3</v></c><c r="B2" t="inlineStr"><is><t>Widget</t></is></c><c r="C2"><v>7</v></c><c r="D2" t="b"><v>0</v></c></row>'
        "</sheetData></worksheet>"
    )
    valid_xlsx = _build_xlsx_with_cells(sheet_xml, shared_xml)
    parsed_rows = _read_xlsx_stdlib(valid_xlsx)
    assert parsed_rows == [["SKU", "Description", "Qty", "TRUE"], ["ITEM-1", "Widget", "7", "FALSE"]]

    # Cell ref ZZZZZZ1 OOM bomb -> DocumentSecurityError (400)
    zzzz_sheet = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="1"><c r="ZZZZZZ1" t="inlineStr"><is><t>BOOM</t></is></c></row></sheetData>'
        "</worksheet>"
    )
    zzzz_xlsx = _build_xlsx_with_cells(zzzz_sheet)
    with pytest.raises(DocumentSecurityError) as exc_info:
        _read_xlsx_stdlib(zzzz_xlsx)
    assert exc_info.value.status_code == 400

    # Excessive compression ratio bomb (>100:1)
    bomb_buf = io.BytesIO()
    with zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", " " * 300_000)
    ratio_bomb_xlsx = bomb_buf.getvalue()
    with pytest.raises(DocumentSecurityError) as ratio_exc:
        _read_xlsx_stdlib(ratio_bomb_xlsx)
    assert ratio_exc.value.status_code == 400

    # Oversized decompressed ZipInfo (> 20 MB cap; test with lowered cap for speed)
    monkeypatch.setattr("app.doc_parser.MAX_XLSX_ENTRY_UNCOMPRESSED_BYTES", 50_000)
    monkeypatch.setattr("app.doc_parser.MAX_XLSX_TOTAL_UNCOMPRESSED_BYTES", 50_000)
    big_buf = io.BytesIO()
    with zipfile.ZipFile(big_buf, "w", compression=zipfile.ZIP_STORED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"X" * 60_000)
    oversized_xlsx = big_buf.getvalue()
    with pytest.raises(DocumentSecurityError) as big_exc:
        _read_xlsx_stdlib(oversized_xlsx)
    assert big_exc.value.status_code == 413

    # Full XLSX upload flow (parse-preview AND documents upload) rejects ZZZZZZ1 & oversized ZipInfo cleanly
    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]
    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    prev_zzzz = client.post(
        f"/api/orders/{tid}/documents/parse-preview",
        data={"doc_type": "quote"},
        files={"file": ("bomb.xlsx", zzzz_xlsx, xlsx_mime)},
    )
    assert prev_zzzz.status_code == 400

    up_zzzz = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote"},
        files={"file": ("bomb.xlsx", zzzz_xlsx, xlsx_mime)},
    )
    assert up_zzzz.status_code == 400

    up_oversized = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote"},
        files={"file": ("oversized.xlsx", oversized_xlsx, xlsx_mime)},
    )
    assert up_oversized.status_code == 413

    corrupt_xml_xlsx = _build_xlsx_with_cells("<worksheet><broken")
    up_corrupt_xml = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote"},
        files={"file": ("corrupt.xlsx", corrupt_xml_xlsx, xlsx_mime)},
    )
    assert up_corrupt_xml.status_code == 400


@pytest.mark.anyio
async def test_read_upload_limited_and_upload_endpoints_return_413(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import HTTPException, UploadFile

    f = UploadFile(filename="big.bin", file=io.BytesIO(b"A" * 5000))
    with pytest.raises(HTTPException) as exc_info:
        await read_upload_limited(f, max_bytes=1024, chunk_size=512)
    assert exc_info.value.status_code == 413

    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]

    monkeypatch.setattr(main_module, "MAX_DOC_UPLOAD_BYTES", 256)
    res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote"},
        files={"file": ("quote.pdf", b"%PDF-1.4 " + (b"0" * 512), "application/pdf")},
    )
    assert res.status_code == 413

    monkeypatch.setattr(main_module, "MAX_FEED_UPLOAD_BYTES", 256)
    feed_413 = client.post(
        "/api/xml/upload",
        files={"files": ("big.xml", b"<syntechstock>" + (b"A" * 512) + b"</syntechstock>", "application/xml")},
    )
    assert feed_413.status_code == 413

    monkeypatch.setattr(main_module, "MAX_STOCK_UPLOAD_BYTES", 256)
    stock_413 = client.post(
        "/api/analyze",
        files={"file": ("STOCKLEVELINFO.TXT", b"A" * 512, "text/plain")},
    )
    assert stock_413.status_code == 413


def test_pdf_exceeding_page_cap_rejected_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.doc_parser.MAX_PDF_PAGES", 3)
    monkeypatch.setattr("app.order_service.MAX_PDF_PAGES", 3)

    writer = PdfWriter()
    for _ in range(4):
        writer.add_blank_page(width=200, height=200)
    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)
    four_page_pdf = pdf_buf.getvalue()

    with pytest.raises(DocumentSecurityError) as exc_info:
        parse_document_lines(four_page_pdf, "many_pages.pdf", "application/pdf")
    assert exc_info.value.status_code == 400

    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]
    res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote"},
        files={"file": ("many_pages.pdf", four_page_pdf, "application/pdf")},
    )
    assert res.status_code == 400


# ---------------------------------------------------------------------------
# 5. XML hardening tests
# ---------------------------------------------------------------------------


def test_xml_rejects_doctype_entity_and_excessive_nesting() -> None:
    client = make_authenticated_client()

    dtd_payload = b'<?xml version="1.0"?><!DOCTYPE foo><syntechstock/>'
    res_dtd = client.post(
        "/api/xml/upload",
        files={"files": ("dtd.xml", dtd_payload, "application/xml")},
    )
    assert res_dtd.status_code == 400

    entity_payload = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe "boom">]>'
        b"<syntechstock><stock><product><sku>&xxe;</sku><name>Test</name></product></stock></syntechstock>"
    )
    res_entity = client.post(
        "/api/xml/upload",
        files={"files": ("entity.xml", entity_payload, "application/xml")},
    )
    assert res_entity.status_code == 400

    depth = 80
    nested_payload = b"<syntechstock>" + (b"<a>" * depth) + b"<sku>X</sku>" + (b"</a>" * depth) + b"</syntechstock>"
    res_depth = client.post(
        "/api/xml/upload",
        files={"files": ("deep.xml", nested_payload, "application/xml")},
    )
    assert res_depth.status_code == 400


# ---------------------------------------------------------------------------
# 6. Formula injection tests
# ---------------------------------------------------------------------------


def test_formula_injection_neutralized_across_exports_while_preserving_negative_numbers() -> None:
    assert sanitize_csv_cell("=CMD(...)") == "'=CMD(...)"
    assert sanitize_csv_cell("+1+1") == "'+1+1"
    assert sanitize_csv_cell("@SUM(1,2)") == "'@SUM(1,2)"
    assert sanitize_csv_cell("\t=1+1") == "'\t=1+1"
    assert sanitize_csv_cell("\r=1+1") == "'\r=1+1"
    assert sanitize_csv_cell("-1+1") == "'-1+1"
    assert sanitize_csv_cell("-123.45") == "-123.45"
    assert sanitize_csv_cell(-42.5) == -42.5

    payload_items = [
        {"itemNo": "=CMD('calc')", "recommendedQty": 2, "cost": 10.0, "supplier": "Syntech"},
        {"itemNo": "+1+1", "recommendedQty": 1, "cost": 5.0, "supplier": "Syntech"},
        {"itemNo": "@SUM(A1:A2)", "recommendedQty": 1, "cost": 5.0, "supplier": "Syntech"},
        {"itemNo": "\t=1+1", "recommendedQty": 1, "cost": 5.0, "supplier": "Syntech"},
        {"itemNo": "-12.50", "recommendedQty": 1, "cost": 5.0, "supplier": "Syntech"},
    ]

    po_csv = export_reorder_csv(payload_items)
    po_rows = list(csv.reader(io.StringIO(po_csv)))
    assert [r[0] for r in po_rows[1:]] == [
        "'=CMD('calc')",
        "'+1+1",
        "'@SUM(A1:A2)",
        "'\t=1+1",
        "-12.50",
    ]

    zip_bytes = export_reorder_zip(payload_items)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        inner_rows = list(csv.reader(io.StringIO(zf.read("Syntech.csv").decode("utf-8"))))
        assert [r[0] for r in inner_rows[1:]] == [
            "'=CMD('calc')",
            "'+1+1",
            "'@SUM(A1:A2)",
            "'\t=1+1",
            "-12.50",
        ]

    # Stock import CSV neutralization + URL validation
    si_bytes = stock_import.export_stock_import_csv(
        [
            {
                "sku": "=CMD(1)",
                "description": "+1+1 ITEM",
                "cat": "NET",
                "unitPrice": 50.0,
                "supplierKey": "syntech",
                "supplierDisplay": "Syntech",
            }
        ],
        defaults=stock_import.validate_stock_import_defaults({"includeHeaderRow": True}),
        xml_index={
            "by_pair": {
                "syntech::=cmd(1)": {
                    "url": "javascript:alert(1)",
                    "brand": "@SUM(1)",
                }
            },
            "by_sku": {},
        },
    )
    si_rows = list(csv.reader(io.StringIO(si_bytes.decode("cp1252"))))
    col = dict(zip(si_rows[0], si_rows[1]))
    assert col["STOCKNO"].startswith("'=")
    assert col["DESCRIP"].startswith("'@")
    assert col["BRAND"].startswith("'@")
    assert col["URL"] == ""

    # Also verify +1+1, =CMD, @SUM across STOCKNO, SUPSTOCKNO, BRAND, UNIT, BINLOC in Stock Import CSV
    si_plus_defaults = stock_import.validate_stock_import_defaults(
        {"includeHeaderRow": True, "unit": "+1", "binloc": "=CMD(2)"}
    )
    si_plus_bytes = stock_import.export_stock_import_csv(
        [
            {
                "sku": "+1+1",
                "description": "Formula SKU Item",
                "cat": "NET",
                "unitPrice": 50.0,
                "supplierKey": "syntech",
                "supplierDisplay": "Syntech",
            }
        ],
        defaults=si_plus_defaults,
        xml_index={
            "by_pair": {
                "syntech::+1+1": {
                    "vendorCode": "@SUM(A1)",
                    "brand": "+1+1",
                    "url": "javascript:alert(1)",
                }
            },
            "by_sku": {},
        },
    )
    si_plus_rows = list(csv.reader(io.StringIO(si_plus_bytes.decode("cp1252"))))
    col_plus = dict(zip(si_plus_rows[0], si_plus_rows[1]))
    assert col_plus["STOCKNO"] == "'+1+1"
    assert col_plus["SUPSTOCKNO"] == "'@SUM(A1)"
    assert col_plus["BRAND"] == "'+1+1"
    assert col_plus["UNIT"] == "'+1"
    assert col_plus["BINLOC"] == "'=CMD(2)"
    assert col_plus["URL"] == ""


# ---------------------------------------------------------------------------
# 7. Path containment & symlink tests
# ---------------------------------------------------------------------------


def test_path_containment_and_symlinks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    feeds_dir = tmp_path / "data dir with spaces" / "feeds"
    outside_xml = tmp_path / "outside secret.xml"
    outside_xml.write_bytes(_syntech_xml("OUT-1", "Outside Secret"))

    symlink_path = feeds_dir / "linked_feed.xml"
    symlink_path.symlink_to(outside_xml)

    reg = XmlFeedRegistry()
    summaries = reg.sync_local_directory(feeds_dir)
    assert summaries == []

    # Cross-supplier overwrite attempt via supplier_name does NOT clobber existing Syntech feed
    reg.save_local_bytes(_syntech_xml("SYN-1", "Original Syntech"), "Syntech.xml", feeds_dir)
    reg.save_local_bytes(
        _syntech_xml("PIN-1", "Different Feed"),
        "other_feed.xml",
        feeds_dir,
        supplier_override="Syntech",
    )
    assert b"SYN-1" in (feeds_dir / "Syntech.xml").read_bytes()
    assert (feeds_dir / "other_feed.xml").exists()

    # Path traversal in remove_feed & DELETE /api/xml/...
    with pytest.raises(ValueError):
        reg.remove_feed("local:../../outside secret.xml", directory=feeds_dir)
    assert outside_xml.exists()

    client = make_authenticated_client()
    del_trav = client.delete("/api/xml/local:..%2f..%2foutside%20secret.xml")
    assert del_trav.status_code == 400
    assert outside_xml.exists()

    # Path traversal in document upload filename
    ticket = _create_po_ticket(client)
    tid = ticket["id"]
    up_trav = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote"},
        files={"file": ("../../evil.pdf", MINIMAL_PDF_BYTES, "application/pdf")},
    )
    assert up_trav.status_code == 400

    # Path traversal in stored_filename blocked on download
    with db_module.SessionLocal() as db:
        bad_doc = TicketDocument(
            ticket_id=tid,
            doc_type="quote",
            version=10,
            is_revision=False,
            original_filename="escape.pdf",
            stored_filename="../../sec_test.db",
            content_type="application/pdf",
            file_size=10,
        )
        db.add(bad_doc)
        db.commit()
        db.refresh(bad_doc)
        bad_doc_id = bad_doc.id
    dl_trav = client.get(f"/api/orders/{tid}/documents/{bad_doc_id}")
    assert dl_trav.status_code == 400

    # Rescan safely skips tampered traversal doc without crashing or reading outside DOCUMENTS_DIR
    with db_module.SessionLocal() as db:
        rescan_detail = order_service.rescan_ticket_documents(db, tid)
        assert rescan_detail["id"] == tid

    # Cancel and delete ticket cleans up contained directory cleanly
    assert client.post(f"/api/orders/{tid}/cancel", json={"reason": "test"}).status_code == 200
    assert client.delete(f"/api/orders/{tid}").status_code == 200
    assert not (db_module.DOCUMENTS_DIR / str(tid)).exists()

    # SERVE_FRONTEND=true traversal check in directory with spaces
    dist_dir = tmp_path / "spa with spaces" / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html>SPA</html>", encoding="utf-8")
    (dist_dir / "assets" / "app.js").write_text("console.log(1);", encoding="utf-8")
    (tmp_path / "spa with spaces" / "secret.txt").write_text("SECRET_DATA", encoding="utf-8")
    (dist_dir / "leak.txt").symlink_to(tmp_path / "spa with spaces" / "secret.txt")

    monkeypatch.setenv("SERVE_FRONTEND", "true")
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist_dir))

    assert "SECRET_DATA" not in client.get("/../../secret.txt").text
    assert client.get("/assets/..%2f..%2fsecret.txt").status_code == 404
    assert client.get("/leak.txt").status_code == 404


# ---------------------------------------------------------------------------
# 8. Security headers, HttpOnly cookies, CORS & SPA index checks
# ---------------------------------------------------------------------------


def test_security_headers_httponly_cookie_and_cors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>App</body></html>", encoding="utf-8")
    (dist_dir / "assets" / "main.js").write_text("export {};", encoding="utf-8")

    monkeypatch.setenv("SERVE_FRONTEND", "true")
    monkeypatch.setenv("FRONTEND_DIST_DIR", str(dist_dir))

    client = make_authenticated_client()

    sess = client.get("/api/session")
    assert sess.status_code == 200
    set_cookie = sess.headers.get("set-cookie", "")
    assert DEVICE_COOKIE_NAME in set_cookie
    assert "httponly" in set_cookie.lower()

    for path in ("/api/health", "/", "/assets/main.js"):
        res = client.get(path)
        assert res.status_code == 200
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"
        assert res.headers["referrer-policy"] == "no-referrer"
        assert "default-src 'self'" in res.headers["content-security-policy"]
        assert "script-src 'self'" in res.headers["content-security-policy"]

    # CORS preflight disallows arbitrary methods/headers
    preflight_bad = client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "TRACE",
        },
    )
    assert preflight_bad.status_code == 400

    preflight_ok = client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )
    assert preflight_ok.status_code == 200
    assert preflight_ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "*" not in preflight_ok.headers.get("access-control-allow-methods", "")
    assert "*" not in preflight_ok.headers.get("access-control-allow-headers", "")


# ---------------------------------------------------------------------------
# 8. Corrupt, truncated, and encrypted PDF uploads (Issue #135)
# ---------------------------------------------------------------------------


def _build_pdf_with_raw_objects(
    objs: dict[int, bytes],
    root: int = 1,
    *,
    header: bytes = b"%PDF-1.4\n",
    trailer_extra: bytes = b"",
) -> bytes:
    buf = bytearray(header)
    offsets: dict[int, int] = {}
    for num in sorted(objs):
        offsets[num] = len(buf)
        buf.extend(f"{num} 0 obj\n".encode("ascii") + objs[num] + b"\nendobj\n")
    xref_pos = len(buf)
    max_num = max(objs)
    buf.extend(f"xref\n0 {max_num + 1}\n0000000000 65535 f \n".encode("ascii"))
    for num in range(1, max_num + 1):
        buf.extend(f"{offsets.get(num, 0):010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {max_num + 1} /Root {root} 0 R ".encode("ascii")
        + trailer_extra
        + f" >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def test_corrupt_and_truncated_pdf_uploads_return_400_without_orphans() -> None:
    client = make_authenticated_client()

    # Fresh pending_po ticket (document directory does not exist yet)
    client.post(
        "/api/cart/items",
        json={
            "items": [
                {
                    "itemNo": "PDF-CORRUPT-1",
                    "sku": "PDF-CORRUPT-1",
                    "isAlternative": False,
                    "isNewItem": True,
                    "description": "Corrupt PDF Test Item",
                    "supplierRaw": "Syntech",
                    "cat": "NET",
                    "unitPrice": 100.0,
                    "orderedQty": 1,
                    "calculatedRecommendedQty": 1,
                }
            ]
        },
    )
    pending_ticket = client.post("/api/cart/checkout/syntech").json()["ticket"]
    pending_tid = pending_ticket["id"]
    pending_dir = db_module.DOCUMENTS_DIR / str(pending_tid)
    assert not pending_dir.exists()

    corrupt_samples = {
        "truncated_valid.pdf": MINIMAL_PDF_BYTES[: len(MINIMAL_PDF_BYTES) // 2],
        "garbage_after_header.pdf": b"%PDF-1.4\ngarbage-not-a-real-pdf-trailer",
        "missing_startxref.pdf": b"%PDF-1.4\n%%EOF",
        # Passes PdfReader(...) construction, then raises PdfReadError inside len(reader.pages)
        "missing_root.pdf": _build_pdf_with_raw_objects({1: b"<<>>"}),
        "cyclic_pages.pdf": _build_pdf_with_raw_objects(
            {
                1: b"<< /Type /Catalog /Pages 2 0 R >>",
                2: b"<< /Type /Pages /Kids [2 0 R] /Count 1 >>",
            }
        ),
    }

    for fname, bad_bytes in corrupt_samples.items():
        res = client.post(
            f"/api/orders/{pending_tid}/documents",
            data={"doc_type": "po", "is_revision": "false", "po_number": "PO-BAD-PDF"},
            files={"file": (fname, bad_bytes, "application/pdf")},
        )
        assert res.status_code == 400, f"{fname} returned {res.status_code}: {res.text}"
        assert res.json()["detail"] == "Invalid or corrupt PDF content"
        assert not pending_dir.exists()

    # Now upload a valid PO PDF and verify subsequent corrupt quote uploads & parse-preview
    # leave zero orphaned files on disk (including mixed valid + corrupt multi-file batches).
    ticket = _create_po_ticket(client)
    tid = ticket["id"]
    ticket_dir = db_module.DOCUMENTS_DIR / str(tid)
    before_files = {p.name for p in ticket_dir.iterdir()}
    assert len(before_files) == 1

    for fname, bad_bytes in corrupt_samples.items():
        res = client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": "quote", "is_revision": "false"},
            files={"file": (fname, bad_bytes, "application/pdf")},
        )
        assert res.status_code == 400, f"{fname} returned {res.status_code}: {res.text}"
        assert res.json()["detail"] == "Invalid or corrupt PDF content"
        assert {p.name for p in ticket_dir.iterdir()} == before_files

        prev = client.post(
            f"/api/orders/{tid}/documents/parse-preview",
            data={"doc_type": "quote", "is_revision": "false"},
            files={"file": (fname, bad_bytes, "application/pdf")},
        )
        assert prev.status_code == 400, f"preview {fname} returned {prev.status_code}: {prev.text}"
        assert prev.json()["detail"] == "Invalid or corrupt PDF content"

    mixed_batch = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files=[
            ("files", ("good.pdf", MINIMAL_PDF_BYTES, "application/pdf")),
            ("files", ("bad.pdf", corrupt_samples["missing_root.pdf"], "application/pdf")),
        ],
    )
    assert mixed_batch.status_code == 400
    assert mixed_batch.json()["detail"] == "Invalid or corrupt PDF content"
    assert {p.name for p in ticket_dir.iterdir()} == before_files


def test_encrypted_pdf_uploads_handled_cleanly(monkeypatch: pytest.MonkeyPatch) -> None:
    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]

    encrypted_pw = make_minimal_pdf(password="secret-pw")
    prev_res = client.post(
        f"/api/orders/{tid}/documents/parse-preview",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("encrypted_quote.pdf", encrypted_pw, "application/pdf")},
    )
    assert prev_res.status_code == 200
    assert prev_res.json()["files"][0]["parseStatus"] == "unparseable"

    up_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("encrypted_quote.pdf", encrypted_pw, "application/pdf")},
    )
    assert up_res.status_code == 200
    assert any(d["originalFilename"] == "encrypted_quote.pdf" for d in up_res.json()["documents"])

    # Empty-password encrypted PDFs still enforce MAX_PDF_PAGES
    monkeypatch.setattr(order_service, "MAX_PDF_PAGES", 2)
    encrypted_empty_ok = make_minimal_pdf(page_count=2, password="")
    ok_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("enc_ok.pdf", encrypted_empty_ok, "application/pdf")},
    )
    assert ok_res.status_code == 200

    ticket_dir = db_module.DOCUMENTS_DIR / str(tid)
    before_files = {p.name for p in ticket_dir.iterdir()}
    encrypted_empty_too_many = make_minimal_pdf(page_count=3, password="")
    too_many_res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("enc_too_many.pdf", encrypted_empty_too_many, "application/pdf")},
    )
    assert too_many_res.status_code == 400
    assert "maximum allowed page count" in too_many_res.json()["detail"].lower()
    assert {p.name for p in ticket_dir.iterdir()} == before_files

    # AES-256 (V=5, R=6, /AESV3) raises pypdf DependencyError without cryptography,
    # and unsupported /Encrypt dictionaries raise NotImplementedError. Both must
    # upload cleanly and fall back to manual entry instead of returning HTTP 500.
    base_objs = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 72 72] >>",
    }
    unsupported_encrypted_samples = {
        "aes256_encrypted.pdf": _build_pdf_with_raw_objects(
            {
                **base_objs,
                4: (
                    b"<< /Filter /Standard /V 5 /R 6 /Length 256 /P -3904 "
                    b"/CF << /StdCF << /AuthEvent /DocOpen /CFM /AESV3 /Length 32 >> >> "
                    b"/StmF /StdCF /StrF /StdCF "
                    b"/O <" + b"00" * 48 + b"> /U <" + b"00" * 48 + b"> "
                    b"/OE <" + b"00" * 32 + b"> /UE <" + b"00" * 32 + b"> "
                    b"/Perms <" + b"00" * 16 + b"> >>"
                ),
            },
            header=b"%PDF-1.7\n",
            trailer_extra=b"/Encrypt 4 0 R /ID [<" + b"00" * 8 + b"> <" + b"00" * 8 + b">]",
        ),
        "custom_drm.pdf": _build_pdf_with_raw_objects(
            {**base_objs, 4: b"<< /Filter /CustomDRM >>"},
            header=b"%PDF-1.7\n",
            trailer_extra=b"/Encrypt 4 0 R",
        ),
        "bad_v99_encrypted.pdf": _build_pdf_with_raw_objects(
            {**base_objs, 4: b"<< /Filter /Standard /V 99 /R 2 >>"},
            header=b"%PDF-1.7\n",
            trailer_extra=b"/Encrypt 4 0 R",
        ),
        "subfilter_pkcs7.pdf": _build_pdf_with_raw_objects(
            {**base_objs, 4: b"<< /Filter /Standard /SubFilter /adbe.pkcs7.detached /V 4 /R 4 >>"},
            header=b"%PDF-1.7\n",
            trailer_extra=b"/Encrypt 4 0 R",
        ),
        "bad_stmf_encrypted.pdf": _build_pdf_with_raw_objects(
            {
                **base_objs,
                4: (
                    b"<< /Filter /Standard /V 4 /R 4 /Length 128 "
                    b"/CF << /StdCF << /CFM /BadMethod /Length 16 >> >> "
                    b"/StmF /StdCF /StrF /StdCF >>"
                ),
            },
            header=b"%PDF-1.7\n",
            trailer_extra=b"/Encrypt 4 0 R",
        ),
    }

    for fname, raw_pdf in unsupported_encrypted_samples.items():
        prev = client.post(
            f"/api/orders/{tid}/documents/parse-preview",
            data={"doc_type": "quote", "is_revision": "false"},
            files={"file": (fname, raw_pdf, "application/pdf")},
        )
        assert prev.status_code == 200, f"preview {fname} returned {prev.status_code}: {prev.text}"
        assert prev.json()["files"][0]["parseStatus"] == "unparseable"

        up = client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": "quote", "is_revision": "false"},
            files={"file": (fname, raw_pdf, "application/pdf")},
        )
        assert up.status_code == 200, f"upload {fname} returned {up.status_code}: {up.text}"
        assert any(d["originalFilename"] == fname for d in up.json()["documents"])


def test_pdf_reader_recursion_and_zlib_errors_return_400_without_orphans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]
    ticket_dir = db_module.DOCUMENTS_DIR / str(tid)
    before_files = {p.name for p in ticket_dir.iterdir()}

    for exc in (RecursionError("maximum recursion depth exceeded"), zlib.error("Error -3 while decompressing")):

        def _raise_exc(_stream: io.BytesIO, _exc: Exception = exc) -> None:
            raise _exc

        monkeypatch.setattr(order_service, "PdfReader", _raise_exc)
        res = client.post(
            f"/api/orders/{tid}/documents",
            data={"doc_type": "quote", "is_revision": "false"},
            files={"file": ("corrupt.pdf", MINIMAL_PDF_BYTES, "application/pdf")},
        )
        assert res.status_code == 400
        assert res.json()["detail"] == "Invalid or corrupt PDF content"
        assert {p.name for p in ticket_dir.iterdir()} == before_files


def _build_objstm_pdf(filter_name: bytes) -> bytes:
    """Build a minimal PDF 1.5 whose catalog and page tree live in a compressed /ObjStm."""
    obj1 = b"<< /Type /Catalog /Pages 2 0 R >>"
    obj2 = b"<< /Type /Pages /Kids [] /Count 0 >>"
    index = f"1 0 2 {len(obj1) + 1} ".encode("ascii")
    obj_body = index + obj1 + b" " + obj2
    compressed = zlib.compress(obj_body)
    objstm = (
        f"<< /Type /ObjStm /N 2 /First {len(index)} /Filter ".encode("ascii")
        + filter_name
        + f" /Length {len(compressed)} >>\nstream\n".encode("ascii")
        + compressed
        + b"\nendstream"
    )
    buf = bytearray(b"%PDF-1.5\n")
    off3 = len(buf)
    buf.extend(b"3 0 obj\n" + objstm + b"\nendobj\n")
    off4 = len(buf)
    # XRef entries: 0=free, 1 & 2=compressed inside obj 3 (indices 0 and 1), 3 & 4=uncompressed
    xref_data = (
        b"\x00\x00\x00\xff"
        + b"\x02\x00\x03\x00"
        + b"\x02\x00\x03\x01"
        + b"\x01"
        + off3.to_bytes(2, "big")
        + b"\x00"
        + b"\x01"
        + off4.to_bytes(2, "big")
        + b"\x00"
    )
    xref_compressed = zlib.compress(xref_data)
    buf.extend(
        f"4 0 obj\n<< /Type /XRef /Size 5 /W [1 2 1] /Root 1 0 R /Filter /FlateDecode /Length {len(xref_compressed)} >>\nstream\n".encode(
            "ascii"
        )
        + xref_compressed
        + f"\nendstream\nendobj\nstartxref\n{off4}\n%%EOF\n".encode("ascii")
    )
    return bytes(buf)


def test_pdf_abbreviated_filter_deprecation_error_returns_400_without_orphans() -> None:
    # Sanity check: the exact same /ObjStm parses cleanly with /FlateDecode,
    # whereas pypdf 7.x raises DeprecationError (not a PyPdfError subclass) on /Fl.
    assert len(PdfReader(io.BytesIO(_build_objstm_pdf(b"/FlateDecode"))).pages) == 0
    abbr_filter_pdf = _build_objstm_pdf(b"/Fl")
    with pytest.raises(DeprecationError):
        _ = len(PdfReader(io.BytesIO(abbr_filter_pdf)).pages)

    client = make_authenticated_client()
    ticket = _create_po_ticket(client)
    tid = ticket["id"]
    ticket_dir = db_module.DOCUMENTS_DIR / str(tid)
    before_files = {p.name for p in ticket_dir.iterdir()}

    res = client.post(
        f"/api/orders/{tid}/documents",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("legacy_fl_filter.pdf", abbr_filter_pdf, "application/pdf")},
    )
    assert res.status_code == 400
    assert res.json()["detail"] == "Invalid or corrupt PDF content"
    assert {p.name for p in ticket_dir.iterdir()} == before_files

    prev = client.post(
        f"/api/orders/{tid}/documents/parse-preview",
        data={"doc_type": "quote", "is_revision": "false"},
        files={"file": ("legacy_fl_filter.pdf", abbr_filter_pdf, "application/pdf")},
    )
    assert prev.status_code == 400
    assert prev.json()["detail"] == "Invalid or corrupt PDF content"
