"""Generate packaging/clipper.ico (coral rounded square + white play triangle). No dependencies."""
import os
import struct
import zlib


def _png(size: int) -> bytes:
    coral, white = (255, 90, 54, 255), (255, 255, 255, 255)
    r = size * 0.22
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            cx, cy = x + 0.5, y + 0.5
            # rounded-square mask
            dx = max(r - cx, 0, cx - (size - r))
            dy = max(r - cy, 0, cy - (size - r))
            inside = dx * dx + dy * dy <= r * r
            px = (0, 0, 0, 0)
            if inside:
                px = coral
                # play triangle
                tx0, tx1, ty0, ty1 = size * 0.38, size * 0.72, size * 0.28, size * 0.72
                if tx0 <= cx <= tx1:
                    half = (ty1 - ty0) / 2 * (1 - (cx - tx0) / (tx1 - tx0))
                    if abs(cy - size / 2) <= half:
                        px = white
            row += bytes(px)
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


def main() -> None:
    sizes = [16, 32, 48, 256]
    images = [_png(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for s, img in zip(sizes, images):
        entries += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(img), offset + len(blobs))
        blobs += img
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clipper.ico")
    with open(out, "wb") as f:
        f.write(header + entries + blobs)
    print("wrote", out)


if __name__ == "__main__":
    main()
