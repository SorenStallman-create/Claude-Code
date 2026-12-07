"""chartkit: precise terminal price charts. Pure functions, no network.

Resolution by glyph tier (see term.py):
  full    braille canvas, 2x4 dots per cell (line/area), candles drawn with half-cell resolution (blocks + box heavy/light)
  blocks  half blocks: 1 column x 2 half-rows per cell (line/area use ▀ ▄ █ ░, candles use ▀ ▄ █ │)
  ascii   1 x 1 per cell, pure ASCII
Layout (top to bottom): price pane, optional volume pane (own scale, eighth blocks), x axis, x labels.
Left gutter: right-aligned 'nice' (1/2/5 x 10^k) y tick labels, dotted gridlines on the tick rows; right edge: last-price tag.
A price p lands on cell row  ph-1 - floor((p-lo)/(hi-lo)*ph)  and so do its tick label and gridline (one formula, `Chart.row_of`).

Public API:
  render(bars, ...) -> Chart(lines, legend, readout, geom)      bars: dicts t,o,h,l,c,v (None closes are dropped)
      hlines=[(price, label, rgb)]: dashed horizontal reference lines (e.g. the S1 exit / re-entry lines); the caller passes the
      numbers and the label text, the chart only places them (same `row_of` as every tick), labels sit in the right margin
  readout(bars, idx, interval=, sma=, sma_history=) -> str      crosshair text: date, O H L C, vol, % vs first bar
  resolve_cursor(bars, spec, interval=) -> int                  spec: bar index (negative ok) or YYYY-MM-DD[ HH:MM]
  nice_ticks(lo, hi, target) -> (ticks, step, decimals)
  parse_sma("20,50,200") -> (20, 50, 200);  strip_ansi(s) -> str
Colors are emitted only when color=True (callers pass core.color_enabled(): TTY rules, NO_COLOR, MT_COLOR)."""
import datetime as dt
import math
import re
import shutil
from collections import namedtuple

from . import term
from .core import DOWN, PURPLE, UP, MTError

Chart = namedtuple("Chart", "lines legend readout geom")

DIM = (82, 82, 100)
AXIS = (135, 135, 155)
CURSOR = (205, 205, 220)
OVERLAY_RGB = [(251, 191, 36), (34, 211, 238), (244, 114, 182), (163, 230, 53)]
VS_RGB = PURPLE
MIN_W, MIN_H = 40, 10
RANGES = ("1d", "5d", "1mo", "3mo", "6mo", "1y", "5y", "max")
STYLES = ("line", "area", "candle")
_HV = {"full": (2, 4), "blocks": (1, 2), "ascii": (1, 1)}
_EIGHTHS = {"full": " ▁▂▃▄▅▆▇█", "blocks": " ▁▂▃▄▅▆▇█", "ascii": " _.,-=+*#"}
_OVER = {"full": "─═┄~", "blocks": "─═≈~", "ascii": "-+o~"}
_HGLYPH = {"full": "╌", "blocks": "─", "ascii": "-"}      # leading glyph of a reference-line label and the line's cell glyph below braille
HLINE_REACH = 0.6                                       # a reference line outside the data range stretches the y axis by at most this x the data span
_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(s):
    return _ANSI.sub("", s)


# ============================================================ ticks and numbers
def _decimals(step):
    d = 0
    while d < 8 and abs(step * 10 ** d - round(step * 10 ** d)) > 1e-9 * max(1.0, abs(step) * 10 ** d):
        d += 1
    return d


def nice_ticks(lo, hi, target=5):
    """Ticks at multiples of a 1/2/5 x 10^k step inside [lo, hi], about `target` of them (at least 2 when possible).
    -> (ticks, step, decimals)"""
    span = hi - lo
    if not span > 0:
        return [lo], 0.0, 2
    raw = span / max(2, target)
    for _ in range(10):
        mag = 10 ** math.floor(math.log10(raw))
        step = next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw * (1 - 1e-9))
        k0, k1 = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
        ticks = [round(k * step, 10) for k in range(k0, k1 + 1)]
        if len(ticks) >= 2:
            return ticks, step, _decimals(step)
        raw = step / 2.5
    return ticks, step, _decimals(step)


def _compact(x):
    x = x or 0
    for div, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(x) >= div:
            v = x / div
            return f"{v:.1f}{s}" if abs(v) < 100 else f"{v:.0f}{s}"
    return f"{x:.0f}"


