"""chartkit tests: offline, synthetic bars. Tick niceness, axis/point alignment, width fit, panes, crosshair, glyph tiers."""
import datetime as dt
import json
import math
import os
import re
from types import SimpleNamespace

import pytest

from mt import chartkit as ck
from mt import market
from mt.core import MTError

T0 = dt.datetime(2026, 1, 5, 9, 30)


def mk(closes, vols=None, step=dt.timedelta(days=1), spread=0.5, t0=T0):
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        if c is None:
            out.append({"t": t0 + i * step, "o": None, "h": None, "l": None, "c": None, "v": None})
            continue
        o = prev
        out.append({"t": t0 + i * step, "o": o, "h": max(o, c) + spread, "l": min(o, c) - spread, "c": c,
                    "v": (vols[i] if vols else 1000 * (1 + i % 7))})
        prev = c
    return out


def wave(n=80, base=100.0):
    return mk([base + 10 * math.sin(i / 6.0) + i * 0.1 for i in range(n)])


def label_row(chart, text):
    g = chart.geom
    rows = [r for r in range(g["ph"]) if strip(chart.lines[r])[:g["gutter"] - 2].strip() == text]
    assert len(rows) == 1, (text, rows)
    return rows[0]


def strip(s):
    return ck.strip_ansi(s)


# ------------------------------------------------------------------ ticks
@pytest.mark.parametrize("lo,hi,target", [(97.3, 112.9, 5), (0.0123, 0.0187, 4), (3_500, 48_000, 6), (-5.5, 7.25, 3),
                                          (449.1, 451.7, 2), (1e-5, 3e-5, 3), (1e9, 1.7e9, 5), (99.99, 100.01, 4)])
def test_nice_ticks_are_1_2_5_steps_inside_range_with_consistent_decimals(lo, hi, target):
    ticks, step, dec = ck.nice_ticks(lo, hi, target)
    assert len(ticks) >= 2
    mant = step / 10 ** math.floor(math.log10(step))
    assert any(abs(mant - m) < 1e-6 for m in (1, 2, 5)), step
    assert all(lo - 1e-12 <= t <= hi + 1e-12 for t in ticks)
    gaps = {round(b - a, 9) for a, b in zip(ticks, ticks[1:])}
    assert gaps == {round(step, 9)}
    labels = [f"{t:,.{dec}f}" for t in ticks]
    assert len({len(l.split(".")[1]) if "." in l else 0 for l in labels}) == 1
    assert all(abs(float(l.replace(",", "")) - t) < 1e-9 * max(1, abs(t)) + 10 ** -dec for l, t in zip(labels, ticks))


def test_nice_ticks_degenerate():
    assert ck.nice_ticks(5, 5)[0] == [5]
    assert ck.nice_ticks(100.0, 100.4, 5)[2] >= 1


# ------------------------------------------------------------------ alignment
@pytest.mark.parametrize("tier", ["ascii", "blocks", "full"])
@pytest.mark.parametrize("h", [10, 16, 31])
def test_tick_row_matches_plotted_row_of_that_price(tier, h):
    closes = [100.0 + i for i in range(101)]            # a bar sits exactly on every integer price
    b = mk(closes, spread=0.0)
    c = ck.render(b, width=70, height=h, style="line", tier=tier, volume=(h > 12))
    g = c.geom
    assert g["ticks"]
    for row, val, label in g["ticks"]:
        assert label_row(c, label) == row
        i = int(round(val - 100.0))
        assert 0 <= i <= 100
        assert g["row_of"](closes[i]) == row            # same price -> same row (the identity the chart relies on)
        col = g["gutter"] + g["col_of"](i) if tier != "full" else g["gutter"] + (round(i * (g["pw"] * 2 - 1) / 100)) // 2
        ch = strip(c.lines[row])[col]
        assert ch not in " ", (tier, val, row, ch)       # the point of the series is drawn in the tick's row
        if tier == "ascii":
            assert ch == "*"
    # and a bar's row never differs by more than one row from where a linear scale puts it
    for i in (0, 25, 50, 75, 100):
        frac = (closes[i] - g["lo"]) / (g["hi"] - g["lo"])
        assert abs((g["ph"] - 1 - g["row_of"](closes[i])) - frac * (g["ph"] - 1)) <= 1


