"""Generate the extension icons with the standard library only."""
import struct
import sys
import zlib
from pathlib import Path

INK, PAPER, RED, CLEAR = (30, 29, 26, 255), (246, 242, 233, 255), (178, 58, 46, 255), (0, 0, 0, 0)
LINES = ((0.47, 0.60), (0.62, 0.60), (0.77, 0.38))  # (center y, length)


def color(x, y, n):
    u, v, r = (x + 0.5) / n, (y + 0.5) / n, 0.2
    dx, dy = max(abs(u - 0.5) - (0.5 - r), 0), max(abs(v - 0.5) - (0.5 - r), 0)
    if dx * dx + dy * dy > r * r:
        return CLEAR
    if (u - 0.72) ** 2 + (v - 0.27) ** 2 < 0.1 ** 2:
        return RED
    for cy, length in LINES:
        if abs(v - cy) < 0.045 and 0.2 <= u <= 0.2 + length:
            return PAPER
    return INK


def png(n):
    raw = b"".join(b"\x00" + b"".join(bytes(color(x, y, n)) for x in range(n)) for y in range(n))

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", n, n, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "extension/icons")
    out.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 48, 128):
        (out / ("%d.png" % size)).write_bytes(png(size))
    print("icons written to", out)
