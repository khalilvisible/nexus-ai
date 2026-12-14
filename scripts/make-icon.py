from __future__ import annotations

import struct
import zlib
from pathlib import Path

SIZE = 256
SUPERSAMPLE = 2
BACKGROUND = (11, 15, 13)
ACCENT = (94, 234, 212)


def inside_rounded(x: float, y: float, radius: float = 52) -> bool:
    if radius <= x <= SIZE - 1 - radius or radius <= y <= SIZE - 1 - radius:
        return True
    corner_x = radius if x < radius else SIZE - 1 - radius
    corner_y = radius if y < radius else SIZE - 1 - radius
    return (x - corner_x) ** 2 + (y - corner_y) ** 2 <= radius**2


def distance_to_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    vx, vy = bx - ax, by - ay
    denominator = vx * vx + vy * vy
    if not denominator:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / denominator))
    dx, dy = px - (ax + t * vx), py - (ay + t * vy)
    return (dx * dx + dy * dy) ** 0.5


def color_at(x: float, y: float) -> tuple[int, int, int, int]:
    if not inside_rounded(x, y):
        return (0, 0, 0, 0)
    in_left_bar = 74 <= x <= 104 and 66 <= y <= 190
    in_right_bar = 152 <= x <= 182 and 66 <= y <= 190
    on_diagonal = distance_to_segment(x, y, 86, 70, 170, 186) <= 17
    if in_left_bar or in_right_bar or on_diagonal:
        return (*ACCENT, 255)
    return (*BACKGROUND, 255)


def render() -> list[list[tuple[int, int, int, int]]]:
    rows: list[list[tuple[int, int, int, int]]] = []
    samples = [(0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75)]
    for y in range(SIZE):
        row = []
        for x in range(SIZE):
            red = green = blue = alpha = 0
            for offset_x, offset_y in samples:
                pixel = color_at(x + offset_x, y + offset_y)
                red += pixel[0] * pixel[3]
                green += pixel[1] * pixel[3]
                blue += pixel[2] * pixel[3]
                alpha += pixel[3]
            if alpha:
                row.append((red // alpha, green // alpha, blue // alpha, alpha // 4))
            else:
                row.append((0, 0, 0, 0))
        rows.append(row)
    return rows


def png_bytes(rows: list[list[tuple[int, int, int, int]]]) -> bytes:
    raw = b"".join(
        b"\x00" + bytes(channel for pixel in row for channel in pixel) for row in rows
    )

    def chunk(kind: bytes, payload: bytes) -> bytes:
        return (
            struct.pack(">I", len(payload))
            + kind
            + payload
            + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b"")
    )


def ico_bytes(png: bytes) -> bytes:
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def main() -> None:
    target = Path(__file__).resolve().parents[1] / "apps" / "desktop" / "build"
    target.mkdir(parents=True, exist_ok=True)
    png = png_bytes(render())
    (target / "icon.png").write_bytes(png)
    (target / "icon.ico").write_bytes(ico_bytes(png))
    print(f"wrote {target / 'icon.ico'}")


if __name__ == "__main__":
    main()