def test_y_range_is_min_max_with_3pct_padding_and_none_close_skipped():
    closes = [100.0, None, 110.0, 120.0, None, 130.0, 140.0]
    c = ck.render(mk(closes), width=60, height=12, style="line", tier="ascii")
    g = c.geom
    assert g["n"] == 5
    ys = [100.0, 110.0, 120.0, 130.0, 140.0]
    pad = 0.03 * (max(ys) - min(ys))
    # spread=0.5 only affects candles; line range is closes only
    assert g["lo"] == pytest.approx(min(ys) - pad) and g["hi"] == pytest.approx(max(ys) + pad)


def test_last_price_tag_on_row_of_last_close():
    b = wave(60)
    c = ck.render(b, width=60, height=14, style="line", tier="full")
    g = c.geom
    row = g["tag_row"]
    assert row == g["row_of"](b[-1]["c"])
    assert strip(c.lines[row]).endswith(f"{b[-1]['c']:,.2f}") and "◂" in c.lines[row]


# ------------------------------------------------------------------ width / size fit
@pytest.mark.parametrize("tier", ["full", "blocks", "ascii"])
@pytest.mark.parametrize("style", ["line", "area", "candle"])
@pytest.mark.parametrize("w,h", [(40, 10), (41, 11), (60, 14), (100, 24), (200, 40)])
def test_no_line_longer_than_width_and_exact_height(tier, style, w, h):
    b = wave(130)
    for color in (False, True):
        c = ck.render(b, width=w, height=h, style=style, volume=True, sma=(20, 50, 200), tier=tier, color=color, cursor=40)
        assert len(c.lines) == h
        assert max(len(strip(l)) for l in c.lines) <= w
        assert c.geom["pw"] >= 8
        if not color:
            assert "\033" not in "".join(c.lines) and "\033" not in c.legend
        else:
            assert "\033[" in "".join(c.lines)


def test_few_bars_and_huge_bar_counts_work():
    for n in (2, 3, 5, 5000):
        c = ck.render(wave(n), width=50, height=12, style="candle", volume=True, tier="full")
        assert len(c.lines) == 12 and max(len(strip(l)) for l in c.lines) <= 50
    with pytest.raises(MTError):
        ck.render(mk([100.0]), width=50, height=12)
    with pytest.raises(MTError):
        ck.render(mk([100.0, None, None]), width=50, height=12)


def test_flat_series_does_not_divide_by_zero():
    c = ck.render(mk([50.0] * 30, spread=0.0), width=50, height=12, tier="full", style="candle", volume=True)
    assert c.geom["hi"] > c.geom["lo"]


def test_auto_size_uses_terminal(monkeypatch):
    monkeypatch.setattr(ck.shutil, "get_terminal_size", lambda fb=None: os.terminal_size((90, 30)))
    c = ck.render(wave(80), tier="ascii")
    assert c.geom["width"] == 90 and c.geom["height"] == 22
    monkeypatch.setattr(ck.shutil, "get_terminal_size", lambda fb=None: os.terminal_size((20, 5)))
    c = ck.render(wave(80), tier="ascii")
    assert (c.geom["width"], c.geom["height"]) == (40, 10)


# ------------------------------------------------------------------ candles and volume
def test_candle_up_down_colors_and_glyphs():
    closes = [100, 104, 99, 108, 101, 110, 95, 105]
    b = mk([float(x) for x in closes])
    c = ck.render(b, width=44, height=14, style="candle", tier="full", color=True)
    body = "".join(c.lines[:c.geom["ph"]])
    up, down = "\033[38;2;74;222;128m", "\033[38;2;248;113;113m"
    assert up in body and down in body
    plain = strip(body)
    assert any(ch in plain for ch in "█▀▄") and any(ch in plain for ch in "│╵╷╿╽")
    # a rising bar's body is green, a falling bar's body red
    g = c.geom
    col = g["gutter"]
    for i, expect in ((1, up), (2, down)):
        cx = g["col_of"](i)
        seg = [l for l in c.lines[:g["ph"]]]
        colored = [l for l in seg if _cell(l, col + cx) and any(ch in _cell(l, col + cx)[1] for ch in "█▀▄")]
        assert colored and all(_cell(l, col + cx)[0] == expect for l in colored)


