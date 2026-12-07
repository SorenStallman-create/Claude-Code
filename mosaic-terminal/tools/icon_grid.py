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


# ---- round 3: dense mosaic with the M as negative space (blocky M, V joining the stems) ----
M_BLOCKY = [(118, 664), (118, 170), (300, 170), (412, 420), (524, 170), (706, 170), (706, 664), (554, 664), (554, 420), (450, 640), (374, 640), (270, 420), (270, 664)]
PAL = [(139, 86, 247), (112, 64, 224), (88, 48, 190), (166, 120, 255), (126, 78, 236), (206, 184, 255), (225, 205, 255), (255, 203, 154), (160, 205, 255), (236, 196, 255)]
WTS = [5, 5, 4, 5, 4, 2.4, 1.2, 0.7, 0.8, 1.0]


def mosaic(grout, gapcol, seed=7, n=24, poly=None, shade=1.0, round_r=0, pal=None, wts=None, mask_img=None):
    import random
    rnd = random.Random(seed)
    cs = BODY / n
    V = [[(i * cs + (rnd.uniform(-.2, .2) * cs if 0 < i < n else 0), j * cs + (rnd.uniform(-.2, .2) * cs if 0 < j < n else 0)) for i in range(n + 1)] for j in range(n + 1)]
    N = BODY * K
    img = Image.new("RGBA", (N, N), grout + (255,)); d = ImageDraw.Draw(img)
    used = [[False] * n for _ in range(n)]
    tiles = []
    for j in range(n):
        for i in range(n):
            if used[j][i]:
                continue
            big = i + 1 < n and j + 1 < n and not used[j][i + 1] and not used[j + 1][i] and not used[j + 1][i + 1] and rnd.random() < .1
            if big:
                for a, b in ((0, 0), (1, 0), (0, 1), (1, 1)): used[j + b][i + a] = True
                tiles.append([V[j][i], V[j][i + 2], V[j + 2][i + 2], V[j + 2][i]])
                continue
            used[j][i] = True
            q = [V[j][i], V[j][i + 1], V[j + 1][i + 1], V[j + 1][i]]
            r = rnd.random()
            if r < .45: tiles.append([q[0], q[1], q[2]]); tiles.append([q[0], q[2], q[3]])
            elif r < .7: tiles.append([q[1], q[2], q[3]]); tiles.append([q[1], q[3], q[0]])
            else: tiles.append(q)
    for t in tiles:
        c = rnd.choices(pal or PAL, wts or WTS)[0]; k = rnd.uniform(.9, 1.08) * shade
        col = tuple(max(0, min(255, int(v * k))) for v in c) + (255,)
        cx, cy = sum(p[0] for p in t) / len(t), sum(p[1] for p in t) / len(t)
        ins = []
        for x, y in t:
            dx, dy = cx - x, cy - y; L = max(1e-6, (dx * dx + dy * dy) ** .5); g = 1.7
            ins.append(((x + dx / L * g) * K, (y + dy / L * g) * K))
        d.polygon(ins, fill=col)
    m = Image.new("L", (N, N), 0); ImageDraw.Draw(m).polygon([P(p) for p in (poly or M_BLOCKY)], fill=255)
    if mask_img is not None:
        mask_img = mask_img.crop(mask_img.getbbox())
        w = 560; h = round(w * mask_img.height / mask_img.width)  # full width again; thinner strokes come from the erosion above
        m = Image.new("L", (N, N), 0); m.paste(mask_img.resize((w * K, h * K), Image.LANCZOS), (((BODY - w) // 2) * K, ((BODY - h) // 2 + 8) * K))
    if round_r:  # soft-round every corner: blur then threshold
        m = m.filter(ImageFilter.GaussianBlur(round_r * K)).point(lambda v: 255 if v > 127 else 0).filter(ImageFilter.GaussianBlur(.8 * K))
    gap = Image.new("RGBA", (N, N), gapcol + (255,))
    img.paste(gap, (0, 0), m)
    return img


def concept_h(): return mosaic((16, 8, 38), (16, 8, 38))            # dark gap
def concept_i(): return mosaic((96, 70, 170), (246, 241, 255))     # light gap, violet grout


def save_round3(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    imgs = {}
    for n, f in {"h-mosaic-dark-gap": concept_h, "i-mosaic-light-gap": concept_i}.items():
        im = compose(f()); imgs[n] = im; im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (2 * 400, 400), (58, 58, 66, 255))
    for i, im in enumerate(imgs.values()):
        sheet.alpha_composite(im.resize((300, 300), Image.LANCZOS), (i * 400 + 20, 10))
        for j, s in enumerate((128, 64, 32, 16)):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (i * 400 + 20 + [0, 140, 215, 260][j], 330 if j else 300))
    sheet.save(out / "compare-round3-dock-sizes.png")


# ---- final: light rounded M gap (straight left stem, deep V, right stem flares and tapers) in a dark purple mosaic ----
M_ROUND = [(150, 660), (150, 185), (300, 172), (415, 430), (530, 172), (728, 190), (662, 660), (548, 660), (548, 420), (445, 632), (385, 632), (290, 430), (290, 660)]


def concept_final():
    # M outline in the reference's own 1002 x 786 frame (measured from the reference, then thinned: legs 205 wide, V steeper so strokes are ~25% thinner)
    pts = [(0, 0), (330, 0), (500, 340), (670, 0), (1001, 0), (990, 786), (796, 786), (796, 230), (517, 786), (483, 786), (205, 230), (205, 786), (0, 786)]
    mk = Image.new("L", (1002, 786), 0); ImageDraw.Draw(mk).polygon(pts, fill=255)
    mk = mk.filter(ImageFilter.GaussianBlur(3)).point(lambda v: 255 if v > 127 else 0)
    return mosaic((12, 6, 30), (190, 160, 255), seed=7, n=17, mask_img=mk, shade=0.56, round_r=0, pal=PAL[:6] + [(190, 120, 255), (150, 90, 235)], wts=[5, 5, 4, 5, 4, 1.6, 1.5, 1.5])  # purples only: no peach/sky, which go brown when darkened


def save_final(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    im = compose(concept_final()); im.save(out / "final-default.png")
    sheet = Image.new("RGBA", (720, 340), (58, 58, 66, 255))
    sheet.alpha_composite(im.resize((300, 300), Image.LANCZOS), (20, 20))
    x = 350
    for s in (128, 64, 32, 16):
        sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 20)); x += s + 14 if s > 32 else s + 14
    sheet.save(out / "final-dock-sizes.png")
    return im


# ---- round 4: letterless marks (brand-identity rules: primitives on a grid, fills not strokes, one colour family, legible at 16 px;
#      CVD-safe because tiles differ by LIGHTNESS steps of one purple hue, never by hue) ----
import math


def _bg():
    img = vgrad((40, 18, 96), (20, 9, 52)); return img, ImageDraw.Draw(img)


def _rot_sq(cx, cy, half, ang):
    return [(cx + half * math.cos(ang + k * math.pi / 2 + math.pi / 4) * math.sqrt(2), cy + half * math.sin(ang + k * math.pi / 2 + math.pi / 4) * math.sqrt(2)) for k in range(4)]


def concept_j():  # faceted tessera: a hexagonal gem cut into 6 lightness-stepped facets
    img, d = _bg(); cx, cy, r = 412, 412, 270
    pts = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(-90, 270, 60)]
    tones = [(214, 190, 255), (178, 140, 255), (140, 98, 240), (104, 64, 205), (150, 108, 245), (196, 164, 255)]
    for i in range(6):
        _poly(d, [(cx, cy), pts[i], pts[(i + 1) % 6]], tones[i] + (255,))
    return sheen(img)


