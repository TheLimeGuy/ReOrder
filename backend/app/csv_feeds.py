from __future__ import annotations

import csv
import io
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, BinaryIO
from urllib.parse import urlparse

from app.security import _parse_http_url

_CANDIDATE_DELIMITERS = (",", ";", "\t", "|")
MAX_FEED_CSV_ROWS = 100_000
MAX_FEED_CSV_COLS = 256
MAX_FEED_CSV_TOTAL_CELLS = 2_000_000

_INACTIVE_STATUSES = frozenset(
    {
        "discontinued",
        "inactive",
        "eol",
        "end of life",
        "obsolete",
        "deleted",
        "disabled",
        "archived",
    }
)

_EMPTY_STOCK_TOKENS = frozenset({"", "n/a", "na", "-", "--", "call", "poa", "tba", "enquire", "null", "none/na"})

_OOS_TEXT_TOKENS = frozenset(
    {
        "out of stock",
        "oos",
        "no stock",
        "none",
        "no",
        "false",
        "n",
        "sold out",
        "unavailable",
        "backorder",
        "back order",
        "0 in stock",
    }
)

_INSTOCK_TEXT_TOKENS = frozenset(
    {
        "in stock",
        "instock",
        "available",
        "avail",
        "yes",
        "true",
        "y",
        "plenty",
        "high",
        "low stock",
        "limited",
    }
)

_WAREHOUSE_CODES = frozenset(
    {
        "cpt",
        "jhb",
        "dbn",
        "pta",
        "bfn",
        "pe",
        "kzn",
        "gauteng",
        "wc",
        "ec",
        "ct",
    }
)

_WAREHOUSE_PAIR_WORDS = frozenset(
    {"stock", "qty", "avail", "available", "soh", "onhand", "units", "warehouse", "branch", "depot"}
)

_SUPPLIER_NOISE_WORDS = frozenset(
    {
        "stocklist",
        "pricelist",
        "stock",
        "prices",
        "price",
        "feed",
        "catalog",
        "catalogue",
        "products",
        "product",
        "inventory",
        "export",
        "list",
        "sheet",
        "data",
        "csv",
        "tsv",
        "report",
        "avail",
        "availability",
        "soh",
        "file",
        "supplier",
        "distributor",
        "remote",
        "new",
        "latest",
        "final",
        "full",
        "all",
        "items",
        "item",
    }
)

_HOST_SUBDOMAINS = frozenset(
    {"www", "api", "cdn", "feed", "feeds", "media", "images", "img", "static", "portal", "shop", "store"}
)

_GENERIC_TLDS = frozenset({"co", "com", "net", "org", "io", "za", "uk", "de", "eu", "biz", "info"})

_CAMEL_RE_1 = re.compile(r"([a-z0-9])([A-Z])")
_CAMEL_RE_2 = re.compile(r"([A-Z]+)([A-Z][a-z])")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
_BARCODE_RE = re.compile(r"^\d{8,14}$")
_CURRENCY_WORDS_RE = re.compile(r"(?i)\b(?:zar|usd|eur|gbp|aud|cad|ex\.?\s*vat|excl\.?\s*vat|incl\.?\s*vat|vat)\b")
_LEADING_CURRENCY_RE = re.compile(r"(?i)^\s*(?:[$€£¥]|r(?=\s*[\d.,]))\s*")
_TRAILING_CURRENCY_RE = re.compile(r"\s*[$€£¥]\s*$")
_CURRENCY_RE = re.compile(
    r"(?i)(?:\b(?:zar|usd|eur|gbp|aud|cad|ex\.?\s*vat|excl\.?\s*vat|incl\.?\s*vat|vat)\b|^\s*(?:[$€£¥]|r(?=\s*[\d.,]))|\s*[$€£¥]\s*$)"
)
_DATE_OR_VERSION_RE = re.compile(r"^(?:\d{4}[-_]?\d{2}[-_]?\d{2}|v\d+(?:\.\d+)*|\d+)$", re.I)


def _parse_image_url(raw: str) -> str | None:
    cleaned = _parse_http_url(raw)
    if not cleaned:
        return None
    lower = cleaned.lower()
    if "no_selection" in lower or "placeholder" in lower:
        return None
    return cleaned


