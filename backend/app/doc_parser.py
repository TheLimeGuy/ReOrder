from __future__ import annotations

import csv
import io
import logging
import math
import os
import re
import zipfile
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET
from defusedxml import DefusedXmlException
from pypdf import PdfReader
from rapidfuzz import fuzz

from app.description_matcher import (
    _normalized_sku_variants,
    load_dictionary,
    normalize_for_search,
)
from app.security import DocumentSecurityError

logger = logging.getLogger(__name__)

MAX_PDF_PAGES = 100
MAX_XLSX_ZIP_ENTRIES = 200
MAX_XLSX_ENTRY_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_XLSX_TOTAL_UNCOMPRESSED_BYTES = 20 * 1024 * 1024
MAX_XLSX_COMPRESSION_RATIO = 100
MAX_XLSX_MIN_SIZE_FOR_RATIO_CHECK = 16 * 1024
MAX_XLSX_ROWS = 10_000
MAX_XLSX_COLS = 256
MAX_XLSX_SHARED_STRINGS = 100_000
MAX_XLSX_XML_DEPTH = 64
MAX_CSV_ROWS = 20_000
MAX_CSV_COLS = 256
MAX_CSV_TOTAL_CELLS = 500_000

_XLSX_CELL_REF_RE = re.compile(r"^([A-Za-z]+)\d+$")

PRICE_VARIANCE_TOLERANCE = float(os.environ.get("PRICE_VARIANCE_TOLERANCE", "0.01"))

_FREIGHT_KEYWORDS = (
    "freight",
    "courier",
    "delivery",
    "shipping",
    "transport",
    "carriage",
)
_FREIGHT_SKU_PREFIXES = ("freight", "courier", "ship")

_FOOTER_PREFIXES = (
    "total excluding",
    "total tax",
    "total including",
    "sub-total",
    "subtotal",
    "sub total",
    "freight charge",
    "total units",
    "total r",
    "vat @",
    "vat ",
    "banking details",
    "bank details",
    "eft details",
    "special instructions",
    "all goods sold",
    "good received by",
    "prices and specifications",
    "comments:",
    "page ",
)

_NUM_TOKEN_RE = re.compile(
    r"^(?:R|ZAR)?\s*-?\d[\d\s,]*(?:[.,]\d{1,4})?$",
    re.IGNORECASE,
)