def concept_k():  # fan of five tiles turning about one pivot, lightness stepping up
    img, d = _bg()
    tones = [(70, 40, 150), (98, 60, 198), (130, 90, 236), (172, 134, 255), (222, 202, 255)]
    pivot = (412, 640)
    for i, t in enumerate(tones):
        ang = math.radians(-44 + 22 * i); w, h = 150, 400
        corners = [(-w / 2, -h), (w / 2, -h), (w / 2, 0), (-w / 2, 0)]
        pts = [(pivot[0] + x * math.cos(ang) - y * math.sin(ang), pivot[1] + x * math.sin(ang) + y * math.cos(ang)) for x, y in corners]
        d.polygon([P(p) for p in pts], fill=t + (255,))
    return sheen(img)


def concept_l():  # nested turning tiles: five squares, each smaller and turned 9 degrees, lightness stepping up toward the centre
    img, d = _bg()
    tones = [(70, 40, 150), (96, 58, 196), (128, 86, 232), (170, 130, 255), (222, 202, 255)]
    for i, t in enumerate(tones):
        half = 330 * (0.78 ** i) / math.sqrt(2) * 1.0
        d.polygon([P(p) for p in _rot_sq(412, 412, half, math.radians(9 * i))], fill=t + (255,))
    return img


def save_round4(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    imgs = {}
    for n, f in {"j-facet-gem": concept_j, "k-tile-fan": concept_k, "l-turning-tiles": concept_l}.items():
        im = compose(f()); imgs[n] = im; im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (3 * 330, 400), (58, 58, 66, 255))
    for i, im in enumerate(imgs.values()):
        sheet.alpha_composite(im.resize((300, 300), Image.LANCZOS), (i * 330 + 15, 10))
        x = i * 330 + 30
        for s in (64, 32, 16):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 330)); x += s + 24
    sheet.save(out / "compare-round4-dock-sizes.png")


