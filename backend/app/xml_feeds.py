from __future__ import annotations

import hashlib
import io
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO

import httpx


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _text(elem: ET.Element, *names: str) -> str:
    for name in names:
        child = elem.find(name)
        if child is not None and child.text:
            val = child.text.strip()
            if val:
                return val
    # Case-insensitive / namespace-agnostic fallback
    want = {n.lower() for n in names}
    for child in elem:
        if _strip_ns(child.tag).lower() in want and child.text:
            val = child.text.strip()
            if val:
                return val
    return ""


def _parse_image_url(raw: str) -> str | None:
    cleaned = raw.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    if not lower.startswith(("http://", "https://")):
        return None
    if "no_selection" in lower or "placeholder" in lower:
        return None
    return cleaned


def _first_nested_text(elem: ET.Element, parent_name: str, child_name: str) -> str:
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


def _parse_float(raw: str) -> float | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip()
    try:
        val = float(cleaned)
        return val if val >= 0 else None
    except ValueError:
        return None


def _parse_int(raw: str) -> int | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip().rstrip("+").strip()
    try:
        return int(float(cleaned))
    except ValueError:
        return None


def _detect_supplier_from_root(root_tag: str, filename: str) -> tuple[str, str]:
    """Return (feed_kind, supplier_name) from the XML root tag and filename."""
    lower = root_tag.lower()
    if lower == "syntechstock":
        return "syntech", "Syntech"
    if lower == "pinnacle":
        return "pinnacle", "Pinnacle"
    if lower == "collectionofproductdto":
        return "rct", "Rectron"
    if lower == "productcatalog":
        return "asbis", "Asbis"
    if lower == "content" and ("asbis" in filename.lower() or "priceavail" in filename.lower()):
        return "asbis_priceavail", "Asbis"
    stem = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return "generic", stem or "Supplier"


def _parse_syntech_product(elem: ET.Element, supplier_name: str) -> dict[str, Any] | None:
    sku = _text(elem, "sku")
    desc = _text(elem, "name")
    if not sku and not desc:
        return None
    cpt = _parse_int(_text(elem, "cptstock")) or 0
    jhb = _parse_int(_text(elem, "jhbstock")) or 0
    dbn = _parse_int(_text(elem, "dbnstock")) or 0
    all_images_raw = _text(elem, "all_images")
    first_all_img = all_images_raw.split("|", 1)[0].strip() if all_images_raw else ""
    image_url = (
        _parse_image_url(_text(elem, "featured_image"))
        or _parse_image_url(first_all_img)
        or _parse_image_url(_first_nested_text(elem, "additional_images", "additional_image"))
    )
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": None,
        "barcode": _text(elem, "ean", "upc", "barcode") or None,
        "description": desc or sku,
        "price": _parse_float(_text(elem, "price")),
        "stockQty": cpt + jhb + dbn,
        "stockBreakdown": f"CPT: {cpt}, JHB: {jhb}, DBN: {dbn}",
        "eta": _text(elem, "nextshipmenteta") or None,
        "url": _text(elem, "url") or None,
        "imageUrl": image_url,
        "category": _text(elem, "categories", "categorytree") or None,
        "weight": _parse_float(_text(elem, "weight")),
        "boxWidth": _parse_float(_text(elem, "width")),
        "boxLength": _parse_float(_text(elem, "length")),
        "boxHeight": _parse_float(_text(elem, "height")),
        "warranty": _parse_int(_text(elem, "warranty")),
    }


def _parse_pinnacle_product(elem: ET.Element, supplier_name: str) -> dict[str, Any] | None:
    sku = _text(elem, "StockCode")
    desc = _text(elem, "ProdName")
    if not sku and not desc:
        return None
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": _text(elem, "Brand") or None,
        "barcode": _text(elem, "BarcodeEAN", "BarcodeUPC") or None,
        "description": desc or sku,
        "price": _parse_float(_text(elem, "ProdPriceExclVAT")),
        "stockQty": _parse_int(_text(elem, "ProdQty")),
        "stockBreakdown": None,
        "eta": None,
        "url": _text(elem, "ProdExternalURL") or None,
        "imageUrl": _parse_image_url(_text(elem, "ProdImg")),
        "category": _text(elem, "TopCat", "category_tree") or None,
    }


def _parse_rct_product(elem: ET.Element, supplier_name: str) -> dict[str, Any] | None:
    sku = _text(elem, "Code")
    desc = _text(elem, "Title", "Description")
    if not sku and not desc:
        return None
    eta = _text(elem, "Eta")
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": _text(elem, "VendorCode") or sku or None,
        "brand": _text(elem, "ProductLine") or None,
        "barcode": _text(elem, "UpcBarcode") or None,
        "description": desc or sku,
        "price": _parse_float(_text(elem, "SellingPrice")),
        "stockQty": _parse_int(_text(elem, "OnHand")),
        "stockBreakdown": None,
        "eta": eta[:10] if eta else None,
        "url": None,
        "imageUrl": None,
        "category": _text(elem, "ProductLine") or None,
    }