def parse_decimal(raw: Any) -> float | None:
    """Parse SA/international numeric strings like '1 813,40', '1,374.24', '182,15', 'R 350.00'."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        val = float(raw)
        return val if math.isfinite(val) else None

    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"^(?:ZAR|R)\s*", "", s, flags=re.IGNORECASE).strip()
    s = s.replace("\u00a0", " ")
    # Remove spaces used as thousands separators
    s = re.sub(r"(?<=\d)\s+(?=\d)", "", s)
    s = s.replace(" ", "")
    if not s or not re.search(r"\d", s):
        return None

    has_comma = "," in s
    has_dot = "." in s

    if has_comma and has_dot:
        if s.rfind(",") > s.rfind("."):
            # 1.813,40 -> 1813.40
            s = s.replace(".", "").replace(",", ".")
        else:
            # 1,374.24 -> 1374.24
            s = s.replace(",", "")
    elif has_comma:
        parts = s.split(",")
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            # 182,15 or 2,00 -> 182.15 or 2.00
            s = f"{parts[0]}.{parts[1]}"
        else:
            # 1,374 or 1,000,000
            s = s.replace(",", "")

    try:
        val = float(s)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _is_freight_line(sku: str, description: str, unit_price: float | None) -> bool:
    sku_l = sku.strip().lower()
    desc_l = description.strip().lower()
    if any(sku_l.startswith(p) for p in _FREIGHT_SKU_PREFIXES):
        return True
    if any(kw in desc_l for kw in _FREIGHT_KEYWORDS):
        if unit_price is None or unit_price <= 0.01 or "freight" in desc_l or "courier" in desc_l:
            return True
    return False


def _score_line_confidence(
    qty: int,
    unit_price: float | None,
    line_total: float | None,
    base: float = 0.75,
) -> float:
    score = base
    if qty > 0 and unit_price is not None and line_total is not None:
        expected = qty * unit_price
        tol = max(0.05, abs(line_total) * 0.015)
        if abs(expected - line_total) <= tol:
            score = max(score, 0.95)
        elif abs(expected - line_total) <= max(1.0, abs(line_total) * 0.05):
            score = max(score, 0.8)
        else:
            score = min(score, 0.6)
    elif qty > 0 and unit_price is not None:
        score = max(score, 0.85)
    return round(min(1.0, max(0.0, score)), 2)


def _split_layout_columns(line: str) -> list[tuple[int, str]]:
    """Split a layout-mode line into (start_col, text_segment) chunks separated by >=2 spaces."""
    segments: list[tuple[int, str]] = []
    for m in re.finditer(r"(?:(?<!\s)\s(?!\s)|\S)+", line):
        seg = m.group(0).strip()
        if seg:
            segments.append((m.start(), seg))
    return segments


def _extract_trailing_numbers(line: str, max_count: int = 4) -> tuple[str, list[float]]:
    """Extract up to max_count trailing numeric tokens from the right of a layout line."""
    # Split on 2+ spaces first so numbers separated by column gaps stay distinct,
    # while numbers like "1 813,40" (single space thousands) stay intact.
    chunks = [c.strip() for c in re.split(r"\s{2,}", line.rstrip()) if c.strip()]
    nums: list[float] = []
    idx = len(chunks) - 1
    while idx >= 0 and len(nums) < max_count:
        chunk = chunks[idx]
        # Sometimes two numbers are separated by a single space (e.g. "1 813,40 3,626.80")
        sub_tokens = chunk.split()
        if len(sub_tokens) > 1:
            # Try parsing the whole chunk first (handles "1 813,40")
            whole_val = parse_decimal(chunk)
            if whole_val is not None and re.match(r"^\d{1,3}(?:\s\d{3})+(?:[.,]\d{1,4})?$", chunk):
                nums.append(whole_val)
                idx -= 1
                continue
            # Otherwise parse sub_tokens from right
            sub_nums: list[float] = []
            consumed_all = True
            for st in reversed(sub_tokens):
                v = parse_decimal(st)
                if v is not None and len(nums) + len(sub_nums) < max_count:
                    sub_nums.append(v)
                else:
                    consumed_all = False
                    break
            if sub_nums and consumed_all:
                nums.extend(sub_nums)
                idx -= 1
                continue
            if sub_nums and not consumed_all:
                # Partial trailing numbers inside a chunk
                nums.extend(sub_nums)
                rem = " ".join(sub_tokens[: len(sub_tokens) - len(sub_nums)])
                chunks[idx] = rem
                break
        val = parse_decimal(chunk)
        if val is not None and _NUM_TOKEN_RE.match(chunk):
            nums.append(val)
            idx -= 1
        else:
            break
    nums.reverse()
    prefix = "  ".join(chunks[: idx + 1])
    return prefix, nums


def _is_footer_line(line_lower: str) -> bool:
    stripped = line_lower.strip()
    if "banking" in stripped and (stripped.endswith("banking") or "details" in stripped):
        return True
    return any(stripped.startswith(p) for p in _FOOTER_PREFIXES)


def _parse_item_number_excl_lines(lines: list[str], filename: str) -> tuple[list[dict[str, Any]], str | None]:
    results: list[dict[str, Any]] = []
    in_table = False
    backorder_notes: list[str] = []
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "item number" in low and "description" in low and "quantity" in low:
            in_table = True
            continue
        if not in_table:
            continue
        if _is_footer_line(low):
            in_table = False
            continue
        if stripped.startswith("*"):
            note_text = stripped.lstrip("* ").strip()
            if "backorder" in note_text.lower() and note_text not in backorder_notes:
                backorder_notes.append(note_text)
            continue

        segs = _split_layout_columns(raw_line)
        if len(segs) < 3:
            continue

        prefix, nums = _extract_trailing_numbers(raw_line, max_count=3)
        if not nums:
            continue

        # Columns: Item Number | Description | Quantity | Unit Price | Total Excl
        qty: int | None = None
        unit_price: float | None = None
        line_total: float | None = None
        if len(nums) >= 3:
            qty = int(round(nums[-3]))
            unit_price = round(nums[-2], 2)
            line_total = round(nums[-1], 2)
        elif len(nums) == 2:
            # Sometimes Unit Price / Total Excl is clipped or qty + unit_price
            if nums[0] == int(nums[0]) and nums[0] <= 10000:
                qty = int(nums[0])
                unit_price = round(nums[1], 2)
            else:
                unit_price = round(nums[0], 2)
                line_total = round(nums[1], 2)
                qty = 1
        elif len(nums) == 1:
            qty = int(round(nums[0]))

        if qty is None or qty < 0:
            continue

        prefix_segs = [c.strip() for c in re.split(r"\s{2,}", prefix) if c.strip()]
        if not prefix_segs:
            continue
        raw_sku = prefix_segs[0]
        description = " ".join(prefix_segs[1:]) if len(prefix_segs) > 1 else ""
        if not raw_sku or raw_sku == "*":
            continue

        results.append(
            {
                "rawSku": raw_sku,
                "description": description,
                "qty": qty,
                "unitPrice": unit_price,
                "lineTotal": line_total,
                "sourceFilename": filename,
                "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.85),
                "isFreight": _is_freight_line(raw_sku, description, unit_price),
                "backorderQty": 0,
            }
        )
    combined_bo = "; ".join(backorder_notes) if backorder_notes else None
    if combined_bo:
        for row in results:
            row["backorderNote"] = combined_bo
    return results, combined_bo


def _parse_product_code_lines(lines: list[str], filename: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    in_table = False
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "product code" in low and "description" in low and "quantity" in low:
            in_table = True
            continue
        if not in_table:
            continue
        if _is_footer_line(low) or "sub-total" in low:
            in_table = False
            continue

        prefix, nums = _extract_trailing_numbers(raw_line, max_count=3)
        if len(nums) < 2:
            continue
        if len(nums) >= 3:
            qty = int(round(nums[-3]))
            unit_price = round(nums[-2], 2)
            line_total = round(nums[-1], 2)
        else:
            qty = int(round(nums[0]))
            unit_price = round(nums[1], 2)
            line_total = None

        prefix_segs = [c.strip() for c in re.split(r"\s{2,}", prefix) if c.strip()]
        if not prefix_segs:
            continue
        raw_sku = prefix_segs[0]
        description = " ".join(prefix_segs[1:]) if len(prefix_segs) > 1 else ""
        if not raw_sku:
            continue

        results.append(
            {
                "rawSku": raw_sku,
                "description": description,
                "qty": max(0, qty),
                "unitPrice": unit_price,
                "lineTotal": line_total,
                "sourceFilename": filename,
                "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.85),
                "isFreight": _is_freight_line(raw_sku, description, unit_price),
                "backorderQty": 0,
            }
        )
    return results


def _parse_numbered_backorder_lines(lines: list[str], filename: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    in_table = False
    id_col_end = 35
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "line" in low and "description" in low and ("qreq" in low or "unitpr" in low):
            in_table = True
            desc_pos = low.find("description")
            if desc_pos > 10:
                id_col_end = desc_pos
            continue
        if not in_table:
            continue
        if _is_footer_line(low):
            in_table = False
            continue

        prefix, nums = _extract_trailing_numbers(raw_line, max_count=4)
        # Primary line starts with an integer Line number
        m_primary = re.match(r"^\s*(\d{1,4})\s{2,}(.+)$", prefix)
        if m_primary and len(nums) >= 3:
            # nums: QReq, QBck, UnitPr, Nett
            if len(nums) >= 4:
                q_req = int(round(nums[-4]))
                q_bck = int(round(nums[-3]))
                unit_price = round(nums[-2], 2)
                line_total = round(nums[-1], 2)
            else:
                q_req = int(round(nums[-3]))
                q_bck = 0
                unit_price = round(nums[-2], 2)
                line_total = round(nums[-1], 2)
            qty = max(0, q_req - q_bck)
            rest = m_primary.group(2)
            rest_segs = [c.strip() for c in re.split(r"\s{2,}", rest) if c.strip()]
            if not rest_segs:
                continue
            raw_sku = rest_segs[0]
            description = " ".join(rest_segs[1:]) if len(rest_segs) > 1 else ""
            results.append(
                {
                    "rawSku": raw_sku,
                    "description": description,
                    "qty": qty,
                    "unitPrice": unit_price,
                    "lineTotal": line_total,
                    "sourceFilename": filename,
                    "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.85),
                    "isFreight": _is_freight_line(raw_sku, description, unit_price),
                    "backorderQty": q_bck,
                }
            )
        elif results and not nums:
            # Continuation line: check if left SKU column has wrapped suffix (e.g. "DSP-WIN11-" + "PRO64")
            left_part = raw_line[:id_col_end].strip()
            right_part = raw_line[id_col_end:].strip()
            last = results[-1]
            if left_part and (last["rawSku"].endswith("-") or len(left_part) <= 20):
                joiner = "" if last["rawSku"].endswith("-") else " "
                last["rawSku"] = f"{last['rawSku']}{joiner}{left_part}".strip()
            if right_part and not re.match(r"^[A-Z0-9-]{4,}$", right_part):
                last["description"] = f"{last['description']} {right_part}".strip()
    return results


def _parse_numbered_units_lines(lines: list[str], filename: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    in_table = False
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "line" in low and "item description" in low and "units" in low:
            in_table = True
            continue
        if low in ("num", "code") or low.startswith("num "):
            continue
        if not in_table:
            continue
        if _is_footer_line(low):
            in_table = False
            continue

        prefix, nums = _extract_trailing_numbers(raw_line, max_count=3)
        m_primary = re.match(r"^\s*(\d{1,4})\s{2,}(.+)$", prefix)
        if m_primary and len(nums) >= 2:
            if len(nums) >= 3:
                qty = int(round(nums[-3]))
                unit_price = round(nums[-2], 2)
                line_total = round(nums[-1], 2)
            else:
                qty = int(round(nums[0]))
                unit_price = round(nums[1], 2)
                line_total = None
            rest_segs = [c.strip() for c in re.split(r"\s{2,}", m_primary.group(2)) if c.strip()]
            if not rest_segs:
                continue
            raw_sku = rest_segs[0]
            description = " ".join(rest_segs[1:]) if len(rest_segs) > 1 else ""
            results.append(
                {
                    "rawSku": raw_sku,
                    "description": description,
                    "qty": max(0, qty),
                    "unitPrice": unit_price,
                    "lineTotal": line_total,
                    "sourceFilename": filename,
                    "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.85),
                    "isFreight": _is_freight_line(raw_sku, description, unit_price),
                    "backorderQty": 0,
                }
            )
        elif results and not nums:
            # Description continuation line
            results[-1]["description"] = f"{results[-1]['description']} {stripped}".strip()
    return results


def _parse_generic_lines(lines: list[str], filename: str) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    header_idx: int | None = None
    for idx, raw_line in enumerate(lines):
        low = raw_line.lower()
        hits = sum(
            1
            for kw in (
                ("sku", "code", "item", "part", "product"),
                ("description", "desc", "particulars"),
                ("qty", "quantity", "units"),
                ("price", "unit", "rate", "cost"),
                ("total", "nett", "amount", "excl"),
            )
            if any(k in low for k in kw)
        )
        if hits >= 2:
            header_idx = idx
            break

    scan_lines = lines[header_idx + 1 :] if header_idx is not None else lines
    for raw_line in scan_lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if _is_footer_line(low):
            if results:
                break
            continue

        prefix, nums = _extract_trailing_numbers(raw_line, max_count=3)
        if len(nums) < 2:
            continue
        if len(nums) >= 3:
            qty = int(round(nums[-3]))
            unit_price = round(nums[-2], 2)
            line_total = round(nums[-1], 2)
        else:
            # 2 numbers: could be qty + unit_price or qty + line_total
            qty = int(round(nums[0]))
            unit_price = round(nums[1], 2)
            line_total = None

        if qty < 0 or qty > 100000:
            continue

        # Split prefix into SKU + description
        segs = [c.strip() for c in re.split(r"\s{2,}", prefix) if c.strip()]
        if len(segs) >= 2:
            # Skip leading line number if present
            if segs[0].isdigit() and len(segs) >= 3:
                raw_sku = segs[1]
                description = " ".join(segs[2:])
            else:
                raw_sku = segs[0]
                description = " ".join(segs[1:])
        else:
            toks = prefix.strip().split(None, 1)
            if not toks:
                continue
            raw_sku = toks[0]
            description = toks[1] if len(toks) > 1 else ""

        if not raw_sku or len(raw_sku) > 64:
            continue
        # Require at least one alphanumeric character in SKU
        if not re.search(r"[A-Za-z0-9]", raw_sku):
            continue

        results.append(
            {
                "rawSku": raw_sku,
                "description": description,
                "qty": qty,
                "unitPrice": unit_price,
                "lineTotal": line_total,
                "sourceFilename": filename,
                "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.7),
                "isFreight": _is_freight_line(raw_sku, description, unit_price),
                "backorderQty": 0,
            }
        )
    return results


def _parse_fincon_grv_lines(lines: list[str], filename: str) -> list[dict[str, Any]]:
    """Parse Fincon Goods Received Voucher PDFs: Item Number | Description | Unit | Quantity | Price | Total Excl | Tax | Total Incl."""
    results: list[dict[str, Any]] = []
    in_table = False
    unit_tokens = frozenset({"ea", "pk", "bx", "box", "set", "m", "unit", "units", "pcs", "pc"})
    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        low = stripped.lower()
        if "item number" in low and "description" in low and "quantity" in low and "total excl" in low:
            in_table = True
            continue
        if not in_table:
            continue
        if "contact person:" in low or "telephone number:" in low:
            in_table = False
            continue

        prefix, nums = _extract_trailing_numbers(raw_line, max_count=5)
        if len(nums) < 5:
            continue
        qty = int(round(nums[-5]))
        unit_price = round(nums[-4], 2)
        line_total = round(nums[-3], 2)
        prefix_segs = [c.strip() for c in re.split(r"\s{2,}", prefix) if c.strip()]
        if not prefix_segs:
            continue
        if len(prefix_segs) >= 2 and prefix_segs[-1].lower() in unit_tokens:
            prefix_segs = prefix_segs[:-1]
        if not prefix_segs:
            continue
        raw_sku = prefix_segs[0]
        description = " ".join(prefix_segs[1:]) if len(prefix_segs) > 1 else ""
        if not raw_sku:
            continue
        results.append(
            {
                "rawSku": raw_sku,
                "description": description,
                "qty": max(0, qty),
                "unitPrice": unit_price,
                "lineTotal": line_total,
                "sourceFilename": filename,
                "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.9),
                "isFreight": _is_freight_line(raw_sku, description, unit_price),
                "backorderQty": 0,
            }
        )
    return results


def _extract_pdf_doc_ref(full_text: str) -> str | None:
    for pat in (
        r"GRV\s+Number\s*:\s*([A-Za-z0-9_-]+)",
        r"Order\s+Number\s*:\s*([A-Za-z0-9_-]+)",
        r"Our\s+Ref\s*:\s*([A-Za-z0-9_-]+)",
        r"Order\s*:\s*([A-Za-z0-9_-]+)",
    ):
        m = re.search(pat, full_text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


def _parse_pdf_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    page_texts: list[str] = []
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        if len(reader.pages) > MAX_PDF_PAGES:
            raise DocumentSecurityError(
                f"PDF exceeds maximum allowed page count ({MAX_PDF_PAGES})",
                status_code=400,
            )
        for page in reader.pages:
            txt = ""
            try:
                txt = page.extract_text(extraction_mode="layout") or ""
            except Exception:
                txt = ""
            if not txt.strip():
                txt = page.extract_text() or ""
            if txt.strip():
                page_texts.append(txt)
    except DocumentSecurityError:
        raise
    except Exception as exc:
        logger.warning("Could not parse PDF %s: %s", filename, exc)
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": "unparseable",
            "lines": [],
            "warnings": ["Could not read PDF — enter values manually."],
        }

    full_text = "\n".join(page_texts)
    if len(re.sub(r"\s+", "", full_text)) < 15:
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": "unparseable",
            "lines": [],
            "warnings": ["No selectable text found (possibly a scanned PDF) — enter values manually."],
        }

    all_lines = full_text.splitlines()
    low_full = full_text.lower()
    doc_ref = _extract_pdf_doc_ref(full_text)
    backorder_note: str | None = None

    if "goods received voucher" in low_full and "total excl" in low_full:
        layout = "fincon_grv"
        parsed = _parse_fincon_grv_lines(all_lines, filename)
    elif "item number" in low_full and "total excl" in low_full and "quantity" in low_full:
        layout = "item_number_excl"
        parsed, backorder_note = _parse_item_number_excl_lines(all_lines, filename)
    elif "product code" in low_full and (
        ("description" in low_full and "quantity" in low_full) or "special bid" in low_full
    ):
        layout = "product_code"
        parsed = _parse_product_code_lines(all_lines, filename)
    elif ("qreq" in low_full and "qbck" in low_full) or (
        "line" in low_full and "description" in low_full and ("qreq" in low_full or "unitpr" in low_full)
    ):
        layout = "numbered_backorder"
        parsed = _parse_numbered_backorder_lines(all_lines, filename)
    elif "line" in low_full and "item description" in low_full and "units" in low_full:
        layout = "numbered_units"
        parsed = _parse_numbered_units_lines(all_lines, filename)
    else:
        layout = "generic"
        parsed = _parse_generic_lines(all_lines, filename)

    if not parsed and layout != "generic":
        # Fallback to generic if supplier-specific heuristic yielded nothing
        parsed = _parse_generic_lines(all_lines, filename)
        if parsed:
            layout = f"{layout}_fallback"

    if not parsed:
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": layout,
            "documentRef": doc_ref,
            "backorderNote": backorder_note,
            "lines": [],
            "warnings": ["Could not detect tabular line items in PDF — enter values manually."],
        }

    return {
        "filename": filename,
        "parseStatus": "parsed",
        "detectedLayout": layout,
        "documentRef": doc_ref,
        "backorderNote": backorder_note,
        "lines": parsed,
        "warnings": [],
    }


_HDR_SKU_STRONG_RE = re.compile(
    r"\b(?:sku|item\s*(?:no|num(?:ber)?|code|id)|product\s*(?:no|num(?:ber)?|code)|stock\s*(?:no|num(?:ber)?|code)|part\s*(?:no|num(?:ber)?|code))\b"
)
_HDR_SKU_WEAK_RE = re.compile(r"\b(?:parts?|code|id)\b")
_HDR_DESC_RE = re.compile(r"\b(?:description|desc|particulars|product(?:\s+name)?|item\s+name)\b")
_HDR_QTY_RE = re.compile(r"\b(?:qty|quantity|units?|qreq)\b")
_HDR_PRICE_RE = re.compile(r"\b(?:unit\s*price|unitpr|price|cost|rate)\b")
_HDR_TOTAL_RE = re.compile(r"\b(?:line\s*total|total(?:\s*(?:excl|incl))?|nett|amount)\b")


def _parse_tabular_rows(rows: list[list[Any]], filename: str, layout: str) -> dict[str, Any]:
    if not rows:
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": layout,
            "lines": [],
            "warnings": ["File contains no rows — enter values manually."],
        }

    header_idx: int | None = None
    col_map: dict[str, int] = {}
    for idx, row in enumerate(rows[:20]):
        cells = [str(c or "").strip().lower() for c in row]
        candidate: dict[str, int] = {}
        sku_strong = False
        for ci, cell in enumerate(cells):
            if not cell:
                continue
            if _HDR_SKU_STRONG_RE.search(cell):
                if "sku" not in candidate or not sku_strong:
                    candidate["sku"] = ci
                    sku_strong = True
                continue
            if "sku" not in candidate and _HDR_SKU_WEAK_RE.search(cell):
                candidate["sku"] = ci
            elif "desc" not in candidate and _HDR_DESC_RE.search(cell):
                candidate["desc"] = ci
            elif "qty" not in candidate and _HDR_QTY_RE.search(cell):
                candidate["qty"] = ci
            elif "price" not in candidate and _HDR_PRICE_RE.search(cell):
                candidate["price"] = ci
            elif "total" not in candidate and _HDR_TOTAL_RE.search(cell):
                candidate["total"] = ci
        if "sku" in candidate and "qty" in candidate:
            header_idx = idx
            col_map = candidate
            break

    if header_idx is None:
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": layout,
            "lines": [],
            "warnings": ["Could not locate SKU and Quantity header columns — enter values manually."],
        }

    req_max = max(col_map["sku"], col_map["qty"])
    parsed: list[dict[str, Any]] = []
    for row in rows[header_idx + 1 :]:
        if not row or len(row) <= req_max:
            continue
        raw_sku = str(row[col_map["sku"]] or "").strip()
        if not raw_sku or raw_sku.lower() in ("total", "sub-total", "subtotal", "vat"):
            continue
        qty_val = parse_decimal(row[col_map["qty"]])
        if qty_val is None or qty_val < 0:
            continue
        qty = int(round(qty_val))

        def _opt_cell(key: str) -> Any:
            ci = col_map.get(key)
            return row[ci] if ci is not None and ci < len(row) else None

        desc = str(_opt_cell("desc") or "").strip()
        unit_price = parse_decimal(_opt_cell("price"))
        line_total = parse_decimal(_opt_cell("total"))
        if unit_price is not None:
            unit_price = round(unit_price, 2)
        if line_total is not None:
            line_total = round(line_total, 2)

        parsed.append(
            {
                "rawSku": raw_sku,
                "description": desc,
                "qty": qty,
                "unitPrice": unit_price,
                "lineTotal": line_total,
                "sourceFilename": filename,
                "parseConfidence": _score_line_confidence(qty, unit_price, line_total, base=0.9),
                "isFreight": _is_freight_line(raw_sku, desc, unit_price),
                "backorderQty": 0,
            }
        )

    if not parsed:
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": layout,
            "lines": [],
            "warnings": ["No valid line items found after header row."],
        }

    return {
        "filename": filename,
        "parseStatus": "parsed",
        "detectedLayout": layout,
        "lines": parsed,
        "warnings": [],
    }


def _parse_csv_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    text: str | None = None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": "csv",
            "lines": [],
            "warnings": ["Unable to decode CSV text."],
        }
    rows: list[list[str]] = []
    total_cells = 0
    try:
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
            reader = csv.reader(io.StringIO(text), dialect)
        except csv.Error:
            reader = csv.reader(io.StringIO(text))
        for row in reader:
            if not any(str(c).strip() for c in row):
                continue
            if len(rows) >= MAX_CSV_ROWS:
                raise DocumentSecurityError(
                    f"CSV exceeds maximum allowed row count ({MAX_CSV_ROWS})",
                    status_code=400,
                )
            if len(row) > MAX_CSV_COLS:
                raise DocumentSecurityError(
                    f"CSV exceeds maximum allowed column count ({MAX_CSV_COLS})",
                    status_code=400,
                )
            total_cells += len(row)
            if total_cells > MAX_CSV_TOTAL_CELLS:
                raise DocumentSecurityError(
                    f"CSV exceeds maximum allowed cell count ({MAX_CSV_TOTAL_CELLS})",
                    status_code=400,
                )
            rows.append(row)
    except csv.Error as exc:
        logger.warning("CSV parse error for %s: %s", filename, exc)
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": "csv",
            "lines": [],
            "warnings": ["Could not read CSV — enter values manually."],
        }
    return _parse_tabular_rows(rows, filename, "csv")


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _validate_zip_info_bounds(infos: list[zipfile.ZipInfo]) -> None:
    if len(infos) > MAX_XLSX_ZIP_ENTRIES:
        raise DocumentSecurityError(
            f"XLSX archive exceeds maximum entry count ({MAX_XLSX_ZIP_ENTRIES})",
            status_code=400,
        )
    total_uncompressed = 0
    for info in infos:
        if info.file_size < 0 or info.compress_size < 0:
            raise DocumentSecurityError("Invalid XLSX archive entry metadata", status_code=400)
        if info.file_size > MAX_XLSX_ENTRY_UNCOMPRESSED_BYTES:
            raise DocumentSecurityError(
                "XLSX archive entry exceeds maximum allowed uncompressed size",
                status_code=413,
            )
        total_uncompressed += info.file_size
        if total_uncompressed > MAX_XLSX_TOTAL_UNCOMPRESSED_BYTES:
            raise DocumentSecurityError(
                "XLSX archive exceeds maximum allowed uncompressed size",
                status_code=413,
            )
        if info.file_size > 0 and info.compress_size == 0:
            raise DocumentSecurityError(
                "XLSX archive has invalid compression metadata",
                status_code=400,
            )
        if (
            info.file_size > MAX_XLSX_MIN_SIZE_FOR_RATIO_CHECK
            and (info.file_size / info.compress_size) > MAX_XLSX_COMPRESSION_RATIO
        ):
            raise DocumentSecurityError(
                "XLSX archive exceeds maximum allowed compression ratio",
                status_code=400,
            )


def validate_xlsx_zip(raw_bytes: bytes) -> list[str]:
    """Pre-validate XLSX ZIP archive entry counts, declared sizes, and compression ratios."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            infos = zf.infolist()
            _validate_zip_info_bounds(infos)
            return [info.filename for info in infos]
    except DocumentSecurityError:
        raise
    except (zipfile.BadZipFile, OSError) as exc:
        logger.warning("Invalid XLSX ZIP archive: %s", exc)
        raise DocumentSecurityError("Invalid XLSX archive", status_code=400) from exc