# ---- round 5: darker gem variations (not a cube): brilliant octagon, shard, classic cut, tessera-cut gem ----
DK = [(26, 12, 66), (44, 22, 102), (66, 36, 140), (92, 54, 182), (122, 80, 220), (160, 120, 245), (198, 168, 255)]


def _dbg():
    img = vgrad((26, 12, 60), (11, 5, 30)); return img, ImageDraw.Draw(img)


def _facets(d, facets, grout=0.0):
    for poly, ti in facets:
        pts = poly
        if grout:
            cx, cy = sum(x for x, _ in pts) / len(pts), sum(y for _, y in pts) / len(pts)
            pts = [(x + (cx - x) / max(1e-6, math.hypot(cx - x, cy - y)) * grout, y + (cy - y) / max(1e-6, math.hypot(cx - x, cy - y)) * grout) for x, y in pts]
        _poly(d, pts, DK[ti] + (255,))


def concept_m1():  # brilliant-cut octagon, top view: 8 crown quads + 8 star triangles, light from upper left
    img, d = _dbg(); cx = cy = 412
    ro, ri = 290, 150
    fs = []
    for k in range(8):
        a0, a1 = math.radians(k * 45 - 22.5), math.radians(k * 45 + 22.5); am = (a0 + a1) / 2
        o0, o1 = (cx + ro * math.cos(a0), cy + ro * math.sin(a0)), (cx + ro * math.cos(a1), cy + ro * math.sin(a1))
        i0, i1 = (cx + ri * math.cos(a0), cy + ri * math.sin(a0)), (cx + ri * math.cos(a1), cy + ri * math.sin(a1))
        lit = (math.cos(am - math.radians(225)) + 1) / 2   # facing upper-left = brighter
        fs.append(([o0, o1, i1, i0], 1 + round(lit * 4)))
        tip = (cx + (ro * .62) * math.cos(am), cy + (ro * .62) * math.sin(am))
    for k in range(8):
        a0, a1 = math.radians(k * 45 - 22.5), math.radians(k * 45 + 22.5); am = (a0 + a1) / 2
        lit = (math.cos(am - math.radians(225)) + 1) / 2
        fs.append(([(cx + ri * math.cos(a0), cy + ri * math.sin(a0)), (cx + ri * math.cos(a1), cy + ri * math.sin(a1)), (cx, cy)], 2 + round(lit * 4)))
    _facets(d, fs, grout=0.8)
    return img


def concept_m2():  # asymmetric crystal shard: five facets around an off-centre point
    img, d = _dbg()
    P_ = [(440, 96), (668, 318), (590, 706), (292, 728), (150, 396)]; C = (418, 430)
    tones = [5, 3, 1, 2, 4]
    _facets(d, [([C, P_[i], P_[(i + 1) % 5]], tones[i]) for i in range(5)], grout=0.6)
    return img


