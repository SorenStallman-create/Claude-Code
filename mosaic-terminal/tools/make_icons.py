"""Regenerate the Mosaic app icon (needs Pillow): python tools/make_icons.py
Writes mt/app/static/icon/{icon.svg,icon-1024.png,icon.icns,icon.ico}. The .icns is assembled by hand (PNG chunks), no iconutil needed."""
import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent.parent / "mt" / "app" / "static" / "icon"
BG = "#150B18"
# One abstract, asymmetric M: a single sharp purple polygon (taller leaning left stem, lower right peak). 1024 canvas.
S = 1024
PURPLE = (139, 86, 247)
SHAPES = [[(176, 832), (236, 190), (500, 530), (716, 270), (856, 832), (716, 832), (684, 560), (520, 800), (344, 540), (312, 832)]]


def tiles():
    for poly in SHAPES:
        yield poly, PURPLE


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