def _read_zip_member_limited(
    zf: zipfile.ZipFile,
    name: str,
    max_bytes: int,
) -> bytes:
    info = zf.getinfo(name)
    buf = bytearray()
    with zf.open(info, "r") as member_stream:
        while True:
            chunk = member_stream.read(65536)
            if not chunk:
                break
            if len(buf) + len(chunk) > max_bytes:
                raise DocumentSecurityError(
                    "XLSX archive entry exceeds maximum allowed uncompressed size",
                    status_code=413,
                )
            buf.extend(chunk)
    actual_size = len(buf)
    if actual_size > MAX_XLSX_MIN_SIZE_FOR_RATIO_CHECK and (
        info.compress_size <= 0 or (actual_size / info.compress_size) > MAX_XLSX_COMPRESSION_RATIO
    ):
        raise DocumentSecurityError(
            "XLSX archive exceeds maximum allowed compression ratio",
            status_code=400,
        )
    return bytes(buf)


def _iterparse_xlsx_xml(xml_bytes: bytes):
    depth = 0
    try:
        context = ET.iterparse(
            io.BytesIO(xml_bytes),
            events=("start", "end"),
            forbid_dtd=True,
            forbid_entities=True,
            forbid_external=True,
        )
        for event, elem in context:
            if event == "start":
                depth += 1
                if depth > MAX_XLSX_XML_DEPTH:
                    raise DocumentSecurityError(
                        "XLSX XML exceeds maximum allowed nesting depth",
                        status_code=400,
                    )
            else:
                depth = max(0, depth - 1)
            yield event, elem
    except DefusedXmlException as exc:
        raise DocumentSecurityError(
            "Unsupported XML construct in XLSX archive",
            status_code=400,
        ) from exc