def concept_m3():  # classic brilliant side cut: crown + pavilion, 6 facets, wider than tall
    img, d = _dbg()
    G1, G2, G3, G4, T1, T2, E = (130, 420), (310, 420), (514, 420), (694, 420), (290, 290), (534, 290), (412, 710)
    _facets(d, [([G1, T1, G2], 4), ([T1, T2, G3, G2], 6), ([T2, G4, G3], 3), ([G1, G2, E], 2), ([G2, G3, E], 4), ([G3, G4, E], 1)])
    return img


def concept_m4():  # the same cut, set as grouted mosaic tiles (ties the gem to the Mosaic name)
    img, d = _dbg()
    G1, G2, G3, G4, T1, T2, E = (130, 420), (310, 420), (514, 420), (694, 420), (290, 290), (534, 290), (412, 710)
    _facets(d, [([G1, T1, G2], 4), ([T1, T2, G3, G2], 6), ([T2, G4, G3], 3), ([G1, G2, E], 2), ([G2, G3, E], 4), ([G3, G4, E], 1)], grout=7)
    return img


def save_round5(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    imgs = {}
    for n, f in {"m1-brilliant-octagon": concept_m1, "m2-crystal-shard": concept_m2, "m3-classic-cut": concept_m3, "m4-tessera-cut": concept_m4}.items():
        im = compose(f()); imgs[n] = im; im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (4 * 300, 380), (58, 58, 66, 255))
    for i, im in enumerate(imgs.values()):
        sheet.alpha_composite(im.resize((270, 270), Image.LANCZOS), (i * 300 + 15, 8))
        x = i * 300 + 30
        for s in (64, 32, 16):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 300)); x += s + 24
    sheet.save(out / "compare-round5-dock-sizes.png")


# ---- round 6: shard rework, clearly not a single purple crystal (cluster / tile-built fragment / rising market shards) ----
def concept_n1():  # cluster: three shards of different size, pointing different ways, overlapping in depth
    img, d = _dbg()
    _facets(d, [([(150, 640), (250, 300), (330, 640)], 2), ([(250, 300), (330, 640), (290, 470)], 3)])                     # left shard
    _facets(d, [([(300, 690), (470, 140), (640, 690)], 3), ([(470, 140), (640, 690), (520, 420)], 5), ([(470, 140), (300, 690), (400, 420)], 2)])  # tall centre shard
    _facets(d, [([(560, 700), (680, 400), (790, 560), (720, 700)], 4), ([(680, 400), (790, 560), (700, 520)], 6)])          # right shard, leaning
    return img


def concept_n2():  # a leaning fragment built from grouted mosaic tiles, with a bright glint running diagonally
    img, d = _dbg()
    cols, rows = 5, 6; x0, y0, cw, ch = 170, 130, 96, 92; sl = 34
    fs = []
    for r in range(rows):
        for c in range(cols):
            xa = x0 + c * cw + (rows - r) * sl * .5; xb = xa + cw; y = y0 + r * ch
            xa2 = xa - sl * .5; xb2 = xb - sl * .5
            glint = abs((c * 1.0 + r * 0.8) - 4.6)
            ti = 6 if glint < .45 else 5 if glint < 1.2 else 4 if glint < 2.2 else 2 if (c + r) % 2 else 3
            fs.append(([(xa, y), (xb, y), (xb2, y + ch), (xa2, y + ch)], ti))
    _facets(d, fs, grout=3.2)
    return img


def concept_n3():  # rising shards: four slanted-top columns, chart bars as crystals
    img, d = _dbg()
    base = 690; xs = [150, 290, 430, 570]; tops = [520, 430, 300, 150]; w = 120
    for i, (x, t) in enumerate(zip(xs, tops)):
        _facets(d, [([(x, base), (x, t + 70), (x + w, t), (x + w, base)], 2 + i), ([(x, t + 70), (x + w, t), (x + w * .45, t - 22)], 6 if i == 3 else 5)])
    return img