def _cell(line, pos):
    """-> (ansi prefix or '', char) of the visible char at column `pos` of an ANSI line."""
    vis, i, cur = 0, 0, ""
    while i < len(line):
        if line[i] == "\033":
            j = line.index("m", i)
            cur = line[i:j + 1] if line[i:j + 1] != "\033[0m" else ""
            i = j + 1
            continue
        if vis == pos:
            return cur, line[i]
        vis += 1
        i += 1
    return None


def test_candle_body_spans_open_to_close_within_half_row():
    b = mk([100.0, 110.0], spread=0.0)
    b[1]["o"], b[1]["h"], b[1]["l"] = 100.0, 110.0, 100.0
    c = ck.render(b, width=40, height=12, style="candle", tier="blocks")
    g = c.geom
    col = g["gutter"] + g["col_of"](1)
    rows = [r for r in range(g["ph"]) if strip(c.lines[r])[col] in "█▀▄"]
    assert rows and rows == list(range(rows[0], rows[-1] + 1))
    assert abs(rows[0] - g["row_of"](110.0)) <= 1 and abs(rows[-1] - g["row_of"](100.0)) <= 1


def test_volume_pane_has_own_scale_and_eighth_blocks():
    vols = [1_000_000, 2_000_000, 500_000, 4_000_000, 250_000] * 6        # 30 bars < columns: one bar per column
    b = mk([100.0 + (i % 5) for i in range(30)], vols=vols)
    c = ck.render(b, width=60, height=18, style="line", volume=True, tier="full")
    g = c.geom
    assert g["vh"] >= 2 and g["ph"] + g["vh"] + 2 == 18
    vp = [strip(l) for l in c.lines[g["ph"]:g["ph"] + g["vh"]]]
    assert "4.0M" in vp[0][:g["gutter"]]                               # own scale: label is the max volume
    assert any(ch in "▁▂▃▄▅▆▇█" for l in vp for ch in l)
    # tallest column reaches the top row, the smallest does not
    cols = {}
    for i, v in enumerate(vols):
        cols[g["col_of"](i)] = max(cols.get(g["col_of"](i), 0), v)
    tall = max(cols, key=cols.get)
    short = min(cols, key=cols.get)
    top = vp[0][g["gutter"] + tall]
    assert top == "█" and vp[0][g["gutter"] + short] == " "
    bottom = vp[-1]
    assert bottom[g["gutter"] + short] != " "
    no = ck.render(b, width=60, height=18, style="line", volume=False, tier="full")
    assert no.geom["vh"] == 0 and no.geom["ph"] == 16


def test_volume_colors_follow_candle_direction():
    b = mk([100.0, 101.0, 100.0, 99.0, 102.0], vols=[10, 20, 30, 40, 50])
    c = ck.render(b, width=40, height=12, style="candle", volume=True, tier="full", color=True)
    joined = "".join(c.lines[c.geom["ph"]:c.geom["ph"] + c.geom["vh"]])
    assert "\033[38;2;74;222;128m" in joined and "\033[38;2;248;113;113m" in joined


# ------------------------------------------------------------------ crosshair
def test_crosshair_readout_and_line():
    b = mk([100.0 + i for i in range(30)], vols=[1_500_000] * 30, spread=1.0)
    c = ck.render(b, width=60, height=14, style="line", tier="full", cursor=10, interval="1d")
    r = c.readout
    assert r.startswith("2026-01-15") and "bar 11/30" in r
    assert "O 109.00" in r and "H 111.00" in r and "L 108.00" in r and "C 110.00" in r
    assert "vol 1.5M" in r and "+10.00% vs first bar" in r
    g = c.geom
    col = g["gutter"] + g["cursor_col"]
    seen = [strip(l)[col] for l in c.lines[:g["ph"]] if len(strip(l)) > col]
    assert "│" in seen or "●" in seen
    assert strip(c.lines[g["ph"] + g["vh"]])[col] == "▲"
    assert ck.render(b, width=60, height=14, tier="full").readout is None
    with pytest.raises(MTError):
        ck.render(b, width=60, height=14, cursor=99)


