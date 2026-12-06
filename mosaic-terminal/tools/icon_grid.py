"""macOS icon grid helpers (Pillow + numpy): 1024 canvas, 824 squircle body (100 px margin), soft drop shadow.
  python tools/icon_grid.py   -> writes concept previews to /mnt/project-files/mosaic-app/icons/ (if that folder exists) or ./icon-concepts/"""
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

S, BODY, MARGIN, K = 1024, 824, 100, 2


def squircle_mask(size=BODY, n=5.0, k=K):
    """Superellipse (|x|^n+|y|^n<=1), close to Apple's continuous-corner icon shape."""
    N = size * k
    y, x = np.mgrid[0:N, 0:N]
    u, v = (x + .5) / N * 2 - 1, (y + .5) / N * 2 - 1
    return Image.fromarray(((np.abs(u) ** n + np.abs(v) ** n) <= 1).astype(np.uint8) * 255, "L")


def compose(body_rgba):
    """body_rgba: BODY*K square RGBA content drawn full-bleed -> 1024 canvas with squircle clip + shadow."""
    m = squircle_mask()
    body = body_rgba.copy(); body.putalpha(m)
    canvas = Image.new("RGBA", (S * K, S * K), (0, 0, 0, 0))
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sh.paste((0, 0, 0, 120), (MARGIN * K, (MARGIN + 12) * K), m)
    canvas = Image.alpha_composite(canvas, sh.filter(ImageFilter.GaussianBlur(14 * K)))
    canvas.paste(body, (MARGIN * K, MARGIN * K), body)
    return canvas.resize((S, S), Image.LANCZOS)


def vgrad(c1, c2, N=BODY * K):
    a = np.linspace(0, 1, N)[:, None, None]
    arr = (np.array(c1)[None, None, :] * (1 - a) + np.array(c2)[None, None, :] * a) * np.ones((N, N, 1))
    return Image.fromarray(arr.astype(np.uint8), "RGB").convert("RGBA")


def sheen(img):
    N = img.size[0]
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    d.ellipse([-N * .25, -N * .85, N * 1.25, N * .42], fill=(255, 255, 255, 34))
    ov = ov.filter(ImageFilter.GaussianBlur(N * .02))
    return Image.alpha_composite(img, ov)


def P(pt):  # body-local 0..824 coords -> supersampled px
    return (pt[0] * K, pt[1] * K)


# (current) tile M exactly as in make_icons.py, centred in the 824 body
def concept_current():
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("mi", pathlib.Path(__file__).with_name("make_icons.py")); mi = importlib.util.module_from_spec(spec); spec.loader.exec_module(mi)
    img = Image.new("RGBA", (BODY * K, BODY * K), (21, 11, 24, 255)); d = ImageDraw.Draw(img)
    for x, y, col in mi.tiles():
        x -= MARGIN; y -= MARGIN
        d.rounded_rectangle([x * K, y * K, (x + mi.CELL) * K, (y + mi.CELL) * K], radius=mi.RAD * K, fill=col)
    return img


def concept_a():  # tile M on deep purple squircle + glass sheen
    img = vgrad((58, 28, 128), (24, 10, 62))
    d = ImageDraw.Draw(img)
    cur = concept_current()
    tiles = Image.new("RGBA", img.size, (0, 0, 0, 0)); td = ImageDraw.Draw(tiles)
    import importlib.util, pathlib
    spec = importlib.util.spec_from_file_location("mi", pathlib.Path(__file__).with_name("make_icons.py")); mi = importlib.util.module_from_spec(spec); spec.loader.exec_module(mi)
    for x, y, col in mi.tiles():
        x -= MARGIN; y -= MARGIN
        lift = tuple(min(255, int(c * 1.18 + 20)) for c in col)
        td.rounded_rectangle([x * K, y * K, (x + mi.CELL) * K, (y + mi.CELL) * K], radius=mi.RAD * K, fill=lift)
    img = Image.alpha_composite(img, tiles)
    return sheen(img)


def concept_b():  # M carved as negative space between four pastel tiles
    N = BODY * K
    img = Image.new("RGBA", (N, N), (20, 12, 30, 255)); d = ImageDraw.Draw(img)
    half = 412 * K
    zones = [((0, 0, half, 470 * K), (201, 179, 255)), ((half, 0, N, 470 * K), (255, 203, 154)),
             ((0, 470 * K, half, N), (160, 205, 255)), ((half, 470 * K, N, N), (214, 190, 255))]
    for box, col in zones:
        d.rectangle(box, fill=col)
    path = [P(p) for p in [(170, 650), (170, 180), (412, 470), (654, 180), (654, 650)]]
    d.line(path, fill=(20, 12, 30, 255), width=58 * K, joint="curve")
    for p in (path[0], path[-1]):
        d.ellipse([p[0] - 29 * K, p[1] - 29 * K, p[0] + 29 * K, p[1] + 29 * K], fill=(20, 12, 30, 255))
    d.line([(half, 0), (half, N)], fill=(20, 12, 30, 255), width=10 * K)
    d.line([(0, 470 * K), (N, 470 * K)], fill=(20, 12, 30, 255), width=10 * K)
    return img