def save_round6(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    names = [("ref-obsidian-like", concept_m2), ("n1-shard-cluster", concept_n1), ("n2-tile-fragment", concept_n2), ("n3-rising-shards", concept_n3)]
    imgs = {}
    for n, f in names:
        im = compose(f()); imgs[n] = im
        if n != "ref-obsidian-like": im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (4 * 300, 400), (58, 58, 66, 255)); dr = ImageDraw.Draw(sheet)
    for i, (n, im) in enumerate(imgs.items()):
        sheet.alpha_composite(im.resize((270, 270), Image.LANCZOS), (i * 300 + 15, 8))
        x = i * 300 + 30
        for s in (64, 32, 16):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 300)); x += s + 24
        dr.text((i * 300 + 20, 376), "my sketch of the Obsidian look (not their logo)" if i == 0 else n, fill=(230, 230, 240, 255))
    sheet.save(out / "compare-round6-vs-obsidian.png")


# ---- round 7: terminal-style icon in the CRT theme (amber phosphor on black, scanlines, purple "model" cursor) ----
AMBER, AMBER_DIM, PURPLE_L = (255, 194, 74, 255), (150, 112, 40, 255), (201, 168, 255, 255)


def _crt_base():
    img = vgrad((20, 14, 2), (8, 5, 0)); d = ImageDraw.Draw(img); N = BODY * K
    bar = 96 * K                                            # title bar
    d.rectangle([0, 0, N, bar], fill=(34, 24, 4, 255)); d.line([(0, bar), (N, bar)], fill=(70, 50, 8, 255), width=2 * K)
    for i in range(3):
        cx = (128 + i * 44) * K; cy = bar // 2
        d.ellipse([cx - 11 * K, cy - 11 * K, cx + 11 * K, cy + 11 * K], fill=AMBER_DIM)
    return img, d


def _glow_and_scan(img, layer):
    glow = layer.filter(ImageFilter.GaussianBlur(14 * K)); glow = Image.eval(glow, lambda v: v)  # soft phosphor bloom
    base = Image.alpha_composite(img, Image.merge("RGBA", (*glow.split()[:3], glow.split()[3].point(lambda v: int(v * .55)))))
    base = Image.alpha_composite(base, layer)
    sc = Image.new("RGBA", img.size, (0, 0, 0, 0)); sd = ImageDraw.Draw(sc)
    for y in range(0, img.size[1], 7 * K):
        sd.rectangle([0, y, img.size[0], y + 2 * K], fill=(0, 0, 0, 46))
    return Image.alpha_composite(base, sc)


def concept_t1():  # prompt chevron + block cursor
    img, d = _crt_base(); N = BODY * K
    L = Image.new("RGBA", img.size, (0, 0, 0, 0)); ld = ImageDraw.Draw(L)
    pts = [P((190, 300)), P((350, 430)), P((190, 560))]
    ld.line(pts, fill=AMBER, width=62 * K, joint="curve")
    for p in (pts[0], pts[-1]): ld.ellipse([p[0] - 31 * K, p[1] - 31 * K, p[0] + 31 * K, p[1] + 31 * K], fill=AMBER)
    ld.rectangle([P((410, 502))[0], P((410, 502))[1], P((640, 560))[0], P((640, 560))[1]], fill=PURPLE_L)
    return _glow_and_scan(img, L)


def concept_t2():  # prompt line + rising-bars sparkline as the "output" (ties to the app)
    img, d = _crt_base()
    L = Image.new("RGBA", img.size, (0, 0, 0, 0)); ld = ImageDraw.Draw(L)
    pts = [P((150, 250)), P((270, 330)), P((150, 410))]
    ld.line(pts, fill=AMBER, width=46 * K, joint="curve")
    for p in (pts[0], pts[-1]): ld.ellipse([p[0] - 23 * K, p[1] - 23 * K, p[0] + 23 * K, p[1] + 23 * K], fill=AMBER)
    ld.rectangle([P((330, 392))[0], P((330, 392))[1], P((470, 430))[0], P((430, 430))[1] if False else P((470, 430))[1]], fill=PURPLE_L)
    for i, h in enumerate((90, 150, 215, 290)):
        x = 180 + i * 130
        ld.rectangle([P((x, 700 - h))[0], P((x, 700 - h))[1], P((x + 82, 700))[0], P((x + 82, 700))[1]], fill=AMBER if i < 3 else PURPLE_L)
    return _glow_and_scan(img, L)