def _parse_xlsx_col_index(ref: str) -> int | None:
    stripped = ref.strip()
    if not stripped:
        return None
    m = _XLSX_CELL_REF_RE.match(stripped)
    if not m:
        raise DocumentSecurityError("Invalid XLSX cell reference", status_code=400)
    col_letters = m.group(1).upper()
    if len(col_letters) > 3:
        raise DocumentSecurityError(
            f"XLSX column reference exceeds maximum allowed columns ({MAX_XLSX_COLS})",
            status_code=400,
        )
    col_idx = 0
    for ch in col_letters:
        col_idx = col_idx * 26 + (ord(ch) - ord("A") + 1)
    col_idx -= 1
    if col_idx < 0 or col_idx >= MAX_XLSX_COLS:
        raise DocumentSecurityError(
            f"XLSX column reference exceeds maximum allowed columns ({MAX_XLSX_COLS})",
            status_code=400,
        )
    return col_idx


def _read_xlsx_stdlib(raw_bytes: bytes) -> list[list[Any]]:
    """Hardened stdlib + defusedxml XLSX reader enforcing ZIP, XML, row, and column caps."""
    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(raw_bytes))
    except (zipfile.BadZipFile, OSError) as exc:
        logger.warning("Invalid XLSX ZIP archive: %s", exc)
        raise DocumentSecurityError("Invalid XLSX archive", status_code=400) from exc

    with zf_ctx as zf:
        infos = zf.infolist()
        _validate_zip_info_bounds(infos)
        names = [info.filename for info in infos]
        if not any(n.startswith("xl/") for n in names):
            raise DocumentSecurityError("Archive is not a valid XLSX workbook", status_code=400)

        remaining_budget = MAX_XLSX_TOTAL_UNCOMPRESSED_BYTES
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_bytes = _read_zip_member_limited(zf, "xl/sharedStrings.xml", remaining_budget)
            remaining_budget -= len(ss_bytes)
            for event, elem in _iterparse_xlsx_xml(ss_bytes):
                if event == "end" and _local_tag(elem.tag) == "si":
                    if len(shared_strings) >= MAX_XLSX_SHARED_STRINGS:
                        raise DocumentSecurityError(
                            "XLSX shared string table exceeds maximum allowed entries",
                            status_code=400,
                        )
                    parts = [t.text or "" for t in elem.iter() if _local_tag(t.tag) == "t"]
                    shared_strings.append("".join(parts))
                    elem.clear()

        sheet_names = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        if not sheet_names:
            return []

        sheet_bytes = _read_zip_member_limited(zf, sheet_names[0], remaining_budget)
        rows: list[list[Any]] = []
        row_count = 0
        for event, elem in _iterparse_xlsx_xml(sheet_bytes):
            if event != "end" or _local_tag(elem.tag) != "row":
                continue
            row_count += 1
            if row_count > MAX_XLSX_ROWS:
                raise DocumentSecurityError(
                    f"XLSX exceeds maximum allowed row count ({MAX_XLSX_ROWS})",
                    status_code=400,
                )
            row_vals: list[Any] = []
            for c_el in elem:
                if _local_tag(c_el.tag) != "c":
                    continue
                col_idx = _parse_xlsx_col_index(c_el.attrib.get("r", ""))
                c_type = c_el.attrib.get("t", "")
                val_text = ""
                for child in c_el:
                    ctag = _local_tag(child.tag)
                    if ctag == "v":
                        val_text = child.text or ""
                    elif ctag == "is":
                        val_text = "".join(t.text or "" for t in child.iter() if _local_tag(t.tag) == "t")
                if c_type == "s" and val_text.isdigit():
                    s_idx = int(val_text)
                    val_text = shared_strings[s_idx] if s_idx < len(shared_strings) else ""
                elif c_type == "b":
                    low_b = val_text.strip().lower()
                    if low_b in {"1", "true"}:
                        val_text = "TRUE"
                    elif low_b in {"0", "false"}:
                        val_text = "FALSE"

                if col_idx is not None:
                    while len(row_vals) <= col_idx:
                        row_vals.append("")
                    row_vals[col_idx] = val_text
                else:
                    if len(row_vals) >= MAX_XLSX_COLS:
                        raise DocumentSecurityError(
                            f"XLSX exceeds maximum allowed columns ({MAX_XLSX_COLS})",
                            status_code=400,
                        )
                    row_vals.append(val_text)
            if any(str(v).strip() for v in row_vals):
                rows.append(row_vals)
            elem.clear()
        return rows