def test_resolve_cursor_by_index_and_date():
    b = mk([float(i + 1) for i in range(20)])
    assert ck.resolve_cursor(b, "5") == 5 and ck.resolve_cursor(b, "-1") == 19
    assert ck.resolve_cursor(b, "2026-01-10") == 5
    assert ck.resolve_cursor(b, "2026-01-10 09:30") == 5
    with pytest.raises(MTError):
        ck.resolve_cursor(b, "20")
    with pytest.raises(MTError):
        ck.resolve_cursor(b, "2025-12-01")
    with pytest.raises(MTError):
        ck.resolve_cursor(b, "2027-01-01")
    with pytest.raises(MTError):
        ck.resolve_cursor(b, "yesterday")
    bi = mk([float(i + 1) for i in range(40)], step=dt.timedelta(minutes=5), t0=dt.datetime(2026, 1, 5, 9, 30))
    assert ck.resolve_cursor(bi, "2026-01-05 09:45", "5m") == 3
    assert ck.readout(bi, 3, interval="5m").startswith("2026-01-05 09:45")


# ------------------------------------------------------------------ overlays
def test_sma_overlay_values_and_history_warmup():
    closes = [100.0 + i for i in range(260)]
    b = mk(closes)
    shown = b[-60:]
    c_no = ck.render(shown, width=60, height=14, sma=(20, 50, 200), tier="full")
    c_hist = ck.render(shown, width=60, height=14, sma=(20, 50, 200), sma_history=b, tier="full")
    assert "SMA200 n/a" in c_no.legend and "SMA200 n/a" not in c_hist.legend
    assert f"SMA20 {sum(closes[-20:]) / 20:,.2f}" in c_hist.legend
    assert f"SMA200 {sum(closes[-200:]) / 200:,.2f}" in c_hist.legend
    r = ck.readout(shown, 59, sma=(20, 50), sma_history=b)
    assert f"SMA50 {sum(closes[-50:]) / 50:,.2f}" in r
    assert ck.parse_sma("20, 50,200") == (20, 50, 200) and ck.parse_sma(None) == ()
    with pytest.raises(MTError):
        ck.parse_sma("20,x")
    # the overlay widens the y range so it stays visible
    assert c_hist.geom["lo"] < c_no.geom["lo"]


def test_vs_series_rebased_to_100():
    a = mk([200.0 + i for i in range(40)])
    v = mk([50.0 + 0.5 * i for i in range(40)])
    c = ck.render(a, width=60, height=14, vs=v, vs_label="SPY", tier="full", style="candle", cursor=39)
    assert c.geom["style"] == "line"                       # candles fall back to line when comparing
    assert "SPY" in c.legend and "rebased 100" in c.legend
    assert "SPY (rebased 100) 139.00" in c.readout
    assert abs((c.geom["lo"] + c.geom["hi"]) / 2 - (100 + 139) / 2) < 15   # range is in index units, not dollars
    assert c.geom["tag"].endswith("119.50")                  # 200 -> 239 on base 200 = 119.50
    with pytest.raises(MTError):
        ck.render(a, width=60, height=14, vs=[], vs_label="X")


# ------------------------------------------------------------------ x axis
def test_x_axis_label_formats_by_range():
    daily = wave(120)
    assert ck.x_label_format("1d", "5m", daily) == "%H:%M"
    assert ck.x_label_format("5d", "15m", daily) == "%b %d" and ck.x_label_format("1mo", "1d", daily) == "%b %d"
    assert ck.x_label_format("1y", "1d", daily) == "%b '%y" and ck.x_label_format("5y", "1wk", daily) == "%b '%y"
    intra = mk([100.0 + i for i in range(78)], step=dt.timedelta(minutes=5))
    c = ck.render(intra, width=70, height=12, rng="1d", interval="5m", tier="ascii")
    assert all(re.fullmatch(r"\d\d:\d\d", t) for t in c.geom["x_labels"]) and len(c.geom["x_labels"]) >= 2
    c = ck.render(mk([100.0 + i for i in range(300)]), width=70, height=12, rng="1y", tier="ascii")
    assert all(re.fullmatch(r"[A-Z][a-z]{2} '\d\d", t) for t in c.geom["x_labels"])
    last = strip(c.lines[-1])
    assert all(t in last for t in c.geom["x_labels"])
    assert c.geom["x_labels"][0] == "Jan '26"                 # first label sits on the first bar