def _intraday(interval):
    return not str(interval or "1d").endswith(("d", "wk", "mo"))


def parse_sma(spec):
    """'20,50,200' -> (20, 50, 200); empty/None -> (). Raises MTError on junk."""
    if not spec:
        return ()
    out = []
    for p in str(spec).replace(" ", "").split(","):
        if not p:
            continue
        try:
            n = int(p)
        except ValueError:
            raise MTError(f"--sma: '{p}' is not an integer window")
        if n < 2 or n > 1000:
            raise MTError(f"--sma: window {n} out of range 2..1000")
        if n not in out:
            out.append(n)
    return tuple(out)


def clean_bars(bars):
    """Drop bars with a missing/NaN close or no time; fill missing o/h/l from the close."""
    out = []
    for b in bars or []:
        c = b.get("c")
        if c is None or (isinstance(c, float) and math.isnan(c)) or b.get("t") is None:
            continue
        o, h, l = (b.get(k) for k in ("o", "h", "l"))
        o = c if o is None else o
        h = max(c, o) if h is None else h
        l = min(c, o) if l is None else l
        out.append({"t": b["t"], "o": o, "h": max(h, o, c), "l": min(l, o, c), "c": c, "v": b.get("v") or 0})
    return out


# ============================================================ date axis
def x_label_format(rng, interval, bars):
    """strftime format for the x axis: HH:MM for 1d, 'Mon DD' for 5d..6mo, "Mon 'YY" for 1y/5y/max (span decides when unknown)."""
    if rng == "1d" and _intraday(interval):
        return "%H:%M"
    if rng in ("5d", "1mo", "3mo", "6mo"):
        return "%b %d"
    if rng in ("1y", "2y", "5y", "10y", "max"):
        return "%b '%y"
    span = (bars[-1]["t"] - bars[0]["t"]).total_seconds() / 86400 if len(bars) > 1 else 0
    return "%H:%M" if span <= 1.5 and _intraday(interval) else ("%b %d" if span <= 190 else "%b '%y")


def _date_str(t, interval):
    return t.strftime("%Y-%m-%d %H:%M" if _intraday(interval) else "%Y-%m-%d")


# ============================================================ series helpers
def sma_values(closes, n):
    out = [None] * len(closes)
    if len(closes) >= n:
        s = sum(closes[:n])
        out[n - 1] = s / n
        for i in range(n, len(closes)):
            s += closes[i] - closes[i - n]
            out[i] = s / n
    return out


def _sma_aligned(bars, n, history):
    """SMA(n) of the close for each displayed bar; computed on `history` (longer bars) when given so long windows have warm-up."""
    if history:
        h = clean_bars(history)
        if h:
            m = {b["t"]: v for b, v in zip(h, sma_values([x["c"] for x in h], n))}
            vals = [m.get(b["t"]) for b in bars]
            if any(v is not None for v in vals):
                return vals
    return sma_values([b["c"] for b in bars], n)


def _align_vs(bars, vs_bars, interval):
    """Close of the comparison series at each primary bar (exact time, else same date for daily data, forward filled)."""
    vb = clean_bars(vs_bars)
    by_t = {b["t"]: b["c"] for b in vb}
    by_d = {}
    for b in vb:
        by_d[b["t"].date()] = b["c"]
    out, last = [], None
    for b in bars:
        v = by_t.get(b["t"])
        if v is None and not _intraday(interval):
            v = by_d.get(b["t"].date())
        if v is not None:
            last = v
        out.append(last)
    return out


# ============================================================ canvas
def _seg(x0, y0, x1, y1, out):
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx - dy
    while True:
        out.add((x0, y0))
        if x0 == x1 and y0 == y1:
            return
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            x0 += sx
        if e2 < dx:
            err += dx
            y0 += sy


_BRL = ((0x40, 0x04, 0x02, 0x01), (0x80, 0x20, 0x10, 0x08))    # [dot column][sub-row from bottom]