def _parse_float(raw: str) -> float | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip()
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(val) or val < 0:
        return None
    return val


def _parse_int(raw: str) -> int | None:
    if not raw:
        return None
    cleaned = raw.replace(",", "").strip().rstrip("+").strip()
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return int(val)


def _parse_csv_price(raw: str) -> float | None:
    if not raw:
        return None
    s = raw.replace("\u00a0", " ").strip()
    if not s:
        return None
    # Strip leading/trailing currency tokens/symbols without stripping bare 'R' inside codes like '3R4' or '12R'
    s = _CURRENCY_WORDS_RE.sub("", s).strip()
    s = _LEADING_CURRENCY_RE.sub("", s)
    s = _TRAILING_CURRENCY_RE.sub("", s).strip()
    s = s.strip(" \t,;:-")
    if not s:
        return None
    # Remove spaces used as thousand separators (e.g. "1 299.50")
    s = re.sub(r"(?<=\d)\s+(?=\d)", "", s)
    if not re.match(r"^-?[\d.,]+$", s):
        return None

    # Handle European vs US/ZA decimal formats
    if "," in s and "." in s:
        if s.rfind(",") > s.rfind("."):
            # 1.680,50 -> 1680.50
            s = s.replace(".", "").replace(",", ".")
        else:
            # 1,680.50 -> 1680.50
            s = s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2:
            # 1680,50 -> 1680.50
            s = s.replace(",", ".")
        else:
            # 1,680 or 1,680,000 -> 1680
            s = s.replace(",", "")

    try:
        val = float(s)
    except ValueError:
        return None
    if not math.isfinite(val) or val < 0:
        return None
    return val


def _parse_csv_stock_qty(raw: str) -> int | None:
    if not raw:
        return None
    s = raw.replace("\u00a0", " ").strip()
    lower = s.lower()
    if lower in _EMPTY_STOCK_TOKENS:
        return None
    if lower in _OOS_TEXT_TOKENS:
        return 0
    if lower in _INSTOCK_TEXT_TOKENS:
        return 1

    # Strip comparison operators & unit suffixes (e.g. "10+", ">25", "15 pcs", "15 in stock")
    cleaned = re.sub(r"^[><=~+\s]+", "", lower)
    cleaned = re.sub(r"\s*(?:\+|pcs|units?|ea|in\s*stock)\s*$", "", cleaned).strip()
    cleaned = cleaned.replace(",", "").replace(" ", "")
    if not cleaned:
        return None
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    return max(0, int(val))


def _is_inactive_status(raw: str) -> bool:
    return raw.strip().lower() in _INACTIVE_STATUSES


def _decode_csv_bytes(raw: bytes) -> str:
    if not raw or not raw.strip():
        raise ValueError("CSV file is empty")
    if b"\x00" in raw[:4096]:
        raise ValueError("File appears to be binary rather than CSV text")
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unable to decode CSV text")


def _detect_delimiter(text: str) -> str:
    if not text or not text.strip():
        raise ValueError("CSV file has no content")

    non_empty_lines = [ln for ln in text.splitlines() if ln.strip()][:20]
    sample = "\n".join(non_empty_lines)

    sniffed: str | None = None
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(_CANDIDATE_DELIMITERS))
        if dialect.delimiter in _CANDIDATE_DELIMITERS:
            sniffed = dialect.delimiter
    except csv.Error:
        pass

    best_delim: str | None = None
    best_score = (-1.0, -1, -1, -1)

    for delim in _CANDIDATE_DELIMITERS:
        try:
            reader = csv.reader(io.StringIO(text), delimiter=delim)
            parsed: list[list[str]] = []
            for row in reader:
                if any(c.strip() for c in row):
                    parsed.append(row)
                    if len(parsed) >= 15:
                        break
        except csv.Error:
            continue
        widths = [len(row) for row in parsed]
        if not widths:
            continue
        counts = Counter(widths)
        modal_width, modal_freq = counts.most_common(1)[0]
        if modal_width < 2:
            continue
        # Prefer consistent row widths across parsed records (prevents quoted multiline fields from splitting on wrong delimiter)
        consistency = round(modal_freq / len(widths), 4)
        is_sniffed = 1 if delim == sniffed else 0
        score = (consistency, modal_freq, modal_width, is_sniffed)
        if score > best_score:
            best_score = score
            best_delim = delim

    if best_delim is None:
        raise ValueError("Could not detect multiple CSV columns")
    return best_delim