def _parse_asbis_product(elem: ET.Element, supplier_name: str) -> dict[str, Any] | None:
    sku = _text(elem, "ProductCode")
    desc = _text(elem, "ProductDescription")
    if not sku and not desc:
        return None
    image_url = (
        _parse_image_url(_first_nested_text(elem, "Images", "Image"))
        or _parse_image_url(_text(elem, "Image"))
    )
    price = _parse_float(_text(elem, "MY_PRICE", "Price", "RETAIL_PRICE", "Cost"))
    stock_qty = _parse_int(_text(elem, "AVAIL", "Stock", "StockQty", "Qty", "Available"))
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": _text(elem, "Vendor") or None,
        "barcode": _text(elem, "EAN", "UPC", "Barcode") or None,
        "description": desc or sku,
        "price": price,
        "stockQty": stock_qty,
        "stockBreakdown": None,
        "eta": None,
        "url": _text(elem, "ProductCard") or None,
        "imageUrl": image_url,
        "category": _text(elem, "ProductType", "Category") or None,
        "weight": _parse_float(_text(elem, "Weight")),
    }


def _parse_asbis_price_product(elem: ET.Element, supplier_name: str) -> dict[str, Any] | None:
    sku = _text(elem, "WIC")
    desc = _text(elem, "DESCRIPTION")
    if not sku and not desc:
        return None
    raw_ean = _text(elem, "EAN")
    barcode = raw_ean if raw_ean and raw_ean != "0" else None
    return {
        "supplierName": supplier_name,
        "sku": sku,
        "vendorCode": sku or None,
        "brand": _text(elem, "VENDOR_NAME") or None,
        "barcode": barcode,
        "description": desc or sku,
        "price": _parse_float(_text(elem, "MY_PRICE", "RETAIL_PRICE")),
        "stockQty": _parse_int(_text(elem, "AVAIL")),
        "stockBreakdown": None,
        "eta": None,
        "url": _text(elem, "PRODUCT_CARD") or None,
        "imageUrl": _parse_image_url(_text(elem, "SMALL_IMAGE")),
        "category": _text(elem, "GROUP_NAME") or None,
        "warranty": _parse_int(_text(elem, "WARRANTYTERM")),
    }


