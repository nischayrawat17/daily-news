"""Generate the PWA icons (no image libraries needed).

    python tools/make_icons.py   ->  app/public/icons/*.png

A ring with an orbiting dot and a bright core, anti-aliased with signed
distances. Kept inside the central 80% so it survives maskable cropping.
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "public" / "icons"
BG_TOP, BG_BOTTOM = (15, 23, 42), (30, 41, 74)
RING, ELECTRON, CORE = (91, 140, 255), (245, 158, 11), (241, 245, 249)


def _png(w: int, h: int, rows: list[bytes]) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + r for r in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _mix(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def icon(size: int) -> bytes:
    px = 1.0 / size  # one pixel in unit coordinates, for anti-aliasing
    ex, ey = 0.5 + 0.30 * math.cos(math.radians(-40)), 0.5 + 0.30 * math.sin(math.radians(-40))
    rows = []
    for j in range(size):
        y = (j + 0.5) / size
        row = bytearray()
        for i in range(size):
            x = (i + 0.5) / size
            c = _mix(BG_TOP, BG_BOTTOM, y)
            d = math.hypot(x - 0.5, y - 0.5)
            for sdf, col in ((abs(d - 0.30) - 0.028, RING),                  # orbit ring
                             (math.hypot(x - ex, y - ey) - 0.062, ELECTRON),  # orbiting dot
                             (d - 0.095, CORE)):                              # core
                cover = min(1.0, max(0.0, 0.5 - sdf / px))
                if cover:
                    c = _mix(c, col, cover)
            row += bytes(c)
        rows.append(bytes(row))
    return _png(size, size, rows)


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, size in (("icon-192.png", 192), ("icon-512.png", 512), ("apple-touch-icon.png", 180)):
        (OUT / name).write_bytes(icon(size))
        print("wrote", OUT / name)
