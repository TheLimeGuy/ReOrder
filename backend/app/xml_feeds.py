from __future__ import annotations

import csv
import hashlib
import io
import logging
import os
import re
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, BinaryIO
from urllib.parse import urlparse

import defusedxml.ElementTree as SafeET
from defusedxml import DefusedXmlException

from app.csv_feeds import _parse_float, _parse_image_url, _parse_int, parse_csv_feed
from app.security import _parse_http_url, fetch_public_url_bytes, resolve_contained_path

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element as XmlElement

logger = logging.getLogger(__name__)

MAX_XML_DEPTH = 64
MAX_XML_RECORDS = 100_000


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _extract_child_texts(elem: XmlElement) -> tuple[dict[str, str], dict[str, tuple[int, str]]]:
    """Extract first non-empty stripped text per child tag in a single pass."""
    exact: dict[str, str] = {}
    lower_first: dict[str, tuple[int, str]] = {}
    for idx, child in enumerate(elem):
        raw_text = child.text
        if not raw_text:
            continue
        val = raw_text.strip()
        if not val:
            continue
        tag = child.tag
        if tag not in exact:
            exact[tag] = val
        tag_lower = _strip_ns(tag).lower()
        if tag_lower not in lower_first:
            lower_first[tag_lower] = (idx, val)
    return exact, lower_first


def _text_from_index(exact: dict[str, str], lower_first: dict[str, tuple[int, str]], *names: str) -> str:
    for name in names:
        hit = exact.get(name)
        if hit:
            return hit
    best_idx = -1
    best_val = ""
    for name in names:
        entry = lower_first.get(name.lower())
        if entry is not None and (best_idx == -1 or entry[0] < best_idx):
            best_idx, best_val = entry
    return best_val


def _first_nested_text(elem: XmlElement, parent_name: str, child_name: str) -> str:
    want_parent = parent_name.lower()
    want_child = child_name.lower()
    for child in elem:
        if _strip_ns(child.tag).lower() == want_parent:
            for sub in child:
                if _strip_ns(sub.tag).lower() == want_child and sub.text:
                    val = sub.text.strip()
                    if val:
                        return val
    return ""


_GENERIC_XML_ROOTS = frozenset(
    {
        "catalog",
        "catalogue",
        "stock",
        "feed",
        "feeds",
        "products",
        "productcatalog",
        "collectionofproductdto",
        "content",
        "items",
        "root",
        "data",
        "inventory",
        "pricelist",
        "stocklist",
        "export",
        "response",
    }
)


def _filename_supplier_name(filename: str) -> str:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return stem or "Supplier"


def _detect_supplier_from_root(root_tag: str, filename: str) -> tuple[str, str]:
    """Return (feed_kind, supplier_name) using structural root-tag detection and dynamic naming."""
    lower = root_tag.lower()
    if lower == "collectionofproductdto":
        return "product_dto", _filename_supplier_name(filename)
    if lower == "productcatalog":
        return "product_catalog", _filename_supplier_name(filename)
    if lower == "content" and "priceavail" in filename.lower():
        return "price_avail", _filename_supplier_name(filename)
    if lower not in _GENERIC_XML_ROOTS:
        cleaned = root_tag.strip()
        for suffix in ("catalogue", "catalog", "stock", "feed"):
            if cleaned.lower().endswith(suffix) and len(cleaned) - len(suffix) >= 3:
                cleaned = cleaned[: -len(suffix)]
                break
        if cleaned:
            display = cleaned.capitalize() if cleaned.islower() else cleaned
            return "generic", display
    return "generic", _filename_supplier_name(filename)


_WARRANTY_MONTHS_RE = re.compile(r"^\s*(\d+)")


def _parse_warranty_months(raw: str) -> int | None:
    if not raw:
        return None
    direct = _parse_int(raw)
    if direct is not None:
        return direct
    match = _WARRANTY_MONTHS_RE.match(raw)
    return int(match.group(1)) if match else None


def _is_stockcode_record(elem: XmlElement) -> bool:
    for child in elem:
        if _strip_ns(child.tag).lower() in {"stockcode", "prodname"}:
            return True
    return False


_MULTIWAREHOUSE_CHILD_TAGS = frozenset(
    {"cptstock", "jhbstock", "dbnstock", "featured_image", "all_images", "additional_images", "attributes"}
)


def _has_multiwarehouse_fields(elem: XmlElement) -> bool:
    for child in elem:
        if _strip_ns(child.tag).lower() in _MULTIWAREHOUSE_CHILD_TAGS:
            return True
    return False


