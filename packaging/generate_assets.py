"""Pure-stdlib generator for ReOrder brand assets aligned with amoledTheme.ts.

Outputs under `packaging/assets/`:
  - reorder-icon.svg   (vector source)
  - reorder.ico        (multi-size 16/32/48/64/256px RGBA Windows icon)
  - wizard-side.bmp    (164x314 24-bit BMP for Inno Setup WizardImageFile)
  - wizard-small.bmp   (55x58 24-bit BMP for Inno Setup WizardSmallImageFile)
"""

from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"

# Palette aligned directly with frontend/src/theme/amoledTheme.ts & AppHeader.tsx
BLACK = (0x00, 0x00, 0x00)
SURFACE = (0x0A, 0x0A, 0x0A)
BORDER = (0x26, 0x26, 0x26)
TEXT_LIGHT = (0xF5, 0xF5, 0xF5)
ACCENT_BLUE = (0x25, 0x63, 0xEB)
ACCENT_CYAN = (0x06, 0xB6, 0xD4)
STATUS_GREEN = (0x05, 0x96, 0x69)

SVG_SOURCE = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256" role="img" aria-label="ReOrder">
  <defs>
    <linearGradient id="ro-accent" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#2563EB"/>
      <stop offset="100%" stop-color="#06B6D4"/>
    </linearGradient>
    <linearGradient id="ro-surface" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#111111"/>
      <stop offset="100%" stop-color="#000000"/>
    </linearGradient>
  </defs>
  <rect x="8" y="8" width="240" height="240" rx="52" fill="url(#ro-surface)" stroke="#262626" stroke-width="8"/>
  <rect x="52" y="64" width="152" height="28" rx="14" fill="#F5F5F5"/>
  <rect x="52" y="114" width="108" height="28" rx="14" fill="url(#ro-accent)"/>
  <circle cx="188" cy="128" r="16" fill="#059669"/>
  <rect x="52" y="164" width="132" height="28" rx="14" fill="url(#ro-accent)"/>
  <path d="M168 150 L204 178 L168 206" fill="none" stroke="#06B6D4" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[float, float, float]:
    t = _clamp(t)
    return (
        a[0] + (b[0] - a[0]) * t,
        a[1] + (b[1] - a[1]) * t,
        a[2] + (b[2] - a[2]) * t,
    )


def _blend_over(
    dst: tuple[float, float, float, float],
    src_rgb: tuple[float, float, float],
    src_a: float,
) -> tuple[float, float, float, float]:
    sa = _clamp(src_a)
    if sa <= 0.0:
        return dst
    da = dst[3]
    out_a = sa + da * (1.0 - sa)
    if out_a <= 0.0:
        return (0.0, 0.0, 0.0, 0.0)
    return (
        (src_rgb[0] * sa + dst[0] * da * (1.0 - sa)) / out_a,
        (src_rgb[1] * sa + dst[1] * da * (1.0 - sa)) / out_a,
        (src_rgb[2] * sa + dst[2] * da * (1.0 - sa)) / out_a,
        out_a,
    )


def _sdf_rounded_rect(px: float, py: float, cx: float, cy: float, hw: float, hh: float, r: float) -> float:
    dx = abs(px - cx) - (hw - r)
    dy = abs(py - cy) - (hh - r)
    outside = math.hypot(max(dx, 0.0), max(dy, 0.0))
    inside = min(max(dx, dy), 0.0)
    return outside + inside - r