def concept_c():  # rising purple peak M / candlestick on obsidian, orange accent dot
    N = BODY * K
    img = Image.new("RGBA", (N, N), (12, 10, 16, 255)); d = ImageDraw.Draw(img)
    path = [P(p) for p in [(180, 650), (180, 400), (345, 560), (510, 330), (510, 650)]]
    col = (139, 86, 247, 255)
    d.line(path, fill=col, width=76 * K, joint="curve")
    for p in (path[0], path[-1]):
        d.ellipse([p[0] - 38 * K, p[1] - 38 * K, p[0] + 38 * K, p[1] + 38 * K], fill=col)
    d.line([(510 * K, 330 * K), (510 * K, 200 * K)], fill=(176, 140, 255, 255), width=16 * K)             # candle wick
    d.ellipse([(510 - 36) * K, (150 - 36) * K, (510 + 36) * K, (150 + 36) * K], fill=(255, 130, 20, 255))  # orange accent dot
    return img


def save_all(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    names = {"current-on-grid": concept_current, "a-deep-purple-sheen": concept_a, "b-negative-space-tiles": concept_b, "c-rising-peak": concept_c}
    imgs = {}
    for n, f in names.items():
        im = compose(f()); imgs[n] = im; im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (4 * 280, 330), (58, 58, 66, 255))
    for i, (n, im) in enumerate(imgs.items()):
        sheet.alpha_composite(im.resize((256, 256), Image.LANCZOS), (i * 280 + 12, 10))
        for j, s in enumerate((64, 32)):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (i * 280 + 20 + j * 80, 270 - (s - 32) // 2 - 4))
    sheet.save(out / "compare-dock-sizes.png")
    return imgs


if __name__ == "__main__":
    import os
    save_all("/mnt/project-files/mosaic-app/icons" if os.path.isdir("/mnt/project-files/mosaic-app") else "icon-concepts")


# ---- round 2: heavy single-shape marks (one solid, minimal cuts) on deep purple ----
DEEP = (34, 16, 84)
VIVID, WHITE = (150, 98, 255, 255), (255, 255, 255, 255)


def _base():
    img = vgrad((46, 22, 108), (26, 12, 66)); return img, ImageDraw.Draw(img)


def _poly(d, pts, fill):
    d.polygon([P(p) for p in pts], fill=fill)


def concept_d():  # two heavy arches = an "m", one slot each
    img, d = _base(); bg = DEEP + (255,)
    for x0 in (120, 424):
        d.rounded_rectangle([x0 * K, 200 * K, (x0 + 280) * K, 660 * K], radius=140 * K, fill=VIVID)
        d.rectangle([x0 * K, 520 * K, (x0 + 280) * K, 660 * K], fill=VIVID)
        d.rounded_rectangle([(x0 + 72) * K, 340 * K, (x0 + 208) * K, 700 * K], radius=68 * K, fill=bg)
    d.rectangle([0, 660 * K, BODY * K, BODY * K], fill=bg)
    return sheen(img)


def concept_e():  # blocky M, sharp V cut
    img, d = _base()
    _poly(d, [(120, 650), (120, 180), (310, 180), (412, 430), (514, 180), (704, 180), (704, 650), (556, 650), (556, 400), (452, 620), (372, 620), (268, 400), (268, 650)], WHITE)
    return img


def concept_f():  # peaked M split by one slanted cut
    img, d = _base(); bg = DEEP + (255,)
    _poly(d, [(100, 650), (270, 170), (412, 450), (554, 170), (724, 650), (580, 650), (554, 470), (412, 650), (270, 470), (244, 650)], VIVID)
    d.line([P((60, 520)), P((764, 360))], fill=bg, width=40 * K)
    return img


def concept_g():  # chunky rounded M, bowl-like right side
    img, d = _base()
    pts = [P(p) for p in [(190, 620), (190, 330), (412, 540), (634, 330), (634, 620)]]
    d.line(pts, fill=WHITE, width=140 * K, joint="curve")
    for p in (pts[0], pts[-1]):
        d.ellipse([p[0] - 70 * K, p[1] - 70 * K, p[0] + 70 * K, p[1] + 70 * K], fill=WHITE)
    d.ellipse([(634 - 98) * K, (330 - 98) * K, (634 + 98) * K, (330 + 98) * K], fill=WHITE)
    d.ellipse([(190 - 70) * K, (330 - 70) * K, (190 + 70) * K, (330 + 70) * K], fill=WHITE)
    return img


def save_round2(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    names = {"d-twin-arches": concept_d, "e-blocky-v-cut": concept_e, "f-slanted-cut": concept_f, "g-chunky-rounded": concept_g}
    imgs = {}
    for n, f in names.items():
        im = compose(f()); imgs[n] = im; im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (4 * 280, 330), (58, 58, 66, 255))
    for i, im in enumerate(imgs.values()):
        sheet.alpha_composite(im.resize((256, 256), Image.LANCZOS), (i * 280 + 12, 10))
        for j, s in enumerate((64, 32)):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (i * 280 + 20 + j * 80, 270 - (s - 32) // 2 - 4))
    sheet.save(out / "compare-round2-dock-sizes.png")