def _parse_multiwarehouse_product(elem: XmlElement, supplier_name: str) -> dict[str, Any] | None:
    exact, lower_first = _extract_child_texts(elem)
    sku = _text_from_index(exact, lower_first, "sku")
    desc = _text_from_index(exact, lower_first, "name")
    if not sku and not desc:
        return None
    cpt = _parse_int(_text_from_index(exact, lower_first, "cptstock")) or 0
    jhb = _parse_int(_text_from_index(exact, lower_first, "jhbstock")) or 0
    dbn = _parse_int(_text_from_index(exact, lower_first, "dbnstock")) or 0
    all_images_raw = _text_from_index(exact, lower_first, "all_images")
    first_all_img = all_images_raw.split("|", 1)[0].strip() if all_images_raw else ""
    image_url = (
        _parse_image_url(_text_from_index(exact, lower_first, "featured_image"))
        or _parse_image_url(first_all_img)
        or _parse_image_url(_first_nested_text(elem, "additional_images", "additional_image"))
    )
    brand = _text_from_index(exact, lower_first, "brand") or _first_nested_text(elem, "attributes", "brand") or None
    barcode = (
        _text_from_index(exact, lower_first, "ean", "upc", "barcode")
        or _first_nested_text(elem, "attributes", "ean")
        or _first_nested_text(elem, "attributes", "upc")
        or _first_nested_text(elem, "attributes", "barcode")
        or None
    )
    warranty_raw = _text_from_index(exact, lower_first, "warranty") or _first_nested_text(
        elem, "attributes", "warranty"
    )
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": brand,
        "barcode": barcode,
        "description": desc or sku,
        "price": _parse_float(_text_from_index(exact, lower_first, "price")),
        "stockQty": cpt + jhb + dbn,
        "stockBreakdown": f"CPT: {cpt}, JHB: {jhb}, DBN: {dbn}",
        "eta": _text_from_index(exact, lower_first, "nextshipmenteta") or None,
        "url": _parse_http_url(_text_from_index(exact, lower_first, "url")),
        "imageUrl": image_url,
        "category": _text_from_index(exact, lower_first, "categories", "categorytree") or None,
        "weight": _parse_float(_text_from_index(exact, lower_first, "weight")),
        "boxWidth": _parse_float(_text_from_index(exact, lower_first, "width")),
        "boxLength": _parse_float(_text_from_index(exact, lower_first, "length")),
        "boxHeight": _parse_float(_text_from_index(exact, lower_first, "height")),
        "warranty": _parse_warranty_months(warranty_raw),
    }


def _parse_stockcode_product(elem: XmlElement, supplier_name: str) -> dict[str, Any] | None:
    exact, lower_first = _extract_child_texts(elem)
    sku = _text_from_index(exact, lower_first, "StockCode")
    desc = _text_from_index(exact, lower_first, "ProdName")
    if not sku and not desc:
        return None
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": _text_from_index(exact, lower_first, "Brand") or None,
        "barcode": _text_from_index(exact, lower_first, "BarcodeEAN", "BarcodeUPC") or None,
        "description": desc or sku,
        "price": _parse_float(_text_from_index(exact, lower_first, "ProdPriceExclVAT")),
        "stockQty": _parse_int(_text_from_index(exact, lower_first, "ProdQty")),
        "stockBreakdown": None,
        "eta": None,
        "url": _parse_http_url(_text_from_index(exact, lower_first, "ProdExternalURL")),
        "imageUrl": _parse_image_url(_text_from_index(exact, lower_first, "ProdImg")),
        "category": _text_from_index(exact, lower_first, "TopCat", "category_tree") or None,
    }


def _parse_product_dto(elem: XmlElement, supplier_name: str) -> dict[str, Any] | None:
    exact, lower_first = _extract_child_texts(elem)
    sku = _text_from_index(exact, lower_first, "Code")
    desc = _text_from_index(exact, lower_first, "Title", "Description")
    if not sku and not desc:
        return None
    eta = _text_from_index(exact, lower_first, "Eta")
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": _text_from_index(exact, lower_first, "VendorCode") or sku or None,
        "brand": _text_from_index(exact, lower_first, "ProductLine") or None,
        "barcode": _text_from_index(exact, lower_first, "UpcBarcode") or None,
        "description": desc or sku,
        "price": _parse_float(_text_from_index(exact, lower_first, "SellingPrice")),
        "stockQty": _parse_int(_text_from_index(exact, lower_first, "OnHand")),
        "stockBreakdown": None,
        "eta": eta[:10] if eta else None,
        "url": None,
        "imageUrl": None,
        "category": _text_from_index(exact, lower_first, "ProductLine") or None,
    }