# ------------------------------------------------------------------ tiers
def test_ascii_tier_is_pure_ascii():
    b = wave(120)
    for style in ("line", "area", "candle"):
        c = ck.render(b, width=72, height=18, style=style, volume=True, sma=(20, 50), tier="ascii", cursor=70)
        text = "\n".join(c.lines + [c.legend, c.readout])
        assert text.isascii(), [ch for ch in text if ord(ch) > 127]
    c = ck.render(b, width=72, height=18, style="candle", vs=None, tier="ascii", color=True)
    assert "\n".join(strip(l) for l in c.lines).isascii()


def test_three_tiers_use_their_own_glyph_sets():
    b = wave(120)
    full = "\n".join(ck.render(b, width=72, height=16, tier="full").lines)
    blocks = "\n".join(ck.render(b, width=72, height=16, tier="blocks").lines)
    ascii_ = "\n".join(ck.render(b, width=72, height=16, tier="ascii").lines)
    assert any(0x2800 <= ord(ch) <= 0x28FF for ch in full)
    assert not any(0x2800 <= ord(ch) <= 0x28FF for ch in blocks) and any(ch in blocks for ch in "▀▄█")
    assert ascii_.isascii() and "*" in ascii_
    # blocks tier must stay inside the CP437-safe glyph set
    allowed = set(" ·│─┤┬└◄•▲▀▄█░▁▂▃▄▅▆▇≈═~0123456789.,-+:$ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'")
    for style in ("line", "area", "candle"):
        t = "\n".join(ck.render(b, width=72, height=16, tier="blocks", style=style, volume=True, sma=(20,), cursor=5).lines)
        assert set(t) - {"\n"} <= allowed, set(t) - allowed - {"\n"}


def test_braille_line_resolution_beats_cell_resolution():
    # a ramp should use sub-cell dots: more than one distinct braille pattern in a single row band
    b = mk([100.0 + 0.1 * i for i in range(200)], spread=0.0)
    c = ck.render(b, width=60, height=12, style="line", tier="full")
    pats = {ch for l in c.lines[:c.geom["ph"]] for ch in strip(l) if 0x2800 < ord(ch) <= 0x28FF}
    assert len(pats) >= 3


# ------------------------------------------------------------------ cmd_chart wiring
def _args(**kw):
    d = dict(symbol="TST", range="6mo", interval=None, width=60, height=14, volume=False, style="area", sma=None, vs=None,
             at=None, json=False)
    d.update(kw)
    return SimpleNamespace(**d)


@pytest.fixture
def fake_bars(monkeypatch):
    def _bars(sym, rng="1y", interval="1d", ttl=60):
        n = {"5d": 60, "2y": 500}.get(rng, 80)
        base = 50.0 if sym.upper() == "SPY" else 100.0
        b = mk([base + 5 * math.sin(i / 5.0) + i * 0.05 for i in range(n)], t0=T0 - dt.timedelta(days=n - 80))
        return {"symbol": sym.upper()}, b
    monkeypatch.setattr(market, "bars", _bars)
    monkeypatch.setenv("MT_GLYPHS", "ascii")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("MT_COLOR", raising=False)


def test_cmd_chart_text_has_source_asof_and_no_ansi(fake_bars, capsys):
    market.cmd_chart(_args(volume=True, sma="20,50", at="-1", vs="SPY", style="candle"))
    out = capsys.readouterr().out
    assert "\033" not in out and out.isascii()
    assert "Source: Yahoo Finance | as of " in out and "rebased to 100" in out
    assert "vs first bar" in out and "SMA20" in out