def _is_header_like_row(row: list[str]) -> bool:
    non_empty = [c.strip() for c in row if c.strip()]
    if len(non_empty) < 2:
        return False
    url_like = sum(1 for c in non_empty if c.lower().startswith(("http://", "https://")))
    num_like = sum(1 for c in non_empty if _parse_csv_price(c) is not None or _BARCODE_RE.match(c) is not None)
    if url_like > 0 or num_like > len(non_empty) / 2:
        return False
    return True


def _find_header_row(rows: list[list[str]]) -> int:
    non_empty_indices = [idx for idx, r in enumerate(rows[:20]) if any(c.strip() for c in r)]
    if not non_empty_indices:
        raise ValueError("CSV file has no rows")

    widths = [len(rows[idx]) for idx in non_empty_indices]
    modal_width = Counter(widths).most_common(1)[0][0]
    if modal_width < 2:
        raise ValueError("CSV file does not contain tabular columns")

    for idx in non_empty_indices[:15]:
        row = rows[idx]
        if len(row) == modal_width and _is_header_like_row(row):
            return idx

    for idx in non_empty_indices[:15]:
        if len(rows[idx]) >= 2:
            return idx

    raise ValueError("Could not locate CSV header row")


def _tokenize_header(header: str) -> tuple[list[str], str]:
    s = _CAMEL_RE_2.sub(r"\1 \2", header.strip())
    s = _CAMEL_RE_1.sub(r"\1 \2", s)
    tokens = [t for t in re.split(r"[^a-zA-Z0-9]+", s.lower()) if t]
    return tokens, "".join(tokens)


def _is_image_url_text(val: str) -> bool:
    lower = val.strip().lower()
    if not lower.startswith(("http://", "https://")):
        return False
    if any(ext in lower for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".svg")):
        return True
    return any(kw in lower for kw in ("image", "img", "thumb", "photo", "picture", "partimage"))


def _profile_columns(headers: list[str], data_rows: list[list[str]]) -> list[dict[str, Any]]:
    n_cols = len(headers)
    sample_rows = data_rows[:100]
    profiles: list[dict[str, Any]] = []

    for col_idx in range(n_cols):
        vals = [row[col_idx].strip() for row in sample_rows if col_idx < len(row) and row[col_idx].strip()]
        n = len(vals)
        if n == 0:
            profiles.append(
                {
                    "non_empty": 0,
                    "url_ratio": 0.0,
                    "image_url_ratio": 0.0,
                    "barcode_ratio": 0.0,
                    "price_ratio": 0.0,
                    "numeric_ratio": 0.0,
                    "int_qty_ratio": 0.0,
                    "sku_ratio": 0.0,
                    "avg_len": 0.0,
                    "avg_words": 0.0,
                    "distinct_ratio": 0.0,
                    "decimal_or_currency_ratio": 0.0,
                }
            )
            continue

        urls = sum(1 for v in vals if v.lower().startswith(("http://", "https://")))
        img_urls = sum(1 for v in vals if _is_image_url_text(v))
        barcodes = sum(1 for v in vals if _BARCODE_RE.match(v))
        prices = sum(1 for v in vals if _parse_csv_price(v) is not None)
        dec_or_curr = sum(
            1 for v in vals if _parse_csv_price(v) is not None and ("." in v or "," in v or _CURRENCY_RE.search(v))
        )
        qtys = sum(1 for v in vals if _parse_csv_stock_qty(v) is not None)
        skus = sum(
            1
            for v in vals
            if 2 <= len(v) <= 40
            and not v.lower().startswith(("http://", "https://"))
            and not _BARCODE_RE.match(v)
            and len(v.split()) <= 3
            and not _CURRENCY_RE.search(v)
        )
        avg_len = sum(len(v) for v in vals) / n
        avg_words = sum(len(v.split()) for v in vals) / n
        distinct_ratio = len(set(vals)) / n

        profiles.append(
            {
                "non_empty": n,
                "url_ratio": urls / n,
                "image_url_ratio": img_urls / n,
                "barcode_ratio": barcodes / n,
                "price_ratio": prices / n,
                "numeric_ratio": prices / n,
                "int_qty_ratio": qtys / n,
                "sku_ratio": skus / n,
                "avg_len": avg_len,
                "avg_words": avg_words,
                "distinct_ratio": distinct_ratio,
                "decimal_or_currency_ratio": dec_or_curr / n,
            }
        )

    return profiles