def _sdf_segment(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    abx = bx - ax
    aby = by - ay
    denom = abx * abx + aby * aby
    if denom == 0.0:
        return math.hypot(px - ax, py - ay)
    t = _clamp(((px - ax) * abx + (py - ay) * aby) / denom)
    return math.hypot(px - (ax + t * abx), py - (ay + t * aby))


def _sample_icon(nx: float, ny: float) -> tuple[float, float, float, float]:
    """Evaluate the ReOrder icon mark in normalized 0..256 coordinates."""
    px = nx * 256.0
    py = ny * 256.0
    col = (0.0, 0.0, 0.0, 0.0)

    # Outer rounded squircle container
    d_outer = _sdf_rounded_rect(px, py, 128.0, 128.0, 120.0, 120.0, 52.0)
    if d_outer < 2.0:
        a_outer = _clamp(1.0 - d_outer * 0.5)
        bg = _mix_rgb((0x11, 0x11, 0x11), BLACK, py / 256.0)
        col = _blend_over(col, bg, a_outer)

    # Subtle #262626 border stroke
    d_stroke = abs(d_outer + 4.0) - 4.0
    if d_stroke < 2.0:
        col = _blend_over(col, BORDER, _clamp(1.0 - d_stroke * 0.5))

    # Top bar (#F5F5F5) — full catalog row
    d_top = _sdf_rounded_rect(px, py, 128.0, 78.0, 76.0, 14.0, 14.0)
    if d_top < 2.0:
        col = _blend_over(col, TEXT_LIGHT, _clamp(1.0 - d_top * 0.5))

    # Middle bar (#2563EB -> #06B6D4) — reorder cover bar
    d_mid = _sdf_rounded_rect(px, py, 106.0, 128.0, 54.0, 14.0, 14.0)
    if d_mid < 2.0:
        grad = _mix_rgb(ACCENT_BLUE, ACCENT_CYAN, (px - 52.0) / 140.0)
        col = _blend_over(col, grad, _clamp(1.0 - d_mid * 0.5))

    # Status pulse dot (#059669)
    d_dot = math.hypot(px - 188.0, py - 128.0) - 16.0
    if d_dot < 2.0:
        col = _blend_over(col, STATUS_GREEN, _clamp(1.0 - d_dot * 0.5))

    # Bottom bar (#2563EB -> #06B6D4) — replenishment action bar
    d_bot = _sdf_rounded_rect(px, py, 118.0, 178.0, 66.0, 14.0, 14.0)
    if d_bot < 2.0:
        grad = _mix_rgb(ACCENT_BLUE, ACCENT_CYAN, (px - 52.0) / 150.0)
        col = _blend_over(col, grad, _clamp(1.0 - d_bot * 0.5))

    # Crisp forward chevron (#06B6D4)
    d_chev1 = _sdf_segment(px, py, 168.0, 150.0, 204.0, 178.0) - 7.0
    d_chev2 = _sdf_segment(px, py, 204.0, 178.0, 168.0, 206.0) - 7.0
    d_chev = min(d_chev1, d_chev2)
    if d_chev < 2.0:
        col = _blend_over(col, ACCENT_CYAN, _clamp(1.0 - d_chev * 0.5))

    return col


def render_icon_rgba(size: int) -> bytes:
    """Render an anti-aliased RGBA icon buffer of size x size pixels."""
    samples = 4 if size <= 64 else 2
    out = bytearray(size * size * 4)
    inv_s = 1.0 / samples
    inv_n = 1.0 / (samples * samples)
    for y in range(size):
        for x in range(size):
            r = g = b = a = 0.0
            for sy in range(samples):
                ny = (y + (sy + 0.5) * inv_s) / size
                for sx in range(samples):
                    nx = (x + (sx + 0.5) * inv_s) / size
                    sr, sg, sb, sa = _sample_icon(nx, ny)
                    r += sr * sa
                    g += sg * sa
                    b += sb * sa
                    a += sa
            a *= inv_n
            idx = (y * size + x) * 4
            if a > 0.001:
                out[idx] = int(_clamp((r * inv_n) / a, 0.0, 255.0))
                out[idx + 1] = int(_clamp((g * inv_n) / a, 0.0, 255.0))
                out[idx + 2] = int(_clamp((b * inv_n) / a, 0.0, 255.0))
                out[idx + 3] = int(_clamp(a * 255.0, 0.0, 255.0))
    return bytes(out)


def _encode_png(width: int, height: int, rgba: bytes) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = width * 4
    for y in range(height):
        raw_rows.append(0)  # filter type None
        raw_rows.extend(rgba[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=9)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _encode_ico_dib(size: int, rgba: bytes) -> bytes:
    """Encode a 32-bit BGRA bottom-up BMP DIB + 1-bit AND mask for Windows ICO."""
    header = struct.pack(
        "<IIIHHIIIIII",
        40,  # BITMAPINFOHEADER size
        size,
        size * 2,  # color + AND mask height
        1,  # planes
        32,  # bits per pixel
        0,  # BI_RGB
        size * size * 4,
        0,
        0,
        0,
        0,
    )
    xor_pixels = bytearray(size * size * 4)
    mask_row_bytes = ((size + 31) // 32) * 4
    and_mask = bytearray(mask_row_bytes * size)

    for y in range(size):
        src_y = size - 1 - y
        for x in range(size):
            si = (src_y * size + x) * 4
            r, g, b, a = rgba[si], rgba[si + 1], rgba[si + 2], rgba[si + 3]
            di = (y * size + x) * 4
            xor_pixels[di] = b
            xor_pixels[di + 1] = g
            xor_pixels[di + 2] = r
            xor_pixels[di + 3] = a
            if a < 128:
                and_mask[y * mask_row_bytes + (x // 8)] |= 1 << (7 - (x % 8))

    return header + bytes(xor_pixels) + bytes(and_mask)


def build_ico(sizes: tuple[int, ...] = (16, 32, 48, 64, 256)) -> bytes:
    """Pack uncompressed DIBs for 16..64px and PNG for 256px into a Windows .ico container."""
    entries: list[tuple[int, bytes]] = []
    for sz in sizes:
        rgba = render_icon_rgba(sz)
        payload = _encode_png(sz, sz, rgba) if sz >= 256 else _encode_ico_dib(sz, rgba)
        entries.append((sz, payload))

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    dir_bytes = bytearray()
    blob = bytearray()
    for sz, payload in entries:
        dim = 0 if sz >= 256 else sz
        dir_bytes.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(payload), offset))
        blob.extend(payload)
        offset += len(payload)
    return header + bytes(dir_bytes) + bytes(blob)


def _encode_bmp_24(width: int, height: int, rgb_top_down: bytes) -> bytes:
    """Encode an uncompressed 24-bit BGR bottom-up Windows BMP."""
    row_pad = (4 - (width * 3) % 4) % 4
    row_size = width * 3 + row_pad
    pixel_size = row_size * height
    file_size = 54 + pixel_size

    file_header = struct.pack("<2sIHHI", b"BM", file_size, 0, 0, 54)
    dib_header = struct.pack(
        "<IIIHHIIIIII",
        40,
        width,
        height,
        1,
        24,
        0,
        pixel_size,
        2835,  # ~72 DPI
        2835,
        0,
        0,
    )
    pixels = bytearray()
    pad = b"\x00" * row_pad
    for y in range(height - 1, -1, -1):
        base = y * width * 3
        for x in range(width):
            i = base + x * 3
            pixels.append(rgb_top_down[i + 2])
            pixels.append(rgb_top_down[i + 1])
            pixels.append(rgb_top_down[i])
        pixels.extend(pad)
    return file_header + dib_header + bytes(pixels)


def render_wizard_side() -> bytes:
    """Render 164x314 24-bit BMP matching ReOrder AMOLED theme."""
    w, h = 164, 314
    out = bytearray(w * h * 3)

    icon_size = 84
    icon_x0 = (w - icon_size) // 2
    icon_y0 = 56
    icon_rgba = render_icon_rgba(icon_size)

    for y in range(h):
        for x in range(w):
            col = (*_mix_rgb(SURFACE, BLACK, y / h), 1.0)

            # Subtle technical grid in #262626
            if (x % 24 == 0 or y % 24 == 0) and x > 4 and x < w - 2:
                col = _blend_over(col, BORDER, 0.25)

            # Soft radial blue/cyan glow behind the emblem
            dist_glow = math.hypot(x - w * 0.5, y - (icon_y0 + icon_size * 0.5))
            if dist_glow < 95.0:
                glow_t = (1.0 - dist_glow / 95.0) ** 2
                glow_rgb = _mix_rgb(ACCENT_BLUE, ACCENT_CYAN, y / h)
                col = _blend_over(col, glow_rgb, glow_t * 0.26)

            # Left accent bar (#2563EB -> #06B6D4)
            if x < 4:
                stripe = _mix_rgb(ACCENT_BLUE, ACCENT_CYAN, y / h)
                col = (stripe[0], stripe[1], stripe[2], 1.0)

            # Right border divider (#262626)
            if x == w - 1:
                col = (float(BORDER[0]), float(BORDER[1]), float(BORDER[2]), 1.0)

            # Minimal UI table/card motif under emblem
            for idx, (ry, bw, accent) in enumerate(
                (
                    (178, 96, TEXT_LIGHT),
                    (198, 76, ACCENT_BLUE),
                    (218, 86, ACCENT_CYAN),
                    (244, 62, BORDER),
                    (262, 82, BORDER),
                )
            ):
                d_bar = _sdf_rounded_rect(x, y, 30.0 + bw * 0.5, float(ry), bw * 0.5, 4.0, 4.0)
                if d_bar < 1.5:
                    col = _blend_over(col, accent, _clamp(1.0 - d_bar * 0.5) * (0.9 if idx < 3 else 0.7))
            # Emerald status pulse dot beside the second card bar
            d_status = math.hypot(x - 122.0, y - 198.0) - 4.5
            if d_status < 1.5:
                col = _blend_over(col, STATUS_GREEN, _clamp(1.0 - d_status * 0.5))

            # Subtle bottom rule + emerald readiness pill
            d_pill = _sdf_rounded_rect(x, y, w * 0.5, 290.0, 26.0, 4.0, 4.0)
            if d_pill < 1.5:
                col = _blend_over(col, STATUS_GREEN, _clamp(1.0 - d_pill * 0.5) * 0.85)

            # Composite icon emblem
            ix = x - icon_x0
            iy = y - icon_y0
            if 0 <= ix < icon_size and 0 <= iy < icon_size:
                si = (iy * icon_size + ix) * 4
                sa = icon_rgba[si + 3] / 255.0
                if sa > 0.0:
                    col = _blend_over(col, (icon_rgba[si], icon_rgba[si + 1], icon_rgba[si + 2]), sa)

            oi = (y * w + x) * 3
            out[oi] = int(_clamp(col[0], 0.0, 255.0))
            out[oi + 1] = int(_clamp(col[1], 0.0, 255.0))
            out[oi + 2] = int(_clamp(col[2], 0.0, 255.0))

    return _encode_bmp_24(w, h, bytes(out))


def render_wizard_small() -> bytes:
    """Render 55x58 24-bit BMP matching ReOrder AMOLED theme."""
    w, h = 55, 58
    out = bytearray(w * h * 3)
    icon_size = 46
    ix0 = (w - icon_size) // 2
    iy0 = (h - icon_size) // 2
    icon_rgba = render_icon_rgba(icon_size)

    for y in range(h):
        for x in range(w):
            col = (float(BLACK[0]), float(BLACK[1]), float(BLACK[2]), 1.0)
            if x == 0 or y == 0 or x == w - 1 or y == h - 1:
                col = (float(BORDER[0]), float(BORDER[1]), float(BORDER[2]), 1.0)
            ix = x - ix0
            iy = y - iy0
            if 0 <= ix < icon_size and 0 <= iy < icon_size:
                si = (iy * icon_size + ix) * 4
                sa = icon_rgba[si + 3] / 255.0
                if sa > 0.0:
                    col = _blend_over(col, (icon_rgba[si], icon_rgba[si + 1], icon_rgba[si + 2]), sa)
            oi = (y * w + x) * 3
            out[oi] = int(_clamp(col[0], 0.0, 255.0))
            out[oi + 1] = int(_clamp(col[1], 0.0, 255.0))
            out[oi + 2] = int(_clamp(col[2], 0.0, 255.0))

    return _encode_bmp_24(w, h, bytes(out))


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / "reorder-icon.svg").write_text(SVG_SOURCE, encoding="utf-8")
    (ASSETS_DIR / "reorder.ico").write_bytes(build_ico())
    (ASSETS_DIR / "wizard-side.bmp").write_bytes(render_wizard_side())
    (ASSETS_DIR / "wizard-small.bmp").write_bytes(render_wizard_small())
    for name in ("reorder-icon.svg", "reorder.ico", "wizard-side.bmp", "wizard-small.bmp"):
        path = ASSETS_DIR / name
        print(f"Generated {path} ({path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