def _parse_catalog_product(elem: XmlElement, supplier_name: str) -> dict[str, Any] | None:
    exact, lower_first = _extract_child_texts(elem)
    sku = _text_from_index(exact, lower_first, "ProductCode")
    desc = _text_from_index(exact, lower_first, "ProductDescription")
    if not sku and not desc:
        return None
    image_url = _parse_image_url(_first_nested_text(elem, "Images", "Image")) or _parse_image_url(
        _text_from_index(exact, lower_first, "Image")
    )
    price = _parse_float(_text_from_index(exact, lower_first, "MY_PRICE", "Price", "RETAIL_PRICE", "Cost"))
    stock_qty = _parse_int(_text_from_index(exact, lower_first, "AVAIL", "Stock", "StockQty", "Qty", "Available"))
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": _text_from_index(exact, lower_first, "Vendor") or None,
        "barcode": _text_from_index(exact, lower_first, "EAN", "UPC", "Barcode") or None,
        "description": desc or sku,
        "price": price,
        "stockQty": stock_qty,
        "stockBreakdown": None,
        "eta": None,
        "url": _parse_http_url(_text_from_index(exact, lower_first, "ProductCard")),
        "imageUrl": image_url,
        "category": _text_from_index(exact, lower_first, "ProductType", "Category") or None,
        "weight": _parse_float(_text_from_index(exact, lower_first, "Weight")),
    }


def _parse_price_avail_record(elem: XmlElement, supplier_name: str) -> dict[str, Any] | None:
    exact, lower_first = _extract_child_texts(elem)
    sku = _text_from_index(exact, lower_first, "WIC")
    desc = _text_from_index(exact, lower_first, "DESCRIPTION")
    if not sku and not desc:
        return None
    raw_ean = _text_from_index(exact, lower_first, "EAN")
    barcode = raw_ean if raw_ean and raw_ean != "0" else None
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": _text_from_index(exact, lower_first, "VENDOR_NAME") or None,
        "barcode": barcode,
        "description": desc or sku,
        "price": _parse_float(_text_from_index(exact, lower_first, "MY_PRICE", "RETAIL_PRICE")),
        "stockQty": _parse_int(_text_from_index(exact, lower_first, "AVAIL")),
        "stockBreakdown": None,
        "eta": None,
        "url": _parse_http_url(_text_from_index(exact, lower_first, "PRODUCT_CARD")),
        "imageUrl": _parse_image_url(_text_from_index(exact, lower_first, "SMALL_IMAGE")),
        "category": _text_from_index(exact, lower_first, "GROUP_NAME") or None,
        "warranty": _parse_int(_text_from_index(exact, lower_first, "WARRANTYTERM")),
    }


def _parse_generic_product(elem: XmlElement, supplier_name: str) -> dict[str, Any] | None:
    exact, lower_first = _extract_child_texts(elem)
    sku = _text_from_index(exact, lower_first, "sku", "code", "stockcode", "productcode", "partnumber", "itemno")
    desc = _text_from_index(exact, lower_first, "name", "title", "prodname", "productdescription", "description")
    if not sku and not desc:
        return None
    price = _parse_float(_text_from_index(exact, lower_first, "price", "sellingprice", "prodpriceexclvat", "cost"))
    qty = _parse_int(_text_from_index(exact, lower_first, "qty", "prodqty", "onhand", "stock", "stockqty"))
    image_url = _parse_image_url(
        _text_from_index(
            exact,
            lower_first,
            "featured_image",
            "prodimg",
            "image",
            "image_url",
            "imageurl",
            "img",
            "img_url",
            "thumbnail",
            "picture",
        )
    ) or _parse_image_url(_first_nested_text(elem, "images", "image"))
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": _text_from_index(exact, lower_first, "vendorcode") or sku or None,
        "brand": _text_from_index(exact, lower_first, "brand", "vendor", "productline") or None,
        "barcode": _text_from_index(
            exact, lower_first, "barcode", "barcodeean", "barcodeupc", "upcbarcode", "ean", "upc"
        )
        or None,
        "description": desc or sku,
        "price": price,
        "stockQty": qty,
        "stockBreakdown": None,
        "eta": _text_from_index(exact, lower_first, "eta", "nextshipmenteta") or None,
        "url": _parse_http_url(_text_from_index(exact, lower_first, "url", "prodexternalurl", "productcard")),
        "imageUrl": image_url,
        "category": _text_from_index(
            exact,
            lower_first,
            "category",
            "categories",
            "categorytree",
            "topcat",
            "category_tree",
            "producttype",
        )
        or None,
        "weight": _parse_float(_text_from_index(exact, lower_first, "weight")),
        "boxWidth": _parse_float(_text_from_index(exact, lower_first, "width", "boxwidth")),
        "boxLength": _parse_float(_text_from_index(exact, lower_first, "length", "boxlength")),
        "boxHeight": _parse_float(_text_from_index(exact, lower_first, "height", "boxheight")),
        "warranty": _parse_int(_text_from_index(exact, lower_first, "warranty", "warant")),
    }