def _is_warehouse_header(tokens: list[str], compact: str) -> bool:
    if not tokens:
        return False
    if compact in _WAREHOUSE_CODES:
        return True
    token_set = set(tokens)
    has_wh_code = bool(token_set & _WAREHOUSE_CODES)
    has_pair_word = bool(token_set & _WAREHOUSE_PAIR_WORDS)
    if has_wh_code and has_pair_word:
        return True
    if any(t in {"warehouse", "branch", "depot"} for t in tokens) and len(tokens) >= 2:
        return True
    return False


def _score_header_for_field(field: str, tokens: list[str], compact: str, prof: dict[str, Any]) -> float:
    tset = set(tokens)
    n_non_empty = prof["non_empty"]

    if field == "sku":
        if n_non_empty > 0 and (prof["url_ratio"] > 0.5 or prof["barcode_ratio"] > 0.7):
            return -100.0
        exact = {
            "sku": 100,
            "itemid": 95,
            "itemno": 95,
            "itemnumber": 95,
            "itemcode": 95,
            "stockcode": 95,
            "productcode": 90,
            "partno": 90,
            "partnumber": 90,
            "partnum": 90,
            "part": 75,
            "code": 75,
            "material": 70,
            "articleno": 80,
            "article": 70,
            "modelno": 75,
            "modelnumber": 75,
            "wic": 85,
        }
        score = float(exact.get(compact, 0))
        if score == 0:
            if "sku" in tset:
                score = 80.0
            elif ("item" in tset or "stock" in tset or "product" in tset or "part" in tset) and (
                "id" in tset or "code" in tset or "no" in tset or "num" in tset or "number" in tset
            ):
                score = 72.0
        if score > 0 and (tset & {"supplier", "vendor", "mfr", "mfg", "manufacturer", "oem", "mpn"}):
            score -= 55.0
        return score

    if field == "vendorCode":
        if n_non_empty > 0 and prof["url_ratio"] > 0.5:
            return -100.0
        exact = {
            "vendorcode": 100,
            "supplieritemid": 100,
            "suppliersku": 95,
            "suppliercode": 95,
            "supplierpart": 90,
            "supplierpartno": 90,
            "mpn": 95,
            "mfrpartno": 95,
            "mfgcode": 90,
            "mfgpartno": 90,
            "manufacturerpartnumber": 95,
            "manufacturercode": 90,
            "oemcode": 85,
            "altcode": 75,
        }
        score = float(exact.get(compact, 0))
        if (
            score == 0
            and (tset & {"supplier", "vendor", "mfr", "mfg", "manufacturer", "oem"})
            and (tset & {"id", "code", "sku", "part", "no", "number"})
        ):
            score = 82.0
        return score

    if field == "description":
        if n_non_empty > 0 and (prof["url_ratio"] > 0.5 or prof["numeric_ratio"] > 0.8):
            return -100.0
        exact = {
            "description": 100,
            "productdescription": 98,
            "proddesc": 95,
            "itemdescription": 95,
            "productname": 90,
            "prodname": 90,
            "itemname": 90,
            "name": 82,
            "title": 85,
            "details": 75,
            "modelname": 75,
            "summary": 70,
        }
        score = float(exact.get(compact, 0))
        if score == 0 and (tset & {"description", "desc", "title", "name"}):
            if not (tset & {"supplier", "vendor", "brand", "category", "group", "file"}):
                score = 72.0
        if score > 0 and n_non_empty > 0:
            if prof["avg_len"] >= 18 and prof["avg_words"] >= 2.5:
                score += 12.0
            elif prof["avg_len"] < 6:
                score -= 20.0
        return score

    if field == "price":
        if n_non_empty > 0 and prof["numeric_ratio"] < 0.4:
            return -100.0
        if tset & {"qty", "quantity", "stock", "soh", "barcode", "ean", "upc", "weight", "warranty"}:
            return -100.0
        score = 0.0
        if tset & {"price", "cost", "dealer", "trade", "wholesale", "reseller", "exvat", "excl"}:
            score = 70.0
        elif compact in {"myprice", "sellingprice", "unitprice", "netprice", "zar", "costprice"}:
            score = 80.0
        if score == 0:
            return 0.0
        if tset & {"dealer", "cost", "trade", "wholesale", "reseller", "my"}:
            score += 25.0
        if tset & {"excl", "ex", "exvat", "net"}:
            score += 18.0
        if compact == "price":
            score += 15.0
        if tset & {"incl", "inc", "incvat"}:
            score -= 15.0
        if tset & {"rrp", "retail", "msrp", "srp", "recommended", "list"}:
            score -= 25.0
        return score

    if field == "stockQty":
        if n_non_empty > 0 and prof["int_qty_ratio"] < 0.4:
            return -100.0
        if _is_warehouse_header(tokens, compact):
            return 0.0
        exact = {
            "qtyavailable": 100,
            "availableqty": 100,
            "qty": 95,
            "quantity": 95,
            "stock": 92,
            "stockqty": 98,
            "onhand": 95,
            "stockonhand": 98,
            "soh": 95,
            "avail": 90,
            "available": 90,
            "availability": 85,
            "freestock": 95,
            "instock": 92,
            "prodqty": 95,
            "totalstock": 96,
            "inventory": 85,
            "units": 75,
            "qoh": 95,
        }
        score = float(exact.get(compact, 0))
        if score == 0 and (tset & {"qty", "quantity", "stock", "soh", "avail", "available", "onhand"}):
            if not (tset & {"price", "cost", "status", "eta", "date"}):
                score = 78.0
        return score

    if field == "barcode":
        exact = {
            "barcode": 100,
            "upcbarcode": 100,
            "eanbarcode": 100,
            "ean": 95,
            "ean13": 95,
            "upc": 92,
            "gtin": 92,
            "isbn": 85,
        }
        score = float(exact.get(compact, 0))
        if score == 0 and (tset & {"barcode", "ean", "upc", "gtin"}):
            score = 85.0
        return score

    if field == "imageUrl":
        if n_non_empty > 0 and prof["url_ratio"] < 0.3:
            return -100.0
        exact = {
            "primaryimage": 100,
            "featuredimage": 100,
            "mainimage": 98,
            "imageurl": 96,
            "imgurl": 95,
            "image": 92,
            "prodimg": 92,
            "photo": 88,
            "photourl": 90,
            "picture": 86,
            "smallimage": 75,
        }
        score = float(exact.get(compact, 0))
        if score == 0 and (tset & {"image", "img", "photo", "picture"}) and "thumb" not in tset:
            score = 84.0
        return score

    if field == "thumbnailUrl":
        if n_non_empty > 0 and prof["url_ratio"] < 0.3:
            return -100.0
        if compact in {"thumbnail", "thumb", "thumbnailurl", "thumburl", "smallimage"} or (
            tset & {"thumbnail", "thumb"}
        ):
            return 90.0
        return 0.0

    if field == "url":
        if n_non_empty > 0 and prof["url_ratio"] < 0.3:
            return -100.0
        if tset & {"image", "img", "thumb", "thumbnail", "photo", "picture"}:
            return -100.0
        exact = {
            "url": 95,
            "producturl": 98,
            "prodexternalurl": 95,
            "productcard": 90,
            "link": 88,
            "weblink": 88,
            "href": 85,
        }
        score = float(exact.get(compact, 0))
        if score == 0 and (tset & {"url", "link", "href"}):
            score = 78.0
        return score

    if field == "brand":
        exact = {
            "brand": 100,
            "manufacturer": 95,
            "make": 90,
            "vendor": 85,
            "vendorname": 85,
            "productline": 80,
        }
        return float(exact.get(compact, 0))

    if field == "category":
        exact = {
            "category": 100,
            "categories": 98,
            "categorytree": 96,
            "topcat": 92,
            "producttype": 90,
            "group": 82,
            "groupname": 85,
            "department": 85,
            "dept": 80,
            "subcat": 78,
            "subcategory": 78,
        }
        score = float(exact.get(compact, 0))
        if score == 0 and (tset & {"category", "categories", "department"}):
            score = 80.0
        return score

    if field == "eta":
        if compact in {"eta", "nextshipmenteta", "arrival", "arrivaldate", "restockdate"} or (
            tset & {"eta", "restock"}
        ):
            return 90.0
        return 0.0

    if field == "status":
        if compact in {"status", "itemstatus", "productstatus", "state"}:
            return 90.0
        return 0.0

    if field == "weight":
        if n_non_empty > 0 and prof["numeric_ratio"] < 0.4:
            return -100.0
        if compact in {"weight", "grossweight", "netweight"}:
            return 90.0
        return 0.0

    if field == "warranty":
        if n_non_empty > 0 and prof["int_qty_ratio"] < 0.4:
            return -100.0
        if compact in {"warranty", "warrantyterm", "warrantymonths"}:
            return 90.0
        return 0.0

    if field == "supplierCol":
        if compact in {"supplier", "suppliername", "distributor", "distributorname"}:
            return 90.0
        return 0.0

    return 0.0