def save_round7(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    imgs = {}
    for n, f in {"t1-terminal-prompt": concept_t1, "t2-terminal-bars": concept_t2}.items():
        im = compose(f()); imgs[n] = im; im.save(out / f"{n}.png")
    sheet = Image.new("RGBA", (2 * 360, 400), (58, 58, 66, 255))
    for i, im in enumerate(imgs.values()):
        sheet.alpha_composite(im.resize((300, 300), Image.LANCZOS), (i * 360 + 20, 8))
        x = i * 360 + 40
        for s in (64, 32, 16):
            sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 320)); x += s + 30
    sheet.save(out / "compare-round7-terminal.png")


# ---- round 8: simple bezel-and-screen terminal, own proportions, Retro CRT colours (amber-tinted metal bezel, black screen, amber prompt) ----
def concept_t3():
    N = BODY * K
    img = vgrad((255, 232, 170), (128, 92, 30))                                   # warm metallic bezel, light to dark
    d = ImageDraw.Draw(img)
    m = 64 * K; r = 120 * K
    d.rounded_rectangle([m - 5 * K, m - 5 * K, N - m + 5 * K, N - m + 5 * K], radius=r + 5 * K, fill=(70, 50, 12, 255))   # dark seam
    screen = vgrad((14, 9, 0), (6, 4, 0))
    sm = Image.new("L", (N, N), 0); ImageDraw.Draw(sm).rounded_rectangle([m, m, N - m, N - m], radius=r, fill=255)
    img.paste(screen, (0, 0), sm)
    L = Image.new("RGBA", img.size, (0, 0, 0, 0)); ld = ImageDraw.Draw(L)
    pts = [P((172, 196)), P((250, 258)), P((172, 320))]
    ld.line(pts, fill=AMBER, width=34 * K, joint="curve")
    for p in (pts[0], pts[-1]): ld.ellipse([p[0] - 17 * K, p[1] - 17 * K, p[0] + 17 * K, p[1] + 17 * K], fill=AMBER)
    ld.rectangle([P((290, 300))[0], P((290, 300))[1], P((398, 322))[0], P((398, 322))[1]], fill=AMBER)
    glow = L.filter(ImageFilter.GaussianBlur(10 * K))
    img = Image.alpha_composite(img, Image.merge("RGBA", (*glow.split()[:3], glow.split()[3].point(lambda v: int(v * .6)))))
    img = Image.alpha_composite(img, L)
    sc = Image.new("RGBA", img.size, (0, 0, 0, 0)); sd = ImageDraw.Draw(sc)
    for y in range(m, N - m, 7 * K): sd.rectangle([m, y, N - m, y + 2 * K], fill=(0, 0, 0, 50))
    sc.putalpha(Image.composite(sc.split()[3], Image.new("L", (N, N), 0), sm))
    return Image.alpha_composite(img, sc)


def save_round8(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    im = compose(concept_t3()); im.save(out / "t3-terminal-bezel.png")
    sheet = Image.new("RGBA", (760, 320), (58, 58, 66, 255)); sheet.alpha_composite(im.resize((280, 280), Image.LANCZOS), (20, 20)); x = 330
    for s in (128, 64, 32, 16):
        sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 20)); x += s + 20
    sheet.save(out / "t3-dock-sizes.png")
    return im


