"""mt ui: full-screen futuristic terminal dashboard (Textual) + `--once` static frame (Rich only).

  mt ui [--no-anim] [--once] [--tab NAME] [--refresh SECONDS] [--theme purple|mono] [--demo] [--width N]

Layers (top to bottom of this file):
  1. theme + formatting rules       (documented: every number shown is `fmt_*` of the source JSON value)
  2. pure bar / gauge / spark fns   (width-exact, unit tested)
  3. decorative effects             (decode, glitch, rain, shimmer: PURE functions of time, never touch data)
  4. data feeds                     (subprocess `python -m mt CMD --json` or in-process for quotes; demo = fixtures)
  5. panel builders                 (feeds -> list[Text]; used by BOTH the Textual widgets and `--once`)
  6. Textual app                    (workers, tabs, animation timer with a frame budget)

ACCURACY RULES: once data has arrived, numbers/tickers/dates/bars come only from section 5 builders. The
animation timer never calls them: it repaints Banner, Rain and border ornaments, plus loading placeholders.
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

from .core import MTError, color_enabled, fmt_num

try:
    from rich.text import Text
    from rich.console import Console
except ImportError:  # pragma: no cover
    Text = Console = None

# =============================================================== 1. theme + formatting
GLYPHS = "!@#$%^&*()_+=<>?/\\|{}[]~"
TITLE = "MOSAIC TERMINAL"
PURPLES = ["#6d28d9", "#8b5cf6", "#a78bfa", "#c084fc", "#d8b4fe", "#e879f9", "#c084fc", "#a78bfa", "#8b5cf6"]
MONO_SHADES = ["#606060", "#808080", "#a0a0a0", "#c0c0c0", "#e0e0e0", "#c0c0c0", "#a0a0a0", "#808080"]


def shades():
    return MONO_SHADES if TH.name == "mono" else PURPLES
PALETTES = {
    "purple": dict(bg="#131318", surface="#1c1c24", raised="#25252f", border="#34344a", accent="#8b5cf6",
                   bright="#a78bfa", deep="#6d28d9", pink="#c084fc", text="#e8e8f0", muted="#8e8ea3",
                   up="#4ade80", down="#f87171", warn="#fbbf24"),
    "mono": dict(bg="#101010", surface="#181818", raised="#222222", border="#3a3a3a", accent="#b0b0b0",
                 bright="#e0e0e0", deep="#707070", pink="#d0d0d0", text="#e8e8e8", muted="#8a8a8a",
                 up="#e8e8e8", down="#9a9a9a", warn="#c8c8c8"),
}
BAR_PART = " ▏▎▍▌▋▊▉█"          # index = eighths of a cell
SPARK = "▁▂▃▄▅▆▇█"
SPARK_ASCII = "_.-~=+*#"
TABS = ["home", "markets", "macro", "flows", "forecast", "s1", "calendar", "verify", "screen"]
TAB_LABEL = {"home": "HOME", "markets": "MARKETS", "macro": "MACRO", "flows": "FLOWS", "forecast": "FORECAST",
             "s1": "S1/ARMS", "calendar": "CAL/NEWS", "verify": "VERIFY", "screen": "SCREEN"}
FIXDIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "ui"
DEMO_NOW = dt.datetime(2026, 12, 4, 14, 0, 0, tzinfo=dt.timezone.utc)  # frozen clock for --demo (matches fixtures)
MARKET_SYMS = ["SPY", "QQQ", "IWM", "DIA", "^VIX", "BTC-USD", "GLD", "TLT"]
GRADE = {"tested": "TESTED", "context": "CONTEXT", "no-edge": "NO EDGE"}


class Theme:
    """name: purple|mono. color False -> no styles at all. ascii True -> ASCII-only bars (NO_COLOR path)."""

    def __init__(self, name="purple", color=True, ascii_=False):
        self.name, self.color, self.ascii = name, color, ascii_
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


def set_theme(name="purple", color=None, ascii_=None):
    """Select palette. Defaults honor NO_COLOR (no color + ASCII bars) and MT_COLOR via core.color_enabled()."""
    global TH
    no_color = "NO_COLOR" in os.environ
    TH = Theme(name, (not no_color) if color is None else color, no_color if ascii_ is None else ascii_)
    return TH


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


def trunc(s, n):
    s = str(s)
    return s if len(s) <= n else (s[: max(0, n - 1)] + "…" if n > 0 else "")


def fit(t, width, right=False):
    """Pad/crop a Text or str to exactly `width` cells."""
    if isinstance(t, str):
        t = tx(t)
    t = t.copy()
    t.truncate(width, overflow="ellipsis" if len(t.plain) > width else "crop")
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
    return int(f * width * 8 + 0.5)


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


def shimmer(i, t, speed=0.8, step=0.35):
    """Slowly cycling purple/violet/pink shade for position i at time t."""
    sh = shades()
    pos = (i * step - t * speed) % len(sh)
    k = int(pos)
    return lerp_hex(sh[k], sh[(k + 1) % len(sh)], pos - k)


def cipher_char(seed, i, step):
    return GLYPHS[_h(seed, i, step) % len(GLYPHS)]


def cipher_color(seed, i, step):
    sh = shades()
    return sh[_h(seed, i, step, "c") % len(sh)]


def decode_end(target, dur=1.5):
    return dur + 0.15


def decode_cells(target, t, seed=7, dur=1.5):
    """[(char, color_hex, state)] for the decode-resolve banner at time t (seconds since start).
    state: 'cipher' (random glyph from GLYPHS, changing color), 'flash' (real char, just revealed), 'final'.
    Characters resolve left to right; at t >= decode_end the cells are EXACTLY `target`; at t <= 0 no cell
    contains a character of `target`."""
    n = len(target)
    if t >= decode_end(target, dur):
        return [(c, None, "final") for c in target]
    out = []
    step = int(max(t, 0.0) * 15)
    for i, c in enumerate(target):
        reveal = (0.15 + 0.85 * (i / max(1, n - 1))) * dur - 0.04 * dur * ((_h(seed, i) % 100) / 100.0)
        if t >= reveal + 0.1:
            out.append((c, None, "final"))
        elif t >= reveal:
            out.append((c, "#ffffff", "flash"))
        else:
            out.append((cipher_char(seed, i, step), cipher_color(seed, i, step), "cipher"))
    return out


def glitch_cells(target, t, seed=11, period=4.0, length=0.28):
    """Final text with occasional glitch: once per `period` seconds, 2-4 characters scramble for `length` s.
    Always returns len(target) cells; outside a glitch window every cell is the real character."""
    n = len(target)
    w = int(t // period)
    off = 1.0 + (_h(seed, w) % 200) / 100.0
    pos = t - w * period
    bad = set()
    if off <= pos < off + length:
        k = 2 + _h(seed, w, "k") % 3
        for j in range(k):
            bad.add(_h(seed, w, j) % n)
    step = int(t * 15)
    return [(cipher_char(seed, i, step), cipher_color(seed, i, step), "cipher") if (i in bad and c != " ")
            else (c, None, "final") for i, c in enumerate(target)]


def banner_cells(t, target=TITLE, seed=7):
    if t < decode_end(target):
        return decode_cells(target, t, seed)
    return glitch_cells(target, t - decode_end(target))


def cells_text(cells, t=0.0):
    out = Text(no_wrap=True, overflow="crop")
    for i, (c, col, state) in enumerate(cells):
        if not TH.color:
            out.append(c, style="bold")
        elif state == "final":
            out.append(c, style=f"bold {lerp_hex(TH.hex('bright'), TH.hex('pink'), (math.sin(t * 0.7 + i * 0.4) + 1) / 2)}")
        elif state == "flash":
            out.append(c, style="bold #ffffff")
        else:
            out.append(c, style=f"bold {col}")
    return out


def ornament(n, t=0.0, seed=1, period=1.7):
    """n glyph cells; each glyph re-rolls about every `period` seconds, color shimmers along the string."""
    out = Text(no_wrap=True, overflow="crop")
    for i in range(n):
        ch = GLYPHS[_h(seed, i, int(t / period)) % len(GLYPHS)]
        out.append(ch, style=f"{shimmer(i, t)}" if TH.color else "")
    return out


def rain_cells(width, t, seed=3):
    """One-row data rain: [(char, color_hex)] of `width`. Sparse drifting glyphs with a fading tail."""
    bg, hi = "#25252f", TH.hex("pink")
    out = []
    for x in range(width):
        speed = 0.12 + 0.30 * ((_h(seed, x) % 100) / 100.0)
        p = (x * 0.61803 + t * speed) % 1.0
        if p < 0.30:
            lvl = 1.0 - p / 0.30
            out.append((GLYPHS[_h(seed, x, int(t * 2.5)) % len(GLYPHS)], lerp_hex(bg, hi, 0.25 + 0.75 * lvl)))
        else:
            out.append((" ", None))
    return out


def rain_text(width, t, seed=3):
    out = Text(no_wrap=True, overflow="crop")
    for ch, col in rain_cells(width, t, seed):
        out.append(ch, style=col if (col and TH.color) else "")
    return out


def scramble_lines(width, rows, t, seed=5):
    """Loading placeholder: scrambling glyph rows (decorative only)."""
    lines = []
    step = int(t * 8)
    for r in range(rows):
        line = Text(no_wrap=True, overflow="crop")
        w = max(8, int(width * (0.9 - 0.18 * (r % 3))))
        for i in range(w):
            if (i // 3) % 5 == 4:
                line.append(" ")
                continue
            line.append(cipher_char(seed + r, i, step), style=(cipher_color(seed + r, i, step) + " dim") if TH.color else "")
        lines.append(line)
    return lines


# =============================================================== 4. data feeds
class FeedError(Exception):
    pass


TIMEOUTS = {"markets": 10, "read": 45, "cftc": 30, "short": 30, "insider": 45, "13f": 45, "congress": 45, "forecast": 45,
            "scorecard": 150, "verify": 150, "screen": 300, "news": 15, "s1": 25, "arms": 15}
DEFAULT_TIMEOUT = 10
SLOW = {"cftc": 6, "short": 6, "13f": 12, "congress": 6, "insider": 6, "scorecard": 30, "verify": 30, "screen": 12,
        "forecast": 3}       # refresh multiplier: slow-moving sources are refetched less often
SHORT_SYMS = ["SPY", "QQQ", "NVDA", "TSLA"]


def feed_args(key):
    name, _, p = key.partition(":")
    return {"macro": ["macro"], "rates": ["rates"], "cal": ["cal", "--days", "14"], "news": ["news", "-n", "8"],
            "s1": ["s1"], "arms": ["arms"], "cftc": ["cftc"], "short": ["short", *SHORT_SYMS],
            "insider": ["insider", p or "NVDA", "--days", "180"], "13f": ["13f", p or "berkshire", "--top", "12"],
            "congress": ["congress", "--days", "45"], "forecast": ["forecast", p or "QQQ"],
            "scorecard": ["scorecard"], "verify": ["verify"], "screen": ["screen"],
            "read": ["read", "--market"] if p in ("", "market") else ["read", p]}.get(name)


def fixture_path(key):
    return FIXDIR / (re.sub(r"[^A-Za-z0-9]+", "_", key).strip("_") + ".json")


def load_fixture(key):
    p = fixture_path(key)
    if not p.exists():
        raise FeedError(f"no --demo fixture for {key}")
    return json.loads(p.read_text())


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


def run_mt(args, timeout):
    """Run `python -m mt ARGS --json` and parse stdout. A non-zero exit with valid JSON (verify FAIL) is still data."""
    try:
        p = subprocess.run([sys.executable, "-m", "mt", *args, "--json"], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise FeedError(f"timeout after {timeout}s")
    try:
        return json.loads(p.stdout)
    except ValueError:
        msg = (p.stderr or p.stdout or f"exit {p.returncode}").strip().splitlines()
        last = msg[-1] if msg else f"exit {p.returncode}"
        if "invalid choice" in last:
            last = f"mt {args[0]} not available"
        raise FeedError(trunc(last, 160))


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
    args = feed_args(key)
    if args is None:
        raise FeedError(f"unknown feed {key}")
    return run_mt(args, timeout)


class Payload:
    """Latest result of one feed. data = last good data (kept across failed refreshes so it can be shown dimmed
    with the error, never silently); error = message of the most recent failed fetch (None when last fetch OK)."""

    def __init__(self, key):
        self.key, self.data, self.error, self.ok_ts, self.try_ts, self.version = key, None, None, None, None, 0

    def set_ok(self, data, now):
        self.data, self.error, self.ok_ts, self.try_ts = data, None, now, now
        self.version += 1

    def set_err(self, err, now):
        self.error, self.try_ts = str(err), now
        self.version += 1


class Store(dict):
    def get_p(self, key):
        return self.get(key)


# =============================================================== meta / footer
ET_TZ = None
try:
    from zoneinfo import ZoneInfo
    ET_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    ET_TZ = dt.timezone(dt.timedelta(hours=-5))


def parse_utc(s):
    if not s:
        return None
    try:
        return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def short_src(s):
    s = re.split(r"\s+\(", str(s or ""))[0]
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


def meta_of(key, d):
    """Uniform footer metadata from a feed's JSON: source, as_of, retrieved (datetime), warnings (list[str]), stale."""
    name = key.split(":")[0]
    warns = [str(w) for w in (d.get("warnings") or [])]
    src = d.get("source")
    as_of = d.get("as_of") or d.get("asof") or d.get("date")
    stale = _stale_flag(d.get("stale"))
    if name == "macro":
        src = " / ".join(d.get("sources") or [])
        as_of = d.get("asof")
        if d.get("mixed_dates"):
            as_of = f"{as_of} (oldest {d.get('oldest_value_date')})"
    elif name == "rates":
        pass
    elif name == "cal":
        src = " + ".join((d.get("sources") or {}).keys()) + " calendars"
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
            warns.append(f"provisional month {d.get('provisional_month')}: levels as-if, confirmed at month-end")
    elif name == "arms":
        src = ((d.get("sources") or {}).get("arms") or {}).get("source") or src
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
    return {"source": short_src(src), "as_of": str(as_of or "n/a"), "retrieved": parse_utc(d.get("retrieved_utc")),
            "warnings": warns, "stale": stale}