def _infer_column_mapping(
    headers: list[str], data_rows: list[list[str]]
) -> tuple[dict[str, int], list[tuple[int, str]], bool, dict[str, str]]:
    """
    2-stage adaptive column inference:
    Stage 1: Normalized header token scoring validated against sample data.
    Stage 2: Content-profile fallback for any still-unmapped core fields.
    Returns (field_to_idx, warehouse_cols, productline_is_brand, detected_columns).
    """
    profiles = _profile_columns(headers, data_rows)
    tokenized = [_tokenize_header(h) for h in headers]

    field_order = [
        "sku",
        "vendorCode",
        "description",
        "price",
        "stockQty",
        "barcode",
        "imageUrl",
        "thumbnailUrl",
        "url",
        "brand",
        "category",
        "eta",
        "status",
        "weight",
        "warranty",
        "supplierCol",
    ]

    # Identify warehouse stock columns first
    warehouse_cols: list[tuple[int, str]] = []
    for idx, ((tokens, compact), prof) in enumerate(zip(tokenized, profiles)):
        if _is_warehouse_header(tokens, compact) and (prof["non_empty"] == 0 or prof["int_qty_ratio"] >= 0.4):
            label = headers[idx].strip() or f"WH{idx + 1}"
            warehouse_cols.append((idx, label))

    used_cols: set[int] = {idx for idx, _ in warehouse_cols}
    mapping: dict[str, int] = {}

    # Stage 1: Header scoring
    candidates: list[tuple[float, str, int]] = []
    for field in field_order:
        for idx, ((tokens, compact), prof) in enumerate(zip(tokenized, profiles)):
            if idx in used_cols:
                continue
            score = _score_header_for_field(field, tokens, compact, prof)
            if score > 0:
                candidates.append((score, field, idx))

    candidates.sort(key=lambda item: item[0], reverse=True)
    for score, field, idx in candidates:
        if field in mapping or idx in used_cols:
            continue
        mapping[field] = idx
        used_cols.add(idx)

    # If no dedicated imageUrl was found but thumbnailUrl was, promote thumbnailUrl
    if "imageUrl" not in mapping and "thumbnailUrl" in mapping:
        mapping["imageUrl"] = mapping.pop("thumbnailUrl")

    # Stage 2: Content-profile fallback for unmapped core fields
    unassigned = [i for i in range(len(headers)) if i not in used_cols and profiles[i]["non_empty"] > 0]

    def _pick_best(field: str, predicate: Any, score_fn: Any) -> None:
        if field in mapping:
            return
        best_idx: int | None = None
        best_val = -1.0
        for idx in unassigned:
            if idx in used_cols:
                continue
            prof = profiles[idx]
            if not predicate(prof):
                continue
            val = float(score_fn(prof))
            if val > best_val:
                best_val = val
                best_idx = idx
        if best_idx is not None:
            mapping[field] = best_idx
            used_cols.add(best_idx)

    _pick_best(
        "imageUrl",
        lambda p: p["image_url_ratio"] >= 0.5,
        lambda p: p["image_url_ratio"],
    )
    _pick_best(
        "url",
        lambda p: p["url_ratio"] >= 0.5 and p["image_url_ratio"] < 0.5,
        lambda p: p["url_ratio"],
    )
    _pick_best(
        "barcode",
        lambda p: p["barcode_ratio"] >= 0.5,
        lambda p: p["barcode_ratio"],
    )
    _pick_best(
        "description",
        lambda p: (
            p["url_ratio"] < 0.3
            and p["numeric_ratio"] < 0.3
            and p["barcode_ratio"] < 0.3
            and p["avg_len"] >= 15
            and p["avg_words"] >= 2.0
        ),
        lambda p: p["avg_len"] * p["avg_words"],
    )
    _pick_best(
        "sku",
        lambda p: p["sku_ratio"] >= 0.6 and p["avg_len"] <= 35 and p["distinct_ratio"] >= 0.5,
        lambda p: p["sku_ratio"] + p["distinct_ratio"],
    )
    _pick_best(
        "price",
        lambda p: p["price_ratio"] >= 0.6,
        lambda p: p["price_ratio"] + p["decimal_or_currency_ratio"] * 0.5,
    )
    if not warehouse_cols:
        _pick_best(
            "stockQty",
            lambda p: p["int_qty_ratio"] >= 0.6,
            lambda p: p["int_qty_ratio"],
        )

    if "sku" not in mapping and "description" not in mapping:
        raise ValueError("Could not identify SKU or Description columns in CSV")

    productline_is_brand = "brand" in mapping and tokenized[mapping["brand"]][1] == "productline"

    detected_columns: dict[str, str] = {}
    for key in (
        "sku",
        "vendorCode",
        "description",
        "price",
        "stockQty",
        "brand",
        "category",
        "barcode",
        "imageUrl",
        "url",
        "eta",
        "status",
    ):
        if key in mapping:
            detected_columns[key] = headers[mapping[key]].strip()
    if warehouse_cols:
        detected_columns["stockQty"] = " + ".join(lbl for _, lbl in warehouse_cols)

    return mapping, warehouse_cols, productline_is_brand, detected_columns


