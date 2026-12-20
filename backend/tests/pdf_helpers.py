from __future__ import annotations

import io

from pypdf import PdfWriter


def make_minimal_pdf(
    *,
    page_count: int = 1,
    width: float = 72,
    height: float = 72,
    password: str | None = None,
) -> bytes:
    """Build a small valid PDF in memory for upload tests."""
    writer = PdfWriter()
    for _ in range(page_count):
        writer.add_blank_page(width=width, height=height)
    if password is not None:
        writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


MINIMAL_PDF_BYTES = make_minimal_pdf()