def _wrap1(prefix_text, msg, width, role):
    return cat((prefix_text, role), (trunc(msg, max(0, width - len(prefix_text))), "muted"))


def footer_lines(metas, width, now, errors=(), extra=None):
    """Footer: `src | as of | age` then warnings (max 4 shown). errors: [(feed, msg, last_ok_datetime)]."""
    out = []
    for m in metas[:1]:
        age = fmt_age((now - m["retrieved"]).total_seconds()) if m["retrieved"] else "n/a"
        stale = m["stale"]
        tail = (" │ as of " + m["as_of"] + " │ age " + age + ("  STALE" if stale else ""))
        src = trunc(m["source"], max(8, width - len(tail) - 4))
        line = cat(("src ", "muted", False, True), (src, "bright"), (" │ ", "border"),
                   ("as of ", "muted", False, True), (m["as_of"], "text"), (" │ ", "border"),
                   ("age ", "muted", False, True), (age, "warn" if stale else "text"))
        if stale:
            line.append_text(cat("  ", ("STALE", "down", True)))
        out.append(line)
        if extra:
            out.append(cat((trunc(extra, width), "muted", False, True)))
    seen = set()
    warns = []
    for m in metas:
        for w in m["warnings"]:
            if w not in seen:
                seen.add(w)
                warns.append(w)
    for w in warns[:2]:
        out.append(cat(("⚠ " if not TH.ascii else "! ", "warn"), (trunc(w, width - 2), "warn", False, True)))
    if len(warns) > 2:
        out.append(cat((f"  +{len(warns) - 2} more warnings", "warn", False, True)))
    for fk, msg, last in errors:
        when = f" (showing data from {last.astimezone(ET_TZ):%H:%M} ET, STALE)" if last else ""
        out.append(cat(("FETCH FAILED ", "down", True), (trunc(f"{fk}: {msg}{when}", width - 13), "down")))
    return out


def now_et(now):
    return now.astimezone(ET_TZ)


# =============================================================== 5. panel builders
class Ctx:
    def __init__(self, now=None, demo=False, sym="QQQ", insider="NVDA", filer="berkshire", tab="home"):
        self._now, self.demo, self.sym, self.insider, self.filer, self.tab = now, demo, sym.upper(), insider.upper(), filer, tab

    @property
    def now(self):
        return self._now or dt.datetime.now(dt.timezone.utc)


class Panel:
    def __init__(self, pid, title, tab, needs, build, opt=(), span=False, rows=8, warn=True):
        self.pid, self.title, self.tab, self._needs, self.build, self._opt, self.span, self.rows, self.warn = \
            pid, title, tab, needs, build, opt, span, rows, warn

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


def render_panel(panel, store, width, ctx, t=0.0):
    """feeds -> Rendered. This is the ONLY place real data becomes text; it takes no animation input except the
    decorative loading placeholder (`t`), which is used only while no data exists."""
    keys = panel.needs(ctx)
    pays = [store.get(k) for k in keys]
    opts = [store.get(k) for k in panel.opt(ctx)]
    prim = pays[0] if pays else None
    if prim is None or (prim.data is None and prim.error is None):
        return Rendered("loading", scramble_lines(width, min(panel.rows, 5), t), [cat(("syncing ", "muted", False, True), ("…", "bright"))])
    if prim.data is None:
        return Rendered("error", [cat(("FETCH FAILED ", "down", True), (trunc(prim.error, max(10, width - 13)), "down"))],
                        [cat((trunc(f"{prim.key} at {prim.try_ts.astimezone(ET_TZ):%H:%M:%S} ET" if prim.try_ts else prim.key, width), "muted", False, True))])
    datas = {p.key: p.data for p in pays + opts if p is not None and p.data is not None}
    opt_err = {p.key: p.error for p in opts if p is not None and p.data is None and p.error}
    try:
        lines = panel.build(datas, width, ctx)
    except Exception as e:  # a builder bug must never kill the UI
        lines = [cat(("RENDER ERROR ", "down", True), (trunc(f"{type(e).__name__}: {e}", width - 13), "down"))]
    for k, e in opt_err.items():
        lines.append(cat((trunc(f"{k}: n/a ({e})", width), "muted", False, True)))
    metas = [meta_of(p.key, p.data) for p in pays + opts if p is not None and p.data is not None]
    errs = [(p.key, p.error, p.ok_ts) for p in pays + opts if p is not None and p.data is not None and p.error]
    stale = any(m["stale"] for m in metas[:1]) or bool(errs)
    if not panel.warn:
        metas = [dict(m, warnings=[]) for m in metas]
    foot = footer_lines(metas, width, ctx.now, errs)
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
    out.truncate(width, overflow="crop")
    return out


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


