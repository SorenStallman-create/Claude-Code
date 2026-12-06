"""Regenerate the Mosaic app icon (needs Pillow): python tools/make_icons.py
Writes mt/app/static/icon/{icon.svg,icon-1024.png,icon.icns,icon.ico}. The .icns is assembled by hand (PNG chunks), no iconutil needed."""
import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "mt" / "app" / "static" / "icon"
BG, PURPLE = "#150B18", (131, 74, 245)
M = ["X...X", "XX.XX", "X.X.X", "X...X", "X...X"]
SHADE = [[1.0, .9, .8, .95, 1.0], [.92, 1.0, .8, 1.0, .9], [1.0, .85, 1.0, .85, 1.0], [.88, .8, .9, .8, .95], [1.0, .9, .85, .9, 1.0]]
S, PAD, GAP = 1024, 232, 20          # canvas, margin around the M, gap between tesserae
CELL = (S - 2 * PAD - 4 * GAP) / 5
RAD = 22


def tiles():
    for r, row in enumerate(M):
        for c, ch in enumerate(row):
            if ch == "X":
                x, y = PAD + c * (CELL + GAP), PAD + r * (CELL + GAP)
                k = SHADE[r][c]
                yield x, y, tuple(round(v * k + 21 * (1 - k)) for v in PURPLE)


def svg():
    rects = "".join(f'<rect x="{x:.1f}" y="{y:.1f}" width="{CELL:.1f}" height="{CELL:.1f}" rx="{RAD}" fill="rgb{col}"/>' for x, y, col in tiles())
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}"><rect width="{S}" height="{S}" rx="224" fill="{BG}"/>{rects}</svg>\n'


def png(size):
    k = 4
    im = Image.new("RGBA", (S * k, S * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S * k - 1, S * k - 1], radius=224 * k, fill=BG)
    for x, y, col in tiles():
        d.rounded_rectangle([x * k, y * k, (x + CELL) * k, (y + CELL) * k], radius=RAD * k, fill=col)
    return im.resize((size, size), Image.LANCZOS)


def icns():
    chunks = b""
    for tag, px in (("icp4", 16), ("icp5", 32), ("icp6", 64), ("ic07", 128), ("ic08", 256), ("ic09", 512), ("ic10", 1024)):
        buf = io.BytesIO()
        png(px).save(buf, "PNG")
        chunks += tag.encode() + struct.pack(">I", len(buf.getvalue()) + 8) + buf.getvalue()
    return b"icns" + struct.pack(">I", len(chunks) + 8) + chunks


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "icon.svg").write_text(svg())
    png(1024).save(OUT / "icon-1024.png")
    (OUT / "icon.icns").write_bytes(icns())
    png(256).save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("wrote", OUT)
