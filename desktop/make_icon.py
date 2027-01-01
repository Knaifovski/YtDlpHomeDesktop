#!/usr/bin/env python3
"""Generate YtDlpHomeDesktop icons (PNG, ICO, macOS iconset) without Pillow.

Usage:
    python desktop/make_icon.py [--iconset build/icon.iconset]

Always writes desktop/assets/icon.png (512) and desktop/assets/icon.ico (256).
With --iconset, also writes the PNG set used by iconutil to create icon.icns.
"""

from __future__ import annotations

import argparse
import struct
import zlib
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"

ICONSET_ENTRIES = (
    ("icon_16x16.png", 16),
    ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32),
    ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128),
    ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256),
    ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512),
    ("icon_512x512@2x.png", 1024),
)


def _clamp(value: float) -> int:
    return max(0, min(255, int(round(value))))


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _render_png(size: int) -> bytes:
    rows: list[bytes] = []
    scale = 512.0 / size
    radius = 96.0
    limit = 512.0
    for py in range(size):
        y = (py + 0.5) * scale
        dy = max(radius - y, 0.0, y - (limit - radius))
        row = bytearray()
        for px in range(size):
            x = (px + 0.5) * scale
            dx = max(radius - x, 0.0, x - (limit - radius))
            if dx * dx + dy * dy > radius * radius:
                row.extend((0, 0, 0, 0))
                continue
            t = (x + y) / (2 * limit)
            r = 36 + 54 * t
            g = 124 + 58 * t
            b = 240 - 22 * t
            cx = 256.0
            in_shaft = abs(x - cx) <= 34 and 132 <= y <= 322
            in_head = 322 <= y <= 388 and abs(x - cx) <= (388 - y) * 1.15
            in_base = abs(x - cx) <= 128 and 408 <= y <= 436
            if in_shaft or in_head or in_base:
                r = g = b = 255.0
            row.extend((_clamp(r), _clamp(g), _clamp(b), 255))
        rows.append(bytes(row))
    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", zlib.compress(raw, 9))
        + _chunk(b"IEND", b"")
    )


def _write_ico(png_256: bytes, target: Path) -> None:
    header = struct.pack("<HHH", 0, 1, 1)
    # 256x256 entry uses 0 in the width/height bytes.
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png_256), 22)
    target.write_bytes(header + entry + png_256)


ICNS_CHUNKS = (
    (b"icp4", 16),
    (b"icp5", 32),
    (b"icp6", 64),
    (b"ic07", 128),
    (b"ic08", 256),
    (b"ic09", 512),
    (b"ic10", 1024),
)


def _write_icns(target: Path, png_512: bytes) -> None:
    """Write a PNG-based ICNS container without iconutil (works headless)."""

    chunks = bytearray()
    for kind, size in ICNS_CHUNKS:
        png = png_512 if size == 512 else _render_png(size)
        chunk = kind + struct.pack(">I", len(png) + 8) + png
        chunks.extend(chunk)
    payload = b"icns" + struct.pack(">I", len(chunks) + 8) + bytes(chunks)
    target.write_bytes(payload)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iconset", default=None, help="directory for macOS iconset PNGs")
    parser.add_argument("--icns", default=None, help="write a macOS .icns file")
    args = parser.parse_args()

    ASSETS.mkdir(parents=True, exist_ok=True)
    png_512 = _render_png(512)
    (ASSETS / "icon.png").write_bytes(png_512)
    _write_ico(_render_png(256), ASSETS / "icon.ico")
    print(f"Wrote {ASSETS / 'icon.png'} and {ASSETS / 'icon.ico'}")
    if args.icns:
        _write_icns(Path(args.icns), png_512)
        print(f"Wrote {args.icns}")
    if args.iconset:
        iconset = Path(args.iconset)
        iconset.mkdir(parents=True, exist_ok=True)
        cache: dict[int, bytes] = {}
        for name, size in ICONSET_ENTRIES:
            if size not in cache:
                cache[size] = png_512 if size == 512 else _render_png(size)
            (iconset / name).write_bytes(cache[size])
        print(f"Wrote iconset {iconset}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
