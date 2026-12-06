"""mt ui: full-screen futuristic terminal dashboard (Textual) + `--once` static frame (Rich only).

  mt ui [--no-anim] [--once] [--tab NAME] [--refresh SECONDS] [--theme purple|mono] [--demo] [--width N]

Layers (top to bottom of this file):
  1. theme + formatting rules       (documented: every number shown is `fmt_*` of the source JSON value)
  2. pure bar / gauge / spark fns   (width-exact, unit tested)
  3. decorative effects             (spinner glyph + shimmer sweep only: PURE functions of time, never touch data)
  4. data feeds                     (subprocess `python -m mt CMD --json` or in-process for quotes; demo = fixtures)
  5. panel builders                 (feeds -> list[Text]; used by BOTH the Textual widgets and `--once`)
  6. Textual app                    (workers, tabs, animation timer with a frame budget)

ACCURACY RULES: once data has arrived, numbers/tickers/dates/bars come only from section 5 builders. The
animation timer never calls them: it repaints Banner, Rail, panel title rules and loading placeholders.
"""
import json
import math
import os
import re
import subprocess
import sys
import textwrap
import threading
import time
import zlib
import datetime as dt
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from pathlib import Path

from . import chartkit, heatkit, market, mosaic, term
from .core import MTError, color_enabled, fmt_num

try:
    from rich.text import Text
    from rich.console import Console
except ImportError:  # pragma: no cover
    Text = Console = None

# =============================================================== 1. theme + formatting
TITLE = "MOSAIC TERMINAL"
PALETTES = {
    "purple": dict(bg="#131318", surface="#1c1c24", raised="#25252f", border="#34344a", accent="#8b5cf6",
                   bright="#a78bfa", deep="#6d28d9", pink="#c084fc", text="#e8e8f0", muted="#8e8ea3",
                   up="#4ade80", down="#f87171", warn="#fbbf24",
                   c1="#a78bfa", c2="#e8e8f0", c3="#5eead4", c4="#7dd3fc", c5="#fcd34d"),      # c1..c5: series in multi-line charts
    "mono": dict(bg="#101010", surface="#181818", raised="#222222", border="#3a3a3a", accent="#b0b0b0",
                 bright="#e0e0e0", deep="#707070", pink="#d0d0d0", text="#e8e8e8", muted="#8a8a8a",
                 up="#e8e8e8", down="#9a9a9a", warn="#c8c8c8",
                 c1="#ffffff", c2="#c8c8c8", c3="#a0a0a0", c4="#d8d8d8", c5="#808080"),
}
BAR_PART = " ▏▎▍▌▋▊▉█"          # index = eighths of a cell
SPARK = "▁▂▃▄▅▆▇█"
SPARK_ASCII = "_.-~=+*#"
TABS = ["pos", "home", "markets", "chart", "macro", "flows", "forecast", "s1", "calendar", "accuracy", "screen", "rank"]
TAB_LABEL = {"pos": "POS", "home": "HOME", "markets": "MARKETS", "chart": "CHART", "macro": "MACRO", "flows": "FLOWS",
             "forecast": "FORECAST", "s1": "S1/ARMS", "calendar": "CAL/NEWS", "accuracy": "ACCURACY", "screen": "SCREEN", "rank": "RANK"}
TAB_SHORT = {"pos": "POS", "home": "HOME", "markets": "MKTS", "chart": "CHART", "macro": "MACRO", "flows": "FLOWS",
             "forecast": "FCST", "s1": "S1", "calendar": "CAL", "accuracy": "ACC", "screen": "SCRN", "rank": "RANK"}
TAB_TINY = {**TAB_SHORT, "markets": "MKT", "chart": "CHT", "macro": "MAC", "flows": "FLW", "forecast": "FC", "screen": "SCR"}   # last resort at 80 columns
TAB_KEYS = "1234567890-="                      # tab i is opened by TAB_KEYS[i]
TAB_KEY_NAMES = {"-": "minus", "=": "equals_sign"}                 # Textual key names that differ from the character
DEFAULT_TAB = "pos"
FIXDIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "ui"
DEMO_NOW = dt.datetime(2026, 12, 4, 14, 0, 0, tzinfo=dt.timezone.utc)  # frozen clock for --demo (matches fixtures)
DEFAULT_HEIGHT = 40      # --once without a TTY, and tests
CHROME_ROWS = 5          # banner, rail, tab bar (+ underline), status bar
FLOW_FOOT = 2            # a flex panel's footer lines are budgeted at this
MARKET_SYMS = ["SPY", "QQQ", "IWM", "DIA", "^VIX", "BTC-USD", "GLD", "TLT"]
GRADE = {"tested": "TESTED", "context": "CONTEXT", "no-edge": "NO EDGE"}


class Theme:
    """name: purple|mono. color False -> no styles at all. ascii True -> ASCII-only bars (NO_COLOR path).
    tier: glyph tier full|blocks|ascii (mt/term.py); ascii_=True is the same as tier="ascii"."""

    def __init__(self, name="purple", color=True, ascii_=False, tier=None):
        self.tier = tier if tier in term.TIERS else ("ascii" if ascii_ else "full")
        self.name, self.color, self.ascii = name, color, self.tier == "ascii"
        self.pal = PALETTES.get(name, PALETTES["purple"])

    def hex(self, role):
        return self.pal.get(role, role)

    def style(self, role=None, bold=False, dim=False, bg=None):
        if not self.color:
            return "bold" if bold else ""
        parts = []
        if bold:
            parts.append("bold")
        if dim:
            parts.append("dim")
        if role:
            parts.append(self.hex(role))
        if bg:
            parts.append("on " + self.hex(bg))
        return " ".join(parts)


TH = Theme()


def set_theme(name="purple", color=None, ascii_=None, glyphs=None):
    """Select palette + glyph tier. glyphs=full|blocks|ascii forces a tier; ascii_ True/False forces ascii/full (tests);
    with neither, the tier comes from term.detect_tier() (MT_GLYPHS, OS, terminal, encoding) and NO_COLOR keeps its old
    meaning (no color + ASCII bars) unless MT_GLYPHS says otherwise."""
    global TH
    no_color = "NO_COLOR" in os.environ
    if glyphs is None and ascii_ is None:
        glyphs = term.detect_tier()
        if no_color and not os.environ.get("MT_GLYPHS"):
            glyphs = "ascii"
    TH = Theme(name, (not no_color) if color is None else color, bool(ascii_), tier=glyphs)
    return TH


def ticker(s):
    """Typed symbol -> ticker: upper-cased, company names resolved (VISA -> V), so a feed never asks Yahoo for a name."""
    u = str(s).strip().upper()
    return market.NAME_ALIASES.get(u, u)


def dg(t):
    """Degrade a Text/str to the current glyph tier at the render sink (1 char -> 1 char, so widths and spans hold).
    No-op on the full tier."""
    if t is None or TH.tier == "full":
        return t
    if isinstance(t, str):
        return term.degrade(t, TH.tier)
    p = t.plain
    q = term.degrade(p, TH.tier)
    if q != p:
        t.plain = q
    return t


def tx(s="", role=None, bold=False, dim=False, bg=None):
    return Text(s, style=TH.style(role, bold, dim, bg), no_wrap=True, overflow="crop")


def cat(*parts):
    """Join Text/str/(str, role) parts into one Text."""
    out = Text(no_wrap=True, overflow="crop")
    for p in parts:
        if isinstance(p, str):
            out.append(p)
        elif isinstance(p, tuple):
            out.append_text(tx(*p))
        else:
            out.append_text(p)
    return out


def isnum(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


# ---- number formatting rules (the tests assert panels against exactly these) ----
def f_px(x):
    return f"{x:,.2f}" if isnum(x) else "n/a"


def f_pct(x, d=2):
    return f"{x:+.{d}f}%" if isnum(x) else "n/a"


def f_sgn(x, d=2):
    """Signed money / number with thousands separators: +1,234.56 (n/a when missing)."""
    return f"{x:+,.{d}f}" if isnum(x) else "n/a"


def f_qty(x):
    """Share count: integer when whole, else 4 decimals."""
    if not isnum(x):
        return "n/a"
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.4f}"


def f_lvl(x, d=1):
    return f"{x:.{d}f}%" if isnum(x) else "n/a"


def f_bp(x):
    return f"{x:+.0f}bp" if isnum(x) else "n/a"


def f_yld(x):
    return f"{x:.2f}%" if isnum(x) else "n/a"


def f_big(x):
    return fmt_num(x) if isnum(x) else "n/a"


def f_int(x):
    return f"{x:,.0f}" if isnum(x) else "n/a"


def f_num(x, d=2):
    return f"{x:.{d}f}" if isnum(x) else "n/a"


def sgn_role(x):
    return None if not isnum(x) or x == 0 else ("up" if x > 0 else "down")


CROP_TRACE = None          # tests set this to [] to collect (kind, full text) of every crop that removed a digit


def _crop_note(kind, full, n):
    if CROP_TRACE is not None and re.search(r"\d", full[max(0, n):]):
        CROP_TRACE.append((kind, full))


def safe_cut(s, n):
    """Largest cut position <= n that does not slice through a token containing a digit (numbers are dropped whole, never halved)."""
    if n >= len(s):
        return len(s)
    n = max(0, n)
    if n and s[n - 1] != " " and s[n] != " ":
        a = n
        while a > 0 and s[a - 1] != " ":
            a -= 1
        e = n
        while e < len(s) and s[e] != " ":
            e += 1
        if re.search(r"\d", s[a:e]):
            n = a
    return n


def trunc(s, n):
    s = str(s)
    if len(s) <= n:
        return s
    if n <= 0:
        return ""
    _crop_note("trunc", s, n - 1)
    kept = s[: safe_cut(s, n - 1)].rstrip()
    if kept[-1:].isdigit():                                  # a whole number followed by the ellipsis must not read as a cut number
        kept = s[: safe_cut(s, n - 2)].rstrip()
        return kept + (" …" if kept[-1:].isdigit() else "…")
    return kept + "…"


def crop_text(t, width, kind="row"):
    """Crop a Text to `width` cells; never halves a number."""
    p = t.plain
    if len(p) > width:
        _crop_note(kind, p, width)
        t.truncate(safe_cut(p, width), overflow="crop")
    return t


def fit(t, width, right=False):
    """Pad/crop a Text or str to exactly `width` cells."""
    if isinstance(t, str):
        t = tx(t)
    t = t.copy()
    if len(t.plain) > width:
        _crop_note("fit", t.plain, width - 1)
        cut = safe_cut(t.plain, width - 1)
        t.truncate(cut, overflow="crop")
        t.append("…")
    pad = width - len(t.plain)
    if pad > 0:
        if right:
            t = cat(" " * pad, t)
        else:
            t.append(" " * pad)
    return t


# =============================================================== 2. bars / gauges / sparklines
def _eighths(frac, width):
    f = min(1.0, max(0.0, frac))
    n = int(f * width * 8 + 0.5)
    return n if TH.tier == "full" else int(n / 4 + 0.5) * 4        # blocks tier: half-cell resolution (no thin eighth glyphs)


def _na(width):
    s = "n/a".center(width, "·") if width >= 3 else "·" * width
    return tx(s[:width], "muted", dim=True)


def bar(frac, width, role="accent"):
    """Left-aligned fill, eighth-block resolution; exactly `width` cells. NaN/None -> 'n/a' placeholder."""
    if width <= 0:
        return Text("")
    if not isnum(frac):
        return _na(width)
    if TH.ascii:
        n = int(min(1.0, max(0.0, frac)) * width + 0.5)
        return tx("#" * n + "-" * (width - n))
    n = _eighths(frac, width)
    full, rem = divmod(n, 8)
    t = Text(no_wrap=True, overflow="crop")
    fillst = TH.style(role, bg="raised")
    t.append("█" * full, style=fillst)
    used = full
    if rem:
        t.append(BAR_PART[rem], style=fillst)
        used += 1
    t.append(" " * (width - used), style=TH.style(bg="raised"))
    return t


def diverging(value, scale, width, up_role="up", down_role="down"):
    """Bar centered on 0: green grows right, red grows left. Center cell is '│'. width cells exactly.
    |value| >= scale fills a half. Half = (width-1)//2; an even width gets one spare trailing track cell."""
    if width < 3:
        return _na(width)
    if not isnum(value) or not isnum(scale) or scale <= 0:
        return _na(width)
    half = (width - 1) // 2
    spare = width - (2 * half + 1)
    n = _eighths(abs(value) / scale, half)
    full, rem = divmod(n, 8)
    if TH.ascii:
        k = int(min(1.0, abs(value) / scale) * half + 0.5)
        left = ("." * (half - k) + "#" * k) if value < 0 else "." * half
        right = ("#" * k + "." * (half - k)) if value > 0 else "." * half
        return tx(left + "|" + right + "." * spare)
    trk = TH.style(bg="raised")
    t = Text(no_wrap=True, overflow="crop")
    if value < 0:
        cells = half - full - (1 if rem else 0)
        t.append(" " * cells, style=trk)
        if rem:   # reversed partial: left-aligned block of (8-rem) eighths drawn in track color on the bar color
            t.append(BAR_PART[8 - rem], style=TH.style("raised", bg=down_role))
        t.append("█" * full, style=TH.style(down_role, bg="raised"))
    else:
        t.append(" " * half, style=trk)
    t.append("│", style=TH.style("muted", bg="raised"))
    if value > 0:
        t.append("█" * full, style=TH.style(up_role, bg="raised"))
        if rem:
            t.append(BAR_PART[rem], style=TH.style(up_role, bg="raised"))
        t.append(" " * (half - full - (1 if rem else 0)), style=trk)
    else:
        t.append(" " * half, style=trk)
    t.append(" " * spare, style=trk)
    return t


def range_pos(value, lo, hi, width, role="bright"):
    """Position of `value` inside [lo, hi] as a ◆ marker on a thin track. Clamped to the ends. width cells."""
    if width < 3 or not (isnum(value) and isnum(lo) and isnum(hi)) or hi <= lo:
        return _na(width)
    f = min(1.0, max(0.0, (value - lo) / (hi - lo)))
    idx = int(f * (width - 1) + 0.5)
    mark, line = ("*", "-") if TH.ascii else ("◆", "─")
    t = Text(no_wrap=True, overflow="crop")
    t.append(line * idx, style=TH.style("accent", dim=True))
    t.append(mark, style=TH.style(role, bold=True))
    t.append(line * (width - idx - 1), style=TH.style("border"))
    return t


def sparkline(vals, width, role=None):
    """Exactly `width` cells. Longer series are sampled at evenly spaced points; shorter are right-aligned.
    Scaled to the min/max of the whole series; flat -> mid-level. NaN/None -> blank."""
    xs = [v if isnum(v) else None for v in (vals or [])]
    if width <= 0:
        return Text("")
    good = [v for v in xs if v is not None]
    if not good:
        return _na(width)
    chars = SPARK_ASCII if TH.ascii else SPARK
    lo, hi = min(good), max(good)
    n = len(xs)
    if n > width:
        pts = [xs[int(i * (n - 1) / (width - 1) + 0.5)] if width > 1 else xs[-1] for i in range(width)]
    else:
        pts = [None] * (width - n) + xs
    out = []
    for v in pts:
        if v is None:
            out.append(" ")
        elif hi == lo:
            out.append(chars[3])
        else:
            out.append(chars[min(7, max(0, int((v - lo) / (hi - lo) * 7 + 0.5)))])
    if role is None:
        first = next((v for v in xs if v is not None), None)
        last = next((v for v in reversed(xs) if v is not None), None)
        role = "muted" if first == last else ("up" if last > first else "down")
    return tx("".join(out), role)


def pct_gauge(p, width):
    """0-100 percentile gauge. >= 90 highlighted (bright), <= 10 highlighted (warn), else accent."""
    if not isnum(p):
        return _na(width)
    role = "pink" if p >= 90 else ("warn" if p <= 10 else "accent")
    return bar(p / 100.0, width, role)


def fan_bar(q, price, width):
    """Quantile fan on a shared price scale: ─ tails p05..p25 and p75..p95, █ core p25..p75, │ median, ◆ price.
    Scale = [min(p05, price), max(p95, price)]. width cells."""
    need = ("p05", "p25", "p50", "p75", "p95")
    if width < 7 or not all(isnum((q or {}).get(k)) for k in need) or not isnum(price):
        return _na(width)
    lo, hi = min(q["p05"], price), max(q["p95"], price)
    if hi <= lo:
        return _na(width)
    ix = lambda x: int((x - lo) / (hi - lo) * (width - 1) + 0.5)
    a, b, m, c, d, pi = (ix(q["p05"]), ix(q["p25"]), ix(q["p50"]), ix(q["p75"]), ix(q["p95"]), ix(price))
    tail, core, med, mark = ("-", "#", "|", "*") if TH.ascii else ("─", "█", "│", "◆")
    cells = []
    for i in range(width):
        if i == pi:
            cells.append((mark, TH.style("text", bold=True)))
        elif i == m:
            cells.append((med, TH.style("bright", bold=True)))
        elif b <= i <= c:
            cells.append((core, TH.style("accent")))
        elif a <= i <= d:
            cells.append((tail, TH.style("bright")))
        else:
            cells.append((" ", ""))
    t = Text(no_wrap=True, overflow="crop")
    for ch, st in cells:
        t.append(ch, style=st)
    return t


def level_scale(points, width, lo=None, hi=None):
    """Several labelled markers on ONE scale. points: [(value, glyph, role)]. Later points win a shared cell.
    Returns (Text exactly `width` cells, lo, hi)."""
    vals = [p[0] for p in points if isnum(p[0])]
    if not vals or width < 5:
        return _na(width), None, None
    lo = min(vals) if lo is None else lo
    hi = max(vals) if hi is None else hi
    if hi <= lo:
        return _na(width), lo, hi
    cells = [("-" if TH.ascii else "─", TH.style("border"))] * width
    for v, g, role in points:
        if isnum(v):
            i = int(min(1.0, max(0.0, (v - lo) / (hi - lo))) * (width - 1) + 0.5)
            cells[i] = (g, TH.style(role, bold=True))
    t = Text(no_wrap=True, overflow="crop")
    for ch, st in cells:
        t.append(ch, style=st)
    return t, lo, hi


def seg_bar(parts, width):
    """Proportional segments [(count, role)] summing to exactly `width` cells (largest remainder)."""
    total = sum(max(0, n) for n, _ in parts)
    if total <= 0 or width <= 0:
        return tx("·" * max(width, 0), "muted", dim=True)
    raw = [max(0, n) * width / total for n, _ in parts]
    cells = [int(r) for r in raw]
    order = sorted(range(len(parts)), key=lambda i: -(raw[i] - cells[i]))
    for i in order[: width - sum(cells)]:
        cells[i] += 1
    t = Text(no_wrap=True, overflow="crop")
    for (n, role), c in zip(parts, cells):
        t.append(("#" if TH.ascii else "█") * c, style=TH.style(role))
    return t


def factor_strip(factors, order, zscale=2.0):
    """One glyph per factor, colored by z: ▁..█ height = |z|/zscale (clamped), green z>0, red z<0, dim ~0."""
    t = Text(no_wrap=True, overflow="crop")
    chars = SPARK_ASCII if TH.ascii else SPARK
    for k in order:
        z = (factors or {}).get(k)
        if not isnum(z):
            t.append("·", style=TH.style("muted", dim=True))
            continue
        h = chars[min(7, int(min(1.0, abs(z) / zscale) * 7 + 0.5))]
        t.append(h, style=TH.style(sgn_role(z) if abs(z) >= 0.05 else "muted"))
    return t


# =============================================================== 3. decorative effects (pure functions of time)
FPS_MAX = 12


def _h(*a):
    return zlib.crc32(repr(a).encode()) & 0xFFFFFFFF