def _parse_xlsx_bytes(raw_bytes: bytes, filename: str) -> dict[str, Any]:
    try:
        rows = _read_xlsx_stdlib(raw_bytes)
    except DocumentSecurityError:
        raise
    except Exception as exc:
        logger.warning("Could not parse XLSX %s: %s", filename, exc)
        return {
            "filename": filename,
            "parseStatus": "unparseable",
            "detectedLayout": "xlsx",
            "lines": [],
            "warnings": ["Could not read XLSX — enter values manually."],
        }
    return _parse_tabular_rows(rows, filename, "xlsx")


def parse_document_lines(
    raw_bytes: bytes,
    filename: str,
    content_type: str | None = None,
) -> dict[str, Any]:
    """Extract candidate line items from a PDF, CSV, or XLSX document."""
    ext = Path(filename or "").suffix.lower()
    ctype = (content_type or "").lower()

    if ext == ".csv" or "csv" in ctype:
        return _parse_csv_bytes(raw_bytes, filename)
    if ext in (".xlsx", ".xlsm") or "spreadsheetml" in ctype:
        return _parse_xlsx_bytes(raw_bytes, filename)
    if ext == ".pdf" or "pdf" in ctype or raw_bytes[:4] == b"%PDF":
        return _parse_pdf_bytes(raw_bytes, filename)

    return {
        "filename": filename,
        "parseStatus": "unparseable",
        "detectedLayout": "unsupported",
        "lines": [],
        "warnings": ["Unsupported file format for automatic parsing — enter values manually."],
    }