def _detect_csv_supplier_name(
    filename: str,
    supplier_override: str | None,
    data_rows: list[list[str]],
    mapping: dict[str, int],
) -> str:
    if supplier_override and supplier_override.strip():
        return supplier_override.strip()

    # Check constant supplier column if present
    sup_col = mapping.get("supplierCol")
    if sup_col is not None:
        vals = {row[sup_col].strip() for row in data_rows[:50] if sup_col < len(row) and row[sup_col].strip()}
        if len(vals) == 1:
            return next(iter(vals))

    # Clean filename stem (e.g. "MustekStock.csv" -> "Mustek")
    stem = Path(filename).stem
    s = _CAMEL_RE_2.sub(r"\1 \2", stem)
    s = _CAMEL_RE_1.sub(r"\1 \2", s)
    raw_tokens = [t for t in re.split(r"[^A-Za-z0-9]+", s) if t]
    meaningful = [t for t in raw_tokens if t.lower() not in _SUPPLIER_NOISE_WORDS and not _DATE_OR_VERSION_RE.match(t)]
    if meaningful:
        return " ".join(t.capitalize() if t.islower() else t for t in meaningful)

    # Fallback: infer from imageUrl / url hostnames (e.g. api.mustek.co.za -> Mustek)
    for url_field in ("imageUrl", "url"):
        col = mapping.get(url_field)
        if col is None:
            continue
        for row in data_rows[:25]:
            if col >= len(row):
                continue
            parsed_url = _parse_image_url(row[col]) or _parse_http_url(row[col])
            if not parsed_url:
                continue
            host = (urlparse(parsed_url).hostname or "").lower()
            parts = [p for p in host.split(".") if p]
            # Strip trailing generic TLDs
            while len(parts) > 1 and parts[-1] in _GENERIC_TLDS:
                parts.pop()
            # Strip leading generic subdomains
            while len(parts) > 1 and parts[0] in _HOST_SUBDOMAINS:
                parts.pop(0)
            if parts and parts[0]:
                return parts[0].capitalize()

    return "Supplier"