class _Canvas:
    def __init__(self, pw, ph, tier):
        self.pw, self.ph, self.tier = pw, ph, tier
        self.hres, self.vres = _HV[tier]
        self.W, self.R = pw * self.hres, ph * self.vres
        self.layers, self.direct = [], {}

    def layer(self, kind, prio, rgb, glyph=None):
        lay = {"kind": kind, "prio": prio, "rgb": rgb, "glyph": glyph, "dots": set()}
        self.layers.append(lay)
        return lay["dots"]

    def cells(self):
        """-> {(row, col): (char, rgb)}; row 0 is the top row. Direct (candle) cells outrank every dot layer."""
        ph, tier = self.ph, self.tier
        acc = {}                                    # cell -> {"mask", "prio", "rgb", "lines": {prio: [layer...]}}
        for lay in self.layers:
            for x, y in lay["dots"]:
                if not (0 <= x < self.W and 0 <= y < self.R):
                    continue
                key = (ph - 1 - y // self.vres, x // self.hres)
                a = acc.setdefault(key, {"mask": 0, "best": None, "sub": {}})
                sub = y % self.vres
                if tier == "full":
                    a["mask"] |= _BRL[x % 2][sub]
                a["sub"].setdefault(id(lay), (lay, set()))[1].add(sub)
                if a["best"] is None or lay["prio"] > a["best"]["prio"]:
                    a["best"] = lay
        out = {}
        for key, a in acc.items():
            lay = a["best"]
            if tier == "full":
                ch = chr(0x2800 + a["mask"])
            else:
                subs = a["sub"][id(lay)][1]
                if lay["kind"] == "line":
                    if tier == "blocks":
                        ch = "█" if len(subs) > 1 else ("▀" if 1 in subs else "▄")
                    else:
                        ch = "*"
                elif lay["kind"] == "fill":
                    ch = "░" if tier == "blocks" else ":"
                else:
                    ch = lay["glyph"]
            out[key] = (ch, lay["rgb"], lay["prio"])
        res = {k: (v[0], v[1]) for k, v in out.items()}
        for key, (prio, ch, rgb) in self.direct.items():
            if key not in out or prio >= out[key][2]:
                res[key] = (ch, rgb)
        return res


# ============================================================ painting
def _paint(cells, color):
    """cells: list of (char, rgb|None) -> string (ANSI only when color)."""
    if not color:
        return "".join(c for c, _ in cells).rstrip()
    while cells and cells[-1][0] == " ":
        cells = cells[:-1]
    out, cur, buf = [], None, []
    for ch, rgb in cells + [("", "END")]:
        if ch == " " and cur is not None:           # a space takes the running color: fewer escape sequences
            rgb = cur
        if rgb != cur:
            if buf:
                s = "".join(buf)
                out.append(f"\033[38;2;{cur[0]};{cur[1]};{cur[2]}m{s}\033[0m" if cur else s)
            buf, cur = [], rgb if rgb != "END" else None
        buf.append(ch)
    return "".join(out)


def _put(cells, start, text, rgb=None):
    for i, ch in enumerate(text):
        if 0 <= start + i < len(cells):
            cells[start + i] = (ch, rgb)


# ============================================================ layout helpers
def auto_size(width=None, height=None):
    cols, lines = shutil.get_terminal_size((80, 24))
    w = width if width else min(cols, 160)
    h = height if height else max(MIN_H, min(lines - 8, 28))
    return max(MIN_W, int(w)), max(MIN_H, int(h))


def _y_range(vals):
    lo, hi = min(vals), max(vals)
    span = hi - lo
    if not span > 0:
        span = max(abs(hi) * 0.02, 0.02)
        lo, hi = lo - span / 2, hi + span / 2
    pad = (hi - lo) * 0.03
    return lo - pad, hi + pad


# ============================================================ render
def render(bars, *, width=None, height=None, style="line", volume=False, sma=(), sma_history=None, vs=None,
           vs_label="VS", rng="6mo", interval="1d", cursor=None, tier=None, color=False, hlines=()):
    """Draw a chart. bars: dicts t,o,h,l,c,v (naive datetimes). style: line | area | candle.
    width/height: total cells (default: terminal size; clamped to >= 40 x 10). height counts every row of the chart body
    (price pane + volume pane + x axis + x labels). sma: windows, e.g. (20, 50, 200); sma_history: longer bar list used
    only to warm the averages up. vs: comparison bars; both series are rebased to 100 at the first common bar and the
    style falls back to line. cursor: bar index for a crosshair. hlines: [(price, label[, rgb])] dashed reference lines at real prices
    (ignored on a rebased --vs chart); a line farther than HLINE_REACH x the data span outside the range is not drawn and is named in the
    legend as off scale. Returns Chart(lines, legend, readout, geom)."""
    tier = tier or term.detect_tier()
    if tier not in _HV:
        tier = "ascii"
    if style not in STYLES:
        raise MTError(f"unknown chart style '{style}' (use {', '.join(STYLES)})")
    bars = clean_bars(bars)
    n = len(bars)
    if n < 2:
        raise MTError("not enough data")
    W, H = auto_size(width, height)
    hres, vres = _HV[tier]
    closes = [b["c"] for b in bars]

    # ---- series (possibly rebased) and overlays
    rebased = vs is not None
    scale = 1.0
    vs_vals = None
    if rebased:
        style = "line" if style == "candle" else style
        raw_vs = _align_vs(bars, vs, interval)
        k0 = next((i for i, v in enumerate(raw_vs) if v is not None), None)
        if k0 is None:
            raise MTError(f"{vs_label}: no overlapping bars to compare")
        scale = 100.0 / closes[k0]
        vscale = 100.0 / raw_vs[k0]
        vs_vals = [None if (v is None or i < k0) else v * vscale for i, v in enumerate(raw_vs)]
    shown = [c * scale for c in closes]
    over = []                                       # (label, values, rgb, glyph)
    for j, w in enumerate(sma):
        vals = [None if v is None else v * scale for v in _sma_aligned(bars, w, sma_history)]
        over.append((f"SMA{w}", vals, OVERLAY_RGB[j % len(OVERLAY_RGB)], _OVER[tier][j % 3]))
    if rebased:
        over.append((vs_label, vs_vals, VS_RGB, _OVER[tier][3]))
    candle = style == "candle"

    ys = list(shown)
    if candle:
        ys += [b["h"] for b in bars] + [b["l"] for b in bars]
    for _, vals, _, _ in over:
        ys += [v for v in vals if v is not None]
    refs, off_scale = [], []                        # reference lines (price, label, rgb) drawn / outside the reachable range
    for h_ in ([] if rebased else hlines):
        px_, lab_ = float(h_[0]), str(h_[1])
        rgb_ = h_[2] if len(h_) > 2 and h_[2] else AXIS
        dlo, dhi = min(ys), max(ys)
        if dlo - HLINE_REACH * (dhi - dlo) <= px_ <= dhi + HLINE_REACH * (dhi - dlo):
            refs.append((px_, lab_, rgb_))
        else:
            off_scale.append((px_, lab_, rgb_))
    ys += [r[0] for r in refs]
    lo, hi = _y_range(ys)
    span = hi - lo

    # ---- pane heights
    body = H - 2
    vh = max(2, round(body * 0.22)) if volume else 0
    ph = body - vh
    R = ph * vres

    # ---- y axis
    ticks, step, dec = nice_ticks(lo, hi, max(2, ph // 3))
    tick_rows = {}
    def row_of(p):
        y = min(max(int(math.floor((p - lo) / span * ph)), 0), ph - 1)
        return ph - 1 - y
    for t in ticks:
        tick_rows.setdefault(row_of(t), t)
    tlabels = {r: f"{t:,.{dec}f}" for r, t in tick_rows.items()}
    last_v = shown[-1]
    tag_label = f"{last_v:,.{max(dec, 2)}f}"
    arrow = {"full": "◂", "blocks": "◄", "ascii": "<"}[tier]
    tag = arrow + tag_label
    hg = _HGLYPH[tier]
    ref_txt = [hg + r[1] for r in refs]
    vmax = None
    lw = max([len(s) for s in tlabels.values()] + [len(_compact(0))])
    # volume per column is computed after pw is known; its label is short (<= 6 chars)
    lw = max(lw, 5 if volume else 0)
    gut = lw + 2
    tagw = max([len(tag)] + [len(t) for t in ref_txt])
    pw = W - gut - tagw
    if pw < 8:                                      # absurdly narrow: drop the tag and the line labels
        tag, tagw, ref_txt = "", 0, [""] * len(refs)
        pw = W - gut
    cv = _Canvas(pw, ph, tier)
    cvx = cv.W

    def col_of(i):
        return min(pw - 1, int(round(i * (pw - 1) / (n - 1))))

    def xdot(i):
        if candle:
            return col_of(i) * hres + hres // 2
        return min(cvx - 1, int(round(i * (cvx - 1) / (n - 1))))

    def ydot(p):
        return min(max(int(math.floor((p - lo) / span * R)), 0), R - 1)

    def line_dots(vals, dots):
        prev = None
        for i, v in enumerate(vals):
            if v is None:
                prev = None
                continue
            pt = (xdot(i), ydot(v))
            if prev is None:
                dots.add(pt)
            else:
                _seg(prev[0], prev[1], pt[0], pt[1], dots)
            prev = pt

    up_rgb = UP if shown[-1] >= shown[0] else DOWN
    # ---- price layers
    if candle:
        cols = {}
        for i, b in enumerate(bars):
            cols.setdefault(col_of(i), []).append(b)
        for col, grp in cols.items():
            o, c = grp[0]["o"], grp[-1]["c"]
            h, l = max(g["h"] for g in grp), min(g["l"] for g in grp)
            def hy(p):
                return min(max(int(math.floor((p - lo) / span * 2 * ph)), 0), 2 * ph - 1)
            bl, bh = sorted((hy(o), hy(c)))
            wl, wh = min(hy(l), bl), max(hy(h), bh)
            rgb = UP if c >= o else DOWN
            up = c >= o
            for r in range(ph):
                hb = 2 * (ph - 1 - r)
                st = [2 if bl <= q <= bh else 1 if wl <= q <= wh else 0 for q in (hb, hb + 1)]   # [lower, upper]
                if st == [0, 0]:
                    continue
                cv.direct[(r, col)] = (5, _candle_glyph(st[1], st[0], tier, up), rgb)
    else:
        if style == "area":
            fill = cv.layer("fill", 0, DIM if not color else tuple(int(x * 0.45) for x in up_rgb))
        dots = cv.layer("line", 3, up_rgb)
        line_dots(shown, dots)
        if style == "area":
            lowest = {}
            for x, y in dots:
                lowest[x] = min(y, lowest.get(x, y))
            for x, yl in lowest.items():
                for y in range(yl):
                    if tier != "full" or (x % 2 == 0 and y % 2 == 0):
                        fill.add((x, y))
    for k, (label, vals, rgb, glyph) in enumerate(over):
        d = cv.layer("over", 2 if (rebased and k == len(over) - 1) else 1, rgb, glyph)
        line_dots(vals, d)
    for k, (px_, _, rgb_) in enumerate(refs):       # dashed horizontal line at the exact price (sub-cell on braille)
        d = cv.layer("over", 2, rgb_, hg)
        y_ = ydot(px_)
        for x_ in range(cvx):
            if (x_ % 4 < 3) if tier == "full" else (x_ % 2 == 0):
                d.add((x_, y_))
    grid = cv.cells()

    # ---- volume pane
    vol_cols = {}
    if volume:
        for i, b in enumerate(bars):
            prev_c = bars[i - 1]["c"] if i else b["o"]
            ref = b["o"] if not rebased else prev_c
            e = vol_cols.setdefault(col_of(i), [0.0, True, 0])
            e[0] += b["v"] or 0
            e[1] = b["c"] >= ref
            e[2] += 1
        for e in vol_cols.values():                 # mean volume per bar in the column (columns hold unequal bar counts)
            e[0] /= e[2]
        vmax = max([e[0] for e in vol_cols.values()] + [0.0])

    # ---- crosshair
    ccol = col_of(cursor) if cursor is not None else None
    if cursor is not None and not (0 <= cursor < n):
        raise MTError(f"--at: bar {cursor} out of range 0..{n - 1}")

    # ---- assemble rows
    ax = {"full": "│", "blocks": "│", "ascii": "|"}[tier]
    axt = {"full": "┤", "blocks": "┤", "ascii": "+"}[tier]
    dot = {"full": "·", "blocks": "·", "ascii": "."}[tier]
    vline = {"full": "│", "blocks": "│", "ascii": "|"}[tier]
    marker = {"full": "●", "blocks": "•", "ascii": "o"}[tier]
    lines = []
    tag_row = row_of(last_v)
    ref_rows = {}                                   # label row per reference line: its own row, nudged to the nearest free row when labels collide
    taken = {tag_row} if tag else set()
    for k in sorted(range(len(refs)), key=lambda k: -refs[k][0]):
        want = row_of(refs[k][0])
        pick = min((r for r in range(ph) if r not in taken), key=lambda r: (abs(r - want), r), default=None)
        if pick is not None:
            ref_rows[pick] = k
            taken.add(pick)
    cur_row = row_of(shown[cursor]) if cursor is not None else None
    for r in range(ph):
        cells = [(" ", None)] * (gut + pw + tagw)
        if r in tlabels:
            _put(cells, lw - len(tlabels[r]), tlabels[r], AXIS)
        _put(cells, lw + 1, axt if r in tlabels else ax, AXIS)
        for c in range(pw):
            g = grid.get((r, c))
            if g:
                cells[gut + c] = g
            elif r in tlabels and c % 2 == 0:
                cells[gut + c] = (dot, DIM)
            elif ccol == c:
                cells[gut + c] = (vline, CURSOR)
        if ccol is not None and r == cur_row:
            cells[gut + ccol] = (marker, CURSOR)
        if tag and r == tag_row:
            _put(cells, gut + pw, tag, up_rgb)
        if r in ref_rows and ref_txt[ref_rows[r]]:
            _put(cells, gut + pw, ref_txt[ref_rows[r]], refs[ref_rows[r]][2])
        lines.append(_paint(cells, color))
    if volume:
        eight = _EIGHTHS[tier]
        levels = {c: (round(e[0] / vmax * vh * 8) if vmax else 0) for c, e in vol_cols.items()}
        for r in range(vh):
            cells = [(" ", None)] * (gut + pw + tagw)
            if r == 0:
                lab = _compact(vmax)
                _put(cells, lw - len(lab), lab, AXIS)
            _put(cells, lw + 1, ax, AXIS)
            base = 8 * (vh - 1 - r)
            for c in range(pw):
                lv = levels.get(c, 0)
                f = min(8, max(0, lv - base))
                if f:
                    cells[gut + c] = (eight[f], UP if vol_cols[c][1] else DOWN)
                elif ccol == c:
                    cells[gut + c] = (vline, CURSOR)
            lines.append(_paint(cells, color))
    # ---- x axis + labels
    corner, hz, tk = {"full": ("└", "─", "┬"), "blocks": ("└", "─", "┬"), "ascii": ("+", "-", "+")}[tier]
    fmt = x_label_format(rng, interval, bars)
    L = len(bars[-1]["t"].strftime(fmt))
    k = max(2, min(n, (pw + 3) // (L + 3)))
    picks, prev_end, seen = [], -1, None
    for j in range(k):
        i = int(round(j * (n - 1) / (k - 1)))
        txt = bars[i]["t"].strftime(fmt)
        c = col_of(i)
        start = min(max(0, c - len(txt) // 2), pw + tagw - len(txt))
        if start <= prev_end or txt == seen:
            continue
        picks.append((c, start, txt))
        prev_end, seen = start + len(txt), txt
    axis_cells = [(" ", None)] * (gut + pw)
    axis_cells[lw + 1] = (corner, AXIS)
    for c in range(pw):
        axis_cells[gut + c] = (hz, AXIS)
    for c, _, _ in picks:
        axis_cells[gut + c] = (tk, AXIS)
    if ccol is not None:
        axis_cells[gut + ccol] = ({"ascii": "^"}.get(tier, "▲"), CURSOR)
    lines.append(_paint(axis_cells, color))
    lab_cells = [(" ", None)] * (gut + pw + tagw)
    for _, start, txt in picks:
        _put(lab_cells, gut + start, txt, AXIS)
    lines.append(_paint(lab_cells, color))

    # ---- legend
    sw = "──" if tier != "ascii" else "--"
    items = []
    last_c = lambda vals: next((v for v in reversed(vals) if v is not None), None)
    items.append((f"{sw} {'candles' if candle else ('rebased 100' if rebased else 'close')}", up_rgb if not candle else AXIS))
    for label, vals, rgb, _ in over:
        lv = last_c(vals)
        items.append((f"{sw} {label} {lv:,.2f}" if lv is not None else f"{sw} {label} n/a", rgb))
    for px_, lab_, rgb_ in off_scale:
        items.append((f"{_HGLYPH[tier] * 2} {lab_} (off scale)", rgb_))
    if volume:
        items.append(("vol/bar", AXIS))
    legend = "  ".join(_paint([(ch, rgb) for ch in txt], color) if color else txt for txt, rgb in items)
    ro = readout(bars, cursor, interval=interval, sma=sma, sma_history=sma_history, vs=(vs_vals, vs_label) if rebased else None,
                 _clean=True) if cursor is not None else None
    geom = {"ph": ph, "vh": vh, "pw": pw, "gutter": gut, "tagw": tagw, "width": W, "height": H, "lo": lo, "hi": hi,
            "step": step, "decimals": dec, "hres": hres, "vres": vres, "tier": tier, "n": n,
            "ticks": [(r, tick_rows[r], tlabels[r]) for r in sorted(tick_rows)], "row_of": row_of, "col_of": col_of,
            "tag_row": tag_row, "tag": tag, "hlines": [(row_of(r[0]), r[0], r[1]) for r in refs], "hlines_off": [(r[0], r[1]) for r in off_scale], "x_labels": [t for _, _, t in picks], "style": style, "cursor_col": ccol}
    return Chart(lines, legend, ro, geom)


def _candle_glyph(top, bot, tier, up):
    """Cell glyph for a candle given the state of its upper/lower half: 2 body, 1 wick, 0 empty."""
    if tier == "ascii":
        body = "o" if up else "#"
        return body if 2 in (top, bot) else "|"
    if tier == "blocks":
        if top == 2 and bot == 2:
            return "█"
        if top == 2:
            return "▀"
        if bot == 2:
            return "▄"
        return "│"
    table = {(2, 2): "█", (2, 0): "▀", (0, 2): "▄", (2, 1): "╿", (1, 2): "╽", (1, 1): "│", (1, 0): "╵", (0, 1): "╷"}
    return table[(top, bot)]


# ============================================================ crosshair readout
def readout(bars, idx, *, interval="1d", sma=(), sma_history=None, vs=None, _clean=False):
    """One text line for bar `idx`: date, O H L C, volume, % vs first bar (plus SMA values / comparison when given)."""
    bars = bars if _clean else clean_bars(bars)
    n = len(bars)
    if n == 0:
        raise MTError("not enough data")
    if idx < 0:
        idx += n
    if not 0 <= idx < n:
        raise MTError(f"--at: bar {idx} out of range 0..{n - 1}")
    b = bars[idx]
    pct = (b["c"] / bars[0]["c"] - 1) * 100
    s = (f"{_date_str(b['t'], interval)}  bar {idx + 1}/{n}  O {b['o']:,.2f}  H {b['h']:,.2f}  L {b['l']:,.2f}  "
         f"C {b['c']:,.2f}  vol {_compact(b['v'])}  {pct:+.2f}% vs first bar")
    for w in sma:
        v = _sma_aligned(bars, w, sma_history)[idx]
        s += f"  SMA{w} {v:,.2f}" if v is not None else f"  SMA{w} n/a"
    if vs is not None:
        vals, label = vs
        v = vals[idx]
        s += f"  {label} (rebased 100) {v:,.2f}" if v is not None else f"  {label} n/a"
    return s


def resolve_cursor(bars, spec, interval="1d"):
    """Bar index for `--at`: an integer (0-based; negative counts from the end) or a date 'YYYY-MM-DD' / 'YYYY-MM-DD HH:MM'.
    A date picks the last bar of that day (or the latest bar at or before the given time). Raises MTError when outside the data."""
    bars = clean_bars(bars)
    n = len(bars)
    s = str(spec).strip()
    try:
        i = int(s)
    except ValueError:
        i = None
    if i is not None:
        if i < 0:
            i += n
        if not 0 <= i < n:
            raise MTError(f"--at: bar {spec} out of range 0..{n - 1}")
        return i
    for f, whole_day in (("%Y-%m-%d %H:%M", False), ("%Y-%m-%dT%H:%M", False), ("%Y-%m-%d", True)):
        try:
            d = dt.datetime.strptime(s, f)
            break
        except ValueError:
            d = None
    if d is None:
        raise MTError(f"--at: '{spec}' is neither a bar index nor a date (YYYY-MM-DD[ HH:MM])")
    cutoff = d + dt.timedelta(days=1) if whole_day else d + dt.timedelta(seconds=1)
    cand = [k for k, b in enumerate(bars) if b["t"] < cutoff]
    if not cand:
        raise MTError(f"--at: {spec} is before the first bar ({_date_str(bars[0]['t'], interval)})")
    if d.date() > bars[-1]["t"].date():
        raise MTError(f"--at: {spec} is after the last bar ({_date_str(bars[-1]['t'], interval)})")
    return cand[-1]
