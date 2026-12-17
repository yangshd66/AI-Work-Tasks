"""Generate PWA PNG icons (192/512 + maskable) with the stdlib only.

Run:  python3 -m ai_work_tasks.make_icons
"""
import struct
from pathlib import Path
import zlib

GREEN = (0x11, 0x69, 0x4F)
WHITE = (0xFF, 0xFF, 0xFF)
TRANSPARENT = (0, 0, 0, 0)


def rounded_rect(x, y, size, radius):
    cx = radius if x < radius else size - 1 - radius if x >= size - radius else None
    cy = radius if y < radius else size - 1 - radius if y >= size - radius else None
    if cx is not None and cy is not None and (x - cx) ** 2 + (y - cy) ** 2 > radius ** 2:
        return False
    return True


def on_checkmark(x, y, size):
    # Checkmark from (0.24, 0.52) to (0.43, 0.71) to (0.77, 0.32), stroke ~7.5% of size.
    width = size * 0.075

    def distance(ax, ay, bx, by):
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy or 1)))
        return ((x - ax - t * dx) ** 2 + (y - ay - t * dy) ** 2) ** 0.5

    return (distance(size * .24, size * .52, size * .43, size * .71) < width
            or distance(size * .43, size * .71, size * .77, size * .32) < width)


def render(size, maskable=False):
    # maskable icons need a 20% safe zone; we shrink the rounded tile and fill the rest with the brand green.
    inset = size * 0.1 if maskable else 0
    tile = size - inset * 2
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            if maskable:
                color = GREEN
            elif rounded_rect(x, y, size, size * 0.28):
                color = GREEN
            else:
                color = TRANSPARENT
            tx, ty = x - inset, y - inset
            if 0 <= tx < tile and 0 <= ty < tile and on_checkmark(tx, ty, tile):
                color = WHITE
            row += bytes(color) if len(color) == 4 else bytes(color) + b'\xff'
        rows.append(bytes(row))
    return b''.join(rows)


def png(size, maskable):
    raw = render(size, maskable)
    def chunk(kind, data):
        body = kind + data
        return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body) & 0xffffffff)
    header = struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(raw, 9)) + chunk(b'IEND', b''))


if __name__ == '__main__':
    target = Path(__file__).with_name('icons')
    if not target.is_dir():
        target.mkdir(parents=True, exist_ok=True)
    for name, size, maskable in (('icon-192.png', 192, False), ('icon-512.png', 512, False),
                                 ('icon-maskable-512.png', 512, True)):
        (target / name).write_bytes(png(size, maskable))
        print('wrote', target / name)