def parse_csv_feed(
    stream: BinaryIO,
    filename: str = "feed.csv",
    supplier_override: str | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, str]]:
    """
    Parse a distributor CSV stocklist into normalized supplier product dicts.
    Returns (supplier_name, items, detected_columns).
    """
    raw = stream.read()
    text = _decode_csv_bytes(raw)
    delimiter = _detect_delimiter(text)

    all_rows: list[list[str]] = []
    total_cells = 0
    try:
        for row in csv.reader(io.StringIO(text), delimiter=delimiter):
            if len(all_rows) >= MAX_FEED_CSV_ROWS:
                raise ValueError(f"CSV feed exceeds maximum allowed rows ({MAX_FEED_CSV_ROWS})")
            if len(row) > MAX_FEED_CSV_COLS:
                raise ValueError(f"CSV feed exceeds maximum allowed columns ({MAX_FEED_CSV_COLS})")
            total_cells += len(row)
            if total_cells > MAX_FEED_CSV_TOTAL_CELLS:
                raise ValueError(f"CSV feed exceeds maximum allowed cells ({MAX_FEED_CSV_TOTAL_CELLS})")
            all_rows.append(row)
    except csv.Error as exc:
        raise ValueError("Malformed CSV feed") from exc
    header_idx = _find_header_row(all_rows)
    headers = [h.strip() for h in all_rows[header_idx]]
    data_rows = [r for r in all_rows[header_idx + 1 :] if any(cell.strip() for cell in r)]
    if not data_rows:
        raise ValueError("CSV file contains no product rows")

    mapping, warehouse_cols, productline_is_brand, detected_columns = _infer_column_mapping(headers, data_rows)
    supplier_name = _detect_csv_supplier_name(filename, supplier_override, data_rows, mapping)

    def _cell(row: list[str], field: str) -> str:
        idx = mapping.get(field)
        if idx is None or idx >= len(row):
            return ""
        return row[idx].strip()

    items: list[dict[str, Any]] = []
    for row in data_rows:
        sku = _cell(row, "sku")
        desc = _cell(row, "description")
        if not sku and not desc:
            continue

        vendor_code = _cell(row, "vendorCode") or sku or None
        brand = _cell(row, "brand") or None
        # Leave category unset when ProductLine was mapped to brand so description rules infer categories cleanly.
        raw_cat = _cell(row, "category")
        category = None if (productline_is_brand and not raw_cat) else (raw_cat or None)

        raw_barcode = _cell(row, "barcode")
        barcode = raw_barcode if raw_barcode and raw_barcode != "0" else None

        price = _parse_csv_price(_cell(row, "price"))

        stock_qty: int | None = None
        stock_breakdown: str | None = None
        if warehouse_cols:
            wh_parts: list[str] = []
            wh_total = 0
            any_wh = False
            for wh_idx, wh_label in warehouse_cols:
                val_str = row[wh_idx].strip() if wh_idx < len(row) else ""
                parsed_wh = _parse_csv_stock_qty(val_str)
                if parsed_wh is not None:
                    any_wh = True
                    wh_total += parsed_wh
                    wh_parts.append(f"{wh_label}: {parsed_wh}")
            if any_wh:
                stock_qty = wh_total
                stock_breakdown = ", ".join(wh_parts)
        if stock_qty is None:
            stock_qty = _parse_csv_stock_qty(_cell(row, "stockQty"))

        status_val = _cell(row, "status")
        if status_val and _is_inactive_status(status_val):
            stock_qty = 0

        image_url = _parse_image_url(_cell(row, "imageUrl")) or _parse_image_url(_cell(row, "thumbnailUrl"))
        url = _parse_http_url(_cell(row, "url"))

        raw_eta = _cell(row, "eta")
        eta: str | None = None
        if raw_eta:
            eta = raw_eta[:10] if _ISO_DATE_RE.match(raw_eta) else raw_eta

        items.append(
            {
                "supplierName": supplier_name,
                "sku": sku or desc,
                "vendorCode": vendor_code,
                "brand": brand,
                "barcode": barcode,
                "description": desc or sku,
                "price": price,
                "stockQty": stock_qty,
                "stockBreakdown": stock_breakdown,
                "eta": eta,
                "url": url,
                "imageUrl": image_url,
                "category": category,
                "weight": _parse_float(_cell(row, "weight")),
                "boxWidth": None,
                "boxLength": None,
                "boxHeight": None,
                "warranty": _parse_int(_cell(row, "warranty")),
            }
        )

    if not items:
        raise ValueError("CSV file contains no valid product rows")

    return supplier_name, items, detected_columns