def _alnum_key(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (code or "").strip().lower())


def _trailing_numeric_suffix(code: str) -> str | None:
    m = re.search(r"[-_\s](\d{4,})$", (code or "").strip())
    if m:
        return m.group(1)
    return None


def match_lines_to_ticket_items(
    extracted_lines: list[dict[str, Any]],
    ticket_items: list[Any],
    dict_config: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Match extracted document lines against OrderTicketItem rows."""
    cfg = dict_config or load_dictionary()

    exact_map: dict[str, Any] = {}
    alnum_map: dict[str, Any] = {}
    variant_map: dict[str, Any] = {}
    suffix_candidates: dict[str, list[Any]] = {}
    item_norm_by_id: dict[int, str] = {}

    item_norm_descs: list[tuple[Any, str]] = []
    for it in ticket_items:
        candidates = [getattr(it, "sku", ""), getattr(it, "item_no", ""), getattr(it, "source_item_no", "") or ""]
        for c in candidates:
            norm = c.strip().lower()
            if norm and norm not in exact_map:
                exact_map[norm] = it
            ak = _alnum_key(c)
            if ak and ak not in alnum_map:
                alnum_map[ak] = it
            for v in _normalized_sku_variants(c, is_catalog=True):
                if v and v not in variant_map:
                    variant_map[v] = it
            suf = _trailing_numeric_suffix(c)
            if suf and it not in suffix_candidates.setdefault(suf, []):
                suffix_candidates[suf].append(it)
        desc = getattr(it, "description", "") or ""
        norm_desc = normalize_for_search(desc, cfg)
        item_norm_descs.append((it, norm_desc))
        item_norm_by_id[it.id] = norm_desc

    matched_lines: list[dict[str, Any]] = []
    unmatched_lines: list[dict[str, Any]] = []

    for line in extracted_lines:
        raw_sku = str(line.get("rawSku") or "").strip()
        low = raw_sku.lower()
        ak = _alnum_key(raw_sku)
        line_desc_norm = normalize_for_search(str(line.get("description") or ""), cfg)

        matched_item = exact_map.get(low) or alnum_map.get(ak)
        match_method = "exact"
        if matched_item is None:
            for v in _normalized_sku_variants(raw_sku, is_catalog=False):
                if v in variant_map:
                    matched_item = variant_map[v]
                    break
        if matched_item is None:
            for v in _normalized_sku_variants(raw_sku, is_catalog=True):
                if v in variant_map:
                    matched_item = variant_map[v]
                    break

        # Pass 1b: Fincon 15-char truncated SKU prefix match (e.g. "PCB_HOME_R516G-" -> "PCB_HOME_R516G-V1")
        if matched_item is None and len(low) >= 12:
            prefix_hits = [
                it
                for it in ticket_items
                if (getattr(it, "sku", "").strip().lower().startswith(low))
                or (ak and len(ak) >= 10 and _alnum_key(getattr(it, "sku", "")).startswith(ak))
            ]
            if len(prefix_hits) == 1:
                matched_item = prefix_hits[0]
                match_method = "sku_prefix"

        # Pass 1c: Unique trailing numeric model suffix + description compatibility (e.g. CR111-20256 -> UG-USB3-20256)
        if matched_item is None and not line.get("isFreight"):
            suf = _trailing_numeric_suffix(raw_sku)
            if suf and len(suffix_candidates.get(suf, [])) == 1:
                cand_item = suffix_candidates[suf][0]
                cand_desc = item_norm_by_id.get(cand_item.id, "")
                if line_desc_norm and cand_desc and float(fuzz.token_set_ratio(line_desc_norm, cand_desc)) >= 50.0:
                    matched_item = cand_item
                    match_method = "sku_suffix"

        if matched_item is not None:
            matched_lines.append(
                {
                    **line,
                    "matchedItemId": matched_item.id,
                    "matchedSku": matched_item.sku,
                    "matchMethod": match_method,
                }
            )
            continue

        # Pass 2: fuzzy description match suggestion for non-freight lines
        suggested_item_id: int | None = None
        suggested_sku: str | None = None
        match_score: float | None = None
        if not line.get("isFreight") and line_desc_norm:
            best_score = 0.0
            best_item = None
            for it, it_norm in item_norm_descs:
                if not it_norm:
                    continue
                sc = float(fuzz.token_set_ratio(line_desc_norm, it_norm))
                if sc > best_score:
                    best_score = sc
                    best_item = it
            if best_item is not None and best_score >= 65.0:
                suggested_item_id = best_item.id
                suggested_sku = best_item.sku
                match_score = round(best_score, 1)

        unmatched_lines.append(
            {
                **line,
                "matchedItemId": None,
                "matchedSku": None,
                "matchMethod": "unmatched",
                "suggestedItemId": suggested_item_id,
                "suggestedSku": suggested_sku,
                "matchScore": match_score,
            }
        )

    return matched_lines, unmatched_lines


def evaluate_item_discrepancies(
    po_qty: int,
    po_unit_price: float,
    doc_qty: int | None,
    doc_unit_price: float | None,
    is_partial: bool = False,
    tolerance: float = PRICE_VARIANCE_TOLERANCE,
) -> list[dict[str, Any]]:
    """Compute quantity and price discrepancy descriptors for a single PO item."""
    discrepancies: list[dict[str, Any]] = []
    if doc_qty is not None:
        if not is_partial and doc_qty == 0 and po_qty > 0:
            discrepancies.append(
                {
                    "discrepancyType": "missing_item",
                    "expectedQty": po_qty,
                    "actualQty": 0,
                    "expectedUnitPrice": round(po_unit_price, 2),
                    "actualUnitPrice": round(doc_unit_price, 2) if doc_unit_price is not None else None,
                    "priceDiff": None,
                    "priceDiffPct": None,
                }
            )
        elif not is_partial and 0 < doc_qty < po_qty:
            discrepancies.append(
                {
                    "discrepancyType": "qty_shortfall",
                    "expectedQty": po_qty,
                    "actualQty": doc_qty,
                    "expectedUnitPrice": round(po_unit_price, 2),
                    "actualUnitPrice": round(doc_unit_price, 2) if doc_unit_price is not None else None,
                    "priceDiff": None,
                    "priceDiffPct": None,
                }
            )
        elif doc_qty > po_qty:
            discrepancies.append(
                {
                    "discrepancyType": "qty_overage",
                    "expectedQty": po_qty,
                    "actualQty": doc_qty,
                    "expectedUnitPrice": round(po_unit_price, 2),
                    "actualUnitPrice": round(doc_unit_price, 2) if doc_unit_price is not None else None,
                    "priceDiff": None,
                    "priceDiffPct": None,
                }
            )

    if doc_unit_price is not None and (doc_qty is None or doc_qty > 0):
        if po_unit_price > 0:
            diff = round(doc_unit_price - po_unit_price, 2)
            if abs(diff) > tolerance:
                diff_pct = round((diff / po_unit_price) * 100.0, 2)
                discrepancies.append(
                    {
                        "discrepancyType": "price_increase" if diff > 0 else "price_decrease",
                        "expectedQty": po_qty,
                        "actualQty": doc_qty,
                        "expectedUnitPrice": round(po_unit_price, 2),
                        "actualUnitPrice": round(doc_unit_price, 2),
                        "priceDiff": diff,
                        "priceDiffPct": diff_pct,
                    }
                )
        elif po_unit_price == 0 and doc_unit_price > tolerance:
            diff = round(doc_unit_price, 2)
            discrepancies.append(
                {
                    "discrepancyType": "price_increase",
                    "expectedQty": po_qty,
                    "actualQty": doc_qty,
                    "expectedUnitPrice": 0.0,
                    "actualUnitPrice": diff,
                    "priceDiff": diff,
                    "priceDiffPct": None,
                }
            )

    return discrepancies