_RECORD_PARSERS = {
    "product_dto": ("ProductDto", _parse_product_dto),
    "product_catalog": ("Product", _parse_catalog_product),
    "price_avail": ("PRICE", _parse_price_avail_record),
}


def parse_xml_feed(
    stream: BinaryIO,
    filename: str = "feed.xml",
    supplier_override: str | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """
    Stream-parse a supplier XML feed into normalized supplier product dicts.
    Returns (supplier_name, items).
    """
    items: list[dict[str, Any]] = []
    feed_kind: str | None = None
    supplier_name = supplier_override or ""
    record_tag: str | None = None
    parser_fn = _parse_generic_product
    root_elem: XmlElement | None = None

    context = SafeET.iterparse(
        stream,
        events=("start", "end"),
        forbid_dtd=True,
        forbid_entities=True,
        forbid_external=True,
    )
    depth = 0
    record_count = 0
    for event, elem in context:
        tag = _strip_ns(elem.tag)
        if event == "start":
            depth += 1
            if depth > MAX_XML_DEPTH:
                raise ValueError(f"XML nesting depth exceeds maximum allowed ({MAX_XML_DEPTH})")
            if feed_kind is None:
                root_elem = elem
                feed_kind, detected_name = _detect_supplier_from_root(tag, filename)
                if not supplier_name:
                    supplier_name = detected_name
                if feed_kind in _RECORD_PARSERS:
                    record_tag, parser_fn = _RECORD_PARSERS[feed_kind]
            elif (
                feed_kind == "generic"
                and tag.lower() == "prices"
                and root_elem is not None
                and _strip_ns(root_elem.tag).lower() == "content"
            ):
                feed_kind = "price_avail"
                record_tag, parser_fn = _RECORD_PARSERS[feed_kind]
            continue

        if event != "end":
            continue
        depth = max(0, depth - 1)

        if record_tag is not None and tag == record_tag:
            record_count += 1
            if record_count > MAX_XML_RECORDS:
                raise ValueError(f"XML feed exceeds maximum allowed records ({MAX_XML_RECORDS})")
            parsed = parser_fn(elem, supplier_name)
            if parsed is not None:
                items.append(parsed)
            elem.clear()
        elif record_tag is None and depth == 1 and len(elem) > 0 and _is_stockcode_record(elem):
            record_count += 1
            if record_count > MAX_XML_RECORDS:
                raise ValueError(f"XML feed exceeds maximum allowed records ({MAX_XML_RECORDS})")
            parsed = _parse_stockcode_product(elem, supplier_name)
            if parsed is not None:
                items.append(parsed)
            elem.clear()
        elif record_tag is None and tag.lower() in {"product", "productdto", "item"} and len(elem) > 0:
            record_count += 1
            if record_count > MAX_XML_RECORDS:
                raise ValueError(f"XML feed exceeds maximum allowed records ({MAX_XML_RECORDS})")
            active_parser = _parse_multiwarehouse_product if _has_multiwarehouse_fields(elem) else parser_fn
            parsed = active_parser(elem, supplier_name)
            if parsed is not None:
                items.append(parsed)
            elem.clear()

    return supplier_name or "Supplier", items


def detect_feed_format(
    raw: bytes,
    filename: str | None = None,
    content_type: str | None = None,
) -> str:
    """Detect whether a supplier feed is 'xml' or 'csv'."""
    ext = Path((filename or "").strip()).suffix.lower()
    if ext in {".csv", ".tsv"}:
        return "csv"
    if ext == ".xml":
        return "xml"
    ctype = (content_type or "").lower()
    if "csv" in ctype or "tab-separated" in ctype:
        return "csv"
    if "xml" in ctype:
        return "xml"
    stripped = raw.lstrip(b"\xef\xbb\xbf \t\r\n")
    if stripped.startswith(b"<"):
        return "xml"
    return "csv"


def parse_supplier_feed(
    raw: bytes,
    filename: str = "feed.xml",
    supplier_override: str | None = None,
    content_type: str | None = None,
) -> tuple[str, list[dict[str, Any]], str, dict[str, str] | None]:
    """Parse an XML or CSV supplier feed into (supplier_name, items, feed_format, detected_columns)."""
    feed_format = detect_feed_format(raw, filename=filename, content_type=content_type)
    if feed_format == "csv":
        supplier_name, items, detected_columns = parse_csv_feed(
            io.BytesIO(raw),
            filename=filename,
            supplier_override=supplier_override,
        )
        return supplier_name, items, "csv", detected_columns
    supplier_name, items = parse_xml_feed(
        io.BytesIO(raw),
        filename=filename,
        supplier_override=supplier_override,
    )
    return supplier_name, items, "xml", None


@dataclass
class LoadedXmlFeed:
    feed_id: str
    name: str
    supplier_name: str
    source: str  # "local" | "upload" | "url" | "api"
    items: list[dict[str, Any]] = field(default_factory=list)
    mtime_ns: int | None = None
    size: int | None = None
    feed_format: str = "xml"
    detected_columns: dict[str, str] | None = None
    revision: int = 0
    status: str | None = None
    last_refresh_at: str | None = None
    last_error: str | None = None
    auth_configured: bool | None = None
    cache_ttl_seconds: int | None = None

    def to_summary(self) -> dict[str, Any]:
        has_stock = any(it.get("stockQty") is not None for it in self.items)
        has_price = any(it.get("price") is not None for it in self.items)
        has_images = any(bool(it.get("imageUrl")) for it in self.items)
        summary: dict[str, Any] = {
            "feedId": self.feed_id,
            "name": self.name,
            "supplierName": self.supplier_name,
            "source": self.source,
            "format": self.feed_format,
            "itemCount": len(self.items),
            "hasStock": has_stock,
            "hasPrice": has_price,
            "hasImages": has_images,
        }
        if self.detected_columns:
            summary["detectedColumns"] = self.detected_columns
        if self.source == "api":
            summary["status"] = self.status or "ok"
            summary["lastRefreshAt"] = self.last_refresh_at
            summary["lastError"] = self.last_error
            summary["authConfigured"] = bool(self.auth_configured)
            if self.cache_ttl_seconds is not None:
                summary["cacheTtlSeconds"] = self.cache_ttl_seconds
        return summary


def _sanitize_feed_filename(
    filename: str | None,
    feed_format: str = "xml",
    fallback: str | None = None,
) -> str:
    """Sanitize a user-supplied or URL-derived filename to a safe basename with the right extension."""
    raw_name = (filename or "").strip().replace("\\", "/")
    base = Path(raw_name).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._")
    lower = cleaned.lower()
    if feed_format == "csv":
        ext = ".tsv" if lower.endswith(".tsv") else ".csv"
    else:
        ext = ".xml"
    default_fallback = fallback or (f"supplier{ext}")
    if lower.endswith((".xml", ".csv", ".tsv")):
        stem = cleaned.rsplit(".", 1)[0].strip("._")
    else:
        stem = cleaned
    if not stem:
        fallback_base = Path(default_fallback.strip().replace("\\", "/")).name
        fallback_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", fallback_base).strip("._")
        if fallback_stem.lower().endswith((".xml", ".csv", ".tsv")):
            fallback_stem = fallback_stem.rsplit(".", 1)[0].strip("._")
        stem = fallback_stem or "supplier"
    return f"{stem}{ext}"


def _atomic_write_bytes(target_path: Path, raw: bytes) -> None:
    """Atomically write bytes to target_path using a temp file in the same directory."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path_str = tempfile.mkstemp(
        prefix=f".{target_path.name}.",
        suffix=".tmp",
        dir=str(target_path.parent),
    )
    tmp_path = Path(tmp_path_str)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, target_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class XmlFeedRegistry:
    """In-memory registry for local, uploaded, and URL-fetched supplier XML/CSV feeds."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._feeds: dict[str, LoadedXmlFeed] = {}
        self._revision = 0

    def _next_revision(self) -> int:
        self._revision += 1
        return self._revision

    def sync_local_directory_with_version(
        self,
        directory: Path,
    ) -> tuple[list[dict[str, Any]], tuple[tuple[str, int, int | None, int | None, int], ...]]:
        """Sync local supplier feeds and atomically return (summaries, version_key)."""
        with self._lock:
            summaries = self.sync_local_directory(directory)
            return summaries, self._version_key_unlocked()

    def sync_local_directory(self, directory: Path) -> list[dict[str, Any]]:
        """Load or refresh *.xml, *.csv, and *.tsv supplier feeds in the configured feeds directory (``FEEDS_DIR``), caching by mtime & size."""
        with self._lock:
            if not directory.exists():
                for fid in list(self._feeds.keys()):
                    if fid.startswith("local:"):
                        del self._feeds[fid]
                return self.summaries()

            base_dir = directory.resolve()
            feed_files = sorted(
                [*directory.glob("*.xml"), *directory.glob("*.csv"), *directory.glob("*.tsv")],
                key=lambda p: p.name,
            )
            active_local_ids: set[str] = set()

            for path in feed_files:
                if path.is_symlink():
                    logger.warning("Skipping symlinked feed file: %s", path.name)
                    continue
                try:
                    resolved_path = path.resolve(strict=True)
                except OSError:
                    continue
                if not resolved_path.is_relative_to(base_dir) or not resolved_path.is_file():
                    continue
                try:
                    stat = resolved_path.stat()
                except OSError:
                    continue
                feed_id = f"local:{path.name}"
                existing = self._feeds.get(feed_id)
                if existing is not None and existing.mtime_ns == stat.st_mtime_ns and existing.size == stat.st_size:
                    active_local_ids.add(feed_id)
                    continue
                if path.suffix.lower() in {".csv", ".tsv"}:
                    try:
                        with resolved_path.open("rb") as f:
                            supplier_name, items, detected_columns = parse_csv_feed(f, filename=path.name)
                    except (ValueError, OSError, csv.Error):
                        # Skip corrupt or unrelated non-product CSV/TSV files in FEEDS_DIR
                        continue
                    feed_format = "csv"
                else:
                    try:
                        with resolved_path.open("rb") as f:
                            supplier_name, items = parse_xml_feed(f, filename=path.name)
                    except (SafeET.ParseError, DefusedXmlException, OSError, ValueError) as exc:
                        logger.warning("Skipping invalid local XML feed %s: %s", path.name, exc)
                        continue
                    feed_format = "xml"
                    detected_columns = None
                active_local_ids.add(feed_id)
                self._feeds[feed_id] = LoadedXmlFeed(
                    feed_id=feed_id,
                    name=path.name,
                    supplier_name=supplier_name,
                    source="local",
                    items=items,
                    mtime_ns=stat.st_mtime_ns,
                    size=stat.st_size,
                    feed_format=feed_format,
                    detected_columns=detected_columns,
                    revision=self._next_revision(),
                )

            # Remove local feeds whose files were deleted from FEEDS_DIR or became unreadable
            for fid in list(self._feeds.keys()):
                if fid.startswith("local:") and fid not in active_local_ids:
                    del self._feeds[fid]

            return self.summaries()

    def add_bytes(
        self,
        raw: bytes,
        filename: str,
        source: str = "upload",
        supplier_override: str | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        digest = hashlib.sha1(f"{source}:{filename}".encode("utf-8"), usedforsecurity=False).hexdigest()[:10]
        feed_id = f"{source}:{digest}"
        supplier_name, items, feed_format, detected_columns = parse_supplier_feed(
            raw,
            filename=filename,
            supplier_override=supplier_override,
            content_type=content_type,
        )
        if not items:
            raise ValueError(f"Supplier feed '{filename}' contains no valid product items")
        feed = LoadedXmlFeed(
            feed_id=feed_id,
            name=filename,
            supplier_name=supplier_name,
            source=source,
            items=items,
            size=len(raw),
            feed_format=feed_format,
            detected_columns=detected_columns,
        )
        with self._lock:
            feed.revision = self._next_revision()
            self._feeds[feed_id] = feed
            return feed.to_summary()

    def _resolve_local_target_filename(
        self,
        directory: Path,
        sanitized_filename: str,
        supplier_name: str,
        feed_format: str = "xml",
        allow_supplier_match: bool = True,
    ) -> str:
        """Match an existing local feed file by filename (case-insensitive) or supplier name + format."""
        if (directory / sanitized_filename).exists():
            return sanitized_filename

        want_name = sanitized_filename.lower()
        want_supplier = supplier_name.strip().lower()
        local_feeds = [feed for fid, feed in self._feeds.items() if fid.startswith("local:")]
        for feed in local_feeds:
            if feed.name.lower() == want_name:
                return feed.name
        if allow_supplier_match and want_supplier:
            for feed in local_feeds:
                if feed.feed_format == feed_format and feed.supplier_name.strip().lower() == want_supplier:
                    return feed.name
        return sanitized_filename

    def _remove_stale_nonlocal_feeds(self, target_filename: str, sanitized_filename: str, supplier_name: str) -> None:
        """Remove any in-memory upload:/url: feeds superseded by a saved local feed file."""
        want_names = {target_filename.lower(), sanitized_filename.lower()}
        want_supplier = supplier_name.strip().lower()
        for fid in list(self._feeds.keys()):
            if fid.startswith(("local:", "api:")):
                continue
            feed = self._feeds[fid]
            if feed.name.lower() in want_names or (
                want_supplier and feed.supplier_name.strip().lower() == want_supplier
            ):
                del self._feeds[fid]

    @staticmethod
    def _validate_local_feed_bytes(
        raw: bytes,
        filename: str | None,
        supplier_override: str | None = None,
        content_type: str | None = None,
    ) -> tuple[bytes, str, str, str]:
        if not raw:
            raise ValueError(f"Uploaded file '{filename or 'feed'}' is empty")
        feed_format = detect_feed_format(raw, filename=filename, content_type=content_type)
        sanitized_filename = _sanitize_feed_filename(filename, feed_format=feed_format)
        supplier_name, items, feed_format, _detected_cols = parse_supplier_feed(
            raw,
            filename=sanitized_filename,
            supplier_override=supplier_override,
            content_type=content_type,
        )
        if not items:
            raise ValueError(f"Supplier feed '{filename or sanitized_filename}' contains no valid product items")
        return raw, sanitized_filename, supplier_name, feed_format

    def save_local_batch(
        self,
        entries: list[tuple[bytes, str | None, str | None]],
        directory: Path,
        supplier_override: str | None = None,
    ) -> list[dict[str, Any]]:
        """Validate all feed files in memory before persisting any to disk, then sync atomically."""
        if not entries:
            raise ValueError("At least one feed file is required")

        validated = [
            self._validate_local_feed_bytes(
                raw,
                filename=filename,
                supplier_override=supplier_override,
                content_type=content_type,
            )
            for raw, filename, content_type in entries
        ]

        # Prevent arbitrary cross-supplier file overwrites when supplier_override is explicitly specified
        allow_supplier_match = not bool(supplier_override and supplier_override.strip())
        saved_files: list[dict[str, Any]] = []
        with self._lock:
            self.sync_local_directory(directory)
            for raw, sanitized_filename, supplier_name, feed_format in validated:
                target_filename = self._resolve_local_target_filename(
                    directory,
                    sanitized_filename,
                    supplier_name,
                    feed_format=feed_format,
                    allow_supplier_match=allow_supplier_match,
                )
                if (directory.resolve() / target_filename).is_symlink():
                    raise ValueError("Target feed path cannot be a symlink")
                target_path = resolve_contained_path(directory, target_filename, allow_subdirs=False)
                overwritten = target_path.exists()

                _atomic_write_bytes(target_path, raw)

                # Force sync_local_directory to reload the newly written file even if size/mtime match
                self._feeds.pop(f"local:{target_filename}", None)
                if allow_supplier_match:
                    self._remove_stale_nonlocal_feeds(target_filename, sanitized_filename, supplier_name)
                else:
                    self._remove_stale_nonlocal_feeds(target_filename, sanitized_filename, "")
                saved_files.append(
                    {
                        "filename": target_filename,
                        "overwritten": overwritten,
                        "supplierName": supplier_name,
                        "feedId": f"local:{target_filename}",
                    }
                )
            self.sync_local_directory(directory)

        return saved_files

    def save_local_bytes(
        self,
        raw: bytes,
        filename: str | None,
        directory: Path,
        supplier_override: str | None = None,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Validate/parse XML or CSV bytes, atomically write to directory, and sync local registry."""
        return self.save_local_batch(
            [(raw, filename, content_type)],
            directory=directory,
            supplier_override=supplier_override,
        )[0]

    async def save_local_url(
        self,
        url: str,
        directory: Path,
        supplier_override: str | None = None,
    ) -> dict[str, Any]:
        """Fetch an XML or CSV feed from url, validate, atomically write to directory, and sync."""
        fetched = await fetch_public_url_bytes(url)
        raw = fetched.data
        content_type = fetched.content_type
        if not raw:
            raise ValueError("Fetched supplier feed is empty")
        parsed_path = urlparse(fetched.final_url).path.rstrip("/")
        raw_filename = Path(parsed_path).name
        feed_format = detect_feed_format(raw, filename=raw_filename, content_type=content_type)
        fallback = "remote-feed.csv" if feed_format == "csv" else "remote-feed.xml"
        filename = _sanitize_feed_filename(raw_filename or fallback, feed_format=feed_format, fallback=fallback)
        return self.save_local_bytes(
            raw,
            filename=filename,
            directory=directory,
            supplier_override=supplier_override,
            content_type=content_type,
        )

    def upsert_api_feed(
        self,
        connector_id: str,
        name: str,
        supplier_name: str,
        items: list[dict[str, Any]],
        *,
        status: str = "ok",
        last_refresh_at: str | None = None,
        last_error: str | None = None,
        auth_configured: bool = False,
        cache_ttl_seconds: int | None = None,
    ) -> dict[str, Any]:
        """Insert or replace an API-backed supplier feed atomically with a new revision."""
        feed_id = f"api:{connector_id}"
        feed = LoadedXmlFeed(
            feed_id=feed_id,
            name=name,
            supplier_name=supplier_name,
            source="api",
            items=list(items),
            feed_format="api",
            status=status,
            last_refresh_at=last_refresh_at,
            last_error=last_error,
            auth_configured=auth_configured,
            cache_ttl_seconds=cache_ttl_seconds,
        )
        with self._lock:
            feed.revision = self._next_revision()
            self._feeds[feed_id] = feed
            return feed.to_summary()

    def update_api_feed_metadata(
        self,
        connector_id: str,
        *,
        name: str | None = None,
        supplier_name: str | None = None,
        status: str | None = None,
        last_refresh_at: str | None = None,
        last_error: str | None = None,
        auth_configured: bool | None = None,
        cache_ttl_seconds: int | None = None,
    ) -> bool:
        """Update status metadata on an existing cached API feed while keeping its items."""
        feed_id = f"api:{connector_id}"
        with self._lock:
            feed = self._feeds.get(feed_id)
            if feed is None:
                return False
            if name is not None:
                feed.name = name
            if supplier_name is not None:
                feed.supplier_name = supplier_name
            if status is not None:
                feed.status = status
            if last_refresh_at is not None:
                feed.last_refresh_at = last_refresh_at
            feed.last_error = last_error
            if auth_configured is not None:
                feed.auth_configured = auth_configured
            if cache_ttl_seconds is not None:
                feed.cache_ttl_seconds = cache_ttl_seconds
            return True

    def remove_api_feed(self, connector_id: str) -> bool:
        """Remove an API-backed supplier feed from the in-memory registry."""
        feed_id = f"api:{connector_id}"
        with self._lock:
            return self._feeds.pop(feed_id, None) is not None

    def remove_feed(self, feed_id: str, directory: Path | None = None) -> bool:
        if feed_id.startswith("api:"):
            raise ValueError("API connector feeds must be managed via /api/connectors")
        target: Path | None = None
        if feed_id.startswith("local:"):
            rel = feed_id.removeprefix("local:")
            if not rel or "\x00" in rel or "/" in rel or "\\" in rel or rel in {".", ".."} or ".." in rel:
                raise ValueError("Invalid local feed identifier")
            if directory is not None:
                target = resolve_contained_path(directory, rel, allow_subdirs=False)

        with self._lock:
            removed = self._feeds.pop(feed_id, None) is not None
            if removed and target is not None:
                try:
                    if not target.is_symlink() and target.is_file():
                        target.unlink()
                except OSError:
                    pass
            return removed

    def clear_uploaded(self) -> None:
        with self._lock:
            for fid in list(self._feeds.keys()):
                if not fid.startswith(("local:", "api:")):
                    del self._feeds[fid]

    def _all_items_unlocked(self) -> list[dict[str, Any]]:
        combined: list[dict[str, Any]] = []
        for feed in self._feeds.values():
            combined.extend(feed.items)
        return combined

    def _version_key_unlocked(self) -> tuple[tuple[str, int, int | None, int | None, int], ...]:
        return tuple(
            sorted(
                (feed.feed_id, feed.revision, feed.mtime_ns, feed.size, len(feed.items))
                for feed in self._feeds.values()
            )
        )

    def all_items(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._all_items_unlocked()

    def summaries(self) -> list[dict[str, Any]]:
        with self._lock:
            return [feed.to_summary() for feed in self._feeds.values()]

    def version_key(self) -> tuple[tuple[str, int, int | None, int | None, int], ...]:
        """Return a hashable version signature across all currently loaded feeds."""
        with self._lock:
            return self._version_key_unlocked()

    def snapshot(
        self,
    ) -> tuple[
        list[dict[str, Any]],
        tuple[tuple[str, int, int | None, int | None, int], ...],
        list[dict[str, Any]],
    ]:
        """Atomically capture summaries, version signature, and combined supplier items."""
        with self._lock:
            return (
                [feed.to_summary() for feed in self._feeds.values()],
                self._version_key_unlocked(),
                self._all_items_unlocked(),
            )


xml_registry = XmlFeedRegistry()