def _parse_generic_product(elem: ET.Element, supplier_name: str) -> dict[str, Any] | None:
    sku = _text(elem, "sku", "code", "stockcode", "productcode", "partnumber", "itemno")
    desc = _text(elem, "name", "title", "prodname", "productdescription", "description")
    if not sku and not desc:
        return None
    price = _parse_float(_text(elem, "price", "sellingprice", "prodpriceexclvat", "cost"))
    qty = _parse_int(_text(elem, "qty", "prodqty", "onhand", "stock", "stockqty"))
    image_url = _parse_image_url(
        _text(
            elem,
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
        "vendorCode": _text(elem, "vendorcode") or sku or None,
        "brand": _text(elem, "brand", "vendor", "productline") or None,
        "barcode": _text(elem, "barcode", "barcodeean", "barcodeupc", "upcbarcode", "ean", "upc") or None,
        "description": desc or sku,
        "price": price,
        "stockQty": qty,
        "stockBreakdown": None,
        "eta": _text(elem, "eta", "nextshipmenteta") or None,
        "url": _text(elem, "url", "prodexternalurl", "productcard") or None,
        "imageUrl": image_url,
        "category": _text(elem, "category", "categories", "categorytree", "topcat", "category_tree", "producttype") or None,
        "weight": _parse_float(_text(elem, "weight")),
        "boxWidth": _parse_float(_text(elem, "width", "boxwidth")),
        "boxLength": _parse_float(_text(elem, "length", "boxlength")),
        "boxHeight": _parse_float(_text(elem, "height", "boxheight")),
        "warranty": _parse_int(_text(elem, "warranty", "warant")),
    }


_RECORD_PARSERS = {
    "syntech": ("product", _parse_syntech_product),
    "pinnacle": ("PTH_XaltPL_Feed_SPMRH001", _parse_pinnacle_product),
    "rct": ("ProductDto", _parse_rct_product),
    "asbis": ("Product", _parse_asbis_product),
    "asbis_priceavail": ("PRICE", _parse_asbis_price_product),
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
    root_elem: ET.Element | None = None

    context = ET.iterparse(stream, events=("start", "end"))
    for event, elem in context:
        tag = _strip_ns(elem.tag)
        if event == "start":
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
                feed_kind = "asbis_priceavail"
                if not supplier_override:
                    supplier_name = "Asbis"
                record_tag, parser_fn = _RECORD_PARSERS[feed_kind]
            continue

        if event != "end":
            continue

        is_record = (
            (record_tag is not None and tag == record_tag)
            or (
                record_tag is None
                and tag.lower() in {"product", "productdto", "item"}
                and len(elem) > 0
            )
        )
        if is_record:
            parsed = parser_fn(elem, supplier_name)
            if parsed is not None:
                items.append(parsed)
            elem.clear()
            if root_elem is not None:
                root_elem.clear()

    return supplier_name or "Supplier", items


@dataclass
class LoadedXmlFeed:
    feed_id: str
    name: str
    supplier_name: str
    source: str  # "local" | "upload" | "url"
    items: list[dict[str, Any]] = field(default_factory=list)
    mtime_ns: int | None = None
    size: int | None = None

    def to_summary(self) -> dict[str, Any]:
        has_stock = any(it.get("stockQty") is not None for it in self.items[:50])
        has_price = any(it.get("price") is not None for it in self.items[:50])
        has_images = any(bool(it.get("imageUrl")) for it in self.items[:50])
        return {
            "feedId": self.feed_id,
            "name": self.name,
            "supplierName": self.supplier_name,
            "source": self.source,
            "itemCount": len(self.items),
            "hasStock": has_stock,
            "hasPrice": has_price,
            "hasImages": has_images,
        }


class XmlFeedRegistry:
    """In-memory registry for local, uploaded, and URL-fetched supplier XML feeds."""

    def __init__(self) -> None:
        self._feeds: dict[str, LoadedXmlFeed] = {}

    def sync_local_directory(self, directory: Path) -> list[dict[str, Any]]:
        """Load or refresh all *.xml files in the project root, caching by mtime & size."""
        if not directory.exists():
            return self.summaries()

        xml_files = sorted(directory.glob("*.xml"))
        active_local_ids: set[str] = set()

        for path in xml_files:
            try:
                stat = path.stat()
            except OSError:
                continue
            feed_id = f"local:{path.name}"
            active_local_ids.add(feed_id)
            existing = self._feeds.get(feed_id)
            if (
                existing is not None
                and existing.mtime_ns == stat.st_mtime_ns
                and existing.size == stat.st_size
            ):
                continue
            with path.open("rb") as f:
                supplier_name, items = parse_xml_feed(f, filename=path.name)
            self._feeds[feed_id] = LoadedXmlFeed(
                feed_id=feed_id,
                name=path.name,
                supplier_name=supplier_name,
                source="local",
                items=items,
                mtime_ns=stat.st_mtime_ns,
                size=stat.st_size,
            )

        # Remove local feeds whose files were deleted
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
    ) -> dict[str, Any]:
        digest = hashlib.sha1(f"{source}:{filename}".encode("utf-8")).hexdigest()[:10]
        feed_id = f"{source}:{digest}"
        supplier_name, items = parse_xml_feed(
            io.BytesIO(raw), filename=filename, supplier_override=supplier_override
        )
        feed = LoadedXmlFeed(
            feed_id=feed_id,
            name=filename,
            supplier_name=supplier_name,
            source=source,
            items=items,
            size=len(raw),
        )
        self._feeds[feed_id] = feed
        return feed.to_summary()

    async def add_url(self, url: str, supplier_override: str | None = None) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            raw = resp.content
        filename = url.rstrip("/").split("/")[-1] or "remote-feed.xml"
        if not filename.lower().endswith(".xml"):
            filename = f"{filename}.xml"
        return self.add_bytes(raw, filename=filename, source="url", supplier_override=supplier_override)

    def remove_feed(self, feed_id: str) -> bool:
        return self._feeds.pop(feed_id, None) is not None

    def clear_uploaded(self) -> None:
        for fid in list(self._feeds.keys()):
            if not fid.startswith("local:"):
                del self._feeds[fid]

    def all_items(self) -> list[dict[str, Any]]:
        combined: list[dict[str, Any]] = []
        for feed in self._feeds.values():
            combined.extend(feed.items)
        return combined

    def summaries(self) -> list[dict[str, Any]]:
        return [feed.to_summary() for feed in self._feeds.values()]

    def version_key(self) -> tuple[tuple[str, int | None, int | None, int], ...]:
        """Return a hashable version signature across all currently loaded feeds."""
        return tuple(
            sorted(
                (feed.feed_id, feed.mtime_ns, feed.size, len(feed.items))
                for feed in self._feeds.values()
            )
        )


xml_registry = XmlFeedRegistry()