def lerp_hex(a, b, f):
    a, b = a.lstrip("#"), b.lstrip("#")
    ca = [int(a[i:i + 2], 16) for i in (0, 2, 4)]
    cb = [int(b[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{int(round(x + (y - x) * f)):02x}" for x, y in zip(ca, cb))


# ---- Claude Code-style motifs: spinner glyph cycle, verb rotation, shimmer sweep (all decorative, time-driven)
SPINNER = "·✢✳✶✻✽✻✶✳✢"          # glyph cycle used by Claude Code's status line (there and back)
SPINNER_ASCII = "|/-\\"
GRADIENT = ["#8b5cf6", "#a78bfa", "#c084fc", "#e879f9"]   # purple -> violet -> pink


def spinner_glyph(t, rate=8.0):
    sp = term.spinner_set(TH.tier)
    return sp[int(max(t, 0.0) * rate) % len(sp)]


def grad_at(f, stops=None):
    """Smooth multi-stop color at fraction f in [0, 1] (truecolor interpolation)."""
    stops = stops or (MONO_GRAD if TH.name == "mono" else GRADIENT)
    f = min(1.0, max(0.0, f)) * (len(stops) - 1)
    k = min(int(f), len(stops) - 2)
    return lerp_hex(stops[k], stops[k + 1], f - k)


MONO_GRAD = ["#808080", "#a0a0a0", "#c0c0c0", "#e0e0e0"]


def sweep_period(n, speed=16.0, lead=8):
    return (n + 2 * lead) / speed


def sweep_center(n, t, speed=16.0, lead=8, once=False):
    """Center (in character units) of the bright band at time t: enters from the left, leaves right.
    Loops unless once=True (then it stays past the right edge after one pass)."""
    if once:
        return min(t * speed, n + 2 * lead) - lead if t >= 0 else -lead
    return (t * speed) % (n + 2 * lead) - lead


def shimmer_colors(n, t, base=None, hi="#fbf3ff", speed=16.0, width=3.5, once=False):
    """Per-character colors: static gradient base lightened by a gaussian band sweeping left to right with smooth
    color interpolation. once=True: a single pass, then plain base colors."""
    c = sweep_center(n, t, speed, once=once)
    out = []
    for i in range(n):
        b = base[i] if base else grad_at(i / max(1, n - 1))
        k = math.exp(-(((i - c) / width) ** 2))
        out.append(lerp_hex(b, hi, 0.85 * k))
    return out


def shimmer_text(text, t, bold=True, speed=16.0, width=3.5, once=False, role=None):
    """role: static base color role (default: the purple gradient)."""
    out = Text(no_wrap=True, overflow="crop")
    if not TH.color:
        out.append(text, style="bold" if bold else "")
        return out
    base = [TH.hex(role)] * len(text) if role else None
    for ch, col in zip(text, shimmer_colors(len(text), t, base, speed=speed, width=width, once=once)):
        out.append(ch, style=("bold " if bold else "") + col)
    return out


def gradient_text(text, bold=True):
    out = Text(no_wrap=True, overflow="crop")
    for i, ch in enumerate(text):
        out.append(ch, style=(("bold " if bold else "") + grad_at(i / max(1, len(text) - 1))) if TH.color else ("bold" if bold else ""))
    return out


def title_row(title, state, width, t=0.0, seed=1, anim=False, sync_t0=None):
    """Panel header rule: `<glyph> TITLE [STALE] ──────`. Static `◆`; the Claude Code spinner glyph and a looping shimmer
    only while loading; one shimmer pass when data lands. No random glyphs. Decorative text, no data values."""
    glyph = {"ok": "◆", "stale": "◇", "error": "✕"}.get(state, "·")
    if TH.ascii:
        glyph = {"ok": "*", "stale": "o", "error": "x"}.get(state, spinner_glyph(t))
    elif state == "loading" and anim:
        glyph = spinner_glyph(t)
    role = {"ok": "bright", "stale": "warn", "error": "down"}.get(state, "accent")
    if state == "loading" and anim:
        head_t = shimmer_text(title, t, speed=14.0, role="muted")
    elif anim and sync_t0 is not None and 0 <= t - sync_t0 < sweep_period(len(title), 22.0):
        head_t = shimmer_text(title, t - sync_t0, speed=22.0, once=True, role="bright")
    else:
        head_t = tx(title, "bright", bold=True)
    tag = tx("  STALE", "warn", bold=True) if state == "stale" else (tx("  FAILED", "down", bold=True) if state == "error" else Text(""))
    left = cat((glyph, role, True), " ", head_t, tag, " ")
    if TH.color:
        left.stylize("on " + TH.hex("raised"))                       # title as a tag block, then the rule
    n = max(0, width - len(left.plain))
    heavy = min(2, n)
    if TH.ascii:
        rule = cat(("=" * heavy, "accent", True), ("-" * (n - heavy), "border"))
    else:
        rule = cat(("━" * heavy, "accent", True), ("─" * (n - heavy), "border"))
    return cat(left, rule)


# ---- braille / half-block canvas (2x4 dots per cell; falls back to half blocks, then ASCII)
BRAILLE_BITS = {(0, 0): 0x01, (0, 1): 0x02, (0, 2): 0x04, (1, 0): 0x08, (1, 1): 0x10, (1, 2): 0x20, (0, 3): 0x40, (1, 3): 0x80}


def canvas_mode():
    if TH.ascii:
        return "ascii"
    return "braille" if term.braille_ok(TH.tier) else "half"


class Canvas:
    """Dot canvas. Layers are named point sets; render() resolves one color per cell by layer priority.
    braille: 2x4 dots/cell, half: 1x2 (▀▄█), ascii: 1x1. Pure and deterministic."""
    DIMS = {"braille": (2, 4), "half": (1, 2), "ascii": (1, 1)}

    def __init__(self, cols, rows, mode=None):
        self.cols, self.rows = cols, rows
        self.mode = mode or canvas_mode()
        self.px, self.py = self.DIMS[self.mode]
        self.W, self.H = cols * self.px, rows * self.py
        self.layers = {}
        self.ascii_ch = {}                           # layer -> glyph on the ascii canvas (multi-line charts)

    def dot(self, layer, x, y):
        if 0 <= x < self.W and 0 <= y < self.H:
            self.layers.setdefault(layer, set()).add((int(x), int(y)))

    def line(self, layer, x0, y0, x1, y1, step=1):
        x0, y0, x1, y1 = int(round(x0)), int(round(y0)), int(round(x1)), int(round(y1))
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err, k = dx + dy, 0
        while True:
            if k % step == 0:
                self.dot(layer, x0, y0)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy
            k += 1

    def vspan(self, layer, x, y0, y1, pattern=None):
        a, b = sorted((int(round(y0)), int(round(y1))))
        for y in range(max(a, 0), min(b, self.H - 1) + 1):
            if pattern is None or pattern(x, y):
                self.dot(layer, x, y)

    def render(self, order, style_of, fills=(), fill_hex=None):
        """order: layers high -> low priority. style_of(layer, cell_x) -> rich style string. Returns list[Text].
        fills: layers painted as solid half-block fills (fg/bg truecolor) instead of dots, drawn under dot layers;
        fill_hex(layer, cell_x) -> '#rrggbb'. Fills need color and a non-ASCII canvas, else they fall back to dots."""
        use_fill = bool(fills) and TH.color and self.mode != "ascii" and fill_hex is not None
        hs = max(1, self.py // 2)
        cells, cov = {}, {}
        for li, layer in enumerate(order):
            isf = use_fill and layer in fills
            for (x, y) in self.layers.get(layer, ()):
                c = (x // self.px, y // self.py)
                if isf:
                    cov.setdefault(c, [{}, {}])[(y % self.py) // hs].setdefault(layer, li)
                else:
                    cells.setdefault(c, {}).setdefault(li, []).append((x % self.px, y % self.py))
        out = []
        for cy in range(self.rows):
            line = Text(no_wrap=True, overflow="crop")
            for cx in range(self.cols):
                c, f = cells.get((cx, cy)), cov.get((cx, cy))
                if not c and not f:
                    line.append(" ")
                    continue
                cols_ = []
                if f:
                    for half in f:
                        cols_.append(fill_hex(min(half, key=half.get), cx) if half else None)
                if not c:
                    top, bot = cols_
                    if top and bot and top == bot:
                        line.append("█", style=top)
                    elif top and bot:
                        line.append("▀", style=f"{top} on {bot}")
                    elif top:
                        line.append("▀", style=top)
                    else:
                        line.append("▄", style=bot)
                    continue
                topl = order[min(c)]
                pts = {p for v in c.values() for p in v}
                if self.mode == "braille":
                    ch = chr(0x2800 + sum(BRAILLE_BITS[p] for p in pts))
                elif self.mode == "half":
                    up, lo = (0, 0) in pts, (0, 1) in pts
                    ch = "█" if up and lo else ("▀" if up else "▄")
                else:
                    ch = self.ascii_ch.get(topl) or {"median": "=", "hist": "*", "core": "#", "mid": "+", "outer": ".", "diag": ".", "pt": "o"}.get(topl, ":")
                st = style_of(topl, cx)
                if f and any(cols_):
                    have = [x for x in cols_ if x]
                    st += " on " + (have[0] if len(have) == 1 or have[0] == have[-1] else lerp_hex(have[0], have[1], 0.5))
                line.append(ch, style=st)
            out.append(line)
        return out


# ---- forecast cone (FORECAST tab, HOME risk panel)
CONE_FILL = {"full": " ▁▂▃▄▅▆▇█", "blocks": " ▁▂▃▄▅▆▇█"}          # k/8 of the cell filled from the bottom
CONE_PATH_KEYS = ("p05", "p25", "p50", "p75", "p95")


def cone_ramp():
    """The one purple ramp of the forecast (cone bands and probability strip): three tints from near-background to the
    accent, all mixed from the palette's own bg and accent. tail = outside p05-p95 (strip only), outer = p05-p95, inner = p25-p75."""
    bg, ac = TH.hex("bg"), TH.hex("accent")
    return {"tail": lerp_hex(bg, ac, 0.16), "outer": lerp_hex(bg, ac, 0.36), "inner": lerp_hex(bg, ac, 0.68)}


def cone_paths(fan, price, quant, h):
    """Quantile paths, one value per day from day 0 (= last close) to the horizon: -> (paths, n_days, source).
    source 'fan' = the model's own per-day quantiles (day 0 prepended); 'sqrt-time' = only the horizon quantiles exist, so each
    path is price + (q_h - price) * sqrt(day / h), the diffusion scaling, and nothing finer is claimed; None = no usable data."""
    if fan and all(isinstance(fan.get(k), list) and fan[k] and all(isnum(v) for v in fan[k]) for k in CONE_PATH_KEYS) and isnum(price):
        n = min(len(fan[k]) for k in CONE_PATH_KEYS)
        paths = {k: [price] + list(fan[k][:n]) for k in CONE_PATH_KEYS}
        return paths, n, "fan"
    if quant and isnum(price) and all(isnum(quant.get(k)) for k in CONE_PATH_KEYS):
        n = max(1, int(h or 21))
        return {k: [price + (quant[k] - price) * math.sqrt(d / n) for d in range(n + 1)] for k in CONE_PATH_KEYS}, n, "sqrt-time"
    return None, int(h or 21), None


def _at_day(arr, day):
    day = min(max(day, 0.0), len(arr) - 1.0)
    i = min(int(day), len(arr) - 2)
    return arr[i] + (arr[i + 1] - arr[i]) * (day - i)


def _rebin_mass(edges, counts, a, b):
    """Histogram mass between a and b (uniform inside each bin); a < b in the same unit as edges."""
    m = 0.0
    for e0, e1, c in zip(edges, edges[1:], counts):
        ov = min(b, e1) - max(a, e0)
        if ov > 0 and e1 > e0:
            m += c * ov / (e1 - e0)
    return m


def _cone_cell(t8):
    """Eight sub-rows of one cell (index 0 = bottom, values 0 none / 1 outer / 2 inner) -> (k, bottom, top): the cell is drawn as
    the lower k/8 in `bottom` and the rest in `top` (None = pane background), choosing the split with the fewest wrong sub-rows."""
    def mode(xs):
        xs = [x for x in xs if x]
        return max(set(xs), key=xs.count) if xs else None
    best = None
    for k in (8, 0, 4, 2, 6, 1, 3, 5, 7):
        b, t = mode(t8[:k]), mode(t8[k:])
        err = sum(1 for x in t8[:k] if x != (b or 0)) + sum(1 for x in t8[k:] if x != (t or 0))
        if best is None or err < best[0]:
            best = (err, k, b, t)
    return best[1:]


def cone_chart(hist, fan, price, quant, h, width, rows, dim=False, density=None, qpct=None, probs=None, compact=False, cursor=None):
    """Forecast cone: braille price history, braille median into the horizon, p05-p95 and p25-p75 bands filled at 1/8-cell
    vertical resolution in one purple ramp, nice-tick y axis, today / +Nd x axis, right-edge labels (p95 / p50 / p05 with % vs last,
    dotted -10% / -20% levels inside the y range) and, when `density` allows and the width is there, a probability strip: the
    horizon return density on the SAME y scale with the tail probabilities. Returns (lines, meta); lines = `rows` plot rows,
    the x axis and its labels. hist: closes oldest first; fan: {days, p05..p95} or None; quant/qpct: horizon quantiles (price / %);
    probs: {'up', 'd10', 'd20'} percent (None = not drawn). compact (HOME): no strip, no tail labels."""
    mode, color, tier = canvas_mode(), TH.color, TH.tier
    hres, vres = {"braille": (2, 4), "half": (1, 2), "ascii": (1, 1)}[mode]
    hist = [x for x in (hist or []) if isnum(x)][-46:]
    nh = len(hist)
    paths, H, src = cone_paths(fan, price, quant, h)
    vals = list(hist) + ([price] if isnum(price) else [])
    if paths:
        vals += paths["p05"] + paths["p95"]
    if not vals:
        return [cat(("n/a", "muted", False, True))], {"rows": rows, "cols": 0, "source": None}
    lo, hi = chartkit._y_range(vals)
    span = hi - lo
    ph = max(4, rows)
    R = ph * vres
    ticks, step, dec = chartkit.nice_ticks(lo, hi, max(2, ph // 3))

    def row_of(p):
        return ph - 1 - min(max(int(math.floor((p - lo) / span * ph)), 0), ph - 1)

    tick_rows = {}
    for t in ticks:
        tick_rows.setdefault(row_of(t), t)
    tlabels = {r: f"{t:,.{dec}f}" for r, t in tick_rows.items()}
    lw = max(len(s) for s in tlabels.values()) if tlabels else 4
    gut = lw + 2
    q = quant or {}
    have_q = paths is not None and all(isnum(q.get(k)) for k in CONE_PATH_KEYS)
    pct_of = lambda k: (qpct or {}).get(k) if isnum((qpct or {}).get(k)) else ((q[k] / price - 1) * 100 if isnum(price) and price else None)
    rlabels = []                                                  # (target row, text, role, bold, priority)
    if have_q:
        for k, role, pr in (("p50", "text", 0), ("p95", "bright", 1), ("p05", "bright", 1)):
            rlabels.append((row_of(q[k]), f"{k} {f_px(q[k])} {f_pct(pct_of(k), 1)}", role, k == "p50", pr))
    refs = []
    if isnum(price):
        for frac, name in ((0.9, "-10%"), (0.8, "-20%")):
            lv = price * frac
            if lo <= lv <= hi:
                refs.append((frac, name, lv, row_of(lv)))
                rlabels.append((row_of(lv), f"{name} {f_px(lv)}", "muted", False, 2))
    rw = (max(len(t[1]) for t in rlabels) + 2) if rlabels else 1
    probs = probs or {}
    slab = []                                                      # strip labels: (target row, text, key)
    le = "<=" if tier == "ascii" else "≤"
    if isnum(price):
        if isnum(probs.get("up")):
            slab.append((row_of(price), f"P(up) {f_lvl(probs['up'], 1)}", "up"))
        for key, name, frac in (("d10", f"P{le}-10%", 0.9), ("d20", f"P{le}-20%", 0.8)):
            if isnum(probs.get(key)) and lo <= price * frac <= hi:
                slab.append((row_of(price * frac), f"{name} {f_lvl(probs[key], 1)}", key))
    lbw = max([len(s[1]) for s in slab] + [12])
    dn_ok = bool(density and density.get("edges_pct") and density.get("counts") and isnum(price) and not compact)
    sw = 9
    cfgs = [(True, True), (True, False), (False, False)] if dn_ok else [(False, False)]
    for strip, slabs in cfgs:
        stripw = (1 + sw + (1 + lbw if slabs else 0)) if strip else 0
        pw = width - gut - rw - stripw
        if pw >= 34 or (strip, slabs) == cfgs[-1]:
            break
    if pw < 16:                                                    # absurdly narrow: drop the right labels
        rlabels, refs, rw = [], [], 1
        pw = max(8, width - gut - stripw)
    W = pw * hres
    n_all = max(1, (nh - 1) + H)
    ucol = lambda day: (day + max(nh - 1, 0)) / n_all * (pw - 1)          # day -> cell column (center), may be fractional
    dayc = lambda u: u / max(1, pw - 1) * n_all - max(nh - 1, 0)           # inverse
    ydot = lambda p: min(max(int(math.floor((p - lo) / span * R)), 0), R - 1)
    xdot = lambda u: min(W - 1, max(0, int(u * hres + hres / 2)))
    c_today = min(pw - 1, max(0, int(round(ucol(0)))))
    ramp = cone_ramp()
    bgx = TH.hex("bg")

    # ---- fills: per cell, the tier (0 none / 1 outer / 2 inner) of each of its 8 sub-rows
    fills, col_vals = {}, {}
    if paths:
        for c in range(pw):
            d = dayc(c)
            if d <= 0.0 or c <= c_today and d < 0.5:
                continue
            g = {k: _at_day(paths[k], d) for k in CONE_PATH_KEYS}
            col_vals[c] = g
            r_top, r_bot = row_of(g["p95"]), row_of(g["p05"])
            for r in range(r_top, r_bot + 1):
                t8 = []
                for s in range(8):
                    v = lo + ((ph - 1 - r) * 8 + s + 0.5) / (ph * 8) * span
                    t8.append(2 if g["p25"] <= v <= g["p75"] else (1 if g["p05"] <= v <= g["p95"] else 0))
                if any(t8):
                    fills[(r, c)] = t8

    # ---- line layers: (priority, hex, ascii glyph, dots)
    L = {"hist": [3, TH.hex("up" if (hist and hist[-1] >= hist[0]) else "down"), "*", set()],
         "ref": [1, TH.hex("muted") + " dim", "-", set()],
         "med": [4, TH.hex("text"), "=", set()]}
    if nh >= 2:
        prev = None
        for i, v in enumerate(hist):
            pt = (xdot(ucol(i - (nh - 1))), ydot(v))
            chartkit._seg(*(prev + pt), L["hist"][3]) if prev else L["hist"][3].add(pt)
            prev = pt
    if paths:
        prev = None
        for x in range(xdot(ucol(0)), W):
            d = max(0.0, dayc((x - hres / 2) / hres))
            pt = (x, ydot(_at_day(paths["p50"], d)))
            chartkit._seg(*(prev + pt), L["med"][3]) if prev else L["med"][3].add(pt)
            prev = pt
        for frac, name, lv, _ in refs:
            yy = ydot(lv)
            for x in range(xdot(ucol(0)) + 2 * hres, W, 2 * hres + (2 if hres == 2 else 0)):
                L["ref"][3].add((x, yy))
    lcell = {}
    for name, (prio, rgb, ach, dots) in L.items():
        for x, y in dots:
            if 0 <= x < W and 0 <= y < R:
                key = (ph - 1 - y // vres, x // hres)
                e = lcell.setdefault(key, {"mask": 0, "prio": -1, "rgb": None, "ach": " ", "subs": set()})
                sub = y % vres
                e["mask"] |= chartkit._BRL[x % 2][sub] if mode == "braille" else 0
                e["subs"].add(sub)
                if prio > e["prio"]:
                    e["prio"], e["rgb"], e["ach"] = prio, rgb, ach

    def fill_bg(t8):
        top = max(set(t8), key=t8.count)
        return ramp["inner" if top == 2 else "outer"] if top else None

    marker = "*" if tier == "ascii" else "◆"
    mrow = row_of(price) if isnum(price) else None
    cells = [[(" ", "")] * (gut + pw + rw + 0) for _ in range(ph)]
    shade = {1: "░", 2: "▒"} if tier != "ascii" else {1: ".", 2: ":"}
    for r in range(ph):
        row_cells = cells[r]
        for c in range(pw):
            t8 = fills.get((r, c))
            lc = lcell.get((r, c))
            ch, st = " ", ""
            if r == mrow and c == c_today:
                ch = marker
                st = _cs(TH.hex("text"), fill_bg(t8) if t8 else None, True)
            elif lc:
                if mode == "braille":
                    ch = chr(0x2800 + lc["mask"])
                elif mode == "half":
                    ch = "█" if len(lc["subs"]) > 1 else ("▀" if 1 in lc["subs"] else "▄")
                else:
                    ch = lc["ach"]
                st = _cs(lc["rgb"], fill_bg(t8) if (t8 and mode != "ascii") else None)
            elif t8:
                if tier == "ascii" or not color:
                    top = max(set(t8), key=t8.count)
                    ch = shade[top] if top else " "
                    st = _cs(ramp["inner" if top == 2 else "outer"], None) if (color and top) else ""
                else:
                    k, b, t = _cone_cell(t8)
                    cb, ct = (ramp["inner" if b == 2 else "outer"] if b else None), (ramp["inner" if t == 2 else "outer"] if t else None)
                    if k in (0, 8) or cb == ct:
                        col = cb or ct
                        ch, st = (" ", _cs(None, col)) if col else (" ", "")
                    elif cb is None:
                        ch, st = CONE_FILL[tier][k], _cs(bgx, ct)
                    else:
                        ch, st = CONE_FILL[tier][k], _cs(cb, ct)
            elif r in tlabels and c % 2 == 0:
                ch, st = ("." if tier == "ascii" else "·"), _cs(TH.hex("muted") + " dim", None)
            row_cells[gut + c] = (ch, st)
        if r in tlabels:
            lab = tlabels[r]
            for i, chx in enumerate(lab):
                row_cells[lw - len(lab) + i] = (chx, _cs(TH.hex("muted"), None))
        row_cells[lw + 1] = (("┤" if r in tlabels else "│") if tier != "ascii" else ("+" if r in tlabels else "|"), _cs(TH.hex("muted"), None))

    # ---- right-edge labels (nudged off each other by at most two rows; a reference label is dropped rather than moved far)
    used = set()
    meta_labels = []
    for tr, text, role, bold, pr in sorted(rlabels, key=lambda x: x[4]):
        for sh in (0, 1, -1) + ((2, -2) if pr < 2 else ()):
            rr = tr + sh
            if 0 <= rr < ph and rr not in used:
                used.add(rr)
                for i, chx in enumerate(text):
                    cells[rr][gut + pw + 1 + i] = (chx, _cs(TH.hex(role) + (" dim" if role == "muted" else ""), None, bold))
                meta_labels.append((rr, text))
                break

    # ---- probability strip
    strip_rows, p_unplaced = [], []
    if strip:
        sx = gut + pw + rw
        for i in range(ph):
            cells[i] = cells[i] + [(" ", "")] * (1 + sw + (1 + lbw if slabs else 0))
        dens = []
        edges, counts = density["edges_pct"], density["counts"]
        for r in range(ph):
            pb, pt_ = lo + (ph - 1 - r) / ph * span, lo + (ph - r) / ph * span
            dens.append(_rebin_mass(edges, counts, (pb / price - 1) * 100, (pt_ / price - 1) * 100))
        top = max(dens) or 1.0
        for r in range(ph):
            cells[r][sx] = (("│" if tier != "ascii" else "|"), _cs(TH.hex("muted"), None))
            n8 = int(round(dens[r] / top * sw * 8))
            pc = lo + (ph - 1 - r + 0.5) / ph * span
            if have_q:
                tier_c = ramp["inner"] if q["p25"] <= pc <= q["p75"] else (ramp["outer"] if q["p05"] <= pc <= q["p95"] else ramp["tail"])
            else:
                tier_c = ramp["outer"]
            full, part = divmod(n8, 8)
            for i in range(sw):
                if i < full:
                    cells[r][sx + 1 + i] = ("#" if tier == "ascii" else "█", _cs(tier_c, None))
                elif i == full and part:
                    cells[r][sx + 1 + i] = ("+" if tier == "ascii" else BAR_PART[part], _cs(tier_c, None))
            strip_rows.append(n8)
        if slabs:
            used_s = set()
            for tr, text, key in slab:
                for sh in (0, 1, -1):
                    rr = tr + sh
                    if 0 <= rr < ph and rr not in used_s:
                        used_s.add(rr)
                        role = {"up": "text", "d10": "warn", "d20": "down"}[key]
                        for i, chx in enumerate(text):
                            cells[rr][sx + 2 + sw + i] = (chx, _cs(TH.hex(role), None))
                        break
                else:
                    p_unplaced.append(text)
        else:
            p_unplaced = [s[1] for s in slab]
    else:
        p_unplaced = [s[1] for s in slab]
    for key, name in (("d10", f"P{le}-10%"), ("d20", f"P{le}-20%")):                  # labels whose level is off the y range
        if isnum(probs.get(key)) and not any(s[2] == key for s in slab):
            p_unplaced.append(f"{name} {f_lvl(probs[key], 1)}")
    if isnum(probs.get("up")) and not any(s[2] == "up" for s in slab):
        p_unplaced.insert(0, f"P(up) {f_lvl(probs['up'], 1)}")
    p_unplaced = list(dict.fromkeys(p_unplaced))

    # ---- x axis + labels
    total = gut + pw + rw + (len(cells[0]) - (gut + pw + rw))
    ax_cells = [(" ", "")] * total
    lab_cells = [(" ", "")] * total
    hz, corner, tk, cross = ("-", "+", "+", "+") if tier == "ascii" else ("─", "└", "┬", "┼")
    ax_cells[lw + 1] = (corner, _cs(TH.hex("muted"), None))
    for c in range(pw):
        ax_cells[gut + c] = (hz, _cs(TH.hex("muted"), None))
    want = [(0, "today", 0)]
    fstep = 5 if H >= 10 else 1
    d_ = fstep
    while d_ < H - 1:
        want.append((d_, f"+{d_}d", 2))
        d_ += fstep
    want.append((H, f"+{H}d", 1))
    hstep = 10 if nh <= 60 else 20
    d_ = hstep
    while nh and d_ <= nh - 1:
        want.append((-d_, f"-{d_}d", 3))
        d_ += hstep
    taken, ticks_x = [], []
    for day, text, pr in sorted(want, key=lambda x: x[2]):
        c = min(pw - 1, max(0, int(round(ucol(day)))))
        if nh < 2 and day < 0:
            continue
        a = min(max(0, c - len(text) // 2), pw + rw - len(text))
        if day == H:
            a = min(a, pw - len(text)) if pr == 1 else a
        if any(not (a + len(text) + 2 <= x0 or a >= x1 + 2) for x0, x1 in taken):
            continue
        taken.append((a, a + len(text) - 1))
        ticks_x.append((day, c, text))
        ax_cells[gut + c] = (cross if day == 0 else tk, _cs(TH.hex("muted"), None))
        for i, chx in enumerate(text):
            lab_cells[gut + a + i] = (chx, _cs(TH.hex("text" if day == 0 else "muted"), None, day == 0))
    if strip:
        sx = gut + pw + rw
        ax_cells[sx] = (corner, _cs(TH.hex("muted"), None))
        for i in range(sw):
            ax_cells[sx + 1 + i] = (hz, _cs(TH.hex("muted"), None))
        for i, chx in enumerate(f"+{H}d"):
            lab_cells[sx + 1 + i] = (chx, _cs(TH.hex("muted"), None))
    ccol = None
    if cursor is not None and paths:                              # crosshair: a dotted column in the blank cells + a marker on the axis
        cday = min(max(int(cursor), -(nh - 1)), H)
        ccol = min(pw - 1, max(0, int(round(ucol(cday)))))
        vch = "┆" if tier != "ascii" else ":"
        for r in range(ph):
            if cells[r][gut + ccol] == (" ", ""):
                cells[r][gut + ccol] = (vch, _cs(TH.hex("muted"), None))
        ax_cells[gut + ccol] = ("▲" if tier != "ascii" else "^", _cs(TH.hex("bright"), None, True))
    lines = [_cells_text(rc) for rc in cells] + [_cells_text(ax_cells), _cells_text(lab_cells)]
    meta = {"cursor_col": ccol, "lo": lo, "hi": hi, "rows": ph, "cols": pw, "gutter": gut, "mode": mode, "tier": tier, "row_of": row_of, "ticks": [(r, tick_rows[r], tlabels[r]) for r in sorted(tick_rows)],
            "col_vals": col_vals, "source": src, "days": H, "c_today": c_today, "marker_row": mrow, "labels": meta_labels, "strip": strip, "strip_cols": sw if strip else 0,
            "strip_levels": strip_rows, "p_unplaced": p_unplaced, "ramp": ramp, "refs": [(n, lv, rr) for _, n, lv, rr in refs], "x_ticks": ticks_x, "width": total, "label_w": rw}
    return lines, meta


def _cs(fg, bg=None, bold=False):
    if not TH.color:
        return "bold" if bold else ""
    parts = (["bold"] if bold else []) + ([fg] if fg else []) + (["on " + bg] if bg else [])
    return " ".join(parts)


def _cells_text(cells):
    cells = list(cells)
    while cells and cells[-1] == (" ", ""):                 # trailing blanks only; a space with a background is a band cell
        cells.pop()
    t = Text(no_wrap=True, overflow="crop")
    buf, cur = [], None
    for ch, st in cells:
        if st != cur and buf:
            t.append("".join(buf), style=cur or None)
            buf = []
        cur = st
        buf.append(ch)
    if buf:
        t.append("".join(buf), style=cur or None)
    return t


# =============================================================== 4. data feeds
class FeedError(Exception):
    pass


CHART_RANGES = [("d", "1d", "5m"), ("w", "5d", "15m"), ("m", "1mo", "1d"), ("t", "3mo", "1d"), ("h", "6mo", "1d"), ("y", "1y", "1d"), ("u", "2y", "1d"), ("f", "5y", "1wk")]   # key, Yahoo range, bar interval
CHART_RANGE_LABEL = {"1d": "1D", "5d": "5D", "1mo": "1M", "3mo": "3M", "6mo": "6M", "1y": "1Y", "2y": "2Y", "5y": "5Y"}
CHART_WARM = {"1d": ("5d", "5m"), "5d": ("1mo", "15m"), "1mo": ("1y", "1d"), "3mo": ("2y", "1d"), "6mo": ("2y", "1d"), "1y": ("5y", "1d"), "2y": ("5y", "1d")}   # longer series: SMA warm-up only
CHART_STYLES = ["line", "area", "candle"]
CHART_SMA = [(), (20,), (20, 50), (20, 50, 200)]
TIMEOUTS = {"chart": 25, "cmp": 25, "series": 30, "pos": 45, "markets": 10, "read": 45, "cftc": 30, "short": 30, "insider": 45, "13f": 45, "congress": 45, "forecast": 45,
            "scorecard": 150, "verify": 150, "screen": 300, "rank": 300, "news": 15, "s1": 25, "arms": 15, "hist": 20, "ledger": 30}
DEFAULT_TIMEOUT = 10
SLOW = {"cftc": 6, "short": 6, "13f": 12, "congress": 6, "insider": 6, "scorecard": 30, "verify": 30, "screen": 12, "rank": 12,
        "forecast": 3, "hist": 3, "ledger": 12}       # refresh multiplier: slow-moving sources are refetched less often
SHORT_SYMS = ["SPY", "QQQ", "NVDA", "TSLA"]
COLD_FEEDS = {"screen", "rank", "scorecard", "verify"}      # minutes-long on a cold cache: a timeout means "still loading", never an error


def feed_hint(msg):
    """One-line fix for a failed feed, from its message (host / HTTP status / reason as core.MTError words them)."""
    m = (msg or "").lower()
    if "sec.gov" in m and ("403" in m or "429" in m):
        return "SEC blocks anonymous clients: run  mosaic config contact you@example.com"
    if "429" in m or "rate limited" in m:
        return "rate limited by the source: wait a minute, then refresh"
    if "dns failure" in m or "connection failed" in m or "tls error" in m or "reaching" in m:
        return "no route to the source: check internet / VPN / proxy, then  mosaic doctor"
    if "timeout" in m:
        return "source is slow: refresh, or run  mosaic doctor"
    if "pdf text extractor" in m:
        return "congress needs a PDF reader: pip install pypdf  (or install poppler)"
    if "http 5" in m:
        return "source is down or busy: retry later"
    if "http 403" in m or "http 401" in m:
        return "source refused the request: try later, check VPN/proxy"
    if "not available" in m:
        return "this mt build lacks that command: reinstall (run the installer again)"
    return None


def feeds_lines(store, width):
    """FEEDS section for `--once`: every failed feed with its reason and a hint; slow cold feeds as loading."""
    bad = [p for p in store.values() if p.error]
    slow = [p for p in store.values() if p.slow and p.error is None]
    if not bad and not slow:
        return []
    ok = sum(1 for p in store.values() if p.data is not None and not p.error)
    out = [Text(""), cat(("FEEDS ", "muted", True), (f"{ok} ok  {len(bad)} failed" + (f"  {len(slow)} loading" if slow else ""), "down" if bad else "muted"))]
    for p in bad:
        out.append(cat(("  x " if TH.ascii else "  \u2715 ", "down"), (f"{p.key:<12}", "bright"), (trunc(p.error, max(10, width - 18)), "down")))
        h = feed_hint(p.error)
        if h:
            out.append(cat(("      -> ", "muted"), (trunc(h, max(10, width - 10)), "muted")))
    for p in slow:
        out.append(cat(("  ~ ", "accent"), (f"{p.key:<12}", "bright"), ("still loading (cold cache, first run takes minutes); " + trunc(p.slow, 40), "muted")))
    return out


def feed_args(key):
    name, _, p = key.partition(":")
    return {"macro": ["macro"], "rates": ["rates"], "cal": ["cal", "--days", "14"], "news": ["news", "-n", "16"],
            "s1": ["s1"], "arms": ["arms"], "cftc": ["cftc"], "short": ["short", *SHORT_SYMS],
            "insider": ["insider", p or "NVDA", "--days", "180"], "13f": ["13f", p or "berkshire", "--top", "12"],
            "congress": ["congress", "--days", "45"], "forecast": ["forecast", p or "QQQ"],
            "scorecard": ["scorecard"], "verify": ["verify"], "screen": ["screen"], "rank": ["rank", "--top", str(RANK_TOP)],
            "hist": ["hist", p or "QQQ", "--range", "6mo", "-n", "70"], "ledger": ["forecast", "score"], "pos": ["pos"],
            "read": ["read", "--market"] if p in ("", "market") else ["read", p]}.get(name)


def fixture_path(key):
    return FIXDIR / (re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_") + ".json")


def load_fixture(key):
    p = fixture_path(key)
    if not p.exists():
        if key.startswith("chart:"):
            return demo_chart(key)             # deterministic synthetic series for any symbol/range (--demo only)
        if key.startswith("cmp:"):
            return demo_cmp()
        if key.startswith("series:"):
            return demo_series()
        raise FeedError(f"no --demo fixture for {key}")
    return json.loads(p.read_text(encoding="utf-8-sig"))


# ---- demo chart series: deterministic, seeded by the symbol, anchored to the markets fixture (--demo only, labelled as such)
def _bdays(end, n):
    out, d = [], end
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out[::-1]


def _demo_daily(sym, price, lo52, hi52, n=1260, end=dt.date(2026, 12, 3), prev=None):
    """n daily bars ending `end` at exactly `price`; the last 252 span the 52-week low..high."""
    import random
    rnd = random.Random(zlib.crc32(sym.encode()))
    vol = 0.011 if hi52 / max(lo52, 1e-9) < 2.2 else 0.022
    lp, x = [], 0.0
    for _ in range(n):
        x += rnd.gauss(0.0004, vol)
        lp.append(x)
    u_t = math.log(price / lo52) / math.log(hi52 / lo52) if hi52 > lo52 and lo52 > 0 else 0.5

    def mapped(a_):
        t = [v + a_ * i / (n - 1) for i, v in enumerate(lp)]
        yr = t[-252:]
        lo_, hi_ = min(yr), max(yr)
        return t, lo_, (hi_ - lo_) or 1.0
    lo_a, hi_a = -4.0, 4.0                                  # tilt that puts the last close at the right place inside the 52w range
    for _ in range(50):
        mid = (lo_a + hi_a) / 2
        t, lo_, span = mapped(mid)
        if (t[-1] - lo_) / span < u_t:
            lo_a = mid
        else:
            hi_a = mid
    t, lo_, span = mapped((lo_a + hi_a) / 2)
    px = [lo52 * (hi52 / lo52) ** ((v - lo_) / span) for v in t]
    sc = price / px[-1]
    px = [v * sc for v in px]
    ref, walk = px[n - 252], 0.0
    for i in range(n - 253, -1, -1):                        # the years before the 52-week window: a separate seeded walk, lower in the past
        walk += rnd.gauss(-0.0004, vol)
        px[i] = ref * math.exp(walk)
    if prev:                                                # yesterday's close = today's price - day change, eased in over 15 bars
        f = prev / px[-2]
        for i in range(n - 16, n - 1):
            px[i] *= 1 + (f - 1) * (i - (n - 16)) / 14
    bars = []
    for i, (d, c) in enumerate(zip(_bdays(end, n), px)):
        prev = px[i - 1] if i else c
        o = prev * (1 + rnd.gauss(0, vol * 0.35))
        hi = max(o, c) * (1 + abs(rnd.gauss(0, vol * 0.45)))
        lo = min(o, c) * (1 - abs(rnd.gauss(0, vol * 0.45)))
        v = 4.0e7 * math.exp(rnd.gauss(0, 0.3)) * (1 + 25 * abs(c / prev - 1))
        bars.append([d.isoformat(), round(o, 2), round(hi, 2), round(lo, 2), round(c, 2), int(v)])
    return bars


def _demo_intraday(sym, daily, sessions, step_min):
    import random
    rnd = random.Random(zlib.crc32(f"{sym}:{step_min}".encode()))
    out = []
    for d_, o, h, l, c, v in daily[-sessions:]:
        n = 390 // step_min
        path = [o]
        for _ in range(n - 1):
            path.append(path[-1] + rnd.gauss(0, (h - l) * 0.12))
        shift = [(c - o) * (i + 1) / n - (path[-1] - o) * (i + 1) / n for i in range(n)]    # bridge to the close
        path = [p + (shift[i - 1] if i else 0) for i, p in enumerate(path)]
        span = max(path) - min(path) or 1.0
        path = [l + (p - min(path)) / span * (h - l) for p in path]
        path[0], path[-1] = o, c
        if c >= o:
            path[n // 3], path[(2 * n) // 3] = l, h
        else:
            path[n // 3], path[(2 * n) // 3] = h, l
        day = dt.datetime.fromisoformat(d_)
        t0 = day.replace(hour=9, minute=30)
        for i in range(n):
            a, b = path[i], path[i + 1] if i + 1 < n else path[i]
            hi, lo = max(a, b) + abs(rnd.gauss(0, (h - l) * 0.01)), min(a, b) - abs(rnd.gauss(0, (h - l) * 0.01))
            hi, lo = min(hi, h), max(lo, l)
            hi, lo = max(hi, a, b), min(lo, a, b)
            out.append([(t0 + dt.timedelta(minutes=i * step_min)).strftime("%Y-%m-%dT%H:%M:%S"), round(a, 2), round(hi, 2), round(lo, 2), round(b, 2), int(v / n * (0.5 + rnd.random()))])
    return out


def _demo_weekly(daily):
    out, cur = [], None
    for d_, o, h, l, c, v in daily:
        wk = dt.date.fromisoformat(d_).isocalendar()[:2]
        if cur is None or cur[0] != wk:
            if cur:
                out.append(cur[1])
            cur = [wk, [d_, o, h, l, c, v]]
        else:
            b = cur[1]
            b[2], b[3], b[4], b[5] = max(b[2], h), min(b[3], l), c, b[5] + v
    if cur:
        out.append(cur[1])
    return out


def demo_chart(key):
    """chart:SYM:RANGE -> the same JSON shape as the live feed, built from a seeded random walk (labelled DEMO)."""
    _, sym, rng = (key.split(":") + ["", "1y"])[:3]
    rows = {r["symbol"]: r for r in (load_fixture("markets").get("rows") or [])}
    q = rows.get(sym) or rows.get(sym.upper()) or {}
    price = q.get("price") or 100.0
    lo, hi = q.get("wk52_low") or price * 0.8, q.get("wk52_high") or price * 1.2
    daily = _demo_daily(sym, price, lo, hi, prev=q.get("prev_close"))
    iv = next((i for _, r, i in CHART_RANGES if r == rng), "1d")
    wr = CHART_WARM.get(rng)
    if rng == "1d":
        bars, warm = _demo_intraday(sym, daily, 1, 5), _demo_intraday(sym, daily, 5, 5)
    elif rng == "5d":
        bars, warm = _demo_intraday(sym, daily, 5, 15), _demo_intraday(sym, daily, 20, 15)
    elif rng == "1mo":
        bars, warm = daily[-21:], daily[-252:]
    elif rng in ("3mo", "6mo", "2y"):
        bars, warm = daily[-{"3mo": 63, "6mo": 126, "2y": 504}[rng]:], daily
    elif rng == "5y":
        bars, warm = _demo_weekly(daily), None
    else:
        bars, warm = daily[-252:], daily
    return {"symbol": sym, "range": rng, "interval": iv, "source": "DEMO synthetic series (seeded random walk, not market data)",
            "as_of": bars[-1][0][:16].replace("T", " "), "retrieved_utc": DEMO_NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "warnings": [],
            "cols": ["t", "o", "h", "l", "c", "v"], "bars": bars, "warm": warm}


def demo_cmp():
    """cmp:3mo demo feed: the five comparison symbols as seeded random walks anchored to the markets fixture (last close = its price,
    first close of the window = price / (1 + its 3M return)), so the chart agrees with the watchlist's 3M column. Labelled DEMO."""
    rows = {r["symbol"]: r for r in (load_fixture("markets").get("rows") or [])}
    end = dt.date(2026, 12, 3)
    start = (end - dt.timedelta(days=CMP_DAYS)).isoformat()
    series = {}
    for sym in CMP_SYMS:
        q = rows.get(sym) or {}
        price = q.get("price") or 100.0
        daily = _demo_daily(sym, price, q.get("wk52_low") or price * 0.8, q.get("wk52_high") or price * 1.2, prev=q.get("prev_close"))
        win = [(b[0], b[4]) for b in daily if b[0] >= start]
        r3 = q.get("ret_3m_pct")
        if isnum(r3) and len(win) > 2:
            f0 = price / (1 + r3 / 100.0) / win[0][1]                     # first close -> price / (1 + 3M return), last close unchanged
            n = len(win) - 1
            win = [(t, round(c * math.exp(math.log(f0) * (1 - i / n)), 2)) for i, (t, c) in enumerate(win)]
        series[sym] = [[t, c] for t, c in win]
    return {"range": "3mo", "interval": "1d", "symbols": list(CMP_SYMS), "series": series, "source": "DEMO synthetic series (seeded random walk, not market data)",
            "as_of": end.isoformat(), "retrieved_utc": DEMO_NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "warnings": [],
            "price_basis": "split-adjusted close, NOT dividend-adjusted"}


def _cmp_inproc():
    """Live cmp:3mo feed: 3 months of daily closes per comparison symbol, fetched in parallel; a symbol that fails is a warning."""
    from . import market

    def one(sym):
        try:
            _, b = market.bars(sym, "3mo", "1d", ttl=120)
            return sym, [[x["t"].strftime("%Y-%m-%d"), x["c"]] for x in b if x.get("c") is not None], None
        except Exception as e:
            return sym, [], describe_exc(e)
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(one, CMP_SYMS))
    series = {s: v for s, v, _ in res if len(v) >= 2}
    if len(series) < 2:
        raise FeedError("; ".join(f"{s}: {e}" for s, _, e in res if e) or "not enough comparison data")
    last = max(v[-1][0] for v in series.values())
    return {"range": "3mo", "interval": "1d", "symbols": [s for s in CMP_SYMS if s in series], "series": series, "source": market.SRC, "as_of": last,
            "retrieved_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "warnings": [f"{s}: {e}" for s, _, e in res if e], "price_basis": "split-adjusted close, NOT dividend-adjusted"}


def demo_series():
    """series:1y demo feed: five key macro series as seeded walks ending at the macro fixture's latest values. Labelled DEMO."""
    import random
    m = load_fixture("macro")
    other = {o["series"]: o["value"] for o in m.get("rates_other", [])}
    ten = next((y["yield"] for y in m.get("yields", []) if y["tenor"] == "10y"), 4.5)
    end_v = {"T10Y2Y": (m.get("spreads", {}).get("2s10s", {}).get("bp") or 20.0) / 100.0, "DGS10": ten, "BAMLH0A0HYM2": other.get("BAMLH0A0HYM2", 3.4),
             "T10YIE": other.get("T10YIE", 2.2), "DFF": other.get("DFF", 4.0),
             "DFII10": round(ten - other.get("T10YIE", 2.2), 2), "VIXCLS": next((x["value"] for x in m.get("markets", []) if x.get("key") == "vix"), 18.0)}
    vol = {"T10Y2Y": 0.025, "DGS10": 0.045, "DFII10": 0.04, "BAMLH0A0HYM2": 0.035, "T10YIE": 0.018, "DFF": 0.004, "VIXCLS": 0.9}
    days = _bdays(dt.date(2026, 12, 3), 252)
    out = {}
    for sid, label, unit in SERIES_DEF:
        rnd = random.Random(zlib.crc32(sid.encode()))
        x, walk = 0.0, []
        for _ in days:
            x += rnd.gauss(0, vol[sid])
            walk.append(x)
        n = len(walk) - 1
        walk = [w - walk[-1] * i / n for i, w in enumerate(walk)]         # bridge: the series ends exactly at the fixture's latest value
        pts = [[d.isoformat(), round(end_v[sid] + w, 3)] for d, w in zip(days, walk)]
        out[sid] = {"label": label, "unit": unit, "pts": pts}
    return {"series": out, "source": "DEMO synthetic series (seeded random walk, not market data)", "as_of": days[-1].isoformat(),
            "retrieved_utc": DEMO_NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), "warnings": []}


def _series_inproc():
    """Live series:1y feed: the key FRED series over ~13 months, in parallel; a series that fails is a warning."""
    from . import macro
    since = (dt.date.today() - dt.timedelta(days=400)).isoformat()

    def one(item):
        sid, label, unit = item
        try:
            return sid, label, unit, macro.fred_series(sid, since), None
        except Exception as e:
            return sid, label, unit, [], describe_exc(e)
    with ThreadPoolExecutor(5) as ex:
        res = list(ex.map(one, SERIES_DEF))
    series = {sid: {"label": lb, "unit": un, "pts": [[d, v] for d, v in pts]} for sid, lb, un, pts, _ in res if len(pts) >= 2}
    if not series:
        raise FeedError("; ".join(f"{sid}: {e}" for sid, _, _, _, e in res if e) or "no FRED data")
    return {"series": series, "source": "FRED", "as_of": max(v["pts"][-1][0] for v in series.values()),
            "retrieved_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "warnings": [f"{sid}: {e}" for sid, _, _, _, e in res if e]}


def chart_bars_from(d):
    """Feed JSON -> (bars, warm) lists of chartkit dicts with datetime t."""
    def conv(rows):
        out = []
        for t, o, h, l, c, v in rows or []:
            out.append({"t": dt.datetime.fromisoformat(t), "o": o, "h": h, "l": l, "c": c, "v": v})
        return out
    return conv(d.get("bars")), (conv(d.get("warm")) if d.get("warm") else None)


def _chart_inproc(key):
    """Live chart feed: OHLCV bars (+ a longer series for SMA warm-up) straight from market.bars; JSON like demo_chart."""
    from . import market
    _, sym, rng = (key.split(":") + ["", "1y"])[:3]
    iv = next((i for _, r, i in CHART_RANGES if r == rng), "1d")
    wr = CHART_WARM.get(rng)

    def conv(b):
        fmt = "%Y-%m-%dT%H:%M:%S"
        return [[x["t"].strftime(fmt), x["o"], x["h"], x["l"], x["c"], x["v"]] for x in b if x.get("c") is not None]
    with ThreadPoolExecutor(2) as ex:
        f1 = ex.submit(market.bars, sym, rng, iv, 120)
        f2 = ex.submit(market.bars, sym, wr[0], wr[1], 300) if wr else None
        meta, b = f1.result()
        try:
            warm = conv(f2.result()[1]) if f2 else None
        except Exception:
            warm = None                                    # no warm-up: averages start inside the displayed range
    if len(b) < 2:
        raise FeedError(f"{sym}: not enough data")
    last = b[-1]["t"]
    intraday = iv not in ("1d", "1wk", "1mo")
    return {"symbol": meta.get("symbol") or sym, "range": rng, "interval": iv, "source": market.SRC,
            "as_of": last.strftime("%Y-%m-%d %H:%M" if intraday else "%Y-%m-%d"),
            "retrieved_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "warnings": [], "cols": ["t", "o", "h", "l", "c", "v"], "bars": conv(b), "warm": warm,
            "price_basis": "split-adjusted close, NOT dividend-adjusted"}


def _markets_inproc(timeout):
    from . import market
    watch = [s for s in market._load_watch() if market._norm(s) not in {market._norm(x) for x in MARKET_SYMS}]
    syms = MARKET_SYMS + watch[:6]

    def one(sym):
        q = market.quote_one(sym)
        if "error" not in q:
            try:
                _, b = market.bars(sym, "1y", "1d", ttl=30)
                q["spark"] = [x["c"] for x in b if x.get("c") is not None][-22:]
            except Exception:
                q["spark"] = []
        return q
    with ThreadPoolExecutor(8) as ex:
        rows = list(ex.map(one, syms))
    warns = [f"{r['symbol']}: {w}" for r in rows for w in (r.get("warnings") or [])]
    return {"rows": rows, "source": market.SRC, "retrieved_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "warnings": warns}


def describe_exc(e):
    """Real error text for display: FeedError/str as is, anything else `ExcType: message` (never a bare 'n/a')."""
    if isinstance(e, (str, FeedError)):
        return str(e)
    return f"{type(e).__name__}: {e}"


def mt_error_text(args, proc):
    """The real reason `python -m mt ARGS` produced no JSON: a 'failed to load' line (module import error) first, else the
    first stderr line that looks like an error, else the first stderr/stdout line, else the exit code."""
    lines = [ln.strip() for ln in (proc.stderr or "").splitlines() if ln.strip()]
    load = [ln for ln in lines if "failed to load" in ln]
    pick = load[0] if load else next((ln for ln in lines if re.search(r"error|exception|http|failed|timed out|not found|refused", ln, re.I)), None)
    if pick is None:
        out = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
        pick = lines[0] if lines else (out[0] if out else f"exit {proc.returncode}")
    more = f" (+{len(load) - 1} more module errors)" if len(load) > 1 else ""
    return trunc(f"mt {' '.join(args)}: {pick}{more}", 320)


def run_mt(args, timeout):
    """Run `python -m mt ARGS --json` and parse stdout. A non-zero exit with valid JSON (verify FAIL) is still data."""
    try:
        p = subprocess.run([sys.executable, "-m", "mt", *args, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=term.child_env(), stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise FeedError(f"timeout after {timeout}s")
    try:
        return json.loads(p.stdout)
    except ValueError:
        raise FeedError(mt_error_text(args, p))


def fetch_feed(key, demo=False):
    if demo:
        return load_fixture(key)
    name = key.split(":")[0]
    timeout = TIMEOUTS.get(name, DEFAULT_TIMEOUT)
    if name == "markets":
        with ThreadPoolExecutor(1) as ex:
            fut = ex.submit(_markets_inproc, timeout)
            try:
                return fut.result(timeout=timeout)
            except FutTimeout:
                raise FeedError(f"timeout after {timeout}s")
            except MTError as e:
                raise FeedError(str(e))
    if name in ("chart", "cmp", "series"):
        with ThreadPoolExecutor(1) as ex:
            fut = ex.submit({"chart": lambda: _chart_inproc(key), "cmp": _cmp_inproc, "series": _series_inproc}[name])
            try:
                return fut.result(timeout=timeout)
            except FutTimeout:
                raise FeedError(f"timeout after {timeout}s")
            except MTError as e:
                raise FeedError(str(e))
    args = feed_args(key)
    if args is None:
        raise FeedError(f"unknown feed {key}")
    return run_mt(args, timeout)


class Payload:
    """Latest result of one feed. data = last good data (kept across failed refreshes so it can be shown dimmed
    with the error, never silently); error = message of the most recent failed fetch (None when last fetch OK)."""

    def __init__(self, key):
        self.key, self.data, self.error, self.ok_ts, self.try_ts, self.version = key, None, None, None, None, 0
        self.slow = None        # message of a cold long feed (screen/scorecard/verify) that timed out: still loading, not an error

    def set_ok(self, data, now):
        self.data, self.error, self.slow, self.ok_ts, self.try_ts = data, None, None, now, now
        self.version += 1

    def set_err(self, err, now):
        msg = describe_exc(err)
        if self.key.split(":")[0] in COLD_FEEDS and msg.startswith("timeout"):
            self.slow, self.try_ts = msg, now          # its cache is still warming; the next refresh continues from it
        else:
            self.error, self.slow, self.try_ts = msg, None, now
        self.version += 1


class Store(dict):
    def get_p(self, key):
        return self.get(key)


# =============================================================== meta / footer
from . import tz as _tz

ET_TZ = _tz.eastern()


def parse_utc(s):
    if not s:
        return None
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def short_src(s):
    s = re.split(r"\s+\(|,\s", str(s or ""))[0]
    return trunc(s, 44)


def fmt_age(sec):
    if sec is None:
        return "n/a"
    sec = max(0, int(sec))
    if sec < 90:
        return f"{sec}s"
    if sec < 5400:
        return f"{sec // 60}m"
    if sec < 172800:
        return f"{sec // 3600}h"
    return f"{sec // 86400}d"


def _stale_flag(v):
    return bool(v)


SRC_SHORT = {"Treasury.gov": "Treasury", "Yahoo Finance": "Yahoo", "alternative.me": "alt.me"}


def meta_of(key, d):
    """Uniform footer metadata from a feed's JSON: source, as_of, retrieved (datetime), warnings (list[str]), stale."""
    name = key.split(":")[0]
    warns = [str(w) for w in (d.get("warnings") or [])]
    src = d.get("source")
    as_of = d.get("as_of") or d.get("asof") or d.get("date")
    stale = _stale_flag(d.get("stale"))
    if name == "macro":
        src = " / ".join(SRC_SHORT.get(x, x) for x in (d.get("sources") or []))
        as_of = d.get("asof")
        if d.get("mixed_dates"):
            as_of = f"{as_of} (oldest {d.get('oldest_value_date')})"
    elif name == "rates":
        pass
    elif name == "cal":
        src = " + ".join((d.get("sources") or {}).keys())
        as_of = f"{d.get('from')}..{d.get('to')}"
    elif name == "news":
        items = d.get("items") or []
        as_of = items[0].get("when_et") if items else d.get("retrieved_utc")
    elif name == "s1":
        src = ((d.get("sources") or {}).get("prices") or {}).get("source") or src
        as_of = f"{d.get('as_of')} {d.get('bar_state', '')}".strip()
        dc = d.get("data_check") or {}
        if dc.get("status") not in (None, "OK"):
            warns.append(f"DATA CHECK {dc.get('status')}: {dc.get('message', '')}")
        if d.get("provisional"):
            warns.append(f"provisional {d.get('provisional_month')}: as-if levels until month-end close")
    elif name == "arms":
        src = "Mosaic arms ledger"
        as_of = d.get("latest_check")
        stale = any(a.get("stale") for a in d.get("arms", [])) or d.get("ledger_status") not in (None, "on schedule")
    elif name == "markets":
        as_of = max([r.get("as_of") or "" for r in d.get("rows", [])] or [""]) or None
        stale = any("stale" in w.lower() for w in warns)
    elif name == "verify":
        src, as_of = "mt verify (cross-source)", (d.get("retrieved_utc") or "")[:10]
    elif name == "scorecard":
        pass
    elif name == "insider":
        pass
    elif name == "read":
        src = src or "mt read"
    if any(re.search(r"\bstale\b", w, re.I) for w in warns):
        stale = True
    return {"source": re.sub(r"\s+v\d+$", "", short_src(src)), "as_of": str(as_of or "n/a"), "retrieved": parse_utc(d.get("retrieved_utc")),
            "warnings": warns, "stale": stale}


def _wrap1(prefix_text, msg, width, role):
    return cat((prefix_text, role), (trunc(msg, max(0, width - len(prefix_text))), "muted"))


COMPACT_TABS = ("pos", "home", "markets", "chart", "macro", "flows", "s1", "calendar", "accuracy", "screen", "rank")     # forecast keeps its full footers


def _foot_line(m, width, now, show_src=True, show_asof=True):
    """`src X │ as of Y │ age Z [STALE]`: pieces only as asked. When all of it does not fit one line the source takes its own
    line (cut only if it alone is wider than the panel); the dates and the age are never cut."""
    age = fmt_age((now - m["retrieved"]).total_seconds()) if m["retrieved"] else "n/a"
    stale = m["stale"]
    asof_p = cat(("as of ", "muted", False, True), (m["as_of"], "text")) if show_asof else None
    age_p = cat(("age ", "muted", False, True), (age, "warn" if stale else "text"))
    stale_p = cat(("STALE", "down", True)) if stale else None
    rest = flow([x for x in (asof_p, age_p, stale_p) if x is not None], width, sep=" │ ")
    if not show_src:
        return rest
    src_p = cat(("src ", "muted", False, True), (trunc(m["source"], max(8, width - 4)), "bright"))
    if len(rest) == 1 and len(src_p.plain) + 3 + len(rest[0].plain) <= width:
        return [cat(src_p, (" │ ", "border"), rest[0])]
    return [src_p] + rest


def footer_lines(metas, width, now, errors=(), extra=None, tab_meta=None, max_warn=2):
    """Footer: `src | as of | age` then warnings (max 2 shown). errors: [(feed, msg, last_ok_datetime)].
    tab_meta: the tab's own (source, as of); a part equal to it is not repeated here (the tab prints it once at the bottom)."""
    out = []
    for m in metas[:1]:
        if tab_meta is None:
            age = fmt_age((now - m["retrieved"]).total_seconds()) if m["retrieved"] else "n/a"
            stale = m["stale"]
            tail = (" │ as of " + m["as_of"] + " │ age " + age + ("  STALE" if stale else ""))
            room = width - len(tail) - 4 - (7 if stale else 0)
            stale_t = cat("  ", ("STALE", "down", True)) if stale else Text("")
            asof_t = cat(("as of ", "muted", False, True), (m["as_of"], "text"), (" │ ", "border"), ("age ", "muted", False, True), (age, "warn" if stale else "text"))
            if room >= 8:
                line = cat(("src ", "muted", False, True), (trunc(m["source"], room), "bright"), (" │ ", "border"), asof_t, stale_t)
                out.append(line)
            else:                                              # too narrow for one line: the source on its own line, dates and age never cut
                out.append(cat(("src ", "muted", False, True), (trunc(m["source"], max(8, width - 4)), "bright")))
                out.append(cat(asof_t, stale_t))
        else:
            show_src = m["source"] != tab_meta["source"]
            show_asof = m["as_of"] != tab_meta["as_of"] and m["as_of"] != "n/a"
            if show_src or show_asof:
                out += _foot_line(m, width, now, show_src, show_asof)
            elif m["stale"]:
                out += _foot_line(m, width, now, False, False)
        if extra:
            out.append(cat((trunc(extra, width), "muted", False, True)))
    seen = set()
    warns = []
    for m in metas:
        for w in m["warnings"]:
            if w not in seen:
                seen.add(w)
                warns.append(w)
    if max_warn == 1 and len(warns) > 1:                    # compact: the first warning keeps its row, the rest is a count at its end
        more = f" (+{len(warns) - 1})"
        out.append(cat(("⚠ " if not TH.ascii else "! ", "warn"), (trunc(warns[0], max(8, width - 2 - len(more))), "warn", False, True), (more, "warn", True)))
    else:
        for w in warns[:max_warn]:
            out.append(cat(("⚠ " if not TH.ascii else "! ", "warn"), (trunc(w, width - 2), "warn", False, True)))
        if len(warns) > max_warn:
            out.append(cat((f"  +{len(warns) - max_warn} more warnings", "warn", False, True)))
    for fk, msg, last in errors:
        when = f" (showing data from {last.astimezone(ET_TZ):%H:%M} ET, STALE)" if last else ""
        out += err_rows(f"FETCH FAILED {fk}", f"{msg}{when}", width, 2)
    return out


def tab_primary(tab, store, ctx):
    """The (source, as of) most panels of the tab share (ties: the earliest panel); None before any data or on tabs that keep full footers."""
    if tab not in COMPACT_TABS:
        return None
    ms = []
    for p in PANELS:
        if p.tab != tab:
            continue
        keys = p.needs(ctx)
        pay = store.get(keys[0]) if keys else None
        if pay is not None and pay.data is not None:
            ms.append(meta_of(pay.key, pay.data))
    if not ms:
        return None
    cnt = {}
    for m in ms:
        cnt[(m["source"], m["as_of"])] = cnt.get((m["source"], m["as_of"]), 0) + 1
    top = max(cnt.values())
    return next(m for m in ms if cnt[(m["source"], m["as_of"])] == top)


def tab_footer(tab, store, ctx, width):
    """One `src | as of | age` line at the bottom of the tab: what every panel without its own footer is based on."""
    m = tab_primary(tab, store, ctx)
    if m is None:
        return []
    return _foot_line(m, width, ctx.now)


def now_et(now):
    return now.astimezone(ET_TZ)


def by_level(ctx, *vals):
    """Per-tier setting: by_level(ctx, roomy, snug, compact, mini); a short list repeats its last value."""
    return vals[min(ctx.level, len(vals) - 1)]


def level_of(height, width=120):
    """Tier from rows, one tier denser when the layout is a single stacked column (under 120 cols) and the rows are modest."""
    h = int(height or DEFAULT_HEIGHT)
    lv = 3 if h < 30 else 2 if h < 36 else 1 if h < 48 else 0
    return 2 if (int(width or 120) < 120 and lv == 1) else lv


# =============================================================== 5. panel builders
class Ctx:
    """View state shared by every panel builder: forecast symbol, flows inputs, and the chart / watchlist controls."""

    def __init__(self, now=None, demo=False, sym="QQQ", insider="NVDA", filer="berkshire", tab=DEFAULT_TAB):
        self._now, self.demo, self.sym, self.insider, self.filer, self.tab = now, demo, ticker(sym), insider.upper(), filer, tab
        self.chart_sym, self.chart_rng, self.chart_style = ticker(sym), "1y", "line"
        self.chart_vol, self.chart_sma, self.cursor, self.chart_h = True, (), None, 22
        self.chart_s1, self.fc_cursor = True, None
        self.sort, self.sel_sym = 0, None
        self.height, self.width, self.room = DEFAULT_HEIGHT, 120, None      # terminal rows; room = body lines granted to the flex panel being built

    @property
    def level(self):
        """Density tier from the terminal height: 0 roomy (>= 48 rows), 1 snug (36-47, e.g. 120x40), 2 compact (30-35, e.g. 100x30), 3 mini (< 30, e.g. 80x24).
        Higher = fewer rows per panel, no blank rows between panels, shorter tag strip, banner and rail on one row."""
        return level_of(self.height, self.width)

    @property
    def gap(self):
        """Blank rows between stacked panels (and before the tab footer)."""
        return 0 if self.level >= 2 else 1

    @property
    def body_h(self):
        """Rows left for the tab body: terminal height minus banner, rail, tab bar, status bar."""
        return max(0, int(self.height or DEFAULT_HEIGHT) - CHROME_ROWS + (1 if self.level >= 2 else 0))     # compact: banner and rail share a row

    def vkey(self):
        """Everything besides data and width that changes what a panel draws (part of the render cache key)."""
        return (self.chart_sym, self.chart_rng, self.chart_style, self.chart_vol, self.chart_sma, self.cursor, self.chart_h, self.chart_s1, self.fc_cursor, self.sort, self.sel_sym, self.height, self.width)

    @property
    def now(self):
        return self._now or dt.datetime.now(dt.timezone.utc)


class Panel:
    def __init__(self, pid, title, tab, needs, build, opt=(), span=False, rows=8, warn=True, flex=None, hide=None, unspan=None):
        self.pid, self.title, self.tab, self._needs, self.build, self._opt, self.span, self.rows, self.warn, self.flex, self.hide, self.unspan = \
            pid, title, tab, needs, build, opt, span, rows, warn, flex, hide, unspan
        # hide = Ctx.level from which the panel is not drawn at all (a secondary panel on a compact terminal); None = always drawn.
        # flex = (min, max) body lines: the panel takes the room the tab leaves below its fixed panels (ctx.room) and is dropped
        # when less than min is left (a short terminal loses the extra panel instead of overflowing). Flex panels come last in PANELS.

    def spans(self, ctx):
        """Full-width on a wide terminal; `unspan` = Ctx.level from which it shares a row with the next panel (saves rows on a 120x40)."""
        return self.span and (self.unspan is None or ctx.level < self.unspan)

    def shown(self, ctx):
        return self.hide is None or ctx.level < self.hide

    def needs(self, ctx):
        return self._needs(ctx) if callable(self._needs) else list(self._needs)

    def opt(self, ctx):
        return self._opt(ctx) if callable(self._opt) else list(self._opt)


class Rendered:
    def __init__(self, state, lines, footer, title_extra=""):
        self.state, self.lines, self.footer, self.title_extra = state, lines, footer, title_extra   # state: loading|error|ok|stale

    def all_lines(self):
        return self.lines + self.footer

    def plain(self):
        return "\n".join(t.plain for t in self.all_lines())


def err_rows(label, msg, width, maxlines=3, role="down"):
    """Visible error rows: `label` (bold) then the real message wrapped to the width (never silently truncated to 'n/a')."""
    lab = f"{label} " if label else ""
    wrapped = textwrap.wrap(str(msg), max(10, width - len(lab)), break_long_words=True, break_on_hyphens=False) or [""]
    if len(wrapped) > maxlines:
        wrapped = wrapped[:maxlines]
        wrapped[-1] = trunc(wrapped[-1] + "…", max(10, width - len(lab)))
    out = []
    for i, w in enumerate(wrapped):
        out.append(cat((lab if i == 0 else " " * len(lab), role, True), (w, role)))
    return out


def render_panel(panel, store, width, ctx, t=0.0):
    """feeds -> Rendered. This is the ONLY place real data becomes text; it takes no animation input except the
    decorative loading placeholder (`t`), which is used only while no data exists."""
    keys = panel.needs(ctx)
    pays = [store.get(k) for k in keys]
    opts = [store.get(k) for k in panel.opt(ctx)]
    prim = pays[0] if pays else None
    if prim is None or (prim.data is None and prim.error is None):
        glyph = spinner_glyph(t) if t > 0 else ("·" if not TH.ascii else "-")
        return Rendered("loading", [cat((glyph, "accent", True), " ", ("loading", "muted"))] + [Text("")] * (min(panel.rows, 3) - 1),
                        [cat(("waiting for feed", "muted", False, True))])
    if prim.data is None:
        return Rendered("error", err_rows(f"FETCH FAILED {prim.key}", prim.error, width, 4),
                        [cat((trunc(f"{prim.key} at {prim.try_ts.astimezone(ET_TZ):%H:%M:%S} ET" if prim.try_ts else prim.key, width), "muted", False, True))])
    datas = {p.key: p.data for p in pays + opts if p is not None and p.data is not None}
    opt_err = {p.key: p.error for p in opts if p is not None and p.data is None and p.error}
    try:
        lines = panel.build(datas, width, ctx)
    except Exception as e:  # a builder bug must never kill the UI
        lines = [cat(("RENDER ERROR ", "down", True), (trunc(f"{type(e).__name__}: {e}", width - 13), "down"))]
    for k, e in opt_err.items():
        lines += err_rows(f"FETCH FAILED {k}", e, width, 2)
    metas = [meta_of(p.key, p.data) for p in pays + opts if p is not None and p.data is not None]
    errs = [(p.key, p.error, p.ok_ts) for p in pays + opts if p is not None and p.data is not None and p.error]
    stale = any(m["stale"] for m in metas[:1]) or bool(errs)
    if not panel.warn:
        metas = [dict(m, warnings=[]) for m in metas]
    elif panel.warn == "primary":                          # an optional side feed adds numbers, not its own caveats
        metas = [m if i == 0 else dict(m, warnings=[]) for i, m in enumerate(metas)]
    foot = footer_lines(metas, width, ctx.now, errs, tab_meta=tab_primary(panel.tab, store, ctx), max_warn=by_level(ctx, 2, 1))
    if stale:
        lines = [ln.copy() for ln in lines]
        for ln in lines:
            ln.stylize("dim")
    return Rendered("stale" if stale else "ok", lines, foot)


# ---- small layout helpers
def row(width, *cells):
    """cells: (Text|str, cell_width, right_align) or a bare Text/str that takes natural width. Crops to width.
    Cells are separated by one space; trailing track cells are kept (no rstrip)."""
    out = Text(no_wrap=True, overflow="crop")
    first = True
    for c in cells:
        if not first:
            out.append(" ")
        first = False
        if isinstance(c, tuple) and c[1] == 0:
            out.append_text(c[0] if not isinstance(c[0], str) else tx(c[0]))
        elif isinstance(c, tuple):
            t, w = c[0], c[1]
            out.append_text(fit(t, w, right=(len(c) > 2 and c[2])))
        else:
            out.append_text(tx(c) if isinstance(c, str) else c)
    return crop_text(out, width, "row")


def rowf(width, *items, sep=" "):
    """Summary line of natural-width items: wraps onto more lines instead of cutting the tail (numbers are never cropped)."""
    return flow([i if not isinstance(i, str) else tx(i) for i in items if not (hasattr(i, "plain") and i.plain == "")], width, sep=sep) or [Text("")]


def note_lines(text, width, role="muted"):
    """Footnote of ' │ ' separated facts: whole facts wrap onto the next line, none is cut."""
    return flow([tx(x.strip(), role, dim=True) for x in str(text).split("│")], width, sep=" │ ")


def head(*labels, width=0):
    """Dim column-header row; labels like (text, w, right)."""
    cells = []
    for l in labels:
        cells.append((tx(l[0], "muted", dim=True), *l[1:]))
    return row(width, *cells)


def flow(items, width, sep=" │ "):
    """Pack Text items into lines of <= width."""
    lines, cur = [], Text(no_wrap=True, overflow="crop")
    for it in items:
        if cur.plain and len(cur.plain) + len(sep) + len(it.plain) > width:
            lines.append(cur)
            cur = Text(no_wrap=True, overflow="crop")
        if cur.plain:
            cur.append(sep, style=TH.style("border"))
        cur.append_text(it)
    if cur.plain:
        lines.append(cur)
    return lines


def pct_text(x, d=2):
    return tx(f_pct(x, d), sgn_role(x))


def until(ev_dt, now):
    secs = (ev_dt - now).total_seconds()
    if secs < 0:
        return "past"
    if secs < 3600:
        return f"T-{int(secs // 60)}m"
    if secs < 172800:
        return f"T-{int(secs // 3600)}h"
    return f"T-{int(secs // 86400)}d"


def state_badge(state):
    role = {"IN": "up", "OUT": "down", "HALF": "warn"}.get(str(state), "muted")
    return tx(f" {state} ", role, bold=True)


def status_badge(s):
    role = {"OK": "up", "PASS": "up", "PARTIAL": "warn", "WARN": "warn", "FAIL": "down"}.get(str(s).upper(), "muted")
    return tx(f"{s}", role, bold=True)


def grade_badge(g):
    role = {"tested": "bright", "context": "muted", "no-edge": "muted"}.get(g, "muted")
    return tx(f"[{GRADE.get(g, str(g).upper())}]", role, bold=(g == "tested"), dim=(g == "no-edge"))


def _rows(d, key="rows"):
    return d.get(key) or []


# ---------- MARKETS
def quote_rows(d):
    return [r for r in d.get("rows", []) if "error" not in r]


def _state_dot(st):
    role = {"open": "up", "24h": "up", "pre": "warn", "post": "warn", "closed": "muted"}.get(st, "muted")
    return tx("●" if not TH.ascii else "o", role)


# ---------- column layout: drop low-priority columns before cutting anything; flexible bar columns take the slack
def layout_cols(specs, w, gap=1):
    """specs: dicts {name, w | flex=(min, max), prio}. Columns with the lowest prio are dropped until the row fits `w`;
    leftover width goes to flex columns (bars, sparklines). Numbers keep their fixed width: labels and bars give way first."""
    keep = list(specs)
    base = lambda s: s["w"] if "w" in s else s["flex"][0]
    need = lambda ks: sum(base(s) for s in ks) + gap * max(0, len(ks) - 1)
    while len(keep) > 1 and need(keep) > w:
        drop = min((s for s in keep if not s.get("req")), key=lambda s: s.get("prio", 0), default=None)
        if drop is None:
            break
        keep.remove(drop)
    widths = {id(s): base(s) for s in keep}
    slack = w - need(keep)
    flex = [s for s in keep if "flex" in s]
    while slack > 0 and flex:
        grew = False
        for s in flex:
            if slack > 0 and widths[id(s)] < s["flex"][1]:
                widths[id(s)] += 1
                slack -= 1
                grew = True
        if not grew:
            break
    return [(s, widths[id(s)]) for s in keep]


def _lum(hexc):
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def heat_cell(x, d, scale, width, bold=False):
    """Percent-change cell with a shaded background: intensity grows with |x|/scale (soft green / red). No color -> sign only."""
    if not isnum(x):
        return fit(tx("n/a", "muted", dim=True), width, right=True)
    txt = fit(f" {f_pct(x, d)} ", width, right=True)
    if not TH.color or x == 0:
        return tx(txt.plain, "muted" if x == 0 else None, bold=bold)
    f = min(1.0, abs(x) / scale)
    bg = lerp_hex(TH.hex("bg"), TH.hex("up" if x > 0 else "down"), 0.10 + 0.42 * f)
    fg = "#101010" if _lum(bg) > 0.5 else TH.hex("text")
    return Text(txt.plain, style=("bold " if bold else "") + f"{fg} on {bg}", no_wrap=True, overflow="crop")


SORTS = [("LIST", None), ("1D", "change_pct"), ("1M", "ret_1m_pct"), ("YTD", "ret_ytd_pct"), ("52W", "pct_from_52w_high"), ("SYM", None)]


def watch_rows(d, sort=0):
    """Rows of the markets feed in display order. LIST = feed order; 1D/1M/YTD/52W = best first (missing last); SYM = A-Z."""
    rows = list(d.get("rows") or [])
    good = [r for r in rows if "error" not in r]
    bad = [r for r in rows if "error" in r]
    name, key = SORTS[sort % len(SORTS)]
    if key:
        good.sort(key=lambda r: (not isnum(r.get(key)), -(r.get(key) if isnum(r.get(key)) else 0)))
    elif name == "SYM":
        good.sort(key=lambda r: str(r["symbol"]).lstrip("^"))
    return good + bad


def watch_syms(F):
    d = F.get("markets") if isinstance(F, dict) else None
    syms = [r["symbol"] for r in (d or {}).get("rows", []) if "error" not in r]
    return syms or list(MARKET_SYMS)


def watch_cols(w):
    return layout_cols([
        {"name": "sel", "w": 1, "prio": 9, "req": True}, {"name": "sym", "w": 9, "prio": 9, "req": True},
        {"name": "px", "w": 10, "prio": 9, "req": True}, {"name": "d1", "w": 9, "prio": 9, "req": True},
        {"name": "w1", "w": 8, "prio": 0}, {"name": "m1", "w": 8, "prio": 7}, {"name": "m3", "w": 8, "prio": 2}, {"name": "ytd", "w": 8, "prio": 6},
        {"name": "vhi", "w": 7, "prio": 5}, {"name": "rng", "flex": (10, 30), "prio": 4},
        {"name": "dlo", "w": 10, "prio": 8}, {"name": "dbar", "flex": (10, 28), "prio": 8}, {"name": "dhi", "w": 10, "prio": 8}, {"name": "spk", "flex": (10, 22), "prio": 1}], w)


def b_watch(F, w, ctx):
    d = F["markets"]
    rows = watch_rows(d, ctx.sort)
    cols = watch_cols(w)
    sort_name = SORTS[ctx.sort % len(SORTS)][0]
    mark = {"d1": "1D", "w1": "1W", "m1": "1M", "m3": "3M", "ytd": "YTD", "vhi": "52W"}
    arrow = "v" if TH.ascii else "▼"
    lab = {"sym": "SYMBOL", "px": "PRICE", "d1": "1D%", "w1": "1W%", "m1": "1M%", "m3": "3M%", "ytd": "YTD%", "vhi": "VS HI", "rng": "52W LOW ─ HIGH" if not TH.ascii else "52W LOW - HIGH",
           "dlo": "DAY LOW", "dbar": "", "dhi": "DAY HIGH", "spk": "1M TREND", "sel": ""}
    right = {"px", "d1", "w1", "m1", "m3", "ytd", "vhi", "dlo", "dhi"}
    hdr = []
    for s, cw in cols:
        t = lab[s["name"]]
        if s["name"] == "rng" and cw < len(t):
            t = "52W RANGE"                                      # the long label would be cut at 117 columns
        if mark.get(s["name"]) == sort_name or (sort_name == "SYM" and s["name"] == "sym"):
            t = trunc(t, cw - 1) + arrow if s["name"] not in right else trunc(t, cw - 1).rjust(cw - 1) + arrow
        hdr.append((t, cw, s["name"] in right))
    lines = [head(*hdr, width=w)]
    sel = getattr(ctx, "sel_sym", None)
    for r in rows:
        on = sel is not None and r["symbol"] == sel
        if "error" in r:
            ln = cat((fit(r["symbol"], 9).plain, "text", True), "  ", (trunc(f"n/a: {r['error']}", max(8, w - 12)), "down"))
            lines.append(ln)
            continue
        cells = []
        for s, cw in cols:
            n = s["name"]
            if n == "sel":
                cells.append((tx((">" if TH.ascii else "▸") if on else " ", "bright", bold=True), cw))
            elif n == "sym":
                cells.append((cat(_state_dot(r.get("market_state")), (" " + trunc(r["symbol"], cw - 2), "text", True)), cw))
            elif n == "px":
                cells.append((tx(f_px(r.get("price")), "text", bold=True), cw, True))
            elif n == "d1":
                cells.append((heat_cell(r.get("change_pct"), 2, 3.0, cw, bold=True), cw))
            elif n == "w1":
                cells.append((heat_cell(r.get("ret_1w_pct"), 1, 5.0, cw), cw))
            elif n == "m1":
                cells.append((heat_cell(r.get("ret_1m_pct"), 1, 10.0, cw), cw))
            elif n == "m3":
                cells.append((heat_cell(r.get("ret_3m_pct"), 1, 20.0, cw), cw))
            elif n == "ytd":
                cells.append((heat_cell(r.get("ret_ytd_pct"), 1, 30.0, cw), cw))
            elif n == "vhi":
                cells.append((pct_text(r.get("pct_from_52w_high"), 1), cw, True))
            elif n == "rng":
                cells.append((range_pos(r.get("price"), r.get("wk52_low"), r.get("wk52_high"), cw), cw))
            elif n == "dlo":
                cells.append((tx(f_px(r.get("day_low")), "muted"), cw, True))
            elif n == "dbar":
                cells.append((range_pos(r.get("price"), r.get("day_low"), r.get("day_high"), cw), cw))
            elif n == "dhi":
                cells.append((tx(f_px(r.get("day_high")), "muted"), cw, True))
            elif n == "spk":
                sp = sparkline(r.get("spark"), cw)
                sp.stylize("dim")
                cells.append((sp, cw))
        ln = row(w, *cells)
        if on and TH.color:
            ln.stylize_before(TH.style(bg="raised"))
        lines.append(ln)
    return lines


# ---------- POS (positions, S1 distance, drawdown vs QQQ / SPY)
def _nice_scale(x):
    x = max(abs(x or 0), 1.0)
    for s in (2, 5, 10, 20, 30, 50, 100, 200):
        if x <= s:
            return float(s)
    return float(x)


def pos_cols(w, tgt=False):
    specs = [{"name": "sym", "w": 6, "prio": 9, "req": True}, {"name": "sh", "w": 7, "prio": 8}, {"name": "avg", "w": 9, "prio": 1}, {"name": "cost", "w": 10, "prio": 6},
             {"name": "last", "w": 9, "prio": 5.5}, {"name": "val", "w": 10, "prio": 9, "req": True}, {"name": "pnl", "w": 10, "prio": 9, "req": True},
             {"name": "pnlp", "w": 8, "prio": 9, "req": True}, {"name": "day", "w": 9, "prio": 4}, {"name": "dayp", "w": 7, "prio": 7}, {"name": "wt", "w": 5, "prio": 6.5}]
    if tgt:
        specs += [{"name": "tgt", "w": 5, "prio": 3}, {"name": "drift", "w": 6, "prio": 5}]
    return layout_cols(specs + [{"name": "bar", "flex": (6, 60), "prio": 2}], w)


def _msg_lines(msg, w, role="warn"):
    out = []
    for ln in str(msg).splitlines():
        for part in textwrap.wrap(ln, max(10, w), break_long_words=False, break_on_hyphens=False) or [""]:
            out.append(cat((part, role, False, True)))
    return out


def b_pos_table(F, w, ctx):
    d = F["pos"]
    h = d.get("holdings") or {}
    lines = []
    rows = d.get("positions")
    if rows is None:
        return _msg_lines(h.get("message") or "no holdings", w)
    t = d.get("totals") or {}
    tw = (F.get("s1") or {}).get("target_weights") or {}
    tw = {k: v for k, v in tw.items() if isnum(v)}
    cols = pos_cols(w, bool(tw))
    lab = {"sym": "SYM", "sh": "SHARES", "avg": "AVG", "cost": "COST", "last": "LAST", "val": "VALUE", "pnl": "P&L$", "pnlp": "P&L%", "day": "DAY$", "dayp": "DAY%", "wt": "WT%",
           "tgt": "TGT%", "drift": "DRIFT", "bar": "WEIGHT"}
    right = {"sh", "avg", "cost", "last", "val", "pnl", "pnlp", "day", "dayp", "wt", "tgt", "drift"}
    lines.append(head(*[(lab[s["name"]], cw, s["name"] in right) for s, cw in cols], width=w))

    def mk(r, total=False, cash=False):
        cells = []
        for s, cw in cols:
            n = s["name"]
            b = total
            sym = r.get("symbol")
            tg = tw.get(sym) if sym else None
            if n == "sym":
                c = tx("TOTAL" if total else ("CASH" if cash else r["symbol"]), "bright", bold=True)
            elif n == "sh":
                c = tx("" if total or cash else f_qty(r.get("shares")), "text")
            elif n == "avg":
                c = tx(f_px(r["cost"] / r["shares"]) if not (total or cash) and isnum(r.get("cost")) and isnum(r.get("shares")) and r["shares"] else "", "muted")
            elif n == "cost":
                c = tx("" if cash else f_px(r.get("cost")), "muted" if not total else "text", bold=b)
            elif n == "last":
                c = tx("" if total or cash else f_px(r.get("last")), "text")
            elif n == "val":
                c = tx(f_px(r.get("value")), "text", bold=True)
            elif n == "pnl":
                c = tx("" if cash else f_sgn(r.get("pnl")), sgn_role(r.get("pnl")), bold=True)
            elif n == "pnlp":
                c = tx("" if cash else f_pct(r.get("pnl_pct")), sgn_role(r.get("pnl_pct")), bold=b)
            elif n == "day":
                c = tx("" if cash else f_sgn(r.get("day_chg")), sgn_role(r.get("day_chg")), bold=b)
            elif n == "dayp":
                c = tx("" if cash else f_pct(r.get("day_chg_pct")), sgn_role(r.get("day_chg_pct")), bold=b)
            elif n == "wt":
                wv = r.get("weight_pct")
                c = tx(f_num(wv, 1) if isnum(wv) else "", "text")
            elif n == "tgt":
                c = tx(f_num(tg * 100, 1) if isnum(tg) and not (total or cash) else "", "muted")
            elif n == "drift":
                wv = r.get("weight_pct")
                c = tx(f_sgn((wv - tg * 100), 1) if isnum(tg) and isnum(wv) and not (total or cash) else "", "text")
            else:
                wv = r.get("weight_pct")
                c = bar(wv / 100 if isnum(wv) else None, cw, "accent") if not total and isnum(wv) else Text("")
            cells.append((c, cw, n in right))
        return row(w, *cells)
    for r in rows:
        lines.append(mk(r))
    if t.get("cash"):
        lines.append(mk({"value": t["cash"], "weight_pct": (t["cash"] / t["value"] * 100) if t.get("value") else None}, cash=True))
    lines.append(mk({"value": t.get("value"), "cost": t.get("cost"), "pnl": t.get("pnl"), "pnl_pct": t.get("pnl_pct"),
                     "day_chg": t.get("day_chg"), "day_chg_pct": t.get("day_chg_pct"), "weight_pct": None}, total=True))
    return lines


def _mmdd(x):
    return str(x)[5:10] if x and len(str(x)) >= 10 and str(x)[4] == "-" else str(x or "n/a")


def exit_basis_rows(bases, w, lab_w=8, usd_pos=None):
    """Distance to the exit line on two labelled bases as aligned columns (header + LIVE + CLOSE, or one `CLOSE = LIVE` row).
    `bases` is mosaic.line_bases(): the same dict `mt pos --json` carries, so every number here is that JSON's.
    CLOSE is the month-end rule basis. Returns list[Text]."""
    if not bases or not bases.get("close"):
        return []
    same = bases.get("same")
    lw = 12
    arrow = "→" if not TH.ascii else ">"
    cols = [(lw, False), (8, True), (8, True), (9, True), (9, True)]
    heads = ["", "PRICE", "ABOVE", f"FALL{arrow}LINE", "$/SH"]
    show_date = w >= sum(c for c, _ in cols) + len(cols) + 6
    out = [row(w, *[(tx(h, "muted", dim=True), cw, r) for h, (cw, r) in zip(heads, cols)], *([tx("AS OF", "muted", dim=True)] if show_date else []))]

    def one(label, k, role):
        v = bases[k]
        fall = v.get("fall_pct")
        drole = "down" if isnum(fall) and fall > -10 else ("warn" if isnum(fall) and fall > -20 else "text")
        cells = [(tx(label, role, bold=True), lw, False), (tx(f_px(v.get("price")), "text", bold=True), 8, True),
                 (tx(f_pct(v.get("above_pct")), sgn_role(v.get("above_pct"))), 8, True),
                 (tx(f_pct(fall), drole, bold=True), 9, True),
                 (tx(f_px(abs(v["usd_per_share"])) if isnum(v.get("usd_per_share")) else "n/a", "text"), 9, True)]
        if show_date:
            cells.append(tx(_mmdd(v.get("as_of")) if k == "close" else "now", "muted"))
        return row(w, *cells)
    if same:
        out.append(one("CLOSE = LIVE", "close", "accent"))
    else:
        out.append(one("LIVE", "live", "bright"))
        out.append(one("CLOSE (rule)", "close", "accent"))
    return out


def b_pos_s1(F, w, ctx):
    d = F["pos"]
    s = d.get("s1") or {}
    lv = (F.get("s1") or {}).get("levels") or {}
    bases = {"same": s.get("same"), "live": s.get("live"), "close": s.get("close")} if s.get("close") else None
    lines = []
    prov = [tx("PROVISIONAL", "warn", bold=True)] if s.get("provisional") else []
    lines.append(row(w, (tx("STATE", "muted", dim=True), 8), state_badge(s.get("state")), tx(f"@{s.get('state_as_of')}", "muted"), *prov,
                     tx("QQQ" if s.get("same") else "LIVE", "muted", dim=True), tx(f_px(s.get("qqq_last")), "text", bold=True)))
    lines.append(row(w, (tx("NEXT", "muted", dim=True), 8), tx(f"{s.get('next_check_weekday')} {s.get('next_check')}", "bright", bold=True), tx("16:15 ET", "muted"),
                     tx("fill", "muted", dim=True), tx(f"{s.get('fill_date')} open", "text")))
    if isnum(lv.get("hi12")):
        lines.append(row(w, (tx("12M HI", "muted", dim=True), 8), (tx(f_px(lv.get("hi12")), "text", bold=True), 9, True), (pct_text(lv.get("dd_pct")), 8, True), tx("QQQ drawdown", "muted", dim=True)))
    pos_usd = s.get("exit_dist_pos_usd")
    lines.append(row(w, (tx("EXIT", "muted", dim=True), 8), (tx(f_px(s.get("exit_line")), "down", bold=True), 9, True),
                     tx("rule: month-end close", "muted"),
                     (tx(f"pos {'-' if pos_usd < 0 else '+'}${abs(pos_usd):,.0f} est", "warn") if isnum(pos_usd) else Text(""))))
    lines += exit_basis_rows(bases, w)
    pts = [(s.get("exit_line"), "✕" if not TH.ascii else "x", "down"), (s.get("reentry_line"), "▼" if not TH.ascii else "v", "warn"), (s.get("qqq_last"), "◆" if not TH.ascii else "*", "text")]
    vals = [p[0] for p in pts if isnum(p[0])]
    if vals:
        bw = max(10, min(60, w - 36))
        pad = (max(vals) - min(vals)) * 0.04
        sc = level_scale(pts, bw, min(vals) - pad, max(vals) + pad)[0]
        lines.append(row(w, (tx("LEVELS", "muted", dim=True), 8), (sc, bw), tx("✕ exit  ▼ re-entry  ◆ QQQ" if not TH.ascii else "x exit  v re-entry  * QQQ", "muted", dim=True)))
    lines.append(row(w, (tx("RE-ENTRY", "muted", dim=True), 8), (tx(f_px(s.get("reentry_line")), "warn", bold=True), 9, True),
                     (tx(f_pct(s.get("reentry_dist_pct")), sgn_role(s.get("reentry_dist_pct"))), 8, True), tx("QQQ vs line" if s.get("same") else "LIVE vs line", "muted", dim=True)))
    hi, ex, cl = lv.get("hi12"), lv.get("exit_line"), lv.get("close")
    frac = (hi - cl) / (hi - ex) if all(isnum(x) for x in (hi, ex, cl)) and hi > ex else None
    if frac is not None:
        bw = max(8, w - 22)
        lines.append(row(w, (tx("DD→EXIT" if not TH.ascii else "DD>EXIT", "muted", dim=True), 8), (bar(frac, bw, "warn" if frac >= 0.75 else "accent"), bw), tx(f_lvl(frac * 100, 0), "text")))
    return lines


def _dd_section(win, w, label, cols):
    lab = {"lab": label, "ret": "RET%", "dd": "DD%", "max": "MAXDD%", "bar": "RET"}
    lines = [head(*[(lab[s["name"]], cw, s["name"] in ("ret", "dd", "max")) for s, cw in cols], width=w)]
    rets = [(win.get(k) or {}).get("ret_pct") for k in ("pos", "QQQ", "SPY")]
    scale = _nice_scale(max([abs(x) for x in rets if isnum(x)] + [1]))
    for name, k in (("POS", "pos"), ("QQQ", "QQQ"), ("SPY", "SPY")):
        x = win.get(k)
        cells = []
        for s, cw in cols:
            n = s["name"]
            if n == "lab":
                c = tx("  " + name, "bright", bold=True)
            elif n == "ret":
                c = tx(f_pct(x and x.get("ret_pct")), sgn_role(x and x.get("ret_pct")), bold=True)
            elif n == "dd":
                c = tx(f_pct(x and x.get("dd_pct")), sgn_role(x and x.get("dd_pct")))
            elif n == "max":
                c = tx(f_pct(x and x.get("max_dd_pct")), "muted")
            else:
                c = diverging(x and x.get("ret_pct"), scale, cw)
            cells.append((c, cw, n in ("ret", "dd", "max")))
        lines.append(row(w, *cells))
    gq, gs = win.get("gap_vs_qqq_pts"), win.get("gap_vs_spy_pts")
    lines.append(row(w, (tx("  GAP", "muted", dim=True), 6), (tx(f_sgn(gq), sgn_role(gq), bold=True), 7, True), tx("pts vs QQQ", "muted", dim=True),
                     (tx(f_sgn(gs), sgn_role(gs), bold=True), 7, True), tx("pts vs SPY", "muted", dim=True)))
    return lines


def b_pos_dd(F, w, ctx):
    """Position vs QQQ and SPY over two windows (since entry; trailing 1y with today's shares replayed)."""
    dd = F["pos"].get("drawdown") or {}
    secs = [(dd.get(key) or {}, f"{name} {(dd.get(key) or {}).get('start') or 'n/a'}{note}") for key, name, note in (("since_entry", "ENTRY", ""), ("trailing_1y", "1Y", " REPLAY"))]
    lw = max(16, *(len(lb) for _, lb in secs))
    cols = layout_cols([{"name": "lab", "w": lw, "prio": 9, "req": True}, {"name": "ret", "w": 8, "prio": 9, "req": True}, {"name": "dd", "w": 8, "prio": 9, "req": True},
                        {"name": "max", "w": 8, "prio": 8}, {"name": "bar", "flex": (9, 40), "prio": 4}], w)
    out = []
    for win, label in secs[:1] if ctx.level >= 2 else secs:                # compact: since entry only
        out += _dd_section(win, w, label, cols)
    return out


def _role_rgb(role):
    h = str(TH.hex(role)).lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def s1_hlines(s1):
    """S1 exit / re-entry lines as chartkit reference lines [(price, label, rgb)]. Price and label come from mosaic.line_bases (the single
    source POS / S1 / `mt read` share; the rule tests a month-end CLOSE against these two prices); nothing is computed here. [] without levels."""
    lv = (s1 or {}).get("levels") or {}
    if not all(isnum(lv.get(k)) for k in ("close", "exit_line", "reentry_line")):
        return []
    out = []
    for line, name, role in (("exit", "exit", "down"), ("reentry", "re-entry", "warn")):
        px = mosaic.line_bases(s1, line)["line_px"]
        out.append((px, f"{name} {px:,.2f}", _role_rgb(role)))
    return out


def s1_exit_line(s1, w):
    """CHART (QQQ): S1 exit / re-entry distance from the last price, on both bases (mosaic.line_bases is the single source)."""
    lv = (s1 or {}).get("levels") or {}
    bx, br = mosaic.line_bases(s1, "exit"), mosaic.line_bases(s1, "reentry")
    items = [tx("S1", "bright", bold=True), tx(f"exit {f_px(bx['line_px'])}", "down"), *([tx("close=live", "muted"), pct_text(bx["close"]["fall_pct"])] if bx["same"] else [tx("live", "muted"), pct_text(bx["live"]["fall_pct"]), tx("close", "muted"), pct_text(bx["close"]["fall_pct"])]), tx(f"re-entry {f_px(br['line_px'])}", "warn")]
    if isnum(lv.get("dd_pct")):
        items += [tx("DD", "muted"), pct_text(lv.get("dd_pct"))]
    return flow(items, w, sep="  ")


def _qqq_chart(F, w, h, sma=(), hlines=()):
    """QQQ 1Y price through the same chartkit renderer as the CHART tab: h body rows + 1 legend row."""
    d = F["chart:QQQ:1y"]
    bars, warm = chart_bars_from(d)
    try:
        ch = chartkit.render(bars, width=w, height=h, style="line", volume=False, sma=sma, sma_history=warm, rng="1y", interval=d.get("interval") or "1d",
                             tier=TH.tier, color=TH.color, hlines=hlines)
    except MTError as e:
        return [cat(("CHART ", "down", True), (trunc(str(e), w - 6), "down"))]
    out = []
    for ln in list(ch.lines) + [ch.legend]:
        t = Text.from_ansi(ln)
        t.no_wrap, t.overflow = True, "crop"
        out.append(t)
    return out


def b_pos_chart(F, w, ctx):
    """POS: compact QQQ 1Y price with SMA 50 / 200 and the S1 exit / re-entry lines (the position's underlying and its rule)."""
    h = max(chartkit.MIN_H, min(14, ctx.chart_h // 2), min(20, ctx.body_h - 29))       # grows with a tall terminal (what the fixed panels above leave)
    return _qqq_chart(F, w, h, sma=(50, 200), hlines=s1_hlines(F.get("s1")))


def b_s1_chart(F, w, ctx):
    """S1 tab (flex): QQQ 1Y with the exit and re-entry lines; takes the rows the fixed panels leave."""
    room = ctx.room if ctx.room is not None else 12
    return _qqq_chart(F, w, max(chartkit.MIN_H, room - 1), hlines=s1_hlines(F.get("s1")))


# ---------- CHART (chartkit)
def _readout_lines(text, w):
    items = []
    for part in str(text).split("  "):
        if not part:
            continue
        lab, _, rest = part.partition(" ")
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", part):
            items.append(tx(part, "bright", bold=True))
        elif lab in ("O", "H", "L", "C", "vol") or lab.startswith("SMA") or lab in ("VS",):
            items.append(cat((lab + " ", "muted", False, True), (rest, "text")))
        elif re.match(r"[+-]\d", part):
            items.append(tx(part, sgn_role(float(part.split("%")[0])) if "%" in part else None))
        else:
            items.append(tx(part, "muted"))
    return flow(items, w, sep="  ")


def chart_view(F, ctx):
    """(bars, warm, payload) of the chart feed for the current symbol/range, or None."""
    d = F.get(f"chart:{ctx.chart_sym}:{ctx.chart_rng}")
    if not d:
        return None
    bars, warm = chart_bars_from(d)
    return bars, warm, d


def b_chart(F, w, ctx):
    bars, warm, d = chart_view(F, ctx)
    cl = chartkit.clean_bars(bars)
    n = len(cl)
    if n < 2:
        return [cat(("not enough bars", "down"))]
    iv = d.get("interval") or "1d"
    cur = None if ctx.cursor is None else max(0, min(n - 1, ctx.cursor if ctx.cursor >= 0 else n + ctx.cursor))
    last, first = cl[-1]["c"], cl[0]["c"]
    chg = (last / first - 1) * 100 if first else None
    hi, lo = max(b["h"] for b in cl), min(b["l"] for b in cl)
    chips = []
    for k, r, _ in CHART_RANGES:
        on = r == ctx.chart_rng
        chips.append(tx(f"{k}{CHART_RANGE_LABEL[r]}", "bg", bold=True, bg="bright") if (on and TH.color) else tx(f"[{k}{CHART_RANGE_LABEL[r]}]" if on else f"{k}{CHART_RANGE_LABEL[r]}", None if on else "muted", bold=on))
    sma = ctx.chart_sma
    s1 = F.get("s1") if (ctx.chart_sym == "QQQ" and ctx.chart_rng not in ("1d", "5d")) else None
    hl = s1_hlines(s1) if (s1 and ctx.chart_s1) else []
    mods = [tx(f"c {ctx.chart_style}", "text"), tx("v vol " + ("on" if ctx.chart_vol else "off"), "text" if ctx.chart_vol else "muted"),
            tx("s sma " + (",".join(map(str, sma)) if sma else "off"), "text" if sma else "muted")]
    if s1:
        mods.append(tx("x S1 " + ("on" if ctx.chart_s1 else "off"), "text" if ctx.chart_s1 else "muted"))
    lines = [row(w, tx(ctx.chart_sym, "bright", bold=True), (tx(f_px(last), "text", bold=True)), tx(f_pct(chg), sgn_role(chg), bold=True), tx(f"{ctx.chart_rng}/{iv}", "muted"),
                 tx(f"hi {f_px(hi)}", "muted"), tx(f"lo {f_px(lo)}", "muted")),
             row(w, *chips, tx("│", "border"), *mods)]
    try:
        ch = chartkit.render(bars, width=w, height=max(chartkit.MIN_H, ctx.chart_h), style=ctx.chart_style, volume=ctx.chart_vol, sma=sma, sma_history=warm,
                             rng=ctx.chart_rng, interval=iv, cursor=cur, tier=TH.tier, color=TH.color, hlines=hl)
    except MTError as e:
        return lines + [cat(("CHART ", "down", True), (trunc(str(e), w - 6), "down"))]
    for ln in ch.lines:
        t = Text.from_ansi(ln)
        t.no_wrap, t.overflow = True, "crop"
        lines.append(t)
    if sma:                                                        # a legend only earns its line when overlays need decoding
        t = Text.from_ansi(ch.legend)
        t.no_wrap, t.overflow = True, "crop"
        lines.append(t)
    ro = ch.readout if ch.readout else chartkit.readout(bars, -1, interval=iv, sma=sma, sma_history=warm)
    lines += _readout_lines(ro, w)
    if hl:
        lines += s1_exit_line(s1, w)
    syms = watch_syms(F)
    items = [tx(s, "bright", bold=True) if s == ctx.chart_sym else tx(s, "muted") for s in syms]
    items = [cat(("[", "bright"), i, ("]", "bright")) if i.plain == ctx.chart_sym else i for i in items]
    lines += flow(items, w, sep=" ")
    return lines


def b_heat(F, w, ctx):
    """HEAT: tile map of 1D % for the watchlist. Colour steps by |1D|/3%; mono -> sign only."""
    rows = [r for r in quote_rows(F["markets"]) if isnum(r.get("change_pct"))]
    if not rows:
        return [tx("n/a", "muted")]
    tw, per = heatkit.tile_geometry(w, len(rows))
    out = []
    for i in range(0, len(rows), per):
        l1, l2 = [], []
        for r in rows[i:i + per]:
            x = r.get("change_pct")
            a, b = heatkit.tile_text(r["symbol"], x, tw)
            k = heatkit.intensity(x, 3.0)
            if TH.color and k:
                bg = lerp_hex(TH.hex("bg"), TH.hex("up" if x > 0 else "down"), 0.12 + 0.16 * k)
                fg = "#101010" if _lum(bg) > 0.5 else TH.hex("text")
                st = f"{fg} on {bg}"
            else:
                st = ""
            l1.append(Text(a, style="bold " + st if st else "bold", no_wrap=True))
            l2.append(Text(b, style=st, no_wrap=True))
        for ls in (l1, l2):
            ln = Text(no_wrap=True, overflow="crop")
            for j, c in enumerate(ls):
                ln.append_text(c)
                if j < len(ls) - 1:
                    ln.append(" ")
            out.append(ln)
    return out


def b_tape(F, w, ctx):
    d = F["markets"]
    want = ("QQQ", "QLD", "SPY", "^VIX")
    items = []
    by = {r["symbol"]: r for r in quote_rows(d)}
    for sym in want:
        r = by.get(sym)
        if r:
            items.append(cat((r["symbol"], "bright", True), " ", (f_px(r.get("price")), "text"), " ", pct_text(r.get("change_pct"))))
    return flow(items, w) or [tx("n/a", "muted")]


# ---------- S1
def s1_scale(lv, w):
    pts = [(lv.get("exit_line"), "✕" if not TH.ascii else "x", "down"), (lv.get("hi12"), "▲" if not TH.ascii else "^", "bright"),
           (lv.get("reentry_line"), "▼" if not TH.ascii else "v", "warn"), (lv.get("close"), "◆" if not TH.ascii else "*", "text")]
    vals = [p[0] for p in pts if isnum(p[0])]
    if vals:
        span = (max(vals) - min(vals)) * 0.03
        return level_scale(pts, w, min(vals) - span, max(vals) + span)[0]
    return level_scale(pts, w)[0]


def b_s1_gauge(F, w, ctx, full=False):
    d = F["s1"]
    lv = d.get("levels") or {}
    dc = d.get("data_check") or {}
    st1 = [state_badge(d.get("state")), tx(f"@{d.get('state_date')}", "muted")]
    if d.get("state_asif") not in (None, d.get("state")):
        st1 += [tx("AS-IF", "muted", dim=True), state_badge(d.get("state_asif"))]
    if not full:                                                  # the S1 tab shows the check in its own panel
        st1 += [tx("DATA CHECK", "muted", dim=True), status_badge(dc.get("status", "n/a"))]
    lines = [row(w, tx("STATE", "muted", dim=True), *st1)]
    lines.append(s1_scale(lv, w))
    lg = tx("✕ exit  ▲ 12m high  ▼ re-entry  ◆ QQQ" if not TH.ascii else "x exit  ^ 12m high  v re-entry  * QQQ", "muted", dim=True)
    cmp_ = ctx.level >= 2 and not full                            # compact HOME: scale + the three levels; legend and DD bar are on the S1 tab
    if not cmp_ and not (full and ctx.level >= 2):                # (the S1 tab drops only the legend when compact)
        lines.append(lg)
    lines.append(row(w, (tx("QQQ", "muted", dim=True), 9), (tx(f_px(lv.get("close")), "text", bold=True), 9, True), tx("12M HI", "muted", dim=True), tx(f_px(lv.get("hi12")), "text"), tx("DD", "muted", dim=True), pct_text(lv.get("dd_pct"))))
    ex_away = lv.get("drop_to_exit_pct")
    re_away = lv.get("rise_to_reentry_pct")
    bs = mosaic.line_bases(d) if lv.get("close") is not None and lv.get("exit_line") is not None else None
    if bs and not bs["same"]:
        lines.append(row(w, (tx("EXIT", "muted", dim=True), 9), (tx(f_px(lv.get("exit_line")), "down", bold=True), 9, True), tx("fall", "muted", dim=True),
                         tx("LIVE", "muted", dim=True), pct_text(bs["live"]["fall_pct"]), tx("CLOSE", "muted", dim=True), pct_text(bs["close"]["fall_pct"])))
    else:
        lines.append(row(w, (tx("EXIT", "muted", dim=True), 9), (tx(f_px(lv.get("exit_line")), "down", bold=True), 9, True), tx("fall", "muted", dim=True),
                         tx("CLOSE = LIVE", "muted", dim=True), pct_text(ex_away)))
    lines.append(row(w, (tx("RE-ENTRY", "muted", dim=True), 9), (tx(f_px(lv.get("reentry_line")), "warn", bold=True), 9, True), pct_text(re_away), tx("away", "muted", dim=True)))
    hi, ex, cl = lv.get("hi12"), lv.get("exit_line"), lv.get("close")
    frac = (hi - cl) / (hi - ex) if all(isnum(x) for x in (hi, ex, cl)) and hi > ex else None
    bw = max(8, w - 22)
    if cmp_:
        return lines
    lines.append(row(w, (tx("DD→EXIT", "muted", dim=True) if not TH.ascii else tx("DD>EXIT", "muted", dim=True), 9),
                     (bar(frac, bw, "warn" if (frac or 0) >= 0.75 else "accent"), bw), tx(f_lvl(frac * 100 if frac is not None else None, 0), "text")))
    return lines


def b_s1_next(F, w, ctx):
    d = F["s1"]
    nc = d.get("next_check") or {}
    dc = d.get("data_check") or {}
    lines = [row(w, (tx("NEXT CHECK", "muted", dim=True), 11), tx(f"{nc.get('date')} {nc.get('weekday')}", "bright", bold=True), tx(f"after {nc.get('after_et')} ET", "muted"),
                 tx("EARLY CLOSE", "warn") if nc.get("early_close") else Text(""), tx("DUE NOW", "down", bold=True) if nc.get("due_now") else Text(""))]
    lines.append(row(w, (tx("COUNTDOWN", "muted", dim=True), 11), tx(f"{nc.get('calendar_days')}d", "text", bold=True), tx(f"{nc.get('sessions')} sessions", "muted"),
                     tx("FILL", "muted", dim=True), tx(f"{nc.get('fill_date')} {nc.get('fill_weekday')} {nc.get('fill_at')}", "text")))
    tw = [(k, v) for k, v in (d.get("target_weights") or {}).items() if isnum(v) and v]
    if tw:
        lines.append(row(w, (tx("WEIGHTS", "muted", dim=True), 11), *[tx(f"{k} {v * 100:.0f}%", "text") for k, v in tw]))
    me = (d.get("month_ends") or []) if ctx.level < 2 else []
    if me:
        vals = [x[1] for x in me]
        sw = len(vals)
        lines.append(row(w, (tx("MONTH-ENDS", "muted", dim=True), 11), (sparkline(vals, sw), sw),
                         tx(f"{me[0][0][5:7]}/{me[0][0][2:4]} {f_px(vals[0])}", "muted"), tx("→", "muted"), tx(f"{me[-1][0][5:7]}-{me[-1][0][8:10]} {f_px(vals[-1])}", "text")))
    cf = d.get("confirmed_levels") or {}
    if d.get("provisional") and cf and ctx.level < 2:                               # only while the month is provisional do confirmed and as-if levels differ
        lines.append(row(w, (tx("CONFIRMED", "muted", dim=True), 11), (tx(f_px(cf.get("close")), "text"), 9, True), tx(cf.get("date", "n/a"), "muted"), tx("DD", "muted", dim=True), pct_text(cf.get("dd_pct"))))
        lines.append(row(w, (tx("", ), 11), tx("exit away", "muted", dim=True), pct_text(cf.get("drop_to_exit_pct")), tx("re-entry away", "muted", dim=True), pct_text(cf.get("rise_to_reentry_pct"))))
    srcs = dc.get("sources") or {}
    bad = [(n, sr) for n, sr in srcs.items() if str(sr.get("status", "")).upper() != "OK"]
    lines.append(row(w, (tx("DATA CHECK", "muted", dim=True), 11), status_badge(dc.get("status", "n/a")), tx(f"bar {dc.get('bar_state')}", "muted"), tx(f"latest {dc.get('latest_bar')}", "muted"),
                     tx(f"{len(srcs) - len(bad)}/{len(srcs)} sources OK", "muted") if srcs else Text("")))
    items = [cat((n + " ", "muted"), status_badge(str(sr.get("status", "n/a")).upper()), (f" n={sr.get('n_compared')} Δmax {sr.get('max_abs_diff')}", "muted")) for n, sr in bad]
    lines += flow(items, w)
    for k in ("mismatches", "issues"):
        for x in dc.get(k) or []:
            lines.append(cat((trunc(f"{k}: {x}", w), "warn")))
    return lines


def b_arms(F, w, ctx):
    d = F["arms"]
    cols = layout_cols([{"name": "arm", "w": 3, "prio": 9, "req": True}, {"name": "name", "flex": (8, 40), "prio": 6}, {"name": "state", "w": 6, "prio": 8},
                        {"name": "eq", "w": 11, "prio": 9, "req": True}, {"name": "since", "w": 8, "prio": 8}, {"name": "qqq", "w": 8, "prio": 5},
                        {"name": "xs", "w": 8, "prio": 9, "req": True}, {"name": "bar", "flex": (8, 31), "prio": 2}, {"name": "stale", "w": 5, "prio": 1}], w)
    lab = {"arm": "ARM", "name": "NAME", "state": "STATE", "eq": "EQUITY", "since": "SINCE", "qqq": "QQQ", "xs": "EXCESS", "bar": "◂ -5pt 0 +5pt ▸" if not TH.ascii else "-5 0 +5", "stale": ""}
    lines = [head(*[((lab[s_["name"]] if s_["name"] != "bar" or cw >= len(lab["bar"]) else "±5pt"), cw, s_["name"] in ("eq", "since", "qqq", "xs")) for s_, cw in cols], width=w)]
    for a in d.get("arms", [])[:by_level(ctx, 99, 99, 3)]:                    # compact: A (plain), B, C (= S1)
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            cells.append({"arm": lambda: (tx(a["arm"], "bright", bold=True), cw), "name": lambda: (tx(trunc(a["name"], cw), "text"), cw), "state": lambda: (state_badge(a["state"]), cw),
                          "eq": lambda: (tx(f_px(a.get("equity_usd")), "text"), cw, True), "since": lambda: (pct_text(a.get("since_inception_pct")), cw, True),
                          "qqq": lambda: (pct_text(a.get("qqq_since_inception_pct")), cw, True), "xs": lambda: (pct_text(a.get("excess_vs_qqq_pt")), cw, True),
                          "bar": lambda: (diverging(a.get("excess_vs_qqq_pt"), 5.0, cw), cw),
                          "stale": lambda: (tx("STALE", "down", bold=True) if a.get("stale") else Text(""), cw)}[n]())
        lines.append(row(w, *cells))
    ls = d.get("ledger_status")
    lines += note_lines(("" if ls in (None, "on schedule") else f"ledger {ls} │ ") + f"start {d.get('start_date')} │ price-only, pre-fill marks", w)
    return lines


# ---------- MACRO
def b_curve(F, w, ctx):
    d = F["rates"]
    cv = [c for c in d.get("curve", []) if c.get("tenor") not in ("3y", "7y")]          # the two points nobody trades off
    if ctx.level >= 3:
        cv = [c for c in cv if c.get("tenor") in ("3m", "2y", "10y", "30y")]            # mini: the shape in four points
    cols = layout_cols([{"name": "ten", "w": 5, "prio": 9, "req": True}, {"name": "y", "w": 7, "prio": 9, "req": True}, {"name": "bar", "flex": (8, 50), "prio": 3},
                        {"name": "m1", "w": 7, "prio": 2}, {"name": "d1m", "w": 7, "prio": 6}, {"name": "y1", "w": 7, "prio": 1}, {"name": "d1y", "w": 7, "prio": 8},
                        {"name": "db", "flex": (9, 30), "prio": 4}], w)
    lab = {"ten": "TENOR", "y": "YIELD", "bar": "", "m1": "1M AGO", "d1m": "Δ1M", "y1": "1Y AGO", "d1y": "Δ1Y", "db": "Δ1Y bar"}
    right = {"y", "m1", "d1m", "y1", "d1y"}
    lines = [head(*[(lab[s_["name"]], cw, s_["name"] in right) for s_, cw in cols], width=w)]
    top = max([c["latest"] for c in cv if isnum(c.get("latest"))] + [6.0])
    for c in cv:
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            cells.append({"ten": lambda: (tx(c["tenor"], "bright", bold=True), cw), "y": lambda: (tx(f_yld(c.get("latest")), "text", bold=True), cw, True),
                          "bar": lambda: (bar(c["latest"] / top if isnum(c.get("latest")) else None, cw, "accent"), cw),
                          "m1": lambda: (tx(f_yld(c.get("1m")), "muted"), cw, True), "d1m": lambda: (tx(f_bp(c.get("chg_1m_bp")), sgn_role(c.get("chg_1m_bp"))), cw, True),
                          "y1": lambda: (tx(f_yld(c.get("1y")), "muted"), cw, True), "d1y": lambda: (tx(f_bp(c.get("chg_1y_bp")), sgn_role(c.get("chg_1y_bp"))), cw, True),
                          "db": lambda: (diverging(c.get("chg_1y_bp"), 150.0, cw), cw)}[n]())
        lines.append(row(w, *cells))
    ad = d.get("actual_dates") or {}
    lines.append(cat((f"Δ vs 1m {ad.get('1m')} │ 1y {ad.get('1y')}", "muted", False, True)))
    return lines


def b_macro_snap(F, w, ctx):
    """Spreads, policy / credit and the four market drivers in one table (level, change, as-of per row)."""
    d = F["macro"]
    cols = layout_cols([{"name": "lab", "w": 15, "prio": 9, "req": True}, {"name": "lv", "w": 9, "prio": 9, "req": True}, {"name": "chg", "w": 8, "prio": 9, "req": True},
                        {"name": "bar", "flex": (8, 40), "prio": 3}, {"name": "asof", "w": 10, "prio": 7}], w)
    sp = d.get("spreads") or {}
    items = []                                                   # (label, level text, change text, bar, as_of, stale, flag)
    for k in ("2s10s", "3m10y"):
        s_ = sp.get(k)
        if s_:
            items.append((k, tx(f_bp(s_.get("bp")), sgn_role(s_.get("bp")), bold=True), tx(f"Δ{f_bp(s_.get('chg_bp'))}", sgn_role(s_.get("chg_bp"))),
                          lambda cw, s_=s_: diverging(s_.get("bp"), 100.0, cw), s_.get("as_of"), False, "inverted" if isnum(s_.get("bp")) and s_["bp"] < 0 else ""))
    for r in d.get("rates_other", []):
        scale = 10.0 if r["key"] == "hy_oas" else 6.0
        items.append((r["label"], tx(f_yld(r.get("value")), "text", bold=True), tx(f"Δ{f_bp(r.get('chg_bp'))}", sgn_role(r.get("chg_bp"))),
                      lambda cw, r=r, scale=scale: bar(r["value"] / scale if isnum(r.get("value")) else None, cw, "accent"), r.get("as_of"), r.get("stale"), ""))
    for m in d.get("markets", []):
        if m.get("key") == "btc":
            continue                                             # in the watchlist; not a driver for QQQ / QLD
        items.append((m["label"], tx(f_px(m.get("value")), "text", bold=True), pct_text(m.get("chg_pct")),
                      lambda cw, m=m: diverging(m.get("chg_pct"), 3.0, cw), m.get("as_of"), m.get("stale"), ""))
    if ctx.level >= 3:                                           # mini: the four that matter for the curve, policy, credit and vol
        items = [i for i in items if str(i[0]).startswith(("2s10s", "Fed funds", "HY OAS", "VIX"))]
    lab = {"lab": "", "lv": "LEVEL", "chg": "CHG", "bar": "", "asof": "AS OF"}
    lines = [head(*[(lab[s_["name"]], cw, s_["name"] in ("lv", "chg")) for s_, cw in cols], width=w)]
    for label, lv, chg, barf, asof, stale, flag in items:
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            cells.append({"lab": lambda: (tx(trunc(label, cw), "bright"), cw), "lv": lambda: (lv, cw, True), "chg": lambda: (chg, cw, True),
                          "bar": lambda: (barf(cw), cw), "asof": lambda: (tx(asof or "n/a", "muted"), cw)}[n]())
        if stale:
            cells.append(tx("STALE", "down", bold=True))
        if flag:
            cells.append(tx(flag, "warn"))
        lines.append(row(w, *cells))
    return lines


# ---------- multi-series charts (MARKETS compare, MACRO curve shape): one nice-tick axis, direct end labels, no legend box
SERIES_ROLES = ["c1", "c2", "c3", "c4", "c5"]


def _spread_rows(want, lo, hi):
    """Unique label rows for series ends: each wants a row; collisions are nudged down, then up, keeping the order of `want`."""
    order = sorted(range(len(want)), key=lambda i: (want[i], i))
    out, used = {}, set()
    for i in order:
        r = want[i]
        for cand in sorted(range(lo, hi + 1), key=lambda x: (abs(x - r), x)):
            if cand not in used:
                out[i] = cand
                used.add(cand)
                break
    return out


def multi_chart(series, width, rows, xlabels, base=None, unit_fmt=None, end_text=None, xs=None):
    """series: [{name, vals (list of numbers, same length), role, bold}]. One braille canvas, y axis with nice ticks (chartkit.nice_ticks),
    `base` = optional reference level drawn dotted (100 for rebased charts), each series labelled at its right end with end_text(s) -> str.
    xlabels: [(fraction 0..1, text)] placed under the axis. xs: optional x positions (0..1) per point (default evenly spaced).
    Returns (lines, meta) with rows + 2 lines (plot, axis, labels)."""
    mode = canvas_mode()
    hres, vres = {"braille": (2, 4), "half": (1, 2), "ascii": (1, 1)}[mode]
    vals = [v for s in series for v in s["vals"] if isnum(v)] + ([base] if isnum(base) else [])
    if not vals:
        return [cat(("n/a", "muted", False, True))], {"rows": rows}
    lo, hi = chartkit._y_range(vals)
    span = hi - lo
    ph = max(4, rows)
    ticks, step, dec = chartkit.nice_ticks(lo, hi, max(2, ph // 2))

    def row_of(p):
        return ph - 1 - min(max(int(math.floor((p - lo) / span * ph)), 0), ph - 1)
    fmt = unit_fmt or (lambda x: f"{x:,.{dec}f}")
    tick_rows = {}
    for t in ticks:
        tick_rows.setdefault(row_of(t), t)
    tl = {r: fmt(t) for r, t in tick_rows.items()}
    lw = max(len(x) for x in tl.values()) if tl else 4
    ends = [(s["vals"][-1] if s["vals"] else None) for s in series]
    lab_txt = [end_text(s) if end_text else s["name"] for s in series]
    rw = max([len(x) for x in lab_txt] + [3]) + 2
    pw = max(8, width - lw - 2 - rw)
    cv = Canvas(pw, ph, mode)
    W, H = cv.W, cv.H
    for s in series:
        cv.ascii_ch[s["name"]] = s["name"].lstrip("^")[:1]
    if isnum(base) and lo < base < hi:
        by = int(round((hi - base) / span * (H - 1)))
        for x in range(0, W, 3):
            cv.dot("base", x, by)
    for s in series:
        v = s["vals"]
        n = len(v)
        pts = [((xs[i] if xs else (i / (n - 1) if n > 1 else 0.0)) * (W - 1), (hi - x) / span * (H - 1)) for i, x in enumerate(v) if isnum(x)]
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            cv.line(s["name"], x0, y0, x1, y1)
        if len(pts) == 1:
            cv.dot(s["name"], *pts[0])
    order = [s["name"] for s in series] + ["base"]
    role_of = {s["name"]: s.get("role", "text") for s in series}
    plot = cv.render(order, lambda layer, cx: TH.style(role_of.get(layer, "muted"), dim=(layer == "base")))
    ver = "│" if not TH.ascii else "|"
    want = [row_of(e) if isnum(e) else ph - 1 for e in ends]
    place = _spread_rows(want, 0, ph - 1)
    byrow = {place[i]: i for i in place}
    lines = []
    for r in range(ph):
        lab = tl.get(r)
        left = cat((lab.rjust(lw) if lab else " " * lw, "muted"), (" " + ("┤" if lab and not TH.ascii else ("+" if lab else ver)), "border")) if True else Text("")
        ln = cat(left, plot[r])
        i = byrow.get(r)
        if i is not None:
            ln.append_text(cat(" ", (lab_txt[i], series[i].get("role", "text"), bool(series[i].get("bold")))))
        lines.append(ln)
    axis = cat((" " * lw + " ", "border"), (("└" if not TH.ascii else "+") + ("─" if not TH.ascii else "-") * pw, "border"))
    lines.append(axis)
    xl = [" "] * (lw + 2 + pw + 1)
    last_end = -2
    for f, t in sorted(xlabels):
        c0 = lw + 2 + int(round(f * (pw - 1)))
        c0 = max(lw + 2, min(lw + 2 + pw - len(t), c0 - len(t) // 2))        # centred on its tick, kept inside the plot
        if c0 < last_end + 1:
            continue                                                         # never print two labels into each other
        for k, chx in enumerate(t):
            xl[c0 + k] = chx
        last_end = c0 + len(t)
    lines.append(tx("".join(xl).rstrip(), "muted"))
    return lines, {"rows": ph, "lo": lo, "hi": hi, "pw": pw}


CMP_SYMS = ["QQQ", "SPY", "IWM", "TLT", "GLD"]
CMP_DAYS = 91


def cmp_rebased(d):
    """cmp feed -> [(sym, dates, rebased closes)] on the dates every series has (rebased to 100 at the first common date,
    the same rule as `mt chart --vs`), or [] when there is no common history."""
    ser = {k: dict((str(t)[:10], c) for t, c in v if isnum(c)) for k, v in (d.get("series") or {}).items()}
    names = [s for s in (d.get("symbols") or list(ser)) if s in ser and len(ser[s]) >= 2]
    if len(names) < 2:
        return []
    common = sorted(set.intersection(*[set(ser[n]) for n in names]))
    if len(common) < 5:
        return []
    return [(n, common, [ser[n][t] / ser[n][common[0]] * 100.0 for t in common]) for n in names]


def b_cmp(F, w, ctx):
    d = F["cmp:3mo"]
    rb = cmp_rebased(d)
    if not rb:
        return [cat(("no common history for the comparison", "muted", False, True))]
    rows = (ctx.room if ctx.room is not None else 11) - 2
    series = [{"name": n, "vals": v, "role": SERIES_ROLES[i % len(SERIES_ROLES)], "bold": i == 0} for i, (n, _, v) in enumerate(rb)]
    dates = rb[0][1]
    xl = [(0.0, dt.date.fromisoformat(dates[0]).strftime("%b %d")), (1.0, dt.date.fromisoformat(dates[-1]).strftime("%b %d"))]
    lines, _ = multi_chart(series, w, rows, xl, base=100.0, unit_fmt=lambda x: f"{x:,.0f}",
                           end_text=lambda s: f"{s['name'].lstrip('^'):<4}{f_pct(s['vals'][-1] - 100, 1)}")
    return lines


def _mmm(txt):
    return txt


CURVE_TENORS = ["1m", "3m", "6m", "1y", "2y", "5y", "10y", "20y", "30y"]


def b_curve_shape(F, w, ctx):
    """Yield by tenor now vs 1 month and 1 year ago (x = tenor, y = yield %), from the same `mt rates` feed as the table."""
    d = F["rates"]
    cv = {c["tenor"]: c for c in d.get("curve", [])}
    ten = [t for t in CURVE_TENORS if t in cv and isnum(cv[t].get("latest"))]
    if len(ten) < 3:
        return [cat(("no curve", "muted", False, True))]
    ad = d.get("actual_dates") or {}
    spec = [("now", "latest", "c1", True, d.get("date") or d.get("as_of")), ("1M", "1m", "c4", False, ad.get("1m")), ("1Y", "1y", "c5", False, ad.get("1y"))]
    series = []
    for name, key, role, bold, when in spec:
        vals = [cv[t].get(key) for t in ten]
        if sum(isnum(v) for v in vals) >= 3:
            series.append({"name": name, "vals": vals, "role": role, "bold": bold})
    rows = (ctx.room if ctx.room is not None else 9) - 2
    xs = [i / (len(ten) - 1) for i in range(len(ten))]
    pw = max(8, w - 4 - 2 - 12)
    step = 1 if pw >= 5 * (len(ten) - 1) else 2
    xl = [(xs[i], t) for i, t in enumerate(ten) if i % step == 0 or i == len(ten) - 1]
    lines, _ = multi_chart(series, w, rows, xl, unit_fmt=lambda x: f"{x:.1f}%", xs=xs,
                           end_text=lambda s: f"{s['name']:<4}{f_yld(next((v for v in reversed(s['vals']) if isnum(v)), None))}")
    return lines


def mini_line(vals, width, rows, role="accent"):
    """A `rows`-tall braille line of `vals` scaled to its own min..max (taller sparkline): list[Text] of exactly `width` cells."""
    good = [v for v in vals if isnum(v)]
    cv = Canvas(width, rows, "braille")
    lo, hi = min(good), max(good)
    span = (hi - lo) or 1.0
    n = len(vals)
    pts = [(i / (n - 1) * (cv.W - 1), (hi - v) / span * (cv.H - 1)) for i, v in enumerate(vals) if isnum(v)]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        cv.line("v", x0, y0, x1, y1)
    return cv.render(["v"], lambda layer, cx: TH.style(role))


SERIES_DEF = [("T10Y2Y", "2s10s", "bp"), ("DGS10", "10y", "%"), ("DFII10", "10y real", "%"), ("T10YIE", "10y BE", "%"), ("BAMLH0A0HYM2", "HY OAS", "%"),
              ("DFF", "Fed funds", "%"), ("VIXCLS", "VIX", "")]


def series_summary(pts, unit):
    """[(date, value)] -> {last, lo, hi, d1m (change over ~1 month, bp for % series), n}; None when fewer than 2 points."""
    pts = [(str(t)[:10], v) for t, v in pts if isnum(v)]
    if len(pts) < 2:
        return None
    last_d = dt.date.fromisoformat(pts[-1][0])
    prior = [v for t, v in pts if t <= (last_d - dt.timedelta(days=30)).isoformat()]
    scale = 100.0 if unit in ("bp", "%") else 1.0                      # % series change in bp; VIX in points
    vals = [v for _, v in pts]
    return {"last": vals[-1] * (100.0 if unit == "bp" else 1.0), "lo": min(vals) * (100.0 if unit == "bp" else 1.0),
            "hi": max(vals) * (100.0 if unit == "bp" else 1.0), "d1m": (vals[-1] - prior[-1]) * scale if prior else None, "n": len(vals), "date": pts[-1][0]}


def b_series(F, w, ctx):
    """Key macro series, 1 year: line (1 row, or 2 rows when the terminal is tall), last, 1-month change, where the last sits in its 1Y range."""
    d = F["series:1y"]
    ser = d.get("series") or {}
    cols = layout_cols([{"name": "lab", "w": 9, "prio": 9, "req": True}, {"name": "spark", "flex": (12, 44), "prio": 8},
                        {"name": "last", "w": 7, "prio": 9, "req": True}, {"name": "d1m", "w": 7, "prio": 6},
                        {"name": "rng", "flex": (19, 30), "prio": 3}], w)
    lab = {"lab": "", "spark": "1Y", "last": "LAST", "d1m": "Δ1M", "rng": "1Y LOW ─ HIGH"}
    lines = [head(*[(lab[s_["name"]], cw, s_["name"] in ("last", "d1m")) for s_, cw in cols], width=w)]
    items = [(sid, name, unit, (ser.get(sid) or {}).get("pts") or []) for sid, name, unit in SERIES_DEF]
    items = [(sid, name, unit, pts, series_summary(pts, unit)) for sid, name, unit, pts in items]
    items = [it for it in items if it[4]]
    tall = ctx.room is not None and canvas_mode() != "ascii" and ctx.room >= 2 * len(items) + 1
    for sid, name, unit, pts, sm in items:
        vals = [v * (100.0 if unit == "bp" else 1.0) for _, v in pts if isnum(v)]
        fmtv = (lambda x: f"{x:+.0f}bp") if unit == "bp" else (f_yld if unit == "%" else f_px)

        def rng(cw):
            bw = max(5, cw - 14)
            return cat(fit(tx(fmtv(sm["lo"]), "muted"), 6, right=True), " ", range_pos(sm["last"], sm["lo"], sm["hi"], bw), " ", tx(fmtv(sm["hi"]), "muted"))
        sp = {s_["name"]: cw for s_, cw in cols}.get("spark")
        mini = mini_line(vals, sp, 2) if tall and sp else None
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            cells.append({"lab": lambda: (tx(name, "bright", bold=True), cw), "spark": lambda: ((mini[0] if mini else sparkline(vals, cw, "accent")), cw),
                          "last": lambda: (tx(fmtv(sm["last"]), "text", bold=True), cw, True),
                          "d1m": lambda: (tx(f_bp(sm["d1m"]) if unit else f_sgn(sm["d1m"], 2), sgn_role(sm["d1m"])), cw, True),
                          "rng": lambda: (rng(cw), cw)}[n]())
        lines.append(row(w, *cells))
        if mini:
            lines.append(row(w, *[(tx("", None), cw) if s_["name"] != "spark" else (mini[1], cw) for s_, cw in cols]))
    if len(lines) == 1:
        return [cat(("no series data", "muted", False, True))]
    return lines


# ---------- FLOWS
GRP = {"AssetMgr": "AM", "LevFunds": "LF", "MgdMoney": "MM", "Prod/Merc": "PM", "Dealer": "DL", "Other": "OT"}


def b_cftc(F, w, ctx):
    d = F["cftc"]
    gw = max(6, min(44, (w - 38) // 2))
    lines = [head(("CONTRACT", 18), ("GROUP PERCENTILE (3Y, 0-100)", 0), width=w)]
    others = []
    keep = CFTC_CORE if ctx.level < 2 else CFTC_CORE[:2] + ("VIX",)          # compact: equity index and VIX
    for c in d.get("contracts", []):
        if c["label"] not in keep and ctx.level >= 2:
            continue                                          # snug and smaller: core contracts only, no extremes line
        if c["label"] not in CFTC_CORE:                       # the rest only when a group is at an extreme (>=90 or <=10)
            ex = [g for g in c.get("groups", []) if isnum(g.get("pctile_3y")) and (g["pctile_3y"] >= 90 or g["pctile_3y"] <= 10)]
            if ex:
                others.append(cat((trunc(c["label"], 14), "text"), *[x for g in ex for x in ((" " + GRP.get(g["group"], g["group"][:2]) + " ", "muted"), _cftc_pct(g["pctile_3y"]))]))
            continue
        parts = [(tx(trunc(c["label"], 18), "text"), 18)]
        for g in c.get("groups", []):
            p = g.get("pctile_3y")
            tag = GRP.get(g["group"], g["group"][:2])
            parts += [(tx(tag, "muted"), 2), (pct_gauge(p, gw), gw), (_cftc_pct(p), 4, True)]
        lines.append(row(w, *parts))
    if others:
        lines += flow([tx("OTHER EXTREMES", "muted", dim=True)] + others, w, sep="   ")
    if ctx.level < 1:
        lines += note_lines(f"next report {d.get('next_report_date')} (release {(d.get('next_release_est') or '')[:10]})", w)
    return lines


def b_short(F, w, ctx):
    d = F["short"]
    bw = max(8, min(30, w - 40))
    lines = [head(("TICKER", 7), ("SHORT%", 7, True), ("", bw), ("5D", 5), ("DATE", 10), width=w)]
    for t in d.get("tickers", [])[:by_level(ctx, 9, 3, 2)]:
        l = t.get("latest")
        if not l:
            lines.append(row(w, (tx(t["ticker"], "bright", bold=True), 7), tx("n/a", "muted")))
            continue
        hist = [h["short_ratio_pct"] for h in reversed(t.get("history", []))]
        lines.append(row(w, (tx(t["ticker"], "bright", bold=True), 7), (tx(f_lvl(l.get("short_ratio_pct"), 1), "text", bold=True), 7, True),
                         (bar(l["short_ratio_pct"] / 100.0 if isnum(l.get("short_ratio_pct")) else None, bw, "accent"), bw), (sparkline(hist, 5), 5), (tx(l.get("date") or "n/a", "muted"), 10)))
    return lines


def b_insider(F, w, ctx):
    k = f"insider:{ctx.insider}"
    d = F[k]
    s = d.get("summary") or {}
    buy, sell = s.get("open_mkt_buy_value"), s.get("open_mkt_sell_value")
    top = max([x for x in (buy, sell) if isnum(x)] + [1])
    bw = max(8, min(30, w - 36))
    lines = [row(w, tx(f"{s.get('window_days')}d", "muted"), tx(f"{s.get('filings_scanned')} filings", "muted"), tx("open-market", "muted", dim=True))] if ctx.level < 2 else []
    lines.append(row(w, (tx("BUY", "up", bold=True), 5), (bar(buy / top if isnum(buy) else None, bw, "up"), bw), (tx(f_big(buy), "text"), 10, True), tx(f"n={s.get('buy_count')}", "muted")))
    lines.append(row(w, (tx("SELL", "down", bold=True), 5), (bar(sell / top if isnum(sell) else None, bw, "down"), bw), (tx(f_big(sell), "text"), 10, True), tx(f"n={s.get('sell_count')}", "muted")))
    lines.append(row(w, (tx("NET", "muted", dim=True), 5), (tx(f_big(s.get("net_value")), sgn_role(s.get("net_value")), bold=True), 10), *([tx(f"{s.get('window_days')}d", "muted")] if ctx.level >= 2 else []), tx(f"10b5-1 sells {f_big(s.get('open_mkt_sell_value_10b5_1'))} ({s.get('sell_count_10b5_1')})", "muted")))
    return lines


def b_congress(F, w, ctx):
    d = F["congress"]
    trades = (d.get("trades") or [])[:by_level(ctx, 12, 3, 3)]
    aw = max([len(str(t.get("amount") or "n/a")) for t in trades] + [6])
    cols = layout_cols([{"name": "date", "w": 10, "prio": 3}, {"name": "member", "flex": (10, 24), "prio": 6}, {"name": "tkr", "w": 6, "prio": 9, "req": True},
                        {"name": "type", "w": 7, "prio": 8}, {"name": "amt", "w": aw, "prio": 9, "req": True}, {"name": "delay", "w": 5, "prio": 7},
                        {"name": "late", "w": 4, "prio": 2}], w)
    lab = {"date": "TX DATE", "member": "MEMBER", "tkr": "TKR", "type": "TYPE", "amt": "AMOUNT", "delay": "DELAY", "late": ""}
    lines = [head(*[(lab[s_["name"]], cw, s_["name"] == "delay") for s_, cw in cols], width=w)]
    for t in trades:
        ty = str(t.get("type")).replace("sell (partial)", "sell(p)")
        role = "up" if ty == "buy" else ("down" if ty.startswith("sell") else "muted")
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            c = {"date": lambda: (tx(t.get("tx_date") or "n/a", "muted"), cw), "member": lambda: (tx(trunc(t.get("member"), cw), "text"), cw),
                 "tkr": lambda: (tx(t.get("ticker") or "-", "bright", bold=True), cw), "type": lambda: (tx(trunc(ty, cw), role, bold=True), cw),
                 "amt": lambda: (tx(str(t.get("amount") or "n/a"), "text"), cw),
                 "delay": lambda: (tx(f"{t.get('delay_days')}d", "warn" if t.get("late") else "muted"), cw, True),
                 "late": lambda: (tx("LATE", "warn", bold=True) if t.get("late") else Text(""), cw)}[n]()
            cells.append(c)
        lines.append(row(w, *cells))
    note = f"latest {d.get('latest_trade_date')}" + (f" │ {d.get('parse_failures')} unparsed" if d.get("parse_failures") else "")
    if ctx.level < 2:
        lines += note_lines(note, w)
    return lines


def b_13f(F, w, ctx):
    d = F[f"13f:{ctx.filer}"]
    lines = rowf(w, tx(trunc(d.get("filer"), 24), "bright", bold=True), tx(f"{d.get('period')}", "muted"), tx(f"total {f_big(d.get('total_value'))}", "text"), tx(f"{d.get('num_positions')} pos", "muted"))
    cols = layout_cols([{"name": "n", "w": 2, "prio": 5}, {"name": "iss", "flex": (8, 22), "prio": 9, "req": True}, {"name": "val", "w": 9, "prio": 9, "req": True},
                        {"name": "pct", "w": 7, "prio": 8}, {"name": "bar", "flex": (4, 20), "prio": 2}, {"name": "chg", "w": 14, "prio": 7}], w)
    lab = {"n": "#", "iss": "ISSUER", "val": "VALUE", "pct": "% PORT", "bar": "", "chg": "CHG"}
    lines.append(head(*[(lab[s_["name"]], cw, s_["name"] in ("n", "val", "pct")) for s_, cw in cols], width=w))
    top = max([p.get("pct_portfolio") or 0 for p in d.get("positions", [])] + [1])
    for i, p in enumerate(d.get("positions", [])[:by_level(ctx, 12, 3, 3)], 1):
        ch = p.get("change") or ""
        pc = p.get("shares_change_pct")
        role = {"new": "up", "added": "up", "reduced": "down", "trimmed": "down"}.get(ch, "muted")
        chs = ch if not isnum(pc) or ch in ("unchanged", "new") else f"{ch} {pc:+.1f}%"
        if ch == "unchanged":
            chs = "-" if TH.ascii else "·"                                              # no change is the common case: say it with one dot, not a word
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            cells.append({"n": lambda: (tx(str(i), "muted"), cw, True), "iss": lambda: (tx(trunc(p.get("issuer"), cw), "text"), cw),
                          "val": lambda: (tx(f_big(p.get("value")), "text"), cw, True), "pct": lambda: (tx(f_lvl(p.get("pct_portfolio"), 1), "text"), cw, True),
                          "bar": lambda: (bar((p.get("pct_portfolio") or 0) / top, cw, "accent"), cw), "chg": lambda: (tx(chs, role), cw)}[n]())
        lines.append(row(w, *cells))
    return lines


# ---------- FORECAST
def vol_badge(tr):
    return tx("[VOL SKILL]", "bright", bold=True) if tr.get("vol_skill") else tx("[NO VOL SKILL]", "muted", dim=True)


def dir_badge(tr):
    return tx("[DIR EDGE]", "bright", bold=True) if tr.get("direction_edge") else tx("[NO EDGE]", "muted", dim=True)


def b_track(F, w, ctx):
    d = F[f"forecast:{ctx.sym}"]
    tr = d.get("track_record") or {}
    bw = max(8, w - 30)
    lines = []
    for k, nom, lab in (("coverage_90_pct", 90.0, "COV 90"), ("coverage_50_pct", 50.0, "COV 50")):
        v = tr.get(k)
        b = bar(v / 100 if isnum(v) else None, bw, "accent")
        lines.append(row(w, (tx(lab, "muted", dim=True), 7), (tx(f_lvl(v, 1), "text", bold=True), 7, True), (b, bw), tx(f"nominal {nom:.0f}", "muted")))
    ci = tr.get("vol_skill_ci_pct") or [None, None]
    lines.append(row(w, (tx("VOL SKILL", "muted", dim=True), 10), tx(f_lvl(tr.get("vol_skill_pct"), 1), "text", bold=True), tx(f"CI [{f_num(ci[0], 1)}, {f_num(ci[1], 1)}]", "muted"), vol_badge(tr)))
    lines.append(row(w, (tx("BRIER SKILL", "muted", dim=True), 12), tx(f_lvl(tr.get("brier_skill_pct"), 1), "text", bold=True), dir_badge(tr), tx(f"n={tr.get('n')}  {tr.get('first_origin')}..{tr.get('last_origin')}", "muted")))
    lines.append(cat((trunc(f"verdict: {d.get('verdict')}", w), "muted", False, True)))
    return lines


def b_scorecard(F, w, ctx):
    d = F["scorecard"]
    rows = [r for r in d.get("rows", []) if r.get("symbol") == ctx.sym]
    bl = d.get("bottom_line") or f"{d.get('n_pass')} of {d.get('n_trials')} trials passed (about {d.get('expected_by_chance')} expected by chance)"
    lines = [cat((x, "text" if i == 0 else "muted")) for i, x in enumerate(textwrap.wrap(bl, max(10, w)))]
    if ctx.level >= 3:
        return lines                                             # mini: the verdict sentence, not the table
    cols = layout_cols([{"name": "sig", "w": 10, "prio": 9, "req": True}, {"name": "xs", "w": 10, "prio": 9, "req": True}, {"name": "bh", "w": 8, "prio": 5},
                        {"name": "inm", "w": 7, "prio": 2}, {"name": "p", "w": 7, "prio": 8}, {"name": "pb", "w": 7, "prio": 4}, {"name": "v", "w": 8, "prio": 9, "req": True}], w)
    lab = {"sig": "SIGNAL", "xs": "UNSEEN XS", "bh": "VS B&H", "inm": "IN MKT", "p": "p", "pb": "p BONF", "v": "VERDICT"}
    lines.append(head(*[(lab[s_["name"]], cw, s_["name"] not in ("sig", "v")) for s_, cw in cols], width=w))
    for r in rows[:by_level(ctx, 99, 99, 4, 2)]:
        v = r.get("verdict")
        cells = []
        for s_, cw in cols:
            n = s_["name"]
            cells.append({"sig": lambda: (tx(r["signal"], "text"), cw), "xs": lambda: (tx(f_pct(r.get("unseen_excess_pt"), 2), sgn_role(r.get("unseen_excess_pt"))), cw, True),
                          "bh": lambda: (tx(f_pct(r.get("unseen_excess_vs_buyhold_pt"), 2), sgn_role(r.get("unseen_excess_vs_buyhold_pt"))), cw, True),
                          "inm": lambda: (tx(f_lvl(r.get("time_in_market_pct"), 0), "muted"), cw, True), "p": lambda: (tx(f_num(r.get("p"), 3), "text"), cw, True),
                          "pb": lambda: (tx(f_num(r.get("p_bonferroni"), 3), "muted"), cw, True),
                          "v": lambda: (tx(str(v), "up" if v == "PASS" else "muted", bold=(v == "PASS")), cw)}[n]())
        lines.append(row(w, *cells))
    if not rows:
        lines.append(cat((f"no scorecard rows for {ctx.sym} (battery covers: {', '.join(sorted({r['symbol'] for r in d.get('rows', [])}))})", "muted")))
    return lines


# ---------- HOME
def policy_of(d, comp):
    """(mode, reason) for a forecast component from the JSON `shown_policy` (show|dim|hide) with its stated reason.
    Falls back to the `useful` flags only when shown_policy is absent."""
    sp = d.get("shown_policy") or {}
    raw = sp.get(comp)
    reason = (sp.get("reasons") or {}).get(comp, "")
    mode = None
    if isinstance(raw, str):
        mode = raw
    elif isinstance(raw, dict):
        m = next((raw[k] for k in ("mode", "policy", "show") if isinstance(raw.get(k), str)), None)
        mode = m if m else ("show" if raw.get("show") is True else ("hide" if raw.get("show") is False else None))
        reason = raw.get("reason") or reason
    if mode is None:
        u = d.get("useful") or {}
        mode = {"vol": "show" if (u.get("vol") or {}).get("skill") else "dim",
                "tails": "show" if (u.get("tails") or {}).get("calibrated") else "dim",
                "direction": "show" if (u.get("direction") or {}).get("edge") else "hide"}.get(comp, "show")
    return mode if mode in ("show", "dim", "hide") else "dim", reason


def mode_badge(comp, mode):
    lab = {"vol": "VOL", "tails": "TAILS", "direction": "DIR"}[comp]
    if mode == "show":
        return tx(f"[{lab} OK]", "bright", bold=True)
    if comp == "tails" and mode == "dim":
        return tx("[INDICATIVE]", "warn", bold=True)
    if comp == "direction":
        return tx("[NO EDGE]", "muted", dim=True)
    return tx(f"[{lab} {mode.upper()}]", "muted", dim=True)


def _dim_lines(lines):
    out = []
    for ln in lines:
        ln = ln.copy()
        ln.stylize("dim")
        out.append(ln)
    return out


def hist_closes(F, sym):
    h = F.get(f"hist:{sym}")
    return [b["close"] for b in (h or {}).get("bars", []) if isnum(b.get("close"))]


def cone_readout(d, closes, day, w):
    """One line at forecast day `day` (+N = into the horizon, <=0 = history): band prices and % vs the last price."""
    price, h = d.get("price"), d.get("horizon_days") or 21
    q = d.get("quantiles") or {}
    paths, H, _ = cone_paths(d.get("fan"), price, q, h)
    day = max(-(len(closes) - 1 if closes else 0), min(int(day), H))
    if day <= 0:
        if not closes:
            return []
        px = closes[min(len(closes) - 1, max(0, len(closes) - 1 + day))]
        return [row(w, tx(("today" if day == 0 else f"{day}d"), "bright", bold=True), tx(f"close {f_px(px)}", "text"),
                    pct_text((px / price - 1) * 100 if isnum(price) and price else None))]
    if not paths:
        return []
    items = [tx(f"+{day}d", "bright", bold=True)]
    for k in (CONE_PATH_KEYS if w >= 92 else [k for k in CONE_PATH_KEYS if k in ("p05", "p50", "p95")]):
        v = _at_day(paths[k], day)
        pv = (v / price - 1) * 100 if isnum(price) and price else None
        items.append(cat((k + " ", "muted"), (f_px(v), "text", k == "p50"), " ", (f_pct(pv, 1), sgn_role(pv) if isnum(pv) else "muted")))
    return [row(w, *items)]


def tested_band_line(d, w):
    """Walk-forward band hit rates for this symbol (the `mt forecast-table` cache), next to the cone they test."""
    lk = d.get("tested_band_record")
    if not lk:
        return [row(w, tx("TESTED", "muted"), tx("no cache: run mt forecast-table", "muted", dim=True))]
    ok90, ok50 = abs(lk["cov90"] - 90) <= 3, abs(lk["cov50"] - 50) <= 5
    return [row(w, tx("TESTED", "muted"), tx(f"n={lk['n']}", "muted"), tx(f"90% band hit {lk['cov90']:.1f}", "text" if ok90 else "warn"),
                tx(f"50% band hit {lk['cov50']:.1f}", "text" if ok50 else "warn"), tx(f"[{str(lk['label']).upper()}]", "bright" if (ok90 and ok50) else "warn", bold=True),
                tx(f"as of {lk.get('as_of')}", "muted", dim=True))]


def cone_block(d, closes, w, rows, compact=False, cursor=None):
    """Header, cone (+ probability strip), then at most three lines: horizon quantile table, vol + direction tag, track record.
    compact (HOME): header + cone only."""
    q, qp = d.get("quantiles") or {}, d.get("quantiles_pct") or {}
    tm, _ = policy_of(d, "tails")
    vm, _ = policy_of(d, "vol")
    dm, _ = policy_of(d, "direction")
    h = d.get("horizon_days") or 21
    lines = [row(w, tx(d.get("symbol"), "bright", bold=True), tx(f_px(d.get("price")), "text", bold=True), tx(f"{h}d", "muted"),
                 mode_badge("tails", tm) if tm != "show" else tx("", "muted"))]
    if tm == "hide":
        return lines + [tx("cone hidden by policy", "muted", dim=True)]
    probs = {"up": d.get("p_up_pct") if dm == "show" else None, "d10": d.get("p_drop10_pct"), "d20": d.get("p_drop20_pct")}
    ch, meta = cone_chart(closes, d.get("fan"), d.get("price"), q, h, w, rows, density=d.get("density"), qpct=qp, probs=probs, compact=compact, cursor=cursor)
    lines += ch
    if compact:
        return lines
    lines += cone_readout(d, closes, h if cursor is None else cursor, w)
    vc, tr = d.get("vol_components") or {}, d.get("track_record") or {}
    vl = [tx(f"VOL {f_lvl(d.get('vol_ann_pct'), 2)}", "pink", bold=True), mode_badge("vol", vm)]
    if isnum(vc.get("ewma_ann_pct")) or isnum(vc.get("realized_1y_ann_pct")):
        vl.append(tx(f"ewma {f_lvl(vc.get('ewma_ann_pct'), 1)}  1y {f_lvl(vc.get('realized_1y_ann_pct'), 1)}", "muted"))
    if isnum(tr.get("vol_skill_pct")):
        vl.append(tx(f"skill {f_pct(tr.get('vol_skill_pct'), 1)}", "text"))
    vl += [tx(t, "text") for t in meta["p_unplaced"]]
    vl.append(tx("[DIRECTION UNPROVEN]", "warn", bold=True) if dm != "show" else tx("[DIRECTION INDICATIVE]", "warn", bold=True))
    lines += rowf(w, *vl, sep="  ")
    lines += tested_band_line(d, w)
    return lines


def b_cone(F, w, ctx):
    d = F[f"forecast:{ctx.sym}"]
    rows = max(20, min(40, ctx.body_h - 15)) if ctx.level < 2 else max(6, ctx.body_h - 12 - (2 if ctx.level >= 3 or ctx.width < 100 else 0))       # 20 rows at 40 terminal rows, taller on tall ones; compact: what is left
    return cone_block(d, hist_closes(F, ctx.sym), w, rows, cursor=ctx.fc_cursor)


def b_risk(F, w, ctx):
    """HOME: QQQ cone (compact) + vol/tail lines for QQQ and SPY. Policy decides what is full strength."""
    lines = []
    d = F.get("forecast:QQQ")
    if d and ctx.level < 2:                                        # compact: the numbers below, not the drawing
        lines += cone_block(d, hist_closes(F, "QQQ"), w, 6, compact=True)
    for sym in ("QQQ", "SPY"):
        d = F.get(f"forecast:{sym}")
        if not d:
            lines.append(cat((f"{sym}: no data", "muted")))
            continue
        vm, _ = policy_of(d, "vol")
        tm, _ = policy_of(d, "tails")
        dm, _ = policy_of(d, "direction")
        ln = row(w, (tx(sym, "bright", bold=True), 4), tx(f"VOL {f_lvl(d.get('vol_ann_pct'), 2)}", "pink", bold=True), mode_badge("vol", vm),
                 tx(("P(≤-10%) " if not TH.ascii else "P(<=-10%) ") + f_lvl(d.get("p_drop10_pct"), 1), "warn"),
                 tx(("P(≤-20%) " if not TH.ascii else "P(<=-20%) ") + f_lvl(d.get("p_drop20_pct"), 1), "warn"), mode_badge("direction", dm) if dm != "show" else tx(f"P(up) {f_lvl(d.get('p_up_pct'), 1)}", "text"))
        if vm != "show":
            ln.stylize("dim")
        lines.append(ln)
    return lines


def b_acc_track(F, w, ctx):
    lines = []
    bw = max(8, min(24, w - 46))
    for sym in ("QQQ", "SPY"):
        d = F.get(f"forecast:{sym}")
        if not d:
            lines.append(cat((f"{sym}: no data", "muted")))
            continue
        tr = d.get("track_record") or {}
        vm, _ = policy_of(d, "vol")
        tm, _ = policy_of(d, "tails")
        lines.append(row(w, tx(sym, "bright", bold=True), tx(f"n={tr.get('n')}", "muted"), tx(f"{tr.get('first_origin')}..{tr.get('last_origin')}", "muted"), mode_badge("vol", vm), mode_badge("tails", tm)))
        for k, nom, lab in (("coverage_90_pct", 90.0, "COV 90"), ("coverage_50_pct", 50.0, "COV 50"))[:2 if ctx.level < 2 else 1]:
            v = tr.get(k)
            lines.append(row(w, (tx(lab, "muted", dim=True), 7), (tx(f_lvl(v, 1), "text", bold=True), 7, True), (bar(v / 100 if isnum(v) else None, bw, "accent"), bw), tx(f"nominal {nom:.0f}", "muted")))
        ci = tr.get("vol_skill_ci_pct") or [None, None]
        vs = [(tx("VOL SKILL", "muted", dim=True), 10), tx(f_lvl(tr.get("vol_skill_pct"), 1), "text", bold=True), tx(f"CI [{f_num(ci[0], 1)}, {f_num(ci[1], 1)}]", "muted")]
        bs = [(tx("BRIER SKILL", "muted", dim=True), 12), tx(f_lvl(tr.get("brier_skill_pct"), 1), "text", bold=True), mode_badge("direction", policy_of(d, "direction")[0])]
        if ctx.level >= 2:                                         # compact: skill and Brier share a row, no spacer
            lines.append(row(w, *vs, tx("│", "border"), *bs))
        else:
            lines.append(row(w, *vs))
            lines.append(row(w, *bs))
            lines.append(Text(""))
    if F.get("ledger"):
        lines += b_ledger(F, w, ctx)
    elif lines and not lines[-1].plain:
        lines.pop()
    return lines


def b_ledger(F, w, ctx):
    d = F["ledger"]
    nm, npend = d.get("n_matured"), d.get("n_pending")
    lines = rowf(w, tx("FORWARD LEDGER", "muted", dim=True), tx("MATURED", "muted", dim=True), tx(f_int(nm), "bright", bold=True), tx("PENDING", "muted", dim=True), tx(f_int(npend), "text", bold=True),
                 tx("need ≥30 matured to conclude", "muted", dim=True) if (nm or 0) < 30 else tx("", "muted"))
    rows_ = d.get("rows") or []
    if rows_:
        keys = [k for k, v in rows_[0].items() if not isinstance(v, (dict, list))][:6]
        lines.append(head(*[(k, 11) for k in keys], width=w))
        for r in rows_[:10]:
            lines.append(row(w, *[(tx(trunc(f_num(r.get(k), 2) if isinstance(r.get(k), float) else r.get(k), 11), "text"), 11) for k in keys]))
    for p in (d.get("pending") or [])[:6]:
        lines.append(cat((trunc("pending " + " ".join(str(v) for v in p.values() if not isinstance(v, (dict, list))), w), "muted", False, True)))
    for wmsg in d.get("warnings") or []:                        # the ledger's own caveat is part of its reading, not a footer
        lines += [cat((("⚠ " if not TH.ascii else "! ") if i == 0 else "  ", "warn"), (x, "warn", False, True)) for i, x in enumerate(textwrap.wrap(wmsg, max(10, w - 2)))]
    return lines


def b_events(F, w, ctx, days=7):
    d = F["cal"]
    today = ctx.now.astimezone(ET_TZ).date()
    lim = today + dt.timedelta(days=days)
    lines = []
    for e in d.get("events", []):
        if e.get("importance") != "high" or not (today.isoformat() <= e["date"] <= lim.isoformat()):
            continue
        try:
            when = until(dt.datetime.fromisoformat(e["datetime_et"]), ctx.now)
        except Exception:
            when = ""
        hi = e["importance"] == "high"
        ln = row(w, (tx(("◆" if not TH.ascii else "*") if hi else ("◇" if not TH.ascii else "o"), "pink" if hi else "muted", bold=hi), 1),
                 (tx(f"{e['weekday']} {e['date'][5:]}", "muted"), 9), (tx(e.get("time_et") or "--:--", "text"), 5), (tx(when, "warn" if hi else "muted"), 6),
                 tx(trunc(e["title"], max(8, w - 25)), "text", bold=hi))
        if when == "past":
            ln.stylize("dim")
        lines.append(ln)
    return (lines[:by_level(ctx, 9, 9, 3, 2)] if lines else [tx(f"no high-impact event in the next {days}d", "muted", dim=True)])


def b_regime(F, w, ctx):
    d = F["macro"]
    sp = d.get("spreads") or {}
    bw = max(8, min(30, w - 30))
    lines = []
    for k in ("2s10s", "3m10y"):
        s = sp.get(k)
        if s:
            lines.append(row(w, (tx(k, "bright", bold=True), 6), (tx(f_bp(s.get("bp")), sgn_role(s.get("bp")), bold=True), 7, True), (diverging(s.get("bp"), 100.0, bw), bw), tx(f"Δ{f_bp(s.get('chg_bp'))}", sgn_role(s.get("chg_bp")))))
    yl = {y["tenor"]: y for y in d.get("yields", [])}
    if "10y" in yl:
        y = yl["10y"]
        lines.append(row(w, (tx("10y", "bright", bold=True), 6), (tx(f_yld(y.get("yield")), "text", bold=True), 7, True), (bar(y["yield"] / 6.0 if isnum(y.get("yield")) else None, bw, "accent"), bw), tx(f"Δ{f_bp(y.get('chg_bp'))}", sgn_role(y.get("chg_bp")))))
    hy = next((r for r in d.get("rates_other", []) if r["key"] == "hy_oas"), None)
    if hy:
        lines.append(row(w, (tx("HY OAS", "bright", bold=True), 6), (tx(f_yld(hy.get("value")), "text", bold=True), 7, True), (bar(hy["value"] / 10.0 if isnum(hy.get("value")) else None, bw, "accent"), bw), tx(f"Δ{f_bp(hy.get('chg_bp'))}", sgn_role(hy.get("chg_bp")))))
    vx = next((m for m in d.get("markets", []) if m["key"] == "vix"), None)
    if ctx.level >= 2:                                             # compact: 2s10s and 10y (the curve and the level)
        keep = [ln for ln in lines if ln.plain.startswith(("2s10s", "10y"))]
        return keep or lines[:2]
    if vx:
        lines.append(row(w, (tx("VIX", "bright", bold=True), 6), (tx(f_px(vx.get("value")), "text", bold=True), 7, True), (bar(vx["value"] / 40.0 if isnum(vx.get("value")) else None, bw, "pink"), bw), pct_text(vx.get("chg_pct"), 1)))
    return lines


CFTC_CORE = ("S&P 500 E-mini", "Nasdaq-100 E-mini", "UST 10Y", "UST 2Y", "VIX", "USD Index")      # what moves a QQQ / QLD holder


def _cftc_pct(p):
    return tx(f_num(p, 0) if isnum(p) else "n/a", "pink" if isnum(p) and p >= 90 else ("warn" if isnum(p) and p <= 10 else "text"), bold=isnum(p) and (p >= 90 or p <= 10))


def b_eqpos(F, w, ctx):
    """HOME: positioning of the contracts that matter for QQQ/QLD (equity index, VIX, front rates, dollar)."""
    d = F["cftc"]
    cs = [c for c in d.get("contracts", []) if c["label"] in CFTC_CORE]
    lw = 18
    gw = max(6, min(20, (w - 36) // 2))
    lines = [head(("CONTRACT", lw), ("GROUP PERCENTILE (3Y)", 0), width=w)]
    for c in cs:
        parts = [(tx(trunc(c["label"], lw), "text"), lw)]
        for g in c.get("groups", []):
            p = g.get("pctile_3y")
            parts += [(tx(GRP.get(g["group"], g["group"][:2]), "muted"), 2), (pct_gauge(p, gw), gw), (_cftc_pct(p), 4, True)]
        lines.append(row(w, *parts))
    return lines


# ---------- CALENDAR / NEWS
def b_cal(F, w, ctx):
    d = F["cal"]
    lines = []
    lastd = None
    for e in d.get("events", []):
        hi = e["importance"]
        if hi == "low":
            continue                                            # filler: releases that never moved an index
        try:
            when = until(dt.datetime.fromisoformat(e["datetime_et"]), ctx.now)
        except Exception:
            when = ""
        mark = {"high": ("◆" if not TH.ascii else "*", "pink"), "medium": ("◇" if not TH.ascii else "o", "bright")}.get(hi, ("·", "muted"))
        day = f"{e['weekday']} {e['date'][5:]}" if e["date"] != lastd else ""
        lastd = e["date"]
        ln = row(w, (tx(day, "bright", bold=True), 9), (tx(mark[0], mark[1], bold=True), 1), (tx(e.get("time_et") or "--:--", "text"), 5), (tx(when, "warn" if hi == "high" else "muted"), 6),
                 tx(trunc(e["title"], max(8, w - 25)), "text", bold=(hi == "high")))
        if when == "past":
            ln.stylize("dim")
        lines.append(ln)
    return lines[:by_level(ctx, 99, 99, 99, 6)] or [tx("no high or medium events in the window", "muted", dim=True)]


def _news_src(src):
    return re.sub(r"^(www\.|finance\.)|\.(com|org|net)$", "", str(src or ""))


def b_news(F, w, ctx):
    d = F["news"]
    lines = []
    for it in d.get("items", [])[:by_level(ctx, 99, 99, 99, 5)]:
        lines.append(row(w, (tx(f"{it.get('age_hours')}h", "muted"), 5, True), (tx(trunc(_news_src(it.get("source")), 10), "bright", dim=True), 10), tx(trunc(it.get("title"), max(10, w - 17)), "text")))
    return lines or [tx("no items", "muted", dim=True)]


# ---------- VERIFY
def b_verify(F, w, ctx):
    d = F["verify"]
    cs = d.get("checks", [])
    nw = min(44, max([len(c["check"]) for c in cs] + [20]))
    lines = [row(w, tx(f"PASS {d.get('passed')}", "up", bold=True), tx(f"WARN {d.get('warned')}", "warn", bold=True), tx(f"FAIL {d.get('failed')}", "down", bold=True))]
    for c in cs:
        if ctx.level >= 2 and str(c["status"]).upper() == "PASS":
            continue                                             # compact: the counts above say how many passed; only WARN / FAIL get a row
        lines.append(row(w, (status_badge(c["status"]), 5), (tx(trunc(c["check"], nw), "text"), nw), tx(trunc(c.get("detail"), max(10, w - nw - 8)), "muted")))
    return lines


# ---------- SCREEN
FACTOR_ORDER = ["mom12_1", "trend", "lowvol", "quality", "growth", "value"]


def b_screen(F, w, ctx):
    d = F["screen"]
    sk = d.get("skill") or {}
    tag = sk.get("tag")
    label = {"no-edge": "NO-EDGE OOS", "weak": "WEAK OOS", "tested": "TESTED OOS"}.get(tag, str(tag).upper())
    lines = rowf(w, tx(f"SKILL: {label}", "bright" if tag == "tested" else "muted", bold=True), tx(f"IC {f_num(sk.get('ic'), 3)}", "text"), tx(f"ICIR {f_num(sk.get('icir'), 2)}", "text"),
                 tx(f"SPREAD {f_pct(sk.get('spread_pct_yr'), 1)}/yr", "text"), tx(f"p {f_num(sk.get('p'), 3)}", "text"), tx(f"n={sk.get('n_months')}m", "muted"),
                 tx("SURVIVORSHIP BIAS", "warn", bold=True) if sk.get("survivorship_bias") else Text(""), tx(f"universe {d.get('universe_n')}", "muted"))
    rows = d.get("rows", [])
    smax = max([abs(r.get("score") or 0) for r in rows] + [1e-9])
    bw = max(8, min(30, (w - 74) // 2))
    nm = w >= 100
    nmw = max(10, min(40, w - 54 - bw - 12)) if nm else 0
    hdr = [("#", 3, True), ("SYMBOL", 7), ("SCORE", 6, True), ("", bw), ("MTLQGV", 6)]
    hdr += [("NAME", nmw)] if nm else []
    lines.append(head(*hdr, ("VOL", 7, True), ("1M", 8, True), ("DD", 8, True), ("PRICE", 9, True), width=w))
    dim = tag in ("no-edge", "weak")
    if ctx.level >= 2:                                           # compact: the ranks that fit under the header
        rows = rows[:max(5, ctx.body_h - 7 - (1 if w < 84 else 0))]
    for r in rows:
        ln = row(w, (tx(str(r.get("rank")), "muted"), 3, True), (tx(r["symbol"], "bright", bold=True), 7), (tx(f_num(r.get("score"), 2), sgn_role(r.get("score"))), 6, True),
                 (diverging(r.get("score"), smax, bw), bw), (factor_strip(r.get("factors"), FACTOR_ORDER), 6), *([(tx(trunc(r.get("name") or "", nmw), "muted"), nmw)] if nm else []),
                 (tx(f_lvl(r.get("vol_ann_pct"), 1), "text"), 7, True),
                 (pct_text(r.get("ret_1m_pct"), 1), 8, True), (pct_text(r.get("dd_pct"), 1), 8, True), (tx(f_px(r.get("price")), "text"), 9, True),
                 tx("!", "warn") if r.get("warnings") else Text(""))
        if dim:
            ln.stylize("dim")
        lines.append(ln)
    lines += note_lines("M mom12_1  T trend  L lowvol  Q quality  G growth  V value │ ! factor data missing", w)         # wraps on its facts at 80 columns
    return lines


# ---------- RANK (mt rank): sort orders by measured risk; NEVER a return forecast
RANK_SCORES = ("calm", "qual_risk", "composite")
RANK_TOP = 15
RANK_TAG = {"no-edge": "NO-EDGE", "weak": "WEAK", "tested": "TESTED"}


def _rk(x, d=1, sign=False):
    return "-" if not isnum(x) else (f"{x:+.{d}f}" if sign else f"{x:.{d}f}")


def b_rank(F, w, ctx):
    d = F["rank"]
    sc = d.get("scores") or {}
    name = RANK_SCORES[ctx.sort % len(RANK_SCORES)]
    s = sc.get(name) or {}
    t = s.get("test") or {}
    tag = lambda k: RANK_TAG.get((sc.get(k) or {}).get("tag"), "UNPROVEN")
    # strip 1: UNPROVEN always (a rank direction is never shown as predictive) + each score's own out-of-sample tag from rank.py
    items = [tx(" UNPROVEN ", "bg", bold=True, bg="warn") if TH.color else tx("[UNPROVEN]", "warn", bold=True)]
    for k in RANK_SCORES:
        on = k == name
        items.append(cat((k.upper(), "bright" if on else "muted", on), (" ", "muted"), (tag(k) + (" OOS" if tag(k) != "UNPROVEN" else ""), "text" if on else "muted")))
    items += [tx("SURVIVORSHIP BIAS", "warn", bold=True) if t.get("survivorship_bias") else Text(""), tx(f"universe {d.get('universe_n')}", "muted"), tx(f"h {d.get('h')}d", "muted")]
    lines = rowf(w, *items, sep="  ")
    if isnum(t.get("excess_pct_yr")):
        bits = [tx(f"EXCESS {_rk(t.get('excess_pct_yr'), 2, True)} pt/yr", "text"), tx(f"p {_rk(t.get('p'), 3)}", "text"), tx(f"p(Bonf) {_rk(t.get('p_bonferroni'), 3)}", "text"),
                tx(f"IC {_rk(t.get('ic'), 3, True)}", "text"), tx(f"n={t.get('n_months')}m", "muted")]
        if isnum(t.get("vol_ratio_unseen")):
            bits.append(tx(f"VOL x{_rk(t.get('vol_ratio_unseen'), 2)} vs EW", "muted"))
        lines += rowf(w, *bits, sep="  ")
    rows = [r for r in s.get("rows") or [] if isnum(r.get("score")) and isnum(r.get("vol_ann_pct"))]
    if not rows:
        return lines + [cat((f"no names eligible ({s.get('eligible_n', 0)})", "muted"))]
    if ctx.level >= 2:                                           # compact: the ranks that fit under the header
        rows = rows[:max(3, ctx.body_h - 7)]
    trk = lambda r, k: (r.get("track") or {}).get(k)
    cols = [dict(name="#", w=3, prio=9, req=True), dict(name="SYMBOL", w=6, prio=9, req=True), dict(name="SCORE", w=7, prio=8, req=True), dict(name="VOL%", w=5, prio=8),
            dict(name="P05%", w=6, prio=6), dict(name="P50%", w=6, prio=3), dict(name="P95%", w=6, prio=6), dict(name="DROP10%", w=7, prio=5), dict(name="ES/VOL", w=6, prio=4),
            dict(name="SKILL%", w=6, prio=5), dict(name="COV90", w=5, prio=4), dict(name="N", w=4, prio=2), dict(name="TAG", w=8, prio=7)]
    use = layout_cols(cols, w)
    lines.append(head(*[(c["name"], cw, c["name"] not in ("SYMBOL", "TAG")) for c, cw in use], width=w))
    val = {"#": lambda r: tx(str(r.get("rank")), "muted"), "SYMBOL": lambda r: tx(r["symbol"], "bright", bold=True), "SCORE": lambda r: tx(_rk(r.get("score"), 2), "text"),
           "VOL%": lambda r: tx(_rk(r.get("vol_ann_pct"), 1), "text"), "P05%": lambda r: tx(_rk(r.get("p05_pct"), 1, True), "text"), "P50%": lambda r: tx(_rk(r.get("p50_pct"), 1, True), "muted"),
           "P95%": lambda r: tx(_rk(r.get("p95_pct"), 1, True), "text"), "DROP10%": lambda r: tx(_rk(r.get("p_drop10_pct"), 1), "text"), "ES/VOL": lambda r: tx(_rk(r.get("es5_to_vol"), 2), "muted"),
           "SKILL%": lambda r: tx(_rk(trk(r, "vol_skill_pct"), 0, True), "text"), "COV90": lambda r: tx(_rk(trk(r, "coverage_90_pct"), 0), "text"),
           "N": lambda r: tx(str(trk(r, "n") or "-"), "muted"), "TAG": lambda r: tx(tag(name), "warn" if tag(name) == "UNPROVEN" else "muted")}
    dim = tag(name) in ("NO-EDGE", "WEAK", "UNPROVEN")
    for r in rows:
        ln = row(w, *[(val[c["name"]](r), cw, c["name"] not in ("SYMBOL", "TAG")) for c, cw in use])
        if dim:
            ln.stylize("dim")
        lines.append(ln)
    return lines


# ---------- tag strip (mt read)
def _is(areas=None, cmds=None):
    return lambda b: (areas is None or b.get("area") in areas) and (cmds is None or str(b.get("source_cmd", "")).startswith(cmds))


# tab -> (which `mt read` bullets, how many). The headline already carries S1 and the next event on every tab, so a bullet that
# repeats a panel's own numbers is left out; what stays is the evidence grade of what the tab shows.
TAG_SEL = {"pos": (_is({"events", "risk"}), 2), "home": (_is({"events", "vol"}), 2), "markets": (_is({"vol"}, "mt forecast"), 1),
           "chart": (_is({"vol"}, "mt forecast"), 1), "macro": (_is(None, ("mt macro", "mt rates", "mt fred")), 2), "flows": (_is({"positioning", "flow"}), 2),
           "forecast": (_is({"vol", "risk"}), 2), "s1": (_is({"events"}), 1), "calendar": (_is({"events"}), 1), "accuracy": (lambda b: False, 0),
           "screen": (lambda b: False, 0), "rank": (lambda b: False, 0)}


HEAD_DROP = ("CURVE", "VOL", "EVT")        # headline segments that go first when one row is all there is (the state and S1 stay)


def headline_lines(text, width, level=0):
    """The `mt read` headline: wrapped on its ' | ' segments (never cut). On a compact terminal it is ONE row: low-priority segments are
    dropped (the full line is `mt read`) until it fits."""
    segs = [x.strip() for x in str(text or "n/a").split(" | ") if x.strip()] or ["n/a"]
    if level >= 2:
        for pre in HEAD_DROP:
            if len(" | ".join(segs)) <= width:
                break
            segs = [x for x in segs if not x.startswith(pre)] or segs
        return [tx(trunc(" | ".join(segs), width), "bright", bold=True)]
    return [it for it in flow([tx(x, "bright", bold=True) for x in segs], width, sep=" | ")] or [Text("")]


def tag_strip(read_payload, tab, width, level=0):
    """1 headline line + compact `[GRADE] area: text` rows. Text comes ONLY from `mt read`; nothing is authored here.
    read_payload: Payload or None. level (Ctx.level): 1 keeps one evidence row, 2-3 only the headline. Returns list[Text] (maybe empty)."""
    if tab == "accuracy":
        return []                                                  # no read feed on this tab: no headline either
    if read_payload is None or (read_payload.data is None and read_payload.error is None):
        return [cat(("TAGS ", "muted", True), ("loading", "muted", False, True))]
    if read_payload.data is None:
        return err_rows("TAGS FAILED", read_payload.error, width, 1 if level >= 2 else 2)
    d = read_payload.data
    mark = "▌" if not TH.ascii else "|"
    lines = []
    for i, h in enumerate(headline_lines(d.get("headline"), width - 2, level)):
        lines.append(cat((mark if i == 0 else " ", "accent"), h))
    sel, lim = TAG_SEL.get(tab, (lambda b: True, 3))
    lim = 0 if level >= 2 else min(lim, 1) if level == 1 else lim
    bl = [b for b in d.get("bullets", []) if sel(b)]
    for b in bl[:lim]:
        g = b.get("grade")
        pre = cat(grade_badge(g), " ", (str(b.get("area")), "muted"), (": ", "muted"))
        parts = textwrap.wrap(str(b.get("text")), max(12, width - len(pre.plain)), break_long_words=False, break_on_hyphens=False) or [""]     # wrap, never cut a number off
        for i, part in enumerate(parts):
            ln = cat(pre if i == 0 else " " * len(pre.plain), (part, "text"))
            if g == "no-edge":
                ln.stylize("dim")
            lines.append(ln)
    return lines


# ---------- panel registry
def P(*a, **k):
    return Panel(*a, **k)


PANELS = [
    P("tape", "TAPE", "home", ["markets"], b_tape, span=True, rows=1, warn=False, hide=3),
    P("s1g", "S1 EXIT GAUGE", "home", ["s1"], b_s1_gauge, rows=7),
    P("events", "EVENT RISK 7D", "home", ["cal"], b_events, rows=5),
    P("risk", "RISK CONE QQQ / VOL", "home", ["forecast:QQQ"], b_risk, opt=["forecast:SPY", "hist:QQQ"], span=True, rows=13, unspan=1),
    P("regime", "RATES REGIME", "home", ["macro"], b_regime, rows=6, hide=3),
    P("eqpos", "EQUITY POSITIONING", "home", ["cftc"], b_eqpos, rows=6, hide=1),
    P("pos_tbl", "POSITIONS", "pos", ["pos"], b_pos_table, opt=["s1"], span=True, rows=5, warn="primary"),
    P("pos_s1", "S1 SIGNAL / DISTANCE TO EXIT", "pos", ["pos"], b_pos_s1, opt=["s1"], rows=7, warn=False),
    P("pos_dd", "VS QQQ / SPY", "pos", ["pos"], b_pos_dd, rows=10, warn=False, hide=3),
    P("pos_chart", "QQQ 1Y  SMA 50 / 200  S1 LINES", "pos", ["chart:QQQ:1y"], b_pos_chart, opt=["s1"], span=True, rows=11, warn="primary", hide=2),
    P("watch", lambda c: f"WATCHLIST  sort {SORTS[c.sort % len(SORTS)][0]}", "markets", ["markets"], b_watch, span=True, rows=14),
    P("heat", "HEAT 1D", "markets", ["markets"], b_heat, span=True, rows=4, warn=False, hide=2),
    P("cmp", "3M REBASED TO 100", "markets", ["cmp:3mo"], b_cmp, span=True, rows=12, flex=(7, 24)),
    P("chart", lambda c: f"CHART {c.chart_sym}", "chart", lambda c: [f"chart:{c.chart_sym}:{c.chart_rng}"], b_chart, opt=["markets", "s1"], span=True, rows=24),
    P("curve", "YIELD CURVE", "macro", ["rates"], b_curve, rows=12),
    P("macro_snap", "SPREADS / POLICY / MARKETS", "macro", ["macro"], b_macro_snap, rows=10, warn=False),
    P("curve_shape", "CURVE NOW / 1M / 1Y", "macro", ["rates"], b_curve_shape, rows=10, flex=(7, 16), warn=False),
    P("series", "KEY SERIES 1Y", "macro", ["series:1y"], b_series, rows=8, flex=(8, 16)),
    P("cftc", "CFTC POSITIONING", "flows", ["cftc"], b_cftc, span=True, rows=14),
    P("short", "SHORT VOLUME (FINRA, NOT INTEREST)", "flows", ["short"], b_short, rows=5),
    P("insider", lambda c: f"INSIDER {c.insider}", "flows", lambda c: [f"insider:{c.insider}"], b_insider, rows=6),
    P("congress", "CONGRESS TRADES", "flows", ["congress"], b_congress, rows=8, hide=2),
    P("13f", lambda c: f"13F {trunc(c.filer.upper(), 14)}", "flows", lambda c: [f"13f:{c.filer}"], b_13f, rows=12, hide=2),
    P("f_cone", lambda c: f"FORECAST {c.sym}", "forecast", lambda c: [f"forecast:{c.sym}"], b_cone, opt=lambda c: [f"hist:{c.sym}"], span=True, rows=28, warn=False),
    P("acc_verify", "MT VERIFY (CROSS-SOURCE)", "accuracy", ["verify"], b_verify, span=True, rows=13),
    P("acc_track", "FORECAST TRACK RECORD", "accuracy", ["forecast:QQQ"], b_acc_track, opt=["forecast:SPY", "ledger"], rows=14, warn=False),
    P("acc_score", "SIGNAL SCORECARD", "accuracy", ["scorecard"], b_scorecard, rows=8),
    P("s1_full", "S1 EXIT GAUGE", "s1", ["s1"], lambda F, w, c: b_s1_gauge(F, w, c, full=True), rows=9),
    P("s1_next", "NEXT CHECK / DATA", "s1", ["s1"], b_s1_next, rows=7, warn=False),
    P("arms", "ARMS A-I (PAPER)", "s1", ["arms"], b_arms, span=True, rows=10, hide=3),
    P("s1_chart", "QQQ 1Y  S1 EXIT / RE-ENTRY", "s1", ["chart:QQQ:1y"], b_s1_chart, opt=["s1"], span=True, rows=12, flex=(11, 30), warn="primary"),
    P("cal", "ECONOMIC CALENDAR 14D", "calendar", ["cal"], b_cal, rows=10),
    P("news", "NEWS", "calendar", ["news"], b_news, rows=8),
    P("screen", "RANKED SCREEN", "screen", ["screen"], b_screen, span=True, rows=14),
    P("rank", lambda c: f"RANK  {RANK_SCORES[c.sort % len(RANK_SCORES)].upper()}", "rank", ["rank"], b_rank, span=True, rows=RANK_TOP + 5),
]
PANEL_BY_ID = {p.pid: p for p in PANELS}
READ_KEY_FOR_TAB = lambda tab, ctx: f"read:{ctx.sym}" if tab == "forecast" else "read:market"


def panel_title(p, ctx):
    return p.title(ctx) if callable(p.title) else p.title


def tab_feeds(tab, ctx):
    keys = []
    for p in PANELS:
        if p.tab == tab:
            for k in p.needs(ctx) + p.opt(ctx):
                if k not in keys:
                    keys.append(k)
    rk = READ_KEY_FOR_TAB(tab, ctx)
    if tab != "accuracy" and rk not in keys:
        keys.append(rk)
    if "markets" not in keys:
        keys.append("markets")                      # the rail's market state comes from the markets feed, whatever the tab
    return keys


# =============================================================== static frames (--once) and page layout
GUT = 3                  # gutter between columns


def panel_block(title, rendered, width, t=0.0, seed=1, anim=False, sync_t0=None):
    """Panel as list[Text], exactly `width` cells: a title rule (spinner/shimmer while loading), the body, the footer.
    No box: hierarchy comes from the rule and negative space."""
    out = [title_row(title, rendered.state, width, t, seed, anim, sync_t0)]
    for ln in rendered.all_lines():
        ln = ln.copy()
        crop_text(ln, width, "panel")
        ln.append(" " * (width - len(ln.plain)))
        out.append(ln)
    return out


frame = panel_block


def side_by_side(left, right, wl, wr, gutter=GUT):
    n = max(len(left), len(right))
    out = []
    for i in range(n):
        a = left[i] if i < len(left) else Text(" " * wl)
        b = right[i] if i < len(right) else Text(" " * wr)
        out.append(cat(a, " " * gutter, b))
    return out


def status_hint(tab, width, refresh_s=60):
    """One-line key hint for the status bar: this tab's keys first, then the global ones, as many as fit."""
    L, R, U, D = ("<", ">", "^", "v") if TH.ascii else ("←", "→", "↑", "↓")
    per = {"chart": [(f"{L}{R}", "bar"), ("[ ]", "sym"), ("d w m t h y u f", "range"), ("c", "style"), ("v", "vol"), ("s", "sma"), ("x", "S1"), ("/", "box")],
           "markets": [(f"{U}{D}", "select"), ("enter", "chart"), ("o", "sort")], "rank": [("o", "score")],
           "forecast": [("/", "symbol")], "flows": [("tab", "inputs")]}.get(tab, [])
    extra = [("1-0 - =", "tabs"), (":", "cmd"), ("r", "refresh"), ("a", "anim"), ("e", "errors")]
    tail = cat(("?", "bright", True), " ", ("help", "muted"), "  ", ("q", "bright", True), " ", ("quit", "muted"), "  ")
    out = Text(no_wrap=True, overflow="crop")
    out.append(" ")
    for k, lab in per + extra:
        piece = cat((k, "bright", True), " ", (lab, "muted"), "  ")
        if len(out.plain) + len(piece.plain) + len(tail.plain) > width:
            continue
        out.append_text(piece)
    out.append_text(tail)
    return out


def tab_bar(active, width):
    """One row of tabs: full labels when they fit, else short labels, else compact (single spaces)."""
    def build(labels, pad):
        parts = []
        for i, t in enumerate(TABS):
            lab = f"{TAB_KEYS[i]} {labels[t]}"
            if t == active:
                parts.append(cat(("▌" if pad else "", "deep", False, False, "bright"), (lab + " " * pad, "bg", True, False, "bright")) if TH.color else tx(f"[{lab}]", None, bold=True))
            else:
                parts.append(tx(" " * pad + lab + " " * pad, "muted"))
        return cat(*[p for pp in parts for p in (pp, " ")])
    for labels, pad in ((TAB_LABEL, 1), (TAB_SHORT, 1), (TAB_SHORT, 0), (TAB_TINY, 0)):
        bar_ = build(labels, pad)
        bar_.rstrip()
        if len(bar_.plain) <= width:
            return bar_
    return bar_


def mosaic_mark():
    """2x2 tile mark (2 cells): top row bright/pink, bottom row deep/accent as half blocks; `##` on ascii, plain blocks without color."""
    if TH.ascii:
        return tx("##", "accent", bold=True)
    if not TH.color:
        return tx("▚▞")
    h = TH.hex
    out = Text(no_wrap=True, overflow="crop")
    out.append("▀", style=f"{h('bright')} on {h('deep')}")
    out.append("▀", style=f"{h('pink')} on {h('accent')}")
    return out


def banner_line(width, t=99.0, anim=False, tag=""):
    """Calm header: `MOSAIC TERMINAL ───── TAG`. Static purple gradient title; with anim, one shimmer pass at start."""
    once = anim and TH.color and t < sweep_period(len(TITLE))
    title = shimmer_text(TITLE, t, once=True) if once else gradient_text(TITLE)
    tagt = tx(f" {tag}", "bright", bold=True) if tag else Text("")
    mark = mosaic_mark()
    n = max(0, width - len(TITLE) - len(mark.plain) - 1 - len(tagt.plain) - 1)
    return cat(mark, " ", title, " ", (("─" if not TH.ascii else "-") * n, "border"), tagt)


MKT_STATE = {"open": "OPEN", "pre": "PRE", "post": "AFTER", "closed": "CLOSED", "24h": "24H"}


def market_state_of(store):
    """Market state label taken from the markets feed (SPY row); 'n/a' without data. Never guessed from the clock."""
    p = store.get("markets")
    rows = ((p.data or {}).get("rows") or []) if p is not None else []
    st = next((r.get("market_state") for r in rows if r.get("symbol") == "SPY"), None) or (rows[0].get("market_state") if rows else None)
    if not rows:
        p = store.get("markets")
        return "ERR" if (p is not None and p.error) else "-"
    return MKT_STATE.get(st, "-")


def feed_counts(store):
    ok = sum(1 for p in store.values() if p.data is not None and not p.error)
    err = sum(1 for p in store.values() if p.error)
    return ok, err, sum(1 for p in store.values() if p.data is None and not p.error)


def rail_text(width, store, ctx, t=0.0, anim_label="", mode=""):
    """Compact status rail: ET clock, market state, feeds ok/err (press e for the error list), animation state."""
    now = ctx.now.astimezone(ET_TZ)
    ok, err, load = feed_counts(store)
    sep = (" │ " if not TH.ascii else " | ", "border")
    parts = [cat(((mode + " ") if mode else "", "bright", True), (f"{now:%a %d %b %H:%M:%S} ET", "text")), cat(("MKT ", "muted", False, True), (market_state_of(store), "bright", True)),
             cat(("feeds ", "muted", False, True), (f"{ok} ok", "up", True), " ", (f"{err} err", "down" if err else "muted", bool(err)),
                 *([("  e: show errors", "down", False, True)] if err else []), *([(f" {load} loading", "muted", False, True)] if load else [])),
             cat((anim_label, "muted", False, True))]
    parts = [pt for pt in parts if pt.plain]
    out = Text(no_wrap=True, overflow="crop")
    for i, pt in enumerate(parts):
        out.append_text(cat(*([sep] if i else []), pt))
    out.truncate(width, overflow="crop")
    return out


def rail_compact(width, store, ctx, tag=""):
    """Banner and rail on ONE row (terminals under 36 rows): `MOSAIC TERMINAL │ clock │ MKT x │ feeds a ok b err ──── TAG`.
    Parts that do not fit are dropped whole (feeds first loses its hint), never cut."""
    now = ctx.now.astimezone(ET_TZ)
    ok, err, load = feed_counts(store)
    sep = cat((" │ " if not TH.ascii else " | ", "border"))
    tagt = tx(f" {tag}", "bright", bold=True) if tag else Text("")
    feeds = cat(("feeds ", "muted", False, True), (f"{ok} ok", "up", True), " ", (f"{err} err", "down" if err else "muted", bool(err)))
    cands = [cat(mosaic_mark(), " ", gradient_text(TITLE)), tx(f"{now:%a %d %b %H:%M} ET", "text"), cat(("MKT ", "muted", False, True), (market_state_of(store), "bright", True)), feeds]
    keep = list(cands)
    while len(keep) > 1 and sum(len(c.plain) for c in keep) + 3 * (len(keep) - 1) + len(tagt.plain) + 1 > width:
        keep.pop(-2 if len(keep) > 2 else -1)                      # drop MKT before the clock; feeds (errors) is kept longest
    out = Text(no_wrap=True, overflow="crop")
    for i, c in enumerate(keep):
        out.append_text(cat(*([sep] if i else []), c))
    n = max(0, width - len(out.plain) - len(tagt.plain) - 1)
    out.append_text(cat(" ", (("─" if not TH.ascii else "-") * n, "border"), tagt))
    out.truncate(width, overflow="crop")
    return out


def feeds_section(store, width, now=None):
    """FEEDS: counts and every failed feed with its real error text (and 'showing last good data' when it is stale)."""
    ok, err, load = feed_counts(store)
    out = [title_row("FEEDS", "error" if err else "ok", width)]
    out.append(cat((f"{ok} ok", "up", True), "   ", (f"{err} failed", "down" if err else "muted", bool(err)), "   ", (f"{load} loading", "muted")))
    for k in sorted(store):
        p = store[k]
        if not p.error:
            continue
        when = f" (showing last good data from {p.ok_ts.astimezone(ET_TZ):%H:%M} ET)" if p.data is not None and p.ok_ts else ""
        out += err_rows(f"✕ {k}" if not TH.ascii else f"x {k}", p.error + when, width, 4)
        h = feed_hint(p.error)
        if h:
            out.append(cat(("      -> ", "muted"), (trunc(h, max(10, width - 10)), "muted")))
    if not err:
        out.append(cat((f"all {ok} feeds ok" if ok else "no feeds fetched yet", "muted", False, True)))
    return out


def _layout(tab, store, width, ctx, t=0.0, anim=False, plan=None):
    """Whole tab as list[Text]: tag strip, then panels in 1 or 2 columns. plan {pid: room | None} grants a flex panel its body
    lines; a flex panel missing from the plan (or None) is not drawn."""
    plan = plan or {}
    lines = list(tag_strip(store.get(READ_KEY_FOR_TAB(tab, ctx)), tab, width, ctx.level))
    wide = width >= 120
    colw = (width - GUT) // 2
    colr = width - GUT - colw
    pend = None

    def one(p, w):
        ctx.room = plan.get(p.pid) if p.flex else None
        try:
            return panel_block(panel_title(p, ctx), render_panel(p, store, w, ctx, t), w, t, seed=_h(p.pid) % 97, anim=anim)
        finally:
            ctx.room = None
    gap = [Text("")] * ctx.gap

    def add(block):                                          # panels are separated by ctx.gap blank rows (none before the first)
        nonlocal lines, started
        lines += (gap if started else []) + block
        started = True
    started = False
    for p in [q for q in PANELS if q.tab == tab and q.shown(ctx) and (not q.flex or plan.get(q.pid) is not None)]:
        if not wide:
            add(one(p, width))
        elif p.spans(ctx):
            if pend is not None:
                add(one(pend, width))
                pend = None
            add(one(p, width))
        elif pend is None:
            pend = p
        else:
            add(side_by_side(one(pend, colw), one(p, colr), colw, colr))
            pend = None
    if pend is not None:
        add(one(pend, width))
    foot = tab_footer(tab, store, ctx, width)
    if foot:
        lines += (gap if started else []) + foot
    return lines


def flex_plan(tab, store, width, ctx):
    """Body lines each flex panel of the tab may use: what is left of the terminal after the tab's fixed panels. {pid: room | None}
    (None = too little room, the panel is dropped). Pairs on a wide terminal share the room; stacked panels use it up in order."""
    flex = [q for q in PANELS if q.tab == tab and q.flex and q.shown(ctx)]
    if not flex:
        return {}
    avail = ctx.body_h - len(_layout(tab, store, width, ctx, plan={}))
    wide, plan, i = width >= 120, {}, 0
    while i < len(flex):
        pair = flex[i:i + 2] if wide and not flex[i].spans(ctx) and i + 1 < len(flex) and not flex[i + 1].spans(ctx) else flex[i:i + 1]
        body = avail - 1 - ctx.gap - FLOW_FOOT              # gap rows + title rule + footer
        shown = [q for q in pair if body >= q.flex[0]]
        for q in pair:
            plan[q.pid] = min(body, q.flex[1]) if q in shown else None
        if shown:
            avail -= 1 + ctx.gap + FLOW_FOOT + max(plan[q.pid] for q in shown)
        i += len(pair)
    return plan


def layout_tab(tab, store, width, ctx, t=0.0, anim=False):
    return _layout(tab, store, width, ctx, t, anim, flex_plan(tab, store, width, ctx))


def collect(keys, demo, now_fn=None):
    """Blocking parallel fetch of feeds -> Store (for --once)."""
    store = Store()
    def one(k):
        p = Payload(k)
        try:
            p.set_ok(fetch_feed(k, demo), (now_fn() if now_fn else dt.datetime.now(dt.timezone.utc)))
        except (FeedError, Exception) as e:
            p.set_err(e, (now_fn() if now_fn else dt.datetime.now(dt.timezone.utc)))
        return p
    with ThreadPoolExecutor(8) as ex:
        for p in ex.map(one, keys):
            store[p.key] = p
    return store


def render_once(tab="home", width=120, demo=False, sym="QQQ", now=None, height=None):
    ctx = Ctx(now=now or (DEMO_NOW if demo else None), demo=demo, sym=sym, tab=tab)
    ctx.height, ctx.width = height or DEFAULT_HEIGHT, width
    ctx.chart_h = max(ctx.chart_h, min(40, ctx.height - 21))                  # same rule as the app's fit_chart, never below the 22-row default
    store = collect(tab_feeds(tab, ctx), demo, (lambda: ctx.now))
    mode = "DEMO" if demo else "LIVE"
    out = ([rail_compact(width, store, ctx, mode)] if ctx.level >= 2 else [banner_line(width, anim=False, tag=mode), rail_text(width, store, ctx, 0.0, "")]) + [tab_bar(tab, width)]
    out += layout_tab(tab, store, width, ctx)
    if feed_counts(store)[1]:                              # a healthy run says so in the rail; the list appears only when a feed failed
        out += [Text("")] + feeds_section(store, width)
    for p in [q for q in store.values() if q.slow and q.error is None]:
        out.append(cat(("  ~ ", "accent"), (f"{p.key:<12}", "bright"), ("still loading (cold cache, first run takes minutes); " + trunc(p.slow, 40), "muted")))
    return out


def print_once(tab, width, demo, sym="QQQ", theme="purple", height=None):
    set_theme(theme)
    ansi = TH.color and color_enabled()
    if not ansi:
        set_theme(theme, color=False, glyphs=TH.tier)      # piped / MT_COLOR=0: no escapes, so shade-by-pattern instead of by color
    lines = [dg(ln) for ln in render_once(tab, width, demo, sym, height=height)]
    con = Console(width=width, force_terminal=ansi, color_system="truecolor" if ansi and os.environ.get("COLORTERM", "") in ("truecolor", "24bit") else ("auto" if ansi else None),
                  no_color=not ansi, highlight=False, legacy_windows=False, emoji=False)
    for ln in lines:
        con.print(ln, soft_wrap=False, overflow="crop", no_wrap=True, crop=True)


# =============================================================== 6. Textual app
HELP_LINES = [
    "KEYS", "",
    "GLOBAL",
    "  1-9 0 - =   pos home markets chart macro flows forecast s1 cal accuracy screen rank",
    "  :  or ctrl+p   command palette (tabs, ranges, chart toggles, theme, type a ticker to chart it)",
    "  r refresh tab    a animation on/off    e feed errors    ? help    q quit",
    "  /         symbol box (chart tab: chart symbol, else forecast symbol)", "",
    "CHART",
    "  left right   crosshair one bar    shift+left/right  ten bars    home end  first / last    esc  clear",
    "  [ ]   previous / next watchlist symbol    / type a symbol, Enter applies",
    "  d 1d   w 5d   m 1mo   y 1y   f 5y        range (bars: 5m 15m 1d 1d 1wk)",
    "  c style line > area > candle    v volume    s SMA off > 20 > 20,50 > 20,50,200", "",
    "MARKETS",
    "  up down select a row    enter open it in CHART    o sort LIST > 1D > 1M > YTD > 52W > SYM", "",
    "RANK",
    "  o   score calm > qual_risk > composite    (every score is UNPROVEN as a predictor: a sort order, not a forecast)", "",
    "FLOWS / FORECAST   tab, Enter, Esc move between inputs", "",
    "READING",
    "  bars  eighth blocks    | zero line    heat cells: shade = size of the move",
    "  numbers never animate; only the loading spinner and a title shimmer do",
]

BUDGET_S = 0.06          # a frame slower than this twice in a row switches decoration off for the session
_APP = {}


def anim_allowed(no_anim=False):
    return not (no_anim or os.environ.get("MT_ANIM") == "0" or "NO_COLOR" in os.environ)


def make_app_class():
    if "cls" in _APP:
        return _APP["cls"]
    from textual import on, work
    from textual.app import App, ComposeResult
    from textual.binding import Binding
    from textual.containers import Grid, Horizontal, Vertical, VerticalScroll
    from textual.screen import ModalScreen
    from textual.widget import Widget
    from textual.widgets import Input, Static, TabbedContent, TabPane

    class Anim:
        """Animation clock + bounded budget. t = seconds since start; tick() is driven by one 10 Hz timer."""

        def __init__(self, enabled):
            self.enabled, self.t, self.slow, self.reason = enabled, 0.0, 0, ""
            self.t0 = time.perf_counter()

    class Banner(Widget):
        DEFAULT_CSS = "Banner { height: 1; }"

        def render(self):
            a = self.app.anim
            return dg(banner_line(self.size.width, a.t, a.enabled and not self.app.paused, self.app.mode_tag))

    class Rail(Widget):
        """Top status rail: ET clock, market state, feeds ok/err (e = error list), animation state."""
        DEFAULT_CSS = "Rail { height: 1; }"

        def render(self):
            a, app = self.app.anim, self.app
            if app.ctx.level >= 2:
                return dg(rail_compact(self.size.width, app.store, app.ctx, app.mode_tag))
            lab = "anim on" if (a.enabled and not app.paused) else ("anim paused" if a.enabled else f"anim off{(' (' + a.reason + ')') if a.reason else ''}")
            return dg(rail_text(self.size.width, app.store, app.ctx, 0.0, lab, ""))

    class TagStrip(Widget):
        DEFAULT_CSS = "TagStrip { height: auto; padding: 0 1; }"

        def __init__(self, tab, **kw):
            super().__init__(**kw)
            self.tab = tab

        def _lines(self, width):
            return tag_strip(self.app.store.get(READ_KEY_FOR_TAB(self.tab, self.app.ctx)), self.tab, max(20, width), self.app.ctx.level)

        def get_content_height(self, container, viewport, width):
            return len(self._lines(width))

        def render(self):
            return dg(Text("\n").join(self._lines(self.size.width or 40)))

    class TabFoot(Widget):
        """Bottom of a tab: the one `src | as of | age` line every panel without its own footer is based on."""
        DEFAULT_CSS = "TabFoot { height: auto; padding: 1 1 0 1; }"

        def __init__(self, tab, **kw):
            super().__init__(**kw)
            self.tab = tab

        def _lines(self, width):
            return tab_footer(self.tab, self.app.store, self.app.ctx, max(20, width))

        def get_content_height(self, container, viewport, width):
            return max(1, len(self._lines(width)))

        def render(self):
            return dg(Text("\n").join(self._lines(self.size.width or 40)))

    class PanelTitle(Widget):
        """Title rule of a panel. Decorative widget: spinner + shimmer while loading, one shimmer pass on data arrival."""
        DEFAULT_CSS = "PanelTitle { height: 1; }"

        def __init__(self, panel, **kw):
            super().__init__(**kw)
            self.panel, self.state, self.sync_t0 = panel, "loading", None

        def render(self):
            a = self.app.anim
            on = a.enabled and not self.app.paused
            return dg(title_row(panel_title(self.panel, self.app.ctx), self.state, self.size.width or 40, a.t if on else 0.0, _h(self.panel.pid) % 97, on, self.sync_t0))

    class DataPanel(Widget):
        """Panel body: render_panel() output only."""
        DEFAULT_CSS = "DataPanel { height: auto; }"

        def __init__(self, panel, title_w=None, **kw):
            super().__init__(**kw)
            self.panel, self.title_w, self._cache, self._state = panel, title_w, None, "loading"

        def keys(self):
            c = self.app.ctx
            return self.panel.needs(c) + self.panel.opt(c)

        def _r(self, width):
            """Cached render (layout asks for the height and the content several times per frame)."""
            a = self.app
            c = a.ctx
            pays = [a.store.get(k) for k in self.keys()]
            loading = not pays or pays[0] is None or (pays[0].data is None and pays[0].error is None)
            tabv = tuple((q.version if q else -1) for q in (a.store.get(k) for k in tab_feeds(self.panel.tab, c))) if self.panel.tab in COMPACT_TABS else ()   # footers depend on the whole tab
            room = a.tab_room(self.panel) if self.panel.flex else None
            key = (width, tuple((p.version if p else -1) for p in pays), tabv, c.sym, c.insider, c.filer, c.vkey(), int(c.now.timestamp() // 15),
                   int(a.anim.t * 8) if (loading and a.anim.enabled) else 0, room)
            if self._cache is None or self._cache.get("k") != key[1:]:
                self._cache = {"k": key[1:]}
            hit = self._cache.get(width)
            if hit is not None:
                return hit
            if self.panel.flex and room is None:                       # no room on this terminal: the panel is dropped (its box is hidden)
                r = Rendered("ok", [], [])
            else:
                c.room = room
                try:
                    r = render_panel(self.panel, a.store, max(10, width), c, a.anim.t if a.anim.enabled else 0.0)
                finally:
                    c.room = None
            self._cache[width] = r
            return r

        def get_content_height(self, container, viewport, width):
            return len(self._r(width).all_lines())

        def render(self):
            r = self._r(self.size.width or 40)
            self._state = r.state
            return dg(Text("\n").join(r.all_lines()))

        def on_mount(self):
            self.refresh_state()

        def refresh_state(self):
            """Called on data/selection change (NOT on animation ticks)."""
            r = self._r(self.size.width or 40)
            self._state = r.state
            for c in ("stale", "error", "loading"):
                self.set_class(r.state == c, f"-{c}")
            if self.title_w is not None:
                self.title_w.state = r.state
                self.title_w.sync_t0 = self.app.anim.t if (r.state in ("ok", "stale") and self.app.anim.enabled) else None
                self.title_w.refresh()
            if (self.panel.flex or self.panel.hide) and self.parent is not None:
                self.parent.display = self.app.panel_visible(self.panel)
            self.refresh(layout=True)
            if self.parent is not None:
                self.parent.refresh(layout=True)            # PanelBox is height:auto: re-measure it, or the last (footer) line is clipped

        def tick(self, t):
            """Decorative only: title shimmer/spinner and the loading placeholder frame."""
            tw = self.title_w
            if tw is not None and (self._state == "loading" or (tw.sync_t0 is not None and t - tw.sync_t0 < 2.0)):
                tw.refresh()                                  # spinner/shimmer only while loading or for one pass after data lands
            if self._state == "loading":
                self.refresh()

    class PanelBox(Vertical):
        DEFAULT_CSS = "PanelBox { height: auto; }"

        def __init__(self, panel, **kw):
            super().__init__(**kw)
            self.panel = panel

        def compose(self):
            tw = PanelTitle(self.panel)
            yield tw
            yield DataPanel(self.panel, tw, id=f"b-{self.panel.pid}")

    class HelpScreen(ModalScreen):
        BINDINGS = [Binding("escape,question_mark,q,enter", "app.pop_screen", "close")]
        DEFAULT_CSS = "HelpScreen { align: center middle; } HelpScreen > Static { width: 78; max-width: 96%; max-height: 94%; padding: 1 2; border: round #8b5cf6; background: #1c1c24; overflow-y: auto; }"

        def compose(self):
            yield Static(dg("\n".join(HELP_LINES)))

    class ErrorsScreen(ModalScreen):
        BINDINGS = [Binding("escape,e,q,enter", "app.pop_screen", "close")]
        DEFAULT_CSS = "ErrorsScreen { align: center middle; } ErrorsScreen > Static { width: 100; max-width: 95%; max-height: 90%; padding: 1 2; border: round #8b5cf6; background: #1c1c24; overflow-y: auto; }"

        def compose(self):
            yield Static(Text("\n").join(feeds_section(self.app.store, 94) + [Text(""), cat(("esc/e close", "muted", False, True))]))

    class StatusBar(Widget):
        DEFAULT_CSS = "StatusBar { height: 1; }"

        def render(self):
            return dg(status_hint(self.app.active_tab, self.size.width or 80, self.app.refresh_s))

    class MTUI(App):
        TITLE = "mt ui"
        ENABLE_COMMAND_PALETTE = False
        AUTO_FOCUS = ""
        BINDINGS = [Binding(TAB_KEY_NAMES.get(TAB_KEYS[i], TAB_KEYS[i]), f"tab('{t}')", TAB_LABEL[t], show=False) for i, t in enumerate(TABS)] + [
            Binding("q", "quit", "quit"), Binding("r", "refresh", "refresh"), Binding("a", "toggle_anim", "anim"),
            Binding("colon,ctrl+p", "palette", "palette", show=False),
            Binding("question_mark", "help", "help"), Binding("e", "errors", "errors"), Binding("slash", "focus_sym", "symbol", show=False),
            # chart tab
            Binding("left", "cursor(-1)", "bar", show=False, priority=True), Binding("right", "cursor(1)", "bar", show=False, priority=True),
            Binding("shift+left", "cursor(-10)", "bar x10", show=False, priority=True), Binding("shift+right", "cursor(10)", "bar x10", show=False, priority=True),
            Binding("home", "cursor_edge(0)", "first", show=False, priority=True), Binding("end", "cursor_edge(1)", "last", show=False, priority=True),
            Binding("escape", "cursor_clear", "clear", show=False),
            Binding("left_square_bracket", "sym(-1)", "prev symbol", show=False), Binding("right_square_bracket", "sym(1)", "next symbol", show=False),
            Binding("d", "range('1d')", "1d", show=False), Binding("w", "range('5d')", "5d", show=False), Binding("m", "range('1mo')", "1mo", show=False),
            Binding("y", "range('1y')", "1y", show=False), Binding("f", "range('5y')", "5y", show=False),
            Binding("t", "range('3mo')", "3mo", show=False), Binding("h", "range('6mo')", "6mo", show=False), Binding("u", "range('2y')", "2y", show=False),
            Binding("x", "chart_s1", "S1 lines", show=False),
            Binding("c", "chart_style", "style", show=False), Binding("v", "chart_vol", "volume", show=False), Binding("s", "chart_sma", "sma", show=False),
            # markets tab
            Binding("up", "sel(-1)", "up", show=False, priority=True), Binding("down", "sel(1)", "down", show=False, priority=True),
            Binding("enter", "open_chart", "chart", show=False, priority=True), Binding("o", "sort", "sort", show=False)]

        def __init__(self, tab=DEFAULT_TAB, demo=False, refresh_s=60, no_anim=False, theme="purple", sym="QQQ"):
            super().__init__()
            self.demo, self.refresh_s, self.start_tab = demo, int(refresh_s), tab
            self.mode_tag = "DEMO" if demo else "LIVE"
            self.store = Store()
            self.ctx = Ctx(now=DEMO_NOW if demo else None, demo=demo, sym=sym, tab=tab)
            self.ctx.sel_sym = ticker(sym)
            self.anim = Anim(anim_allowed(no_anim))
            self.paused = False
            self._plans = {}
            self._deco = []
            self._inflight, self._last = set(), {}
            self.theme_name = theme
            self.css_theme = PALETTES.get(theme, PALETTES["purple"])

        @staticmethod
        def _titled(w, title):
            w.border_title = title
            return w

        # ---- composition
        def compose(self) -> ComposeResult:
            yield Banner()
            yield Rail()
            with TabbedContent(initial=f"tab-{self.start_tab}"):
                for i, t in enumerate(TABS):
                    with TabPane(f"{TAB_KEYS[i]} {TAB_LABEL[t]}", id=f"tab-{t}"):
                        yield TagStrip(t, id=f"strip-{t}")
                        if t == "chart":
                            with Horizontal(classes="inrow"):
                                yield Static("SYMBOL ›", classes="lab")
                                yield Input(value=self.ctx.chart_sym, placeholder="symbol", id="in-csym", max_length=12)
                        if t == "forecast":
                            with Horizontal(classes="inrow"):
                                yield Static("SYMBOL ›", classes="lab")
                                yield Input(value=self.ctx.sym, placeholder="symbol", id="in-sym", max_length=12)
                                yield Static("/ focus · Enter apply", classes="hint")
                        if t == "flows":
                            with Horizontal(classes="inrow"):
                                yield Static("INSIDER ›", classes="lab")
                                yield Input(value=self.ctx.insider, placeholder="ticker", id="in-insider", max_length=12)
                                yield Static("13F FILER ›", classes="lab f13")
                                yield Input(value=self.ctx.filer, placeholder="name or CIK", id="in-filer", max_length=40, classes="f13")
                        with VerticalScroll():
                            with Grid(classes="grid"):
                                for p in PANELS:
                                    if p.tab == t:
                                        yield PanelBox(p, id=f"p-{p.pid}", classes="span" if p.spans(self.ctx) else "")
                            yield TabFoot(t, id=f"foot-{t}")
            yield StatusBar()

        @property
        def css_text(self):
            c = self.css_theme
            return CSS.replace("$bg", c["bg"]).replace("$surface", c["surface"]).replace("$raised", c["raised"]).replace("$border", c["border"]) \
                .replace("$accent", c["accent"]).replace("$bright", c["bright"]).replace("$muted", c["muted"]).replace("$text", c["text"]) \
                .replace("$warn", c["warn"]).replace("$down", c["down"])

        def on_mount(self):
            self.stylesheet.add_source(self.css_text, read_from=("mt-ui", "css"))
            self.stylesheet.reparse()
            self.screen.set_class(self.size.width >= 120, "wide")
            self.screen.set_class(self.size.width < 88, "narrow")
            self.ctx.height, self.ctx.width = self.size.height, self.size.width
            self.set_level()
            self.fit_chart()
            self.relabel_tabs()
            self._deco = [self.query_one(Banner), self.query_one(Rail)]
            self._status = self.query_one(StatusBar)
            self.set_interval(1.0 / 10, self.anim_tick)
            self.set_interval(1.0, self._deco[1].refresh)
            self.set_interval(self.refresh_s, self.refresh_active)
            self.load_tab(self.start_tab)

        def on_resize(self, event):
            self.screen.set_class(event.size.width >= 120, "wide")
            self.screen.set_class(event.size.width < 88, "narrow")
            self.paused = event.size.width < 80 or event.size.height < 24
            self.ctx.height, self.ctx.width = event.size.height, event.size.width
            self.set_level()
            self._plans = {}
            self.fit_chart()
            self.relabel_tabs()
            for tab in {p.tab for p in PANELS if p.flex}:
                self.refresh_tab_panels(tab)            # flex panels take the new room (or are dropped / come back)

        def set_level(self):
            """Density classes on the screen (CSS: no panel gaps, no banner row on compact terminals) and a relayout of what depends on the tier."""
            lv = self.ctx.level
            for i in (1, 2, 3):
                self.screen.set_class(lv >= i, f"lv{i}")
            for w in self.query(TagStrip):
                w.refresh(layout=True)
            for w in list(self.query(Rail)) + list(self.query(TabFoot)):
                w.refresh(layout=True)
            for w in self.query(PanelBox):
                if w.panel.hide:
                    w.display = w.panel.shown(self.ctx)
                if w.panel.unspan:
                    w.set_class(w.panel.spans(self.ctx), "span")

        def panel_visible(self, panel):
            return panel.shown(self.ctx) and (not panel.flex or self.tab_room(panel) is not None)

        def tab_room(self, panel):
            """Body lines the flex `panel` may use on this terminal (None = dropped): flex_plan of its tab, cached per data version and size."""
            tab = panel.tab
            key = (self.size.width, self.ctx.height, tuple((self.store[k].version if k in self.store else -1) for k in tab_feeds(tab, self.ctx) if not k.startswith(("cmp", "series"))),
                   self.ctx.vkey())
            hit = self._plans.get(tab)
            if hit is None or hit[0] != key:
                hit = (key, flex_plan(tab, self.store, max(20, self.size.width - 2), self.ctx))
                self._plans[tab] = hit
            return hit[1].get(panel.pid)

        def fit_chart(self):
            """Chart height follows the terminal height (price pane + volume + axis); the width follows its panel."""
            h = max(chartkit.MIN_H, min(40, self.size.height - 21))
            if h != self.ctx.chart_h:
                self.ctx.chart_h = h
                self.refresh_tab_panels("chart")

        def relabel_tabs(self):
            """Short tab names when the full ones would not fit on one row (Textual scrolls tabs; never hide the keys)."""
            try:
                tabs = self.query_one(TabbedContent)
                lab = next((L for L in (TAB_LABEL, TAB_SHORT) if sum(len(f"{TAB_KEYS[i]} {L[t]}") + 2 for i, t in enumerate(TABS)) <= self.size.width - 2), TAB_TINY)
                self.screen.set_class(lab is TAB_TINY, "tight")             # tiny labels: one cell of padding per tab, so all 12 keys stay on screen at 80 columns
                for i, t in enumerate(TABS):
                    tabs.get_tab(f"tab-{t}").label = f"{TAB_KEYS[i]} {lab[t]}"
            except Exception:
                pass

        def check_action(self, action, parameters):
            """Chart and watchlist keys exist only on their tab (and never while an Input has the keyboard), so they cannot
            clash with typing or with the global keys."""
            tab = self.active_tab
            if action in ("cursor", "cursor_edge", "cursor_clear") and tab == "forecast":
                ok = True
            elif action in ("cursor", "cursor_edge", "cursor_clear", "sym", "range", "chart_style", "chart_vol", "chart_sma", "chart_s1"):
                ok = tab == "chart"
            elif action in ("sel", "open_chart", "sort"):
                ok = tab == "markets" or (action == "sort" and tab == "rank")
            else:
                return True
            return ok and not isinstance(self.focused, Input) and not isinstance(self.screen, ModalScreen)

        # ---- data
        def all_panels(self, tab=None):
            return [w for w in self.query(DataPanel) if tab is None or w.panel.tab == tab]

        def load_tab(self, tab, force=False):
            for k in tab_feeds(tab, self.ctx):
                self.request(k, force)

        def refresh_active(self):
            self.load_tab(self.active_tab)

        @property
        def active_tab(self):
            try:
                return self.query_one(TabbedContent).active.removeprefix("tab-")
            except Exception:
                return self.start_tab

        def request(self, key, force=False):
            name = key.split(":")[0]
            if key in self._inflight:
                return
            last = self._last.get(key)
            if not force and last is not None and time.monotonic() - last < self.refresh_s * SLOW.get(name, 1):
                return
            if name in ("verify",) and not force and key in self._last:
                return
            self._inflight.add(key)
            self._last[key] = time.monotonic()
            self.store.setdefault(key, Payload(key))
            self.run_worker(lambda: self._fetch(key), thread=True, group=f"feed:{key}", exit_on_error=False)

        def _fetch(self, key):
            try:
                data, err = fetch_feed(key, self.demo), None
            except Exception as e:
                data, err = None, e
            self.call_from_thread(self.feed_done, key, data, err)

        def feed_done(self, key, data, err):
            self._inflight.discard(key)
            p = self.store.setdefault(key, Payload(key))
            if err is None:
                p.set_ok(data, self.ctx.now)
            else:
                p.set_err(err, self.ctx.now)
            self.update_for(key)
            self._deco[1].refresh()

        def update_for(self, key):
            for w in self.query(DataPanel):
                if key in w.keys():
                    w.refresh_state()
            for w in self.query(DataPanel):
                if key not in w.keys() and (w.panel.tab in COMPACT_TABS and key in tab_feeds(w.panel.tab, self.ctx) or w.panel.flex and w.panel.tab == self.active_tab):
                    w.refresh_state()                     # its footer is relative to the tab's own source / date; a flex panel's room follows the others
            for s in self.query(TagStrip):
                if key == READ_KEY_FOR_TAB(s.tab, self.ctx):
                    s.refresh(layout=True)
            for f in self.query(TabFoot):
                f.refresh(layout=True)

        # ---- actions
        def action_tab(self, name):
            self.query_one(TabbedContent).active = f"tab-{name}"

        @on(TabbedContent.TabActivated)
        def tab_changed(self, event):
            self.ctx.tab = self.active_tab
            self.load_tab(self.active_tab)
            self._status.refresh()

        def action_refresh(self):
            self.load_tab(self.active_tab, force=True)

        def action_toggle_anim(self):
            if self.anim.enabled:
                self.anim.enabled, self.anim.reason = False, "user"
            elif anim_allowed(False):
                self.anim.enabled, self.anim.reason, self.anim.slow = True, "", 0
                self.anim.t0 = time.perf_counter() - self.anim.t
            self._status.refresh()
            self._deco[1].refresh()

        def action_errors(self):
            if not isinstance(self.screen, ErrorsScreen):
                self.push_screen(ErrorsScreen())

        def action_help(self):
            self.push_screen(HelpScreen())

        def action_palette(self):
            if isinstance(self.screen, ModalScreen) or isinstance(self.focused, Input):
                return
            from . import palette
            self.push_screen(palette.make_screen()(TABS, TAB_LABEL, list(PALETTES)), self.run_palette)

        def run_palette(self, entry):
            if not entry:
                return
            _, act, arg = entry
            if act == "symbol":
                self.action_tab("chart")
                self.set_chart_symbol(arg[0])
            elif act == "quit":
                self.exit()
            elif act == "theme":
                self.action_theme(arg[0])
            elif act in ("range", "chart_style", "chart_vol", "chart_sma", "chart_s1"):
                self.action_tab("chart")
                getattr(self, "action_" + act)(*arg)
            else:
                getattr(self, "action_" + act)(*arg)

        def action_theme(self, name):
            if name not in PALETTES:
                return
            set_theme(name, color=TH.color, glyphs=TH.tier)
            self.theme_name, self.css_theme = name, PALETTES[name]
            self.stylesheet.add_source(self.css_text, read_from=("mt-ui", "css"))
            self.stylesheet.reparse()
            for w in self.query(DataPanel):
                w._cache = None
            self.refresh(layout=True)

        def action_focus_sym(self):
            if self.active_tab == "chart":
                self.query_one("#in-csym", Input).focus()
                return
            self.action_tab("forecast")
            self.query_one("#in-sym", Input).focus()

        # ---- chart
        def refresh_tab_panels(self, tab):
            for w in self.query(DataPanel):
                if w.panel.tab == tab:
                    w.refresh_state()

        def chart_changed(self, refetch=True):
            if refetch:
                self.load_tab("chart")
            self.refresh_tab_panels("chart")
            self._status.refresh()

        def chart_n(self):
            p = self.store.get(f"chart:{self.ctx.chart_sym}:{self.ctx.chart_rng}")
            if p is None or p.data is None:
                return 0
            return len(chartkit.clean_bars(chart_bars_from(p.data)[0]))

        def fc_span(self):
            """(first day, last day) the forecast crosshair can reach: history days are negative, the horizon is positive."""
            p = self.store.get(f"forecast:{self.ctx.sym}")
            if p is None or p.data is None:
                return None
            d = p.data
            _, H, _ = cone_paths(d.get("fan"), d.get("price"), d.get("quantiles") or {}, d.get("horizon_days") or 21)
            h = self.store.get(f"hist:{self.ctx.sym}")
            nh = min(46, len([b for b in ((h.data or {}).get("bars", []) if h is not None and h.data else []) if isnum(b.get("close"))]))
            return -max(0, nh - 1), H

        def fc_move(self, fn):
            sp = self.fc_span()
            if sp:
                cur = self.ctx.fc_cursor if self.ctx.fc_cursor is not None else sp[1]
                self.ctx.fc_cursor = max(sp[0], min(sp[1], fn(cur, sp)))
                self.refresh_tab_panels("forecast")

        def action_cursor(self, delta):
            if self.active_tab == "forecast":
                return self.fc_move(lambda c, sp: c + int(delta))
            n = self.chart_n()
            if n:
                cur = self.ctx.cursor if self.ctx.cursor is not None else n - 1
                self.ctx.cursor = max(0, min(n - 1, cur + int(delta)))
                self.chart_changed(False)

        def action_cursor_edge(self, end):
            if self.active_tab == "forecast":
                return self.fc_move(lambda c, sp: sp[1] if int(end) else sp[0])
            n = self.chart_n()
            if n:
                self.ctx.cursor = n - 1 if int(end) else 0
                self.chart_changed(False)

        def action_cursor_clear(self):
            if self.active_tab == "forecast":
                if self.ctx.fc_cursor is not None:
                    self.ctx.fc_cursor = None
                    self.refresh_tab_panels("forecast")
                return
            if self.ctx.cursor is not None:
                self.ctx.cursor = None
                self.chart_changed(False)

        def set_chart_symbol(self, sym):
            self.ctx.chart_sym, self.ctx.cursor, self.ctx.sel_sym = ticker(sym), None, sym.upper()
            try:
                self.query_one("#in-csym", Input).value = self.ctx.chart_sym
            except Exception:
                pass
            self.chart_changed()

        def watch_list(self):
            d = self.store.get("markets")
            return watch_syms({"markets": d.data} if d is not None and d.data else {})

        def action_sym(self, delta):
            syms = self.watch_list()
            i = syms.index(self.ctx.chart_sym) if self.ctx.chart_sym in syms else (0 if int(delta) > 0 else 1)
            self.set_chart_symbol(syms[(i + int(delta)) % len(syms)])

        def action_range(self, rng):
            self.ctx.chart_rng, self.ctx.cursor = rng, None
            self.chart_changed()

        def action_chart_style(self):
            self.ctx.chart_style = CHART_STYLES[(CHART_STYLES.index(self.ctx.chart_style) + 1) % len(CHART_STYLES)]
            self.chart_changed(False)

        def action_chart_s1(self):
            self.ctx.chart_s1 = not self.ctx.chart_s1
            self.chart_changed(False)

        def action_chart_vol(self):
            self.ctx.chart_vol = not self.ctx.chart_vol
            self.chart_changed(False)

        def action_chart_sma(self):
            i = CHART_SMA.index(self.ctx.chart_sma) if self.ctx.chart_sma in CHART_SMA else 0
            self.ctx.chart_sma = CHART_SMA[(i + 1) % len(CHART_SMA)]
            self.chart_changed(False)

        # ---- watchlist
        def market_rows(self):
            p = self.store.get("markets")
            return watch_rows(p.data, self.ctx.sort) if p is not None and p.data else []

        def action_sel(self, delta):
            syms = [r["symbol"] for r in self.market_rows() if "error" not in r]
            if not syms:
                return
            i = syms.index(self.ctx.sel_sym) if self.ctx.sel_sym in syms else (-1 if int(delta) > 0 else len(syms))
            self.ctx.sel_sym = syms[max(0, min(len(syms) - 1, i + int(delta)))]
            self.refresh_tab_panels("markets")

        def action_sort(self):
            rank = self.active_tab == "rank"
            self.ctx.sort = (self.ctx.sort + 1) % (len(RANK_SCORES) if rank else len(SORTS))
            self.refresh_tab_panels("rank" if rank else "markets")

        def action_open_chart(self):
            syms = [r["symbol"] for r in self.market_rows() if "error" not in r]
            sym = self.ctx.sel_sym if self.ctx.sel_sym in syms else (syms[0] if syms else None)
            if sym:
                self.set_chart_symbol(sym)
                self.action_tab("chart")

        @on(Input.Submitted)
        def input_submitted(self, event):
            v = event.value.strip()
            if event.input.id == "in-sym" and re.fullmatch(r"[A-Za-z0-9^.=\-]{1,12}", v):
                self.ctx.sym, self.ctx.fc_cursor = ticker(v), None
                event.input.value = self.ctx.sym
            elif event.input.id == "in-csym" and re.fullmatch(r"[A-Za-z0-9^.=\-]{1,12}", v):
                self.set_focus(None)
                self.set_chart_symbol(v)
                return
            elif event.input.id == "in-insider" and re.fullmatch(r"[A-Za-z0-9.\-]{1,10}", v):
                self.ctx.insider = v.upper()
                event.input.value = self.ctx.insider
            elif event.input.id == "in-filer" and v:
                self.ctx.filer = v
            else:
                self.notify("invalid input", severity="warning")
                return
            self.set_focus(None)
            self.load_tab(self.active_tab, force=False)
            for w in self.query(DataPanel):
                if w.panel.tab == self.active_tab:
                    w.refresh_state()
            for s in self.query(TagStrip):
                s.refresh(layout=True)

        # ---- animation (decorative widgets only; hard frame budget)
        def anim_tick(self, t=None):
            a = self.anim
            if not a.enabled:
                return False
            if self.paused:
                return False
            t0 = time.perf_counter()
            a.t = (t0 - a.t0) if t is None else t
            if a.t < sweep_period(len(TITLE)) + 0.3:
                self._deco[0].refresh()                       # banner: one shimmer pass at start, static afterwards
            for w in self.all_panels(self.active_tab):
                w.tick(a.t)
            dur = time.perf_counter() - t0
            a.slow = a.slow + 1 if dur > BUDGET_S else 0
            if a.slow >= 2:
                a.enabled, a.reason = False, "slow terminal"
                self.notify("animation disabled: frame time over budget", severity="warning")
            return True

    _APP["cls"] = MTUI
    _APP["classes"] = dict(Banner=Banner, Rail=Rail, DataPanel=DataPanel, PanelTitle=PanelTitle, PanelBox=PanelBox, TagStrip=TagStrip, TabFoot=TabFoot, StatusBar=StatusBar, Anim=Anim)
    return MTUI


CSS = """
Screen { background: $bg; color: $text; }
Screen.wide .grid { grid-size: 2; }
.grid { layout: grid; grid-size: 1; grid-gutter: 1 3; grid-rows: auto; height: auto; padding: 0 1; }
Screen.lv2 .grid { grid-gutter: 0 3; }
PanelBox { padding: 0; }
DataPanel { background: $bg; padding: 0; }
PanelTitle { background: $bg; }
Screen.wide PanelBox.span { column-span: 2; }
Banner, Rail { background: $bg; padding: 0 1; }
TabbedContent { height: 1fr; background: $bg; }
TabPane { padding: 0; background: $bg; }
Tabs { background: $bg; }
Tab { color: $muted; background: $bg; }
Tab.-active { color: $bg; text-style: bold; background: $bright; }
Screen.narrow Tab { padding: 0 1 0 0; }              /* 11 short labels need 86 cols with the default padding; 75 without */
Screen.tight Tab { padding: 0 0 0 1; }
Underline > .underline--bar { color: $accent; background: $border; }
Underline { text-style: bold; }
.inrow { height: 1; padding: 0 1; margin: 1 0 0 0; }
Screen.lv2 .inrow { margin: 0; }
Screen.lv2 Banner { display: none; }
Screen.lv2 .f13 { display: none; }               /* the 13F panel is hidden on compact terminals, so is its input */
Screen.lv2 TabFoot { padding: 0 1; }
.inrow .lab { width: auto; color: $bright; text-style: bold; padding: 0 1 0 0; }
.inrow .hint { width: auto; color: $muted; padding: 0 0 0 1; }
.inrow Input { background: $raised; border: none; height: 1; padding: 0 1; width: 22; color: $text; }
.inrow Input:focus { background: $border; }
StatusBar { background: $surface; color: $muted; dock: bottom; }
VerticalScroll { background: $bg; scrollbar-color: $accent; scrollbar-background: $bg; scrollbar-size-vertical: 1; }
Toast { background: $raised; }
"""


# =============================================================== CLI
def _term_cols():
    try:
        return os.get_terminal_size().columns
    except OSError:
        return 120


def _term_rows():
    try:
        return os.get_terminal_size().lines
    except OSError:
        return DEFAULT_HEIGHT


def run_ui(args):
    if Text is None:
        raise MTError("mt ui needs rich: pip install 'mosaic-terminal[ui]'")
    tab = (args.tab or DEFAULT_TAB).lower()
    alias = {"cal": "calendar", "news": "calendar", "arms": "s1", "fc": "forecast", "ver": "accuracy", "verify": "accuracy", "acc": "accuracy",
             "positions": "pos", "watch": "markets", "watchlist": "markets", "chartkit": "chart", "px": "chart"}
    tab = alias.get(tab, tab)
    if tab not in TABS:
        raise MTError(f"unknown tab {args.tab!r}; choose from {', '.join(TABS)}")
    set_theme(args.theme)
    if args.once:
        width = args.width or int(os.environ.get("COLUMNS", 0) or 0) or (_term_cols() if sys.stdout.isatty() else 120)
        height = args.height or int(os.environ.get("LINES", 0) or 0) or (_term_rows() if sys.stdout.isatty() else DEFAULT_HEIGHT)
        print_once(tab, width, args.demo, args.symbol, args.theme, height)
        return
    try:
        cls = make_app_class()
    except ImportError:
        raise MTError("mt ui needs textual: pip install 'mosaic-terminal[ui]'")
    cls(tab=tab, demo=args.demo, refresh_s=args.refresh, no_anim=args.no_anim, theme=args.theme, sym=args.symbol).run()


def register(sub):
    p = sub.add_parser("ui", help="full-screen terminal dashboard (textual); --once prints one static frame")
    p.add_argument("--no-anim", action="store_true", help="disable decorative animation (also MT_ANIM=0, NO_COLOR)")
    p.add_argument("--once", action="store_true", help="print one static frame to stdout and exit")
    p.add_argument("--tab", default=DEFAULT_TAB, help="start tab: " + " ".join(TABS))
    p.add_argument("--refresh", type=int, default=60, help="global refresh seconds (default 60)")
    p.add_argument("--theme", choices=["purple", "mono"], default="purple")
    p.add_argument("--demo", action="store_true", help="use saved fixture data (no network)")
    p.add_argument("--width", type=int, default=0, help="--once width (default terminal width or 120)")
    p.add_argument("--height", type=int, default=0, help="--once terminal rows (default terminal height or 40): flex panels use the room left, or drop when short")
    p.add_argument("--symbol", default="QQQ", help="forecast and chart tab symbol")
    p.add_argument("--json", action="store_true", help=argparse_suppress())
    p.set_defaults(func=run_ui)


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS
