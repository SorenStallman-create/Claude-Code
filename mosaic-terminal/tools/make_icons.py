"""Regenerate the Mosaic app icon (needs Pillow): python tools/make_icons.py
Writes mt/app/static/icon/{icon.svg,icon-1024.png,icon.icns,icon.ico}. The .icns is assembled by hand (PNG chunks), no iconutil needed."""
import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "mt" / "app" / "static" / "icon"
BG = "#150B18"
# M built from 13 separate angular tesserae (chamfered bars, slanted blades, a diamond, two chips), 12px gaps,
# one purple gradient stepped by height so every piece reads on its own. 1024 canvas.
S = 1024
TOP, BOT = (190, 150, 255), (98, 50, 214)
C = 40  # chamfer
SHAPES = [
    [(176 + C, 200), (312, 200), (312, 388), (176, 388), (176, 200 + C)],                       # left pillar top
    [(176, 400), (312, 400), (312, 624), (176, 624)],                                           # left pillar mid
    [(176, 636), (312, 636), (312, 824), (176 + C, 824), (176, 824 - C)],                       # left pillar bottom
    [(712, 200), (848 - C, 200), (848, 200 + C), (848, 388), (712, 388)],                       # right pillar top
    [(712, 400), (848, 400), (848, 624), (712, 624)],                                           # right pillar mid
    [(712, 636), (848, 636), (848, 824 - C), (848 - C, 824), (712, 824)],                       # right pillar bottom
    [(332, 200), (450, 200), (478, 348), (366, 348)],                                           # left blade upper
    [(370, 360), (482, 360), (500, 456), (410, 456)],                                           # left blade mid
    [(692, 200), (574, 200), (546, 348), (658, 348)],                                           # right blade upper
    [(654, 360), (542, 360), (524, 456), (614, 456)],                                           # right blade mid
    [(512, 440), (572, 520), (512, 600), (452, 520)],                                           # centre diamond
    [(440, 616), (498, 616), (440, 690)],                                                       # left chip
    [(584, 616), (526, 616), (584, 690)],                                                       # right chip
]


def _col(poly):
    cy = sum(y for _, y in poly) / len(poly)
    t = min(1, max(0, (cy - 200) / 624))
    return tuple(round(TOP[i] + (BOT[i] - TOP[i]) * t) for i in range(3))


def tiles():
    for poly in SHAPES:
        yield poly, _col(poly)


def svg():
    ps = "".join(f'<polygon points="{" ".join(f"{x},{y}" for x, y in poly)}" fill="rgb{col}" stroke="rgb{col}" stroke-width="6" stroke-linejoin="round"/>' for poly, col in tiles())
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}"><rect width="{S}" height="{S}" rx="224" fill="{BG}"/>{ps}</svg>\n'


def png(size):
    k = 4
    im = Image.new("RGBA", (S * k, S * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, S * k - 1, S * k - 1], radius=224 * k, fill=BG)
    for poly, col in tiles():
        d.polygon([(x * k, y * k) for x, y in poly], fill=col)
        d.line([(x * k, y * k) for x, y in poly + [poly[0]]], fill=col, width=6 * k, joint="curve")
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