def test_cmd_chart_json_unchanged(fake_bars, capsys):
    market.cmd_chart(_args(json=True, sma="20", vs="SPY", at="3", style="candle", volume=True))
    d = json.loads(capsys.readouterr().out)
    assert set(d) == {"symbol", "range", "interval", "start", "end", "first", "last", "change_pct", "high", "low", "closes",
                      "source", "as_of", "retrieved_utc", "price_basis"}
    assert d["interval"] == "1d" and len(d["closes"]) == 80


def test_cmd_chart_default_interval_for_1d_is_intraday(fake_bars, capsys):
    market.cmd_chart(_args(range="1d", json=True))
    assert json.loads(capsys.readouterr().out)["interval"] == "5m"


def test_cmd_chart_bad_at_raises(fake_bars):
    with pytest.raises(MTError):
        market.cmd_chart(_args(at="2030-01-01"))


# ------------------------------------------------------------------ horizontal reference lines (S1 exit / re-entry)
@pytest.mark.parametrize("tier", ["ascii", "blocks", "full"])
def test_hlines_sit_on_the_row_of_their_price_with_the_exact_label(tier):
    b = wave(120)
    px = [x["c"] for x in b]
    lo_, hi_ = min(px), max(px)
    lines = [(lo_ + (hi_ - lo_) * 0.25, "exit 97.25", (248, 113, 113)), (lo_ + (hi_ - lo_) * 0.75, "re-entry 104.50", (251, 191, 36))]
    plain_c = ck.render(b, width=100, height=18, tier=tier)
    c = ck.render(b, width=100, height=18, tier=tier, hlines=lines)
    g = c.geom
    assert [h[1] for h in g["hlines"]] == [l[0] for l in lines]
    for (row, price, label), (p0, txt, _) in zip(g["hlines"], lines):
        assert label == txt and row == g["row_of"](price)              # same formula as every tick and the last-price tag
        ln = strip(c.lines[row])
        assert ln.rstrip().endswith(txt), (tier, ln[-30:])
        body = ln[g["gutter"]:g["gutter"] + g["pw"]]
        assert sum(ch not in " ·." for ch in body) >= g["pw"] // 3         # the dashed line crosses the plot
    assert g["pw"] == plain_c.geom["pw"] - (max(len(l[1]) for l in lines) + 1 - len(plain_c.geom["tag"]))   # labels widen the right margin only
    assert all(len(strip(ln)) <= 100 for ln in c.lines) and len(c.lines) == 18


def test_hlines_colors_and_ascii_only():
    b = wave(120)
    c = ck.render(b, width=100, height=16, tier="full", color=True, hlines=[(105.0, "exit 105.00", (248, 113, 113))])
    assert "\033[38;2;248;113;113m" in "\n".join(c.lines)
    a = ck.render(b, width=100, height=16, tier="ascii", hlines=[(105.0, "exit 105.00", None)])
    assert "\n".join(a.lines + [a.legend]).isascii()


def test_hline_outside_the_reachable_range_is_named_not_drawn():
    b = wave(80)
    c = ck.render(b, width=90, height=14, tier="blocks", hlines=[(1.0, "exit 1.00", None), (105.0, "ok 105.00", None)])
    assert [h[2] for h in c.geom["hlines"]] == ["ok 105.00"] and c.geom["hlines_off"] == [(1.0, "exit 1.00")]
    assert "exit 1.00 (off scale)" in c.legend
    assert c.geom["lo"] > 50                                          # the axis did not stretch to 1.0


def test_hline_inside_reach_stretches_the_axis_and_labels_never_share_a_row():
    b = wave(80)
    hi_ = max(x["c"] for x in b)
    c = ck.render(b, width=90, height=14, tier="blocks", hlines=[(hi_ + 5, "a 1", None), (hi_ + 5.01, "b 2", None)])
    assert c.geom["hi"] >= hi_ + 5.01
    rows = [r for r in range(c.geom["ph"]) if strip(c.lines[r]).rstrip().endswith(("a 1", "b 2"))]
    assert len(rows) == 2


def test_hlines_ignored_on_a_rebased_compare_chart():
    b = wave(80)
    c = ck.render(b, width=90, height=14, tier="blocks", vs=b, hlines=[(105.0, "exit 105.00", None)])
    assert c.geom["hlines"] == [] and c.geom["hlines_off"] == []