# ---- round 9: old CRT look (matches the app's Retro CRT theme): dim phosphor-brown bezel, dashed amber panel frame, chunky amber prompt with bloom,
#      purple badge, heavy scanlines + vignette ----
def concept_t4():
    N = BODY * K
    img = vgrad((40, 28, 6), (14, 10, 1)); d = ImageDraw.Draw(img)                 # CRT plastic, not polished metal
    m = 58 * K; r = 110 * K
    sm = Image.new("L", (N, N), 0); ImageDraw.Draw(sm).rounded_rectangle([m, m, N - m, N - m], radius=r, fill=255)
    scr = vgrad((13, 9, 0), (5, 3, 0)); img.paste(scr, (0, 0), sm)
    d = ImageDraw.Draw(img)
    # dashed panel frame inside the screen
    fm = m + 34 * K; fr = 70 * K; dash, gap = 26 * K, 16 * K
    import math as _m
    def rr_points(x0, y0, x1, y1, rad, step=4 * K):
        pts = []
        for (cx, cy, a0) in ((x1 - rad, y0 + rad, -90), (x1 - rad, y1 - rad, 0), (x0 + rad, y1 - rad, 90), (x0 + rad, y0 + rad, 180)):
            for a in range(a0, a0 + 91, 6): pts.append((cx + rad * _m.cos(_m.radians(a)), cy + rad * _m.sin(_m.radians(a))))
        pts.append(pts[0]); return pts
    raw = rr_points(fm, fm, N - fm, N - fm, fr); pts = []
    for (xa, ya), (xb, yb) in zip(raw, raw[1:]):
        n_ = max(1, int(_m.hypot(xb - xa, yb - ya) // (3 * K)))
        pts += [(xa + (xb - xa) * i / n_, ya + (yb - ya) * i / n_) for i in range(n_)]
    pts.append(raw[-1])
    acc = 0.0; on = True
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        seg = _m.hypot(xb - xa, yb - ya)
        if on: d.line([(xa, ya), (xb, yb)], fill=(150, 110, 34, 255), width=3 * K)
        acc += seg
        if acc >= (dash if on else gap): on = not on; acc = 0.0
    L = Image.new("RGBA", img.size, (0, 0, 0, 0)); ld = ImageDraw.Draw(L)
    # chunky squared chevron + block cursor (monospace feel)
    def poly(pts_): ld.polygon([P(p) for p in pts_], fill=AMBER)
    poly([(176, 214), (214, 176), (322, 266), (322, 296), (214, 386), (176, 348), (252, 281)])                 # '>' with square joins
    poly([(352, 332), (470, 332), (470, 372), (352, 372)])                                                      # '_'
    ld.rectangle([P((176, 450))[0], P((176, 450))[1], P((392, 506))[0], P((392, 506))[1]], fill=(125, 82, 235, 255))  # purple badge
    for y, w in ((552, 360), (602, 250)):                                                                       # dim amber text lines
        ld.rectangle([P((176, y))[0], P((176, y))[1], P((176 + w, y + 22))[0], P((176 + w, y + 22))[1]], fill=(190, 140, 44, 255))
    glow = L.filter(ImageFilter.GaussianBlur(11 * K))
    img = Image.alpha_composite(img, Image.merge("RGBA", (*glow.split()[:3], glow.split()[3].point(lambda v: int(v * .85)))))
    img = Image.alpha_composite(img, L)
    # scanlines + vignette, clipped to the screen
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0)); od = ImageDraw.Draw(ov)
    for y in range(0, N, 6 * K): od.rectangle([0, y, N, y + 2 * K], fill=(0, 0, 0, 70))
    vg = Image.new("L", (N, N), 0); ImageDraw.Draw(vg).ellipse([-N * .15, -N * .15, N * 1.15, N * 1.15], fill=255); vg = vg.filter(ImageFilter.GaussianBlur(N * .12))
    dark = Image.new("RGBA", img.size, (0, 0, 0, 120)); dark.putalpha(vg.point(lambda v: 120 - int(v * 120 / 255)))
    ov = Image.alpha_composite(ov, dark)
    clip = Image.new("L", (N, N), 0); clip.paste(sm, (0, 0)); ov.putalpha(Image.composite(ov.split()[3], Image.new("L", (N, N), 0), clip))
    return Image.alpha_composite(img, ov)


def save_round9(out):
    from pathlib import Path
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    im = compose(concept_t4()); im.save(out / "t4-old-crt.png")
    sheet = Image.new("RGBA", (760, 320), (58, 58, 66, 255)); sheet.alpha_composite(im.resize((280, 280), Image.LANCZOS), (20, 20)); x = 330
    for s in (128, 64, 32, 16):
        sheet.alpha_composite(im.resize((s, s), Image.LANCZOS), (x, 20)); x += s + 20
    sheet.save(out / "t4-dock-sizes.png")
    return im