def b_quotes(F, w, ctx):
    d = F["markets"]
    rows = d.get("rows", [])
    wsym, wpx, wchg, whi = 9, 10, 8, 8
    rest = w - (wsym + wpx + wchg + whi + 4)
    prio = [("chg", 21), ("rng", 20), ("spk", 14), ("m1", 8), ("ytd", 8)]
    inc, need = [], 0
    for name, cw in prio:
        if need + cw + 1 <= rest:
            inc.append((name, cw))
            need += cw + 1
    slack = rest - need
    order = ["chg", "m1", "ytd", "rng", "spk"]
    widths = dict(inc)
    for n in ("chg", "rng"):
        if n in widths and slack > 0:
            add = min(slack // 2, 8)
            widths[n] += add
    use = [(n, widths[n]) for n in order if n in widths]
    lab = {"chg": "◂ -3% 0 +3% ▸", "rng": "52W LOW ─ HIGH", "spk": "1M", "m1": "1M%", "ytd": "YTD%"}
    labA = {"chg": "-3% 0 +3%", "rng": "52W LOW-HIGH", "spk": "1M", "m1": "1M%", "ytd": "YTD%"}
    lines = []
    hdr = [("SYMBOL", wsym), ("PRICE", wpx, True), ("CHG%", wchg, True)]
    for n, cw in use:
        hdr.append(((labA if TH.ascii else lab)[n], cw, n in ("m1", "ytd")))
    hdr.append(("VS HIGH", whi, True))
    lines.append(head(*hdr, width=w))
    for r in rows:
        if "error" in r:
            lines.append(cat((fit(r["symbol"], wsym).plain, "text", True), ("  ", ), (trunc(f"n/a: {r['error']}", w - wsym - 2), "down")))
            continue
        cells = [(cat(_state_dot(r.get("market_state")), (" " + trunc(r["symbol"], wsym - 2), "text", True)), wsym),
                 (tx(f_px(r.get("price")), "text"), wpx, True), (pct_text(r.get("change_pct")), wchg, True)]
        for n, cw in use:
            if n == "chg":
                cells.append((diverging(r.get("change_pct"), 3.0, cw), cw))
            elif n == "rng":
                cells.append((range_pos(r.get("price"), r.get("wk52_low"), r.get("wk52_high"), cw), cw))
            elif n == "spk":
                cells.append((sparkline(r.get("spark"), cw), cw))
            elif n == "m1":
                cells.append((pct_text(r.get("ret_1m_pct"), 1), cw, True))
            else:
                cells.append((pct_text(r.get("ret_ytd_pct"), 1), cw, True))
        cells.append((pct_text(r.get("pct_from_52w_high"), 1), whi, True))
        lines.append(row(w, *cells))
    return lines


def b_ranges(F, w, ctx):
    d = F["markets"]
    both = w >= 100
    bw = max(10, (w - 9 - 12 - 12 - 8 - 6) - (36 if both else 0))
    bw = min(bw, 30)
    hdr = [("SYMBOL", 9), ("52W LOW", 11, True), ("", bw), ("52W HIGH", 11, True), ("VS HI", 7, True)]
    if both:
        hdr += [("DAY LOW", 10, True), ("", 12), ("DAY HIGH", 10, True)]
    lines = [head(*hdr, width=w)]
    for r in quote_rows(d):
        cells = [(tx(trunc(r["symbol"], 9), "text", bold=True), 9), (tx(f_px(r.get("wk52_low")), "muted"), 11, True),
                 (range_pos(r.get("price"), r.get("wk52_low"), r.get("wk52_high"), bw), bw), (tx(f_px(r.get("wk52_high")), "muted"), 11, True),
                 (pct_text(r.get("pct_from_52w_high"), 1), 7, True)]
        if both:
            cells += [(tx(f_px(r.get("day_low")), "muted"), 10, True), (range_pos(r.get("price"), r.get("day_low"), r.get("day_high"), 12), 12),
                      (tx(f_px(r.get("day_high")), "muted"), 10, True)]
        lines.append(row(w, *cells))
    return lines


def b_tape(F, w, ctx):
    d = F["markets"]
    want = ("SPY", "QQQ", "^VIX", "BTC-USD")
    items = []
    for r in quote_rows(d):
        if r["symbol"] in want:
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
    lines = [row(w, tx("STATE", "muted", dim=True), state_badge(d.get("state")), tx(f"@{d.get('state_date')}", "muted"),
                 tx("AS-IF", "muted", dim=True), state_badge(d.get("state_asif")), tx("DATA CHECK", "muted", dim=True), status_badge(dc.get("status", "n/a")))]
    lines.append(s1_scale(lv, w))
    lg = tx("✕ exit  ▲ 12m high  ▼ re-entry  ◆ QQQ" if not TH.ascii else "x exit  ^ 12m high  v re-entry  * QQQ", "muted", dim=True)
    lines.append(lg)
    lines.append(row(w, (tx("QQQ", "muted", dim=True), 9), (tx(f_px(lv.get("close")), "text", bold=True), 9, True), tx("12M HI", "muted", dim=True), tx(f_px(lv.get("hi12")), "text"), tx("DD", "muted", dim=True), pct_text(lv.get("dd_pct"))))
    ex_away = lv.get("drop_to_exit_pct")
    re_away = lv.get("rise_to_reentry_pct")
    lines.append(row(w, (tx("EXIT", "muted", dim=True), 9), (tx(f_px(lv.get("exit_line")), "down", bold=True), 9, True), pct_text(ex_away), tx("away", "muted", dim=True)))
    lines.append(row(w, (tx("RE-ENTRY", "muted", dim=True), 9), (tx(f_px(lv.get("reentry_line")), "warn", bold=True), 9, True), pct_text(re_away), tx("away", "muted", dim=True)))
    hi, ex, cl = lv.get("hi12"), lv.get("exit_line"), lv.get("close")
    frac = (hi - cl) / (hi - ex) if all(isnum(x) for x in (hi, ex, cl)) and hi > ex else None
    bw = max(8, w - 22)
    lines.append(row(w, (tx("DD→EXIT", "muted", dim=True) if not TH.ascii else tx("DD>EXIT", "muted", dim=True), 9),
                     (bar(frac, bw, "warn" if (frac or 0) >= 0.75 else "accent"), bw), tx(f_lvl(frac * 100 if frac is not None else None, 0), "text")))
    if full:
        cf = d.get("confirmed_levels") or {}
        lines.append(row(w, (tx("CONFIRMED", "muted", dim=True), 9), (tx(f_px(cf.get("close")), "text"), 9, True), tx(cf.get("date", "n/a"), "muted"), tx("DD", "muted", dim=True), pct_text(cf.get("dd_pct"))))
        lines.append(row(w, (tx("", ), 9), (tx("exit away", "muted", dim=True), 9, True), pct_text(cf.get("drop_to_exit_pct")), tx("re-entry away", "muted", dim=True), pct_text(cf.get("rise_to_reentry_pct"))))
        tw = d.get("target_weights") or {}
        lines.append(row(w, (tx("WEIGHTS", "muted", dim=True), 9), *[tx(f"{k} {v * 100:.0f}%", "text") for k, v in tw.items()]))
    return lines


def b_s1_next(F, w, ctx):
    d = F["s1"]
    nc = d.get("next_check") or {}
    lines = [row(w, (tx("NEXT CHECK", "muted", dim=True), 11), tx(f"{nc.get('date')} {nc.get('weekday')}", "bright", bold=True), tx(f"after {nc.get('after_et')} ET", "muted"),
                 tx("EARLY CLOSE", "warn") if nc.get("early_close") else Text(""), tx("DUE NOW", "down", bold=True) if nc.get("due_now") else Text(""))]
    lines.append(row(w, (tx("COUNTDOWN", "muted", dim=True), 11), tx(f"{nc.get('calendar_days')}d", "text", bold=True), tx(f"{nc.get('sessions')} sessions", "muted"),
                     tx("FILL", "muted", dim=True), tx(f"{nc.get('fill_date')} {nc.get('fill_weekday')} {nc.get('fill_at')}", "text")))
    try:
        a = dt.date.fromisoformat(d.get("state_date"))
        b = dt.date.fromisoformat(nc.get("date"))
        c = ctx.now.astimezone(ET_TZ).date()
        frac = (c - a).days / (b - a).days
    except Exception:
        frac = None
    bw = max(8, w - 22)
    lines.append(row(w, (tx("CYCLE", "muted", dim=True), 11), (bar(frac, bw, "bright"), bw), tx(f_lvl(frac * 100 if frac is not None else None, 0), "text")))
    me = d.get("month_ends") or []
    if me:
        vals = [x[1] for x in me]
        sw = len(vals)
        lines.append(row(w, (tx("MONTH-ENDS", "muted", dim=True), 11), (sparkline(vals, sw), sw),
                         tx(f"{me[0][0][5:7]}/{me[0][0][2:4]} {f_px(vals[0])}", "muted"), tx("→", "muted"), tx(f"{me[-1][0][5:7]}-{me[-1][0][8:10]} {f_px(vals[-1])}", "text")))
    return lines


def b_datacheck(F, w, ctx):
    d = F["s1"]
    dc = d.get("data_check") or {}
    lines = [row(w, tx("STATUS", "muted", dim=True), status_badge(dc.get("status", "n/a")), tx(f"bar {dc.get('bar_state')}", "muted"), tx(f"latest {dc.get('latest_bar')}", "muted"),
                 tx(f"tol ${dc.get('tolerance_usd')}", "muted"))]
    items = []
    for name, sr in (dc.get("sources") or {}).items():
        st = str(sr.get("status", "n/a")).upper()
        items.append(cat((name + " ", "muted"), status_badge(st), (f" n={sr.get('n_compared')} Δmax {sr.get('max_abs_diff')}", "muted")))
    lines += flow(items, w)
    for k in ("mismatches", "issues"):
        for x in dc.get(k) or []:
            lines.append(cat((trunc(f"{k}: {x}", w), "warn")))
    return lines


def b_arms(F, w, ctx):
    d = F["arms"]
    bw = max(10, min(31, w - 62))
    lines = [head(("ARM", 3), ("NAME", 24), ("STATE", 6), ("EQUITY", 11, True), ("SINCE", 8, True), ("QQQ", 8, True), ("EXCESS", 8, True), ("◂ -5pt 0 +5pt ▸" if not TH.ascii else "-5 0 +5", bw), width=w)]
    for a in d.get("arms", []):
        lines.append(row(w, (tx(a["arm"], "bright", bold=True), 3), (tx(trunc(a["name"], 24), "text"), 24), (state_badge(a["state"]), 6),
                         (tx(f_px(a.get("equity_usd")), "text"), 11, True), (pct_text(a.get("since_inception_pct")), 8, True),
                         (pct_text(a.get("qqq_since_inception_pct")), 8, True), (pct_text(a.get("excess_vs_qqq_pt")), 8, True),
                         (diverging(a.get("excess_vs_qqq_pt"), 5.0, bw), bw), tx("STALE", "down", bold=True) if a.get("stale") else Text("")))
    lines.append(cat((f"ledger {d.get('ledger_status')} │ latest check {d.get('latest_check')} │ start {d.get('start_date')} │ price-only, pre-fill marks", "muted", False, True)))
    return lines


# ---------- MACRO
def b_curve(F, w, ctx):
    d = F["rates"]
    cv = d.get("curve", [])
    bw = max(8, min(22, w - 56))
    dw = 9
    lines = [head(("TENOR", 5), ("YIELD", 7, True), ("", bw), ("1M AGO", 7, True), ("Δ1M", 7, True), ("1Y AGO", 7, True), ("Δ1Y", 7, True), ("Δ1Y bar", dw), width=w)]
    top = max([c["latest"] for c in cv if isnum(c.get("latest"))] + [6.0])
    for c in cv:
        lines.append(row(w, (tx(c["tenor"], "bright", bold=True), 5), (tx(f_yld(c.get("latest")), "text", bold=True), 7, True),
                         (bar(c["latest"] / top if isnum(c.get("latest")) else None, bw, "accent"), bw),
                         (tx(f_yld(c.get("1m")), "muted"), 7, True), (tx(f_bp(c.get("chg_1m_bp")), sgn_role(c.get("chg_1m_bp"))), 7, True),
                         (tx(f_yld(c.get("1y")), "muted"), 7, True), (tx(f_bp(c.get("chg_1y_bp")), sgn_role(c.get("chg_1y_bp"))), 7, True),
                         (diverging(c.get("chg_1y_bp"), 150.0, dw), dw)))
    lines.append(cat((f"bar scale 0..{top:.0f}% │ Δ1Y bar ±150bp │ compare dates 1m {d.get('actual_dates', {}).get('1m')} 1y {d.get('actual_dates', {}).get('1y')}", "muted", False, True)))
    return lines


def b_spreads(F, w, ctx):
    d = F["macro"]
    sp = d.get("spreads") or {}
    bw = max(9, w - 30)
    lines = []
    for k in ("2s10s", "3m10y"):
        s = sp.get(k)
        if not s:
            continue
        lines.append(row(w, (tx(k, "bright", bold=True), 6), (tx(f_bp(s.get("bp")), sgn_role(s.get("bp")), bold=True), 7, True),
                         (diverging(s.get("bp"), 100.0, bw), bw), tx(f"Δ{f_bp(s.get('chg_bp'))}", sgn_role(s.get("chg_bp")))))
        lines.append(cat(("      ", ), (f"as of {s.get('as_of')}", "muted", False, True), ("  inverted" if isnum(s.get("bp")) and s["bp"] < 0 else "", "warn")))
    lines.append(cat((f"bar scale ±100bp", "muted", False, True)))
    return lines


def b_macro_mkts(F, w, ctx):
    d = F["macro"]
    bw = max(9, min(28, w - 52))
    lines = [head(("", 9), ("LEVEL", 10, True), ("CHG%", 8, True), ("◂ -3% 0 +3% ▸" if not TH.ascii else "-3% 0 +3%", bw), ("AS OF", 10), width=w)]
    for m in d.get("markets", []):
        stale = tx("STALE", "down", bold=True) if m.get("stale") else Text("")
        lines.append(row(w, (tx(trunc(m["label"], 9), "bright", bold=True), 9), (tx(f_px(m.get("value")), "text"), 10, True), (pct_text(m.get("chg_pct")), 8, True),
                         (diverging(m.get("chg_pct"), 3.0, bw), bw), (tx(m.get("as_of") or "n/a", "muted"), 10), stale))
    return lines


def b_macro_rates(F, w, ctx):
    d = F["macro"]
    bw = max(8, min(30, w - 56))
    lines = [head(("", 17), ("LEVEL", 7, True), ("Δbp", 6, True), ("", bw), ("AS OF", 10), width=w)]
    for r in d.get("rates_other", []):
        scale = 10.0 if r["key"] == "hy_oas" else 6.0
        lines.append(row(w, (tx(trunc(r["label"], 17), "bright"), 17), (tx(f_yld(r.get("value")), "text", bold=True), 7, True),
                         (tx(f_bp(r.get("chg_bp")), sgn_role(r.get("chg_bp"))), 6, True), (bar(r["value"] / scale if isnum(r.get("value")) else None, bw, "accent"), bw),
                         (tx(r.get("as_of") or "n/a", "muted"), 10), tx("STALE", "down", bold=True) if r.get("stale") else Text("")))
    fg = d.get("fear_greed")
    if fg:
        lines.append(row(w, (tx("Fear&Greed", "bright"), 17), (tx(f_int(fg.get("value")), "text", bold=True), 7, True), (tx("", ), 6), (pct_gauge(fg.get("value"), bw), bw),
                         (tx(fg.get("as_of") or "n/a", "muted"), 10), tx(f"{fg.get('label')} ({fg.get('index')})", "muted")))
    return lines


# ---------- FLOWS
GRP = {"AssetMgr": "AM", "LevFunds": "LF", "MgdMoney": "MM", "Prod/Merc": "PM", "Dealer": "DL", "Other": "OT"}


def b_cftc(F, w, ctx):
    d = F["cftc"]
    gw = max(6, min(24, (w - 38) // 2))
    lines = [head(("CONTRACT", 18), ("GROUP PERCENTILE (3Y, 0-100)", 0), width=w)]
    for c in d.get("contracts", []):
        parts = [(tx(trunc(c["label"], 18), "text"), 18)]
        for g in c.get("groups", []):
            p = g.get("pctile_3y")
            tag = GRP.get(g["group"], g["group"][:2])
            parts += [(tx(tag, "muted"), 2), (pct_gauge(p, gw), gw), (tx(f_num(p, 0) if isnum(p) else "n/a", "pink" if isnum(p) and p >= 90 else ("warn" if isnum(p) and p <= 10 else "text"), bold=isnum(p) and (p >= 90 or p <= 10)), 4, True)]
        lines.append(row(w, *parts))
    lines.append(cat((f"report {d.get('report_date')} │ released ~{(d.get('release_est') or '')[:10]} │ next {d.get('next_report_date')} (rel {(d.get('next_release_est') or '')[:10]}) │ ≥90 / ≤10 highlighted", "muted", False, True)))
    return lines


def b_short(F, w, ctx):
    d = F["short"]
    bw = max(8, min(30, w - 40))
    lines = [head(("TICKER", 7), ("SHORT%", 7, True), ("", bw), ("5D", 5), ("DATE", 10), width=w)]
    for t in d.get("tickers", []):
        l = t.get("latest")
        if not l:
            lines.append(row(w, (tx(t["ticker"], "bright", bold=True), 7), tx("n/a", "muted")))
            continue
        hist = [h["short_ratio_pct"] for h in reversed(t.get("history", []))]
        lines.append(row(w, (tx(t["ticker"], "bright", bold=True), 7), (tx(f_lvl(l.get("short_ratio_pct"), 1), "text", bold=True), 7, True),
                         (bar(l["short_ratio_pct"] / 100.0 if isnum(l.get("short_ratio_pct")) else None, bw, "accent"), bw), (sparkline(hist, 5), 5), (tx(l.get("date") or "n/a", "muted"), 10)))
    lines.append(cat(("SHORT VOL ÷ TOTAL VOL (FINRA daily) │ NOT SHORT INTEREST", "muted", False, True)))
    return lines


def b_insider(F, w, ctx):
    k = f"insider:{ctx.insider}"
    d = F[k]
    s = d.get("summary") or {}
    buy, sell = s.get("open_mkt_buy_value"), s.get("open_mkt_sell_value")
    top = max([x for x in (buy, sell) if isnum(x)] + [1])
    bw = max(8, min(30, w - 36))
    lines = [row(w, tx(d.get("ticker", ctx.insider), "bright", bold=True), tx(f"{s.get('window_days')}d", "muted"), tx(f"{s.get('filings_scanned')} filings", "muted"), tx(f"as of {d.get('as_of')}", "muted"))]
    lines.append(row(w, (tx("BUY", "up", bold=True), 5), (bar(buy / top if isnum(buy) else None, bw, "up"), bw), (tx(f_big(buy), "text"), 10, True), tx(f"n={s.get('buy_count')}", "muted")))
    lines.append(row(w, (tx("SELL", "down", bold=True), 5), (bar(sell / top if isnum(sell) else None, bw, "down"), bw), (tx(f_big(sell), "text"), 10, True), tx(f"n={s.get('sell_count')}", "muted")))
    lines.append(row(w, (tx("NET", "muted", dim=True), 5), (tx(f_big(s.get("net_value")), sgn_role(s.get("net_value")), bold=True), 10), tx(f"10b5-1 sells {f_big(s.get('open_mkt_sell_value_10b5_1'))} ({s.get('sell_count_10b5_1')})", "muted")))
    for x in (s.get("sellers") or [])[:3]:
        if isinstance(x, dict):
            lines.append(row(w, (tx(trunc(str(x.get("insider") or x.get("name") or x), 24), "text"), 24), tx(f_big(x.get("value")), "down")))
        else:
            lines.append(row(w, tx("seller", "muted", dim=True), tx(trunc(str(x), w - 8), "text")))
    return lines


def b_congress(F, w, ctx):
    d = F["congress"]
    lines = [head(("TX DATE", 10), ("MEMBER", 18), ("TKR", 6), ("TYPE", 7), ("AMOUNT", 18), ("DELAY", 6, True), width=w)]
    for t in (d.get("trades") or [])[:9]:
        ty = str(t.get("type")).replace("sell (partial)", "sell(p)")
        role = "up" if ty == "buy" else ("down" if ty.startswith("sell") else "muted")
        lines.append(row(w, (tx(t.get("tx_date") or "n/a", "muted"), 10), (tx(trunc(t.get("member"), 18), "text"), 18), (tx(t.get("ticker") or "-", "bright", bold=True), 6),
                         (tx(trunc(ty, 7), role, bold=True), 7), (tx(trunc(t.get("amount") or "n/a", 18), "text"), 18),
                         (tx(f"{t.get('delay_days')}d", "warn" if t.get("late") else "muted"), 6, True), tx("LATE", "warn", bold=True) if t.get("late") else Text("")))
    lines.append(cat((f"{d.get('trades_total')} trades │ {d.get('parse_failures')} unparsed │ latest {d.get('latest_trade_date')} │ (p)=partial", "muted", False, True)))
    return lines


def b_13f(F, w, ctx):
    d = F[f"13f:{ctx.filer}"]
    bw = max(4, min(20, w - 60))
    lines = [row(w, tx(trunc(d.get("filer"), 24), "bright", bold=True), tx(f"{d.get('period')}", "muted"), tx(f"total {f_big(d.get('total_value'))}", "text"), tx(f"{d.get('num_positions')} pos", "muted"))]
    lines.append(head(("#", 2, True), ("ISSUER", 22), ("VALUE", 9, True), ("% PORT", 7, True), ("", bw), ("CHG", 14), width=w))
    top = max([p.get("pct_portfolio") or 0 for p in d.get("positions", [])] + [1])
    for i, p in enumerate(d.get("positions", []), 1):
        ch = p.get("change") or ""
        pc = p.get("shares_change_pct")
        role = {"new": "up", "added": "up", "reduced": "down", "trimmed": "down"}.get(ch, "muted")
        chs = ch if not isnum(pc) or ch in ("unchanged", "new") else f"{ch} {pc:+.1f}%"
        lines.append(row(w, (tx(str(i), "muted"), 2, True), (tx(trunc(p.get("issuer"), 22), "text"), 22), (tx(f_big(p.get("value")), "text"), 9, True),
                         (tx(f_lvl(p.get("pct_portfolio"), 1), "text"), 7, True), (bar((p.get("pct_portfolio") or 0) / top, bw, "accent"), bw), (tx(trunc(chs, 14), role), 14)))
    return lines


# ---------- FORECAST
def vol_badge(tr):
    return tx("[VOL SKILL]", "bright", bold=True) if tr.get("vol_skill") else tx("[NO VOL SKILL]", "muted", dim=True)


def dir_badge(tr):
    return tx("[DIR EDGE]", "bright", bold=True) if tr.get("direction_edge") else tx("[NO EDGE]", "muted", dim=True)


def b_vol(F, w, ctx):
    d = F[f"forecast:{ctx.sym}"]
    tr = d.get("track_record") or {}
    vc = d.get("vol_components") or {}
    bw = max(8, w - 36)
    top = max([x for x in (d.get("vol_ann_pct"), vc.get("ewma_ann_pct"), vc.get("realized_1y_ann_pct")) if isnum(x)] + [1]) * 1.25
    lines = [row(w, tx(d.get("symbol"), "bright", bold=True), tx(f"h={d.get('horizon_days')}d", "muted"), tx(f"as of {d.get('as_of')}", "muted"), tx(f"px {f_px(d.get('price'))}", "text"))]
    lines.append(row(w, (tx("VOL ANN", "muted", dim=True), 9), (tx(f_lvl(d.get("vol_ann_pct"), 2), "bright", bold=True), 8, True), (bar(d.get("vol_ann_pct") / top if isnum(d.get("vol_ann_pct")) else None, bw, "pink"), bw), vol_badge(tr)))
    lines.append(row(w, (tx("EWMA", "muted", dim=True), 9), (tx(f_lvl(vc.get("ewma_ann_pct"), 2), "text"), 8, True), (bar(vc.get("ewma_ann_pct") / top if isnum(vc.get("ewma_ann_pct")) else None, bw, "accent"), bw)))
    lines.append(row(w, (tx("REAL 1Y", "muted", dim=True), 9), (tx(f_lvl(vc.get("realized_1y_ann_pct"), 2), "text"), 8, True), (bar(vc.get("realized_1y_ann_pct") / top if isnum(vc.get("realized_1y_ann_pct")) else None, bw, "accent"), bw)))
    lines.append(row(w, (tx("SKILL", "muted", dim=True), 9), (tx(f_lvl(tr.get("vol_skill_pct"), 1), "text"), 8, True), tx(f"vs best naive │ n={tr.get('n')} origins", "muted")))
    return lines


def b_fan(F, w, ctx):
    d = F[f"forecast:{ctx.sym}"]
    q, qp = d.get("quantiles") or {}, d.get("quantiles_pct") or {}
    lines = [fan_bar(q, d.get("price"), max(10, w))]
    lg = "─ p05..p95   █ p25..p75   │ p50   ◆ last close" if not TH.ascii else "- p05..p95   # p25..p75   | p50   * last"
    lines.append(tx(lg, "muted", dim=True))
    lines.append(head(("", 6), ("p05", 9, True), ("p25", 9, True), ("p50", 9, True), ("p75", 9, True), ("p95", 9, True), width=w))
    lines.append(row(w, (tx("PRICE", "muted", dim=True), 6), *[(tx(f_px(q.get(k)), "text"), 9, True) for k in ("p05", "p25", "p50", "p75", "p95")]))
    lines.append(row(w, (tx("CHG", "muted", dim=True), 6), *[(pct_text(qp.get(k), 2), 9, True) for k in ("p05", "p25", "p50", "p75", "p95")]))
    return lines


def b_probs(F, w, ctx):
    d = F[f"forecast:{ctx.sym}"]
    tr = d.get("track_record") or {}
    bw = max(8, w - 30)
    edge = tr.get("direction_edge")
    lines = []
    lines.append(row(w, (tx("P(UP)", "muted", dim=not edge), 9), (tx(f_lvl(d.get("p_up_pct"), 2), "text", dim=not edge), 8, True),
                     (bar(d["p_up_pct"] / 100 if isnum(d.get("p_up_pct")) else None, bw, "accent" if edge else "deep"), bw), dir_badge(tr)))
    lines.append(row(w, (tx("BASE UP", "muted", dim=True), 9), (tx(f_lvl(d.get("base_rate_up_pct"), 2), "muted"), 8, True), (bar(d["base_rate_up_pct"] / 100 if isnum(d.get("base_rate_up_pct")) else None, bw, "deep"), bw)))
    for k, lab in (("p_drop10_pct", "P(≤-10%)"), ("p_drop20_pct", "P(≤-20%)")):
        lines.append(row(w, (tx(lab if not TH.ascii else lab.replace("≤", "<="), "muted", dim=True), 9), (tx(f_lvl(d.get(k), 2), "text", bold=True), 8, True),
                         (bar(d[k] / 100 if isnum(d.get(k)) else None, bw, "warn"), bw)))
    return lines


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
    lines = [row(w, tx(f"{d.get('n_pass')} of {d.get('n_trials')} passed", "bright", bold=True), tx(f"~{d.get('expected_by_chance')} by chance", "muted"),
                 tx(f"Bonferroni survivors: {len(d.get('passed_bonferroni') or [])}", "muted"))]
    lines.append(head(("SIGNAL", 10), ("UNSEEN XS", 10, True), ("VS B&H", 8, True), ("IN MKT", 7, True), ("p", 7, True), ("p BONF", 7, True), ("VERDICT", 8), width=w))
    for r in rows:
        v = r.get("verdict")
        lines.append(row(w, (tx(r["signal"], "text"), 10), (tx(f_pct(r.get("unseen_excess_pt"), 2), sgn_role(r.get("unseen_excess_pt"))), 10, True),
                         (tx(f_pct(r.get("unseen_excess_vs_buyhold_pt"), 2), sgn_role(r.get("unseen_excess_vs_buyhold_pt"))), 8, True),
                         (tx(f_lvl(r.get("time_in_market_pct"), 0), "muted"), 7, True), (tx(f_num(r.get("p"), 3), "text"), 7, True), (tx(f_num(r.get("p_bonferroni"), 3), "muted"), 7, True),
                         (tx(str(v), "up" if v == "PASS" else "muted", bold=(v == "PASS")), 8)))
    if not rows:
        lines.append(cat((f"no scorecard rows for {ctx.sym} (battery covers: {', '.join(sorted({r['symbol'] for r in d.get('rows', [])}))})", "muted")))
    lines.append(cat((trunc(d.get("bottom_line") or "", w), "muted", False, True)))
    return lines


# ---------- HOME
def b_risk(F, w, ctx):
    lines = []
    for sym in ("QQQ", "SPY"):
        d = F.get(f"forecast:{sym}")
        if not d:
            lines.append(cat((f"{sym}: n/a (forecast unavailable)", "muted")))
            continue
        tr = d.get("track_record") or {}
        q = d.get("quantiles") or {}
        lines.append(row(w, tx(sym, "bright", bold=True), tx(f"VOL {f_lvl(d.get('vol_ann_pct'), 2)}", "pink", bold=True), vol_badge(tr), tx(f"h{d.get('horizon_days')}d", "muted"), tx(f"px {f_px(d.get('price'))}", "text")))
        lines.append(fan_bar(q, d.get("price"), w))
        lines.append(row(w, tx(f"p05 {f_px(q.get('p05'))}", "muted"), tx(f"p50 {f_px(q.get('p50'))}", "text"), tx(f"p95 {f_px(q.get('p95'))}", "muted")))
        lines.append(row(w, tx(("P(≤-10%) " if not TH.ascii else "P(<=-10%) ") + f_lvl(d.get("p_drop10_pct"), 1), "warn"), tx(("P(≤-20%) " if not TH.ascii else "P(<=-20%) ") + f_lvl(d.get("p_drop20_pct"), 1), "warn"),
                         tx(f"P(up) {f_lvl(d.get('p_up_pct'), 1)}", "text", dim=not tr.get("direction_edge")), dir_badge(tr)))
    return lines


def b_events(F, w, ctx, days=7):
    d = F["cal"]
    today = ctx.now.astimezone(ET_TZ).date()
    lim = today + dt.timedelta(days=days)
    lines = []
    for e in d.get("events", []):
        if e.get("importance") == "low" or not (today.isoformat() <= e["date"] <= lim.isoformat()):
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
    return lines or [tx(f"none in next {days}d (high/medium)", "muted", dim=True)]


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
    if vx:
        lines.append(row(w, (tx("VIX", "bright", bold=True), 6), (tx(f_px(vx.get("value")), "text", bold=True), 7, True), (bar(vx["value"] / 40.0 if isnum(vx.get("value")) else None, bw, "pink"), bw), pct_text(vx.get("chg_pct"), 1)))
    return lines


def b_extremes(F, w, ctx):
    d = F["cftc"]
    ext = []
    for c in d.get("contracts", []):
        for g in c.get("groups", []):
            p = g.get("pctile_3y")
            if isnum(p) and (p >= 90 or p <= 10):
                ext.append((abs(p - 50), c["label"], g["group"], p))
    ext.sort(reverse=True)
    bw = max(8, min(30, w - 40))
    lines = []
    for _, lab, grp, p in ext[:6]:
        lines.append(row(w, (tx(trunc(lab, 18), "text"), 18), (tx(GRP.get(grp, grp), "muted"), 3), (tx(f_num(p, 0), "pink" if p >= 90 else "warn", bold=True), 4, True), (pct_gauge(p, bw), bw), tx("HI" if p >= 90 else "LO", "pink" if p >= 90 else "warn", bold=True)))
    if not ext:
        lines.append(tx("none ≥90 or ≤10", "muted", dim=True))
    lines.append(cat((f"{len(ext)} of {sum(len(c.get('groups', [])) for c in d.get('contracts', []))} group readings extreme │ report {d.get('report_date')}", "muted", False, True)))
    return lines


# ---------- CALENDAR / NEWS
def b_cal(F, w, ctx):
    d = F["cal"]
    lines = []
    lastd = None
    for e in d.get("events", []):
        if e["date"] != lastd:
            lastd = e["date"]
            lines.append(cat((f"{e['weekday']} {e['date']}", "bright", True)))
        hi = e["importance"]
        try:
            when = until(dt.datetime.fromisoformat(e["datetime_et"]), ctx.now)
        except Exception:
            when = ""
        mark = {"high": ("◆" if not TH.ascii else "*", "pink"), "medium": ("◇" if not TH.ascii else "o", "bright")}.get(hi, ("·", "muted"))
        lines.append(row(w, tx(" "), (tx(mark[0], mark[1], bold=True), 1), (tx(e.get("time_et") or "--:--", "text"), 5), (tx(e.get("tz") or "", "muted"), 3), (tx(when, "muted"), 6),
                         tx(trunc(e["title"], max(8, w - 24)), "text", bold=(hi == "high")), tx(e.get("source"), "muted", dim=True)))
    return lines or [tx("no events", "muted", dim=True)]


def b_news(F, w, ctx):
    d = F["news"]
    lines = []
    for it in d.get("items", []):
        lines.append(row(w, (tx(f"{it.get('age_hours')}h", "muted"), 6, True), (tx(trunc(it.get("source"), 14), "bright", dim=True), 14), tx(trunc(it.get("title"), max(10, w - 22)), "text")))
    return lines or [tx("no items", "muted", dim=True)]


# ---------- VERIFY
def b_verify(F, w, ctx):
    d = F["verify"]
    cs = d.get("checks", [])
    lines = [row(w, tx(f"PASS {d.get('passed')}", "up", bold=True), tx(f"WARN {d.get('warned')}", "warn", bold=True), tx(f"FAIL {d.get('failed')}", "down", bold=True)),
             seg_bar([(d.get("passed") or 0, "up"), (d.get("warned") or 0, "warn"), (d.get("failed") or 0, "down")], w)]
    for c in cs:
        lines.append(row(w, (status_badge(c["status"]), 5), (tx(trunc(c["check"], 38), "text"), 38), tx(trunc(c.get("detail"), max(10, w - 46)), "muted")))
    return lines


# ---------- SCREEN
FACTOR_ORDER = ["mom12_1", "trend", "lowvol", "quality", "growth", "value"]


def b_screen(F, w, ctx):
    d = F["screen"]
    sk = d.get("skill") or {}
    tag = sk.get("tag")
    label = {"no-edge": "NO-EDGE OOS", "weak": "WEAK OOS", "tested": "TESTED OOS"}.get(tag, str(tag).upper())
    lines = [row(w, tx(f"SKILL: {label}", "bright" if tag == "tested" else "muted", bold=True), tx(f"IC {f_num(sk.get('ic'), 3)}", "text"), tx(f"ICIR {f_num(sk.get('icir'), 2)}", "text"),
                 tx(f"SPREAD {f_pct(sk.get('spread_pct_yr'), 1)}/yr", "text"), tx(f"p {f_num(sk.get('p'), 3)}", "text"), tx(f"n={sk.get('n_months')}m", "muted"),
                 tx("SURVIVORSHIP BIAS", "warn", bold=True) if sk.get("survivorship_bias") else Text(""), tx(f"universe {d.get('universe_n')}", "muted"))]
    rows = d.get("rows", [])
    smax = max([abs(r.get("score") or 0) for r in rows] + [1e-9])
    bw = max(8, min(18, w - 74))
    nm = w >= 100
    nmw = max(10, min(24, w - 94)) if nm else 0
    hdr = [("#", 3, True), ("SYMBOL", 7), ("SCORE", 6, True), ("", bw), ("MTLQGV", 6)]
    hdr += [("NAME", nmw)] if nm else []
    lines.append(head(*hdr, ("VOL", 7, True), ("1M", 8, True), ("DD", 8, True), ("PRICE", 9, True), width=w))
    dim = tag in ("no-edge", "weak")
    for r in rows:
        ln = row(w, (tx(str(r.get("rank")), "muted"), 3, True), (tx(r["symbol"], "bright", bold=True), 7), (tx(f_num(r.get("score"), 2), sgn_role(r.get("score"))), 6, True),
                 (diverging(r.get("score"), smax, bw), bw), (factor_strip(r.get("factors"), FACTOR_ORDER), 6), *([(tx(trunc(r.get("name") or "", nmw), "muted"), nmw)] if nm else []),
                 (tx(f_lvl(r.get("vol_ann_pct"), 1), "text"), 7, True),
                 (pct_text(r.get("ret_1m_pct"), 1), 8, True), (pct_text(r.get("dd_pct"), 1), 8, True), (tx(f_px(r.get("price")), "text"), 9, True),
                 tx("!", "warn") if r.get("warnings") else Text(""))
        if dim:
            ln.stylize("dim")
        lines.append(ln)
    lines.append(cat(("M mom12_1  T trend  L lowvol  Q quality  G growth  V value │ z: green +, red -", "muted", False, True)))
    return lines


# ---------- tag strip (mt read)
AREAS = {"home": None, "markets": {"risk", "vol", "flow"}, "macro": {"rates", "vol", "risk"}, "flows": {"positioning", "flow"},
         "forecast": {"vol", "risk"}, "s1": {"s1", "events"}, "calendar": {"events"}, "verify": set(), "screen": {"flow", "risk"}}


def tag_strip(read_payload, tab, width):
    """1 headline line + compact `[GRADE] area: text` rows. Text comes ONLY from `mt read`; nothing is authored here.
    read_payload: Payload or None. Returns list[Text] (maybe empty)."""
    if read_payload is None or (read_payload.data is None and read_payload.error is None):
        return [cat(("TAGS ", "muted", True), ("…", "bright"))]
    if read_payload.data is None:
        return [cat(("TAGS ", "muted", True), (trunc(f"n/a ({read_payload.error})", width - 5), "muted", False, True))]
    d = read_payload.data
    lines = [cat(("▌" if not TH.ascii else "|", "accent"), (trunc(str(d.get("headline") or "n/a"), width - 2), "bright", True))]
    want = AREAS.get(tab)
    bl = [b for b in d.get("bullets", []) if want is None or b.get("area") in want]
    for b in bl[:3 if want is None else 2]:
        g = b.get("grade")
        ln = cat(grade_badge(g), " ", (str(b.get("area")), "muted"), (": ", "muted"), (trunc(str(b.get("text")), max(8, width - 22)), "text"))
        if g == "no-edge":
            ln.stylize("dim")
        lines.append(ln)
    return lines


# ---------- panel registry
def P(*a, **k):
    return Panel(*a, **k)


PANELS = [
    P("tape", "TAPE", "home", ["markets"], b_tape, span=True, rows=1, warn=False),
    P("s1g", "S1 EXIT GAUGE", "home", ["s1"], b_s1_gauge, rows=7),
    P("events", "EVENT RISK 7D", "home", ["cal"], b_events, rows=5),
    P("risk", "RISK / VOL FORECAST", "home", ["forecast:QQQ"], b_risk, opt=["forecast:SPY"], rows=8),
    P("regime", "RATES REGIME", "home", ["macro"], b_regime, rows=6),
    P("extremes", "POSITIONING EXTREMES", "home", ["cftc"], b_extremes, span=True, rows=5),
    P("quotes", "QUOTES", "markets", ["markets"], b_quotes, span=True, rows=10),
    P("ranges", "52W / DAY RANGE", "markets", ["markets"], b_ranges, span=True, rows=10, warn=False),
    P("curve", "YIELD CURVE", "macro", ["rates"], b_curve, span=True, rows=12),
    P("spreads", "SPREADS", "macro", ["macro"], b_spreads, rows=4, warn=False),
    P("mmkts", "VIX / DXY / OIL / GOLD / BTC", "macro", ["macro"], b_macro_mkts, rows=6, warn=False),
    P("mrates", "POLICY / CREDIT / SENTIMENT", "macro", ["macro"], b_macro_rates, span=True, rows=5, warn=False),
    P("cftc", "CFTC POSITIONING", "flows", ["cftc"], b_cftc, span=True, rows=14),
    P("short", "FINRA SHORT RATIO", "flows", ["short"], b_short, rows=5),
    P("insider", lambda c: f"INSIDER {c.insider}", "flows", lambda c: [f"insider:{c.insider}"], b_insider, rows=6),
    P("congress", "CONGRESS TRADES", "flows", ["congress"], b_congress, rows=8),
    P("13f", lambda c: f"13F {trunc(c.filer.upper(), 14)}", "flows", lambda c: [f"13f:{c.filer}"], b_13f, rows=12),
    P("f_vol", lambda c: f"VOL FORECAST {c.sym}", "forecast", lambda c: [f"forecast:{c.sym}"], b_vol, rows=6, warn=False),
    P("f_fan", lambda c: f"RETURN FAN {c.sym}", "forecast", lambda c: [f"forecast:{c.sym}"], b_fan, rows=6, warn=False),
    P("f_prob", "PROBABILITIES", "forecast", lambda c: [f"forecast:{c.sym}"], b_probs, rows=5, warn=False),
    P("f_track", "TRACK RECORD", "forecast", lambda c: [f"forecast:{c.sym}"], b_track, rows=6),
    P("f_score", "SCORECARD", "forecast", ["scorecard"], b_scorecard, span=True, rows=8),
    P("s1_full", "S1 EXIT GAUGE", "s1", ["s1"], lambda F, w, c: b_s1_gauge(F, w, c, full=True), rows=9),
    P("s1_next", "MONTH-END CHECK", "s1", ["s1"], b_s1_next, rows=5, warn=False),
    P("arms", "ARMS A-I (PAPER)", "s1", ["arms"], b_arms, span=True, rows=10),
    P("s1_dc", "DATA CHECK", "s1", ["s1"], b_datacheck, span=True, rows=3, warn=False),
    P("cal", "ECONOMIC CALENDAR 14D", "calendar", ["cal"], b_cal, rows=10),
    P("news", "NEWS", "calendar", ["news"], b_news, rows=8),
    P("verify", "MT VERIFY", "verify", ["verify"], b_verify, span=True, rows=12),
    P("screen", "RANKED SCREEN", "screen", ["screen"], b_screen, span=True, rows=14),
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
    if tab != "verify" and rk not in keys:
        keys.append(rk)
    return keys


# =============================================================== static frames (--once) and page layout
def box_chars():
    return ("+", "-", "|", "+", "+", "+") if TH.ascii else ("╭", "─", "│", "╮", "╰", "╯")


def frame(title, rendered, width, t=0.0, seed=1):
    """Bordered panel as list[Text], exactly `width` cells wide. Border: purple (ok), amber (stale), red (error)."""
    tl, hz, vt, tr, bl, br = box_chars()
    role = {"stale": "warn", "error": "down"}.get(rendered.state, "border")
    bst = TH.style(role)
    inner = width - 4
    head_t = cat((tl + hz + " ", bst), (title, "bright", True),
                 (f" {'‹STALE›' if not TH.ascii else '<STALE>'}" if rendered.state == "stale" else "", "warn", True), " ")
    orn_n = max(0, width - len(head_t.plain) - 2)
    top = cat(head_t, ornament(min(orn_n, 8), t, seed), (hz * (orn_n - min(orn_n, 8)) + hz + tr, bst)) if orn_n >= 0 else cat((tl + hz * (width - 2) + tr, bst))
    top.truncate(width, overflow="crop")
    out = [top]
    for ln in rendered.all_lines():
        ln = ln.copy()
        ln.truncate(inner, overflow="crop")
        pad = inner - len(ln.plain)
        out.append(cat((vt + " ", bst), ln, " " * pad, (" " + vt, bst)))
    orn = ornament(5, t, seed + 3)
    out.append(cat((bl + hz * (width - 9 - 1), bst), " ", orn, " ", (hz + br, bst)))
    return out


def side_by_side(left, right, wl, wr):
    n = max(len(left), len(right))
    out = []
    for i in range(n):
        a = left[i] if i < len(left) else Text(" " * wl)
        b = right[i] if i < len(right) else Text(" " * wr)
        out.append(cat(a, " ", b))
    return out


def tab_bar(active, width):
    parts = []
    for i, t in enumerate(TABS, 1):
        lab = f" {i} {TAB_LABEL[t]} "
        parts.append(tx(lab, "bg", bold=True, bg="bright") if (t == active and TH.color) else (tx(f"[{i} {TAB_LABEL[t]}]", None, bold=True) if t == active else tx(lab, "muted")))
    return cat(*[p for pp in parts for p in (pp, " ")])


def banner_line(width, t=99.0, anim=False, tag=""):
    """Header: shimmering glyph ornament, decoded title, ornament fill, static tag (mode)."""
    cells = banner_cells(t) if anim else [(c, None, "final") for c in TITLE]
    title = cells_text(cells, t if anim else 0.0)
    tagt = tx(f" {tag} ", "bright", bold=True) if tag else Text("")
    left_n = 6
    mid = width - left_n - len(TITLE) - len(tagt.plain) - 4
    return cat(ornament(left_n, t if anim else 0.0, 2), " ", title, " ", ornament(max(0, mid), t if anim else 0.0, 4), " ", tagt)


def layout_tab(tab, store, width, ctx, t=0.0):
    """Whole tab as list[Text] (used by --once and tests): tag strip, then panels in 1 or 2 columns."""
    lines = list(tag_strip(store.get(READ_KEY_FOR_TAB(tab, ctx)), tab, width))
    wide = width >= 120
    colw = (width - 1) // 2
    pend = None
    def emit_single(p, w):
        r = render_panel(p, store, w - 4, ctx, t)
        return frame(panel_title(p, ctx), r, w, t, seed=_h(p.pid) % 97)
    for p in [q for q in PANELS if q.tab == tab]:
        if not wide:
            lines += emit_single(p, width)
        elif p.span:
            if pend is not None:
                lines += emit_single(pend, width)
                pend = None
            lines += emit_single(p, width)
        elif pend is None:
            pend = p
        else:
            lines += side_by_side(emit_single(pend, colw), emit_single(p, width - 1 - colw), colw, width - 1 - colw)
            pend = None
    if pend is not None:
        lines += emit_single(pend, width)
    return lines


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


def render_once(tab="home", width=120, demo=False, sym="QQQ", now=None):
    ctx = Ctx(now=now or (DEMO_NOW if demo else None), demo=demo, sym=sym, tab=tab)
    store = collect(tab_feeds(tab, ctx), demo, (lambda: ctx.now))
    mode = "DEMO" if demo else "LIVE"
    out = [banner_line(width, anim=False, tag=mode), rain_text(width, 4.2), tab_bar(tab, width)]
    out += layout_tab(tab, store, width, ctx)
    return out


def print_once(tab, width, demo, sym="QQQ", theme="purple"):
    set_theme(theme)
    lines = render_once(tab, width, demo, sym)
    ansi = TH.color and color_enabled()
    con = Console(width=width, force_terminal=ansi, color_system="truecolor" if ansi and os.environ.get("COLORTERM", "") in ("truecolor", "24bit") else ("auto" if ansi else None),
                  no_color=not ansi, highlight=False, legacy_windows=False, emoji=False)
    for ln in lines:
        con.print(ln, soft_wrap=False, overflow="crop", no_wrap=True, crop=True)


# =============================================================== 6. Textual app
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
    from textual.containers import Grid, Horizontal, VerticalScroll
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
            return banner_line(self.size.width, a.t, a.enabled, self.app.mode_tag)

    class Rain(Widget):
        DEFAULT_CSS = "Rain { height: 1; }"

        def render(self):
            a = self.app.anim
            return rain_text(self.size.width, a.t if a.enabled else 4.2)

    class TagStrip(Widget):
        DEFAULT_CSS = "TagStrip { height: auto; padding: 0 1; }"

        def __init__(self, tab, **kw):
            super().__init__(**kw)
            self.tab = tab

        def _lines(self, width):
            return tag_strip(self.app.store.get(READ_KEY_FOR_TAB(self.tab, self.app.ctx)), self.tab, max(20, width))

        def get_content_height(self, container, viewport, width):
            return max(1, len(self._lines(width)))

        def render(self):
            return Text("\n").join(self._lines(self.size.width or 40))

    class DataPanel(Widget):
        DEFAULT_CSS = "DataPanel { height: auto; }"

        def __init__(self, panel, **kw):
            super().__init__(**kw)
            self.panel, self._sync_t0, self._cache = panel, None, None

        def keys(self):
            c = self.app.ctx
            return self.panel.needs(c) + self.panel.opt(c)

        def _r(self, width):
            """Cached render (layout asks for the height and the content several times per frame)."""
            a = self.app
            c = a.ctx
            pays = [a.store.get(k) for k in self.keys()]
            loading = not pays or pays[0] is None or (pays[0].data is None and pays[0].error is None)
            key = (width, tuple((p.version if p else -1) for p in pays), c.sym, c.insider, c.filer, int(c.now.timestamp() // 15),
                   int(a.anim.t * 8) if (loading and a.anim.enabled) else 0)
            if self._cache and self._cache[0] == key:
                return self._cache[1]
            r = render_panel(self.panel, a.store, max(10, width), c, a.anim.t if a.anim.enabled else 0.0)
            self._cache = (key, r)
            return r

        def get_content_height(self, container, viewport, width):
            return len(self._r(width).all_lines())

        def render(self):
            r = self._r(self.size.width or 40)
            self._state = r.state
            return Text("\n").join(r.all_lines())

        def on_mount(self):
            self.refresh_state()

        def refresh_state(self):
            """Called on data/selection change (NOT on animation ticks)."""
            r = self._r(self.size.width or 40)
            for c in ("stale", "error", "loading"):
                self.set_class(r.state == c, f"-{c}")
            self._sync_t0 = self.app.anim.t if (r.state in ("ok", "stale") and self.app.anim.enabled) else None
            self.refresh(layout=True)
            self.tick(self.app.anim.t)

        def tick(self, t):
            """Decorative only: border title ornament, sync-chip decode, loading placeholder frame."""
            a = self.app
            st = getattr(self, "_state", "loading")
            title = cat((" " + panel_title(self.panel, a.ctx) + " ", "bright", True), (("‹STALE› " if st == "stale" else ""), "warn", True),
                        ornament(6, t if a.anim.enabled else 0.0, _h(self.panel.pid) % 97))
            self.border_title = title
            if self._sync_t0 is not None and t - self._sync_t0 < decode_end("SYNC OK"):
                sub = cat(cells_text(decode_cells("SYNC OK", t - self._sync_t0, seed=5), t), " ")
            else:
                sub = cat(ornament(5, t if a.anim.enabled else 0.0, _h(self.panel.pid, 1) % 97), " ")
            self.border_subtitle = sub
            if st == "loading":
                self.refresh()

    class HelpScreen(ModalScreen):
        BINDINGS = [Binding("escape,question_mark,q,enter", "app.pop_screen", "close")]
        DEFAULT_CSS = "HelpScreen { align: center middle; } HelpScreen > Static { width: 62; padding: 1 2; border: round #8b5cf6; background: #1c1c24; }"

        def compose(self):
            yield Static("\n".join([
                "KEYS", "", "1-9   home markets macro flows forecast s1 cal verify screen", "r     refresh tab      a  animation on/off",
                "/     symbol box       tab/Enter/Esc  inputs", "?     help             q  quit", "",
                "bars  █▉▊▋▌▍▎▏ eighths   │ zero line   ◆ last/price", "only ornaments animate; data is never animated"]))

    class StatusBar(Widget):
        DEFAULT_CSS = "StatusBar { height: 1; }"

        def render(self):
            a = self.app
            now = a.ctx.now.astimezone(ET_TZ)
            nerr = sum(1 for p in a.store.values() if p.error)
            anim = "anim on" if (a.anim.enabled and not a.paused) else ("anim paused" if a.anim.enabled else f"anim off{(' (' + a.anim.reason + ')') if a.anim.reason else ''}")
            return cat((" q", "bright", True), " quit ", ("r", "bright", True), " refresh ", ("a", "bright", True), " anim ", ("?", "bright", True), " help ",
                       ("│ ", "border"), (f"{now:%Y-%m-%d %H:%M:%S} ET", "text"), (" │ ", "border"), (anim, "muted"), (" │ ", "border"),
                       (f"refresh {a.refresh_s}s", "muted"), (f" │ feeds {len(a.store)} err {nerr}", "down" if nerr else "muted"))

    class MTUI(App):
        TITLE = "mt ui"
        ENABLE_COMMAND_PALETTE = False
        BINDINGS = [Binding(str(i + 1), f"tab('{t}')", TAB_LABEL[t], show=False) for i, t in enumerate(TABS)] + [
            Binding("q", "quit", "quit"), Binding("r", "refresh", "refresh"), Binding("a", "toggle_anim", "anim"),
            Binding("question_mark", "help", "help"), Binding("slash", "focus_sym", "symbol", show=False)]

        def __init__(self, tab="home", demo=False, refresh_s=60, no_anim=False, theme="purple", sym="QQQ"):
            super().__init__()
            self.demo, self.refresh_s, self.start_tab = demo, int(refresh_s), tab
            self.mode_tag = "DEMO" if demo else "LIVE"
            self.store = Store()
            self.ctx = Ctx(now=DEMO_NOW if demo else None, demo=demo, sym=sym, tab=tab)
            self.anim = Anim(anim_allowed(no_anim))
            self.paused = False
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
            yield Rain()
            with TabbedContent(initial=f"tab-{self.start_tab}"):
                for i, t in enumerate(TABS, 1):
                    with TabPane(f"{i} {TAB_LABEL[t]}", id=f"tab-{t}"):
                        yield TagStrip(t, id=f"strip-{t}")
                        if t == "forecast":
                            yield self._titled(Input(value=self.ctx.sym, placeholder="symbol", id="in-sym", max_length=12), "SYMBOL  (/ focus, Enter apply)")
                        if t == "flows":
                            with Horizontal(classes="inputs"):
                                yield self._titled(Input(value=self.ctx.insider, placeholder="insider ticker", id="in-insider", max_length=12), "INSIDER TICKER")
                                yield self._titled(Input(value=self.ctx.filer, placeholder="13F filer (name or CIK)", id="in-filer", max_length=40), "13F FILER")
                        with VerticalScroll():
                            with Grid(classes="grid"):
                                for p in PANELS:
                                    if p.tab == t:
                                        yield DataPanel(p, id=f"p-{p.pid}", classes="span" if p.span else "")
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
            self._deco = [self.query_one(Banner), self.query_one(Rain)]
            self._status = self.query_one(StatusBar)
            self.set_interval(1.0 / 10, self.anim_tick)
            self.set_interval(1.0, self._status.refresh)
            self.set_interval(self.refresh_s, self.refresh_active)
            self.load_tab(self.start_tab)
            self.load_tab("home") if self.start_tab != "home" else None

        def on_resize(self, event):
            self.screen.set_class(event.size.width >= 120, "wide")
            self.paused = event.size.width < 80 or event.size.height < 24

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

        def update_for(self, key):
            for w in self.query(DataPanel):
                if key in w.keys():
                    w.refresh_state()
            for s in self.query(TagStrip):
                if key == READ_KEY_FOR_TAB(s.tab, self.ctx):
                    s.refresh(layout=True)

        # ---- actions
        def action_tab(self, name):
            self.query_one(TabbedContent).active = f"tab-{name}"

        @on(TabbedContent.TabActivated)
        def tab_changed(self, event):
            self.ctx.tab = self.active_tab
            self.load_tab(self.active_tab)

        def action_refresh(self):
            self.load_tab(self.active_tab, force=True)

        def action_toggle_anim(self):
            if self.anim.enabled:
                self.anim.enabled, self.anim.reason = False, "user"
            elif anim_allowed(False):
                self.anim.enabled, self.anim.reason, self.anim.slow = True, "", 0
                self.anim.t0 = time.perf_counter() - self.anim.t
            self._status.refresh()

        def action_help(self):
            self.push_screen(HelpScreen())

        def action_focus_sym(self):
            self.action_tab("forecast")
            self.query_one("#in-sym", Input).focus()

        @on(Input.Submitted)
        def input_submitted(self, event):
            v = event.value.strip()
            if event.input.id == "in-sym" and re.fullmatch(r"[A-Za-z0-9^.=\-]{1,12}", v):
                self.ctx.sym = v.upper()
                event.input.value = self.ctx.sym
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
            for w in self._deco:
                w.refresh()
            for w in self.all_panels(self.active_tab):
                w.tick(a.t)
            dur = time.perf_counter() - t0
            a.slow = a.slow + 1 if dur > BUDGET_S else 0
            if a.slow >= 2:
                a.enabled, a.reason = False, "slow terminal"
                self.notify("animation disabled: frame time over budget", severity="warning")
            return True

    _APP["cls"] = MTUI
    _APP["classes"] = dict(Banner=Banner, Rain=Rain, DataPanel=DataPanel, TagStrip=TagStrip, StatusBar=StatusBar, Anim=Anim)
    return MTUI


CSS = """
Screen { background: $bg; color: $text; }
Screen.wide .grid { grid-size: 2; }
.grid { layout: grid; grid-size: 1; grid-gutter: 0 1; grid-rows: auto; height: auto; padding: 0 0; }
DataPanel { border: round $border; background: $surface; padding: 0 1; margin: 0 0 0 0; border-title-align: left; border-subtitle-align: right; }
DataPanel.-stale { border: round $warn; }
DataPanel.-error { border: round $down; }
DataPanel.-loading { border: round $accent; }
Screen.wide DataPanel.span { column-span: 2; }
TabbedContent { height: 1fr; background: $bg; }
TabPane { padding: 0; background: $bg; }
Tabs { background: $surface; }
Tab { color: $muted; background: $surface; }
Tab.-active { color: $bright; text-style: bold; background: $raised; }
Underline > .underline--bar { color: $accent; background: $border; }
Input { background: $raised; border: round $border; color: $text; height: 3; }
Input:focus { border: round $accent; }
.inputs { height: auto; }
.inputs Input { width: 1fr; }
StatusBar { background: $surface; color: $muted; dock: bottom; }
VerticalScroll { background: $bg; scrollbar-color: $accent; scrollbar-background: $surface; scrollbar-size-vertical: 1; }
Toast { background: $raised; }
"""


# =============================================================== CLI
def run_ui(args):
    if Text is None:
        raise MTError("mt ui needs rich: pip install 'mosaic-terminal[ui]'")
    tab = (args.tab or "home").lower()
    alias = {"cal": "calendar", "news": "calendar", "arms": "s1", "fc": "forecast", "ver": "verify"}
    tab = alias.get(tab, tab)
    if tab not in TABS:
        raise MTError(f"unknown tab {args.tab!r}; choose from {', '.join(TABS)}")
    set_theme(args.theme)
    if args.once:
        width = args.width or int(os.environ.get("COLUMNS", 0) or 0) or (os.get_terminal_size().columns if sys.stdout.isatty() else 120)
        print_once(tab, width, args.demo, args.symbol, args.theme)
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
    p.add_argument("--tab", default="home", help="start tab: " + " ".join(TABS))
    p.add_argument("--refresh", type=int, default=60, help="global refresh seconds (default 60)")
    p.add_argument("--theme", choices=["purple", "mono"], default="purple")
    p.add_argument("--demo", action="store_true", help="use saved fixture data (no network)")
    p.add_argument("--width", type=int, default=0, help="--once width (default terminal width or 120)")
    p.add_argument("--symbol", default="QQQ", help="forecast tab symbol")
    p.add_argument("--json", action="store_true", help=argparse_suppress())
    p.set_defaults(func=run_ui)


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS
