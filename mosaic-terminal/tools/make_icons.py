"""Regenerate the Mosaic app icon (needs Pillow): python tools/make_icons.py
Writes mt/app/static/icon/{icon.svg,icon-1024.png,icon.icns,icon.ico}. The .icns is assembled by hand (PNG chunks), no iconutil needed."""
import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "mt" / "app" / "static" / "icon"
BG = "#150B18"
# Abstract M from 7 sharp triangles: two faceted peaks (4 triangles), an inverted V, a small apex chip. 1024 canvas.
S = 1024
TOP, BOT = (196, 160, 255), (92, 44, 210)
SHAPES = [
    [(176, 824), (330, 223), (330, 824)],       # left peak, lit
    [(342, 223), (496, 824), (342, 824)],       # left peak, shade
    [(528, 824), (682, 223), (682, 824)],       # right peak, lit
    [(694, 223), (848, 824), (694, 824)],       # right peak, shade
    [(420, 200), (604, 200), (512, 500)],       # inverted V
    [(512, 540), (566, 700), (458, 700)],       # centre chip
    [(336, 200), (336 + 12, 200), (336, 212)],  # placeholder, removed below
]
SHAPES = SHAPES[:-1]


LIGHT = [1.0, 0.8, 1.0, 0.8, 1.0, 0.9]  # lit facets vs shade facets


def tiles():
    for poly, k in zip(SHAPES, LIGHT):
        cy = sum(y for _, y in poly) / len(poly)
        t = min(1, max(0, (cy - 200) / 624))
        base = [TOP[i] + (BOT[i] - TOP[i]) * t for i in range(3)]
        yield poly, tuple(round(v * k + 21 * (1 - k)) for v in base)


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
