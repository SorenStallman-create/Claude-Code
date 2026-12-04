"""mt ui tests: pure bar/gauge/decode functions with hand-computed expectations, panel numbers vs fixture JSON,
animation boundedness, NO_COLOR, layout, stale handling, golden `--once --demo` frame. All offline (< 15 s)."""
import asyncio
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mt import ui

FIX = Path(__file__).parent / "fixtures" / "ui"
ROOT = Path(__file__).resolve().parent.parent
BLOCKS = set("█▉▊▋▌▍▎▏▁▂▃▄▅▆▇◆")


@pytest.fixture(autouse=True)
def _theme():
    ui.set_theme("purple", color=True, ascii_=False)
    yield
    ui.set_theme("purple", color=True, ascii_=False)


def J(name):
    return json.loads((FIX / f"{name}.json").read_text())


def demo_store(tab, sym="QQQ"):
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, sym=sym, tab=tab)
    return ui.collect(ui.tab_feeds(tab, ctx), True, lambda: ctx.now), ctx


def ptext(pid, width=116, sym="QQQ", store=None):
    p = ui.PANEL_BY_ID[pid]
    st, ctx = demo_store(p.tab, sym) if store is None else (store, ui.Ctx(now=ui.DEMO_NOW, demo=True, sym=sym))
    return ui.render_panel(p, st, width, ctx)


# ------------------------------------------------------------------ bars (hand computed)
def plain(t):
    return t.plain


def test_bar_fractions_and_width():
    assert plain(ui.bar(0.5, 10)) == "█████     "          # 0.5*10*8 = 40 eighths = 5 full
    assert plain(ui.bar(0.3, 4)) == "█▎  "                  # 9.6 -> 10 eighths = 1 full + 2/8
    assert plain(ui.bar(1.0, 6)) == "██████"
    assert plain(ui.bar(0.0, 6)) == "      "
    assert plain(ui.bar(0.0156, 8)) == "▏       "            # 0.9984 -> 1 eighth
    assert plain(ui.bar(0.0078, 8)) == "        "            # 0.4992 -> 0
    for f in (0, 0.01, 0.33, 0.5, 0.99, 1):
        for w in (1, 5, 17, 40):
            assert len(plain(ui.bar(f, w))) == w


def test_bar_clamp_and_nan():
    assert plain(ui.bar(1.7, 5)) == "█████"
    assert plain(ui.bar(-0.4, 5)) == "     "
    for bad in (float("nan"), None, float("inf"), "x"):
        t = plain(ui.bar(bad, 9))
        assert len(t) == 9 and "n/a" in t


def test_diverging_hand_cases():
    assert plain(ui.diverging(0, 3, 11)) == "     │     "
    assert plain(ui.diverging(1.5, 3, 11)) == "     │██▌  "    # half=5, 0.5*40=20 eighths -> 2 full + 4/8
    assert plain(ui.diverging(-3, 3, 11)) == "█████│     "
    assert plain(ui.diverging(9, 3, 11)) == "     │█████"      # clamped
    assert plain(ui.diverging(-1, 3, 11)) == "   ▍█│     "      # 13 eighths: 1 full + 5/8 -> reversed (8-5)=3/8 glyph
    assert plain(ui.diverging(3, 3, 10)) == "    │████ "         # even width: spare trailing cell
    for v in (-5, -0.3, 0, 0.7, 2.9, 40):
        assert len(plain(ui.diverging(v, 3, 13))) == 13
    assert "n/a" in plain(ui.diverging(float("nan"), 3, 11))
    assert "n/a" in plain(ui.diverging(1, 0, 11))


def test_diverging_colors_and_sides():
    t = ui.diverging(-1.0, 3, 11)
    cols = {str(s.style) for s in t.spans}
    assert any(ui.PALETTES["purple"]["down"] in c for c in cols)
    assert not any(ui.PALETTES["purple"]["up"] in c for c in cols)
    t = ui.diverging(1.0, 3, 11)
    assert any(ui.PALETTES["purple"]["up"] in str(s.style) for s in t.spans)


def test_range_pos():
    assert plain(ui.range_pos(50, 0, 100, 11)) == "─────◆─────"
    assert plain(ui.range_pos(150, 0, 100, 5)) == "────◆"
    assert plain(ui.range_pos(-5, 0, 100, 5)) == "◆────"
    assert plain(ui.range_pos(0, 0, 100, 5)) == "◆────"
    assert plain(ui.range_pos(25, 0, 100, 5)) == "─◆───"        # 0.25*4 = 1.0 -> idx 1
    for bad in ((None, 0, 1), (1, 1, 1), (1, 2, 1), (float("nan"), 0, 1)):
        assert "n/a" in plain(ui.range_pos(*bad, 8))


def test_sparkline():
    assert plain(ui.sparkline([1, 2, 3, 4, 5, 6, 7, 8], 8)) == "▁▂▃▄▅▆▇█"
    assert plain(ui.sparkline([5, 5, 5], 3)) == "▄▄▄"
    assert plain(ui.sparkline([0, 10], 2)) == "▁█"
    assert plain(ui.sparkline([1, 2], 5)) == "   ▁█"             # shorter series right aligned
    assert plain(ui.sparkline([0, None, 10], 3)) == "▁ █"
    assert len(plain(ui.sparkline(list(range(100)), 12))) == 12
    assert plain(ui.sparkline(list(range(100)), 12))[0] == "▁" and plain(ui.sparkline(list(range(100)), 12))[-1] == "█"
    assert "n/a" in plain(ui.sparkline([], 6))
    assert "n/a" in plain(ui.sparkline([None, float("nan")], 6))


def test_fan_bar_hand_case():
    q = {"p05": 0, "p25": 40, "p50": 50, "p75": 60, "p95": 100}
    # scale 0..100 width 11: p05->0 p25->4 p50->5 p75->6 p95->10 price->5 (price marker beats median)
    assert plain(ui.fan_bar(q, 50, 11)) == "────█◆█────"
    # price outside the bands extends the scale: lo=0 hi=200 -> p95 index 5, price 10
    assert plain(ui.fan_bar(q, 200, 11)).endswith("◆") and len(plain(ui.fan_bar(q, 200, 11))) == 11
    assert "n/a" in plain(ui.fan_bar({"p05": 1}, 5, 11))
    assert "n/a" in plain(ui.fan_bar(q, float("nan"), 11))


def test_seg_bar_and_factor_strip_and_scale():
    assert plain(ui.seg_bar([(1, "up"), (1, "warn"), (1, "down")], 10)) == "█" * 10
    t = ui.seg_bar([(10, "up"), (1, "warn"), (0, "down")], 11)
    assert len(plain(t)) == 11 and sum(1 for s in t.spans if ui.PALETTES["purple"]["warn"] in str(s.style)) == 1
    assert len(plain(ui.seg_bar([(0, "up")], 7))) == 7
    fs = ui.factor_strip({"a": 2.0, "b": -1.0, "c": 0.0, "d": None}, ["a", "b", "c", "d"])
    assert plain(fs) == "█▅▁·"           # |z|/2 -> 7, 3.5->int(3.5+.5)=4? see below
    t, lo, hi = ui.level_scale([(0, "a", "up"), (100, "b", "down"), (50, "c", "warn")], 11)
    assert plain(t) == "a────c────b" and (lo, hi) == (0, 100)


def test_pct_gauge_roles():
    assert any(ui.PALETTES["purple"]["pink"] in str(s.style) for s in ui.pct_gauge(95, 10).spans)
    assert any(ui.PALETTES["purple"]["warn"] in str(s.style) for s in ui.pct_gauge(5, 10).spans)
    assert plain(ui.pct_gauge(50, 10)) == "█████     "


def test_ascii_fallback_bars():
    ui.set_theme("purple", color=False, ascii_=True)
    assert plain(ui.bar(0.5, 10)) == "#####-----"
    assert plain(ui.diverging(-1.5, 3, 11)) == "..###|....."          # k = int(0.5*5+.5)=3 hashes left
    out = "".join(plain(x) for x in (ui.bar(0.4, 12), ui.diverging(1, 3, 11), ui.diverging(-2, 3, 11),
                                    ui.range_pos(3, 0, 10, 12), ui.sparkline([1, 3, 2, 5], 8),
                                    ui.fan_bar({"p05": 0, "p25": 4, "p50": 5, "p75": 6, "p95": 10}, 5, 20)))
    assert all(ord(c) < 128 for c in out), out
    assert plain(ui.diverging(0, 3, 11)) == ".....|....."


# ------------------------------------------------------------------ decode / glitch / rain / shimmer
def test_decode_start_and_end():
    target = ui.TITLE
    c0 = ui.decode_cells(target, 0.0)
    s0 = "".join(c for c, _, _ in c0)
    assert len(s0) == len(target)
    assert not (set(s0) & set(target.replace(" ", "")))       # nothing of the target is visible at t=0
    assert all(ch in ui.GLYPHS for ch in s0)
    end = ui.decode_end(target)
    cend = ui.decode_cells(target, end)
    assert "".join(c for c, _, _ in cend) == target and all(st == "final" for _, _, st in cend)
    assert "".join(c for c, _, _ in ui.decode_cells(target, end + 50)) == target


def test_decode_monotonic_left_to_right():
    target, prev = ui.TITLE, 0
    n_mid = 0
    for k in range(0, 200):
        t = k * 0.01
        cells = ui.decode_cells(target, t)
        revealed = [i for i, (c, _, st) in enumerate(cells) if st != "cipher"]
        assert len(revealed) >= prev
        prev = len(revealed)
        if 0 < prev < len(target):
            n_mid += 1
        for i, (c, col, st) in enumerate(cells):
            if st != "cipher":
                assert c == target[i]
    assert n_mid > 50                                          # the resolve really takes time
    assert 1.4 <= ui.decode_end(target) <= 1.7                 # ~1.5 s


def test_decode_deterministic_and_colors_cycle():
    a = ui.decode_cells(ui.TITLE, 0.4, seed=3)
    assert a == ui.decode_cells(ui.TITLE, 0.4, seed=3)
    cols = {col for t in (0.0, 0.2, 0.4, 0.6) for _, col, st in ui.decode_cells(ui.TITLE, t) if st == "cipher"}
    assert len(cols) >= 4 and cols <= set(ui.PURPLES)


def test_glitch_occasional_and_recovers():
    t = ui.TITLE
    bad_frames, max_bad = 0, 0
    for k in range(0, 1600):                                   # 40 s at 25 fps
        cells = ui.glitch_cells(t, k * 0.04)
        assert len(cells) == len(t)
        nb = sum(1 for (c, _, st), r in zip(cells, t) if c != r)
        if nb:
            bad_frames += 1
            max_bad = max(max_bad, nb)
            assert all(c in ui.GLYPHS for (c, _, st) in cells if st == "cipher")
    assert 0 < bad_frames < 1600 * 0.2                         # glitches exist but are rare
    assert max_bad <= 4
    assert "".join(c for c, _, _ in ui.glitch_cells(t, 0.0)) == t   # starts clean


def test_rain_and_shimmer_and_ornament():
    r = ui.rain_cells(80, 3.0)
    assert len(r) == 80 and all(c in ui.GLYPHS + " " for c, _ in r)
    lit = sum(1 for c, _ in r if c != " ")
    assert 5 < lit < 50
    assert ui.rain_cells(80, 3.0) == r and ui.rain_cells(80, 3.4) != r
    c = {ui.shimmer(i, t) for i in range(10) for t in (0, 1, 2)}
    assert len(c) > 10 and all(len(x) == 7 for x in c)
    o = ui.ornament(8, 1.0)
    assert len(o.plain) == 8 and all(ch in ui.GLYPHS for ch in o.plain)
    assert ui.ornament(8, 1.0).plain == o.plain and ui.ornament(8, 9.0).plain != o.plain


def test_scramble_placeholder_only_glyphs():
    lines = ui.scramble_lines(40, 3, 1.2)
    assert len(lines) == 3 and all(set(x.plain) <= set(ui.GLYPHS + " ") for x in lines)


# ------------------------------------------------------------------ formatting rules
def test_format_rules():
    assert ui.f_px(739.18) == "739.18" and ui.f_px(51785.264) == "51,785.26" and ui.f_px(None) == "n/a"
    assert ui.f_pct(0.0433) == "+0.04%" and ui.f_pct(-1.857) == "-1.86%" and ui.f_pct(float("nan")) == "n/a"
    assert ui.f_bp(22.0) == "+22bp" and ui.f_bp(-3.0) == "-3bp"
    assert ui.f_yld(5.08) == "5.08%" and ui.f_lvl(33.71, 1) == "33.7%"
    assert ui.f_big(75901188420) == "75.90B"
    assert ui.trunc("abcdef", 4) == "abc…" and ui.trunc("ab", 4) == "ab"


# ------------------------------------------------------------------ numbers in panels == source JSON
def test_markets_numbers_match_source():
    r = ptext("quotes", 116)
    lines = {ln.plain.split()[1] if ln.plain.startswith(("●", "o")) else "": ln.plain for ln in r.lines}
    d = J("markets")
    for q in d["rows"]:
        line = lines[q["symbol"]] if q["symbol"] in lines else next(l for l in r.lines if q["symbol"] in l.plain).plain
        assert ui.f_px(q["price"]) in line
        assert ui.f_pct(q["change_pct"]) in line
        assert ui.f_pct(q["pct_from_52w_high"], 1) in line
    r2 = ptext("ranges", 116).plain()
    for q in d["rows"]:
        for k in ("wk52_low", "wk52_high"):
            assert ui.f_px(q[k]) in r2


def test_macro_and_rates_numbers():
    d, rt = J("macro"), J("rates")
    t = ptext("curve", 116).plain()
    for c in rt["curve"]:
        assert ui.f_yld(c["latest"]) in t and ui.f_bp(c["chg_1y_bp"]) in t and ui.f_bp(c["chg_1m_bp"]) in t
    t = ptext("spreads", 70).plain()
    for k in ("2s10s", "3m10y"):
        assert ui.f_bp(d["spreads"][k]["bp"]) in t
    t = ptext("mmkts", 70).plain() + ptext("mrates", 116).plain()
    for m in d["markets"]:
        assert ui.f_px(m["value"]) in t and ui.f_pct(m["chg_pct"]) in t
    for r in d["rates_other"]:
        assert ui.f_yld(r["value"]) in t


def test_s1_numbers():
    d = J("s1")
    t = ptext("s1_full", 70).plain()
    lv = d["levels"]
    for v in (lv["close"], lv["hi12"], lv["exit_line"], lv["reentry_line"]):
        assert ui.f_px(v) in t
    assert ui.f_pct(lv["dd_pct"]) in t and ui.f_pct(lv["drop_to_exit_pct"]) in t and ui.f_pct(lv["rise_to_reentry_pct"]) in t
    assert f"DATA CHECK {d['data_check']['status']}" in t
    nt = ptext("s1_next", 70).plain()
    assert d["next_check"]["date"] in nt and f"{d['next_check']['calendar_days']}d" in nt
    # DD->EXIT bar fraction = (hi - close) / (hi - exit)
    frac = (lv["hi12"] - lv["close"]) / (lv["hi12"] - lv["exit_line"])
    assert f"{frac * 100:.0f}%" in t


def test_arms_numbers():
    d = J("arms")
    t = ptext("arms", 116).plain()
    for a in d["arms"]:
        assert ui.f_px(a["equity_usd"]) in t and ui.f_pct(a["since_inception_pct"]) in t and ui.f_pct(a["excess_vs_qqq_pt"]) in t


def test_forecast_numbers_and_honest_labels():
    d = J("forecast_QQQ")
    allt = "\n".join(ptext(p, 70).plain() for p in ("f_vol", "f_fan", "f_prob", "f_track"))
    for k, v in d["quantiles"].items():
        assert ui.f_px(v) in allt
    for k, v in d["quantiles_pct"].items():
        assert ui.f_pct(v) in allt
    assert ui.f_lvl(d["vol_ann_pct"], 2) in allt and ui.f_lvl(d["p_up_pct"], 2) in allt
    assert ui.f_lvl(d["p_drop10_pct"], 2) in allt and ui.f_lvl(d["p_drop20_pct"], 2) in allt
    tr = d["track_record"]
    assert ui.f_lvl(tr["coverage_90_pct"], 1) in allt and ui.f_lvl(tr["coverage_50_pct"], 1) in allt
    assert f"n={tr['n']}" in allt
    assert tr["direction_edge"] is False and "[NO EDGE]" in allt                  # honesty badge when no edge
    assert "[VOL SKILL]" in allt
    assert d["warnings"][1][:30] in ptext("f_track", 70).plain()                   # MISCALIBRATED warning surfaced
    spy = "\n".join(ptext(p, 70, "SPY").plain() for p in ("f_vol", "f_prob"))
    assert "[NO VOL SKILL]" in spy and ui.f_lvl(J("forecast_SPY")["vol_ann_pct"], 2) in spy


def test_direction_edge_true_label(monkeypatch):
    d = J("forecast_QQQ")
    d["track_record"]["direction_edge"] = True
    st, ctx = demo_store("forecast")
    st["forecast:QQQ"].data = d
    t = ui.render_panel(ui.PANEL_BY_ID["f_prob"], st, 70, ctx).plain()
    assert "[DIR EDGE]" in t and "[NO EDGE]" not in t


def test_scorecard_counts_and_rows():
    d = J("scorecard")
    t = ptext("f_score", 116).plain()
    assert f"{d['n_pass']} of {d['n_trials']} passed" in t
    for r in d["rows"]:
        if r["symbol"] == "QQQ":
            assert r["signal"] in t and ui.f_pct(r["unseen_excess_pt"]) in t and ui.f_num(r["p"], 3) in t


def test_flows_numbers():
    c = J("cftc")
    t = ptext("cftc", 116).plain()
    for k in c["contracts"]:
        assert ui.trunc(k["label"], 18) in t
        for g in k["groups"]:
            assert ui.f_num(g["pctile_3y"], 0) in t
    s = J("short")
    t = ptext("short", 70).plain()
    for k in s["tickers"]:
        assert ui.f_lvl(k["latest"]["short_ratio_pct"], 1) in t
    i = J("insider_NVDA")
    t = ptext("insider", 70).plain()
    assert ui.f_big(i["summary"]["open_mkt_sell_value"]) in t and ui.f_big(i["summary"]["net_value"]) in t
    f = J("13f_berkshire")
    t = ptext("13f", 70).plain()
    for p in f["positions"][:3]:
        assert ui.f_big(p["value"]) in t and ui.f_lvl(p["pct_portfolio"], 1) in t
    cg = J("congress")
    t = ptext("congress", 70).plain()
    for tr in cg["trades"][:5]:
        assert tr["tx_date"] in t


def test_home_panels_and_calendar():
    t = ptext("regime", 70).plain()
    d = J("macro")
    assert ui.f_bp(d["spreads"]["2s10s"]["bp"]) in t
    ev = ptext("events", 70).plain()
    assert "Employment Situation" in ev and "FOMC" in ev
    cal = ptext("cal", 70).plain()
    for e in J("cal")["events"]:
        assert e["title"][:20] in cal.replace("…", "") or e["title"][:15] in cal
    ex = ptext("extremes", 116).plain()
    assert "extreme" in ex
    r = ptext("risk", 70).plain()
    assert ui.f_lvl(J("forecast_QQQ")["vol_ann_pct"], 2) in r and ui.f_lvl(J("forecast_SPY")["vol_ann_pct"], 2) in r


def test_verify_and_screen():
    v = J("verify")
    t = ptext("verify", 116).plain()
    assert f"PASS {v['passed']}" in t and f"WARN {v['warned']}" in t and f"FAIL {v['failed']}" in t
    sc = J("screen")
    t = ptext("screen", 116).plain()
    assert "SKILL: NO-EDGE OOS" in t and "SURVIVORSHIP BIAS" in t
    for r in sc["rows"]:
        assert ui.f_num(r["score"], 2) in t and ui.f_px(r["price"]) in t and ui.f_pct(r["dd_pct"], 1) in t


# ------------------------------------------------------------------ stale / error / loading
def test_stale_marking_dims_and_labels():
    st, ctx = demo_store("macro")
    st["rates"].data["stale"] = ["DGS10"]
    r = ui.render_panel(ui.PANEL_BY_ID["curve"], st, 100, ctx)
    assert r.state == "stale" and "STALE" in r.plain()
    assert all("dim" in str(ln.style) or any("dim" in str(s.style) for s in ln.spans) for ln in r.lines)
    fr = ui.frame("YIELD CURVE", r, 100)
    assert "STALE" in fr[0].plain and fr[0].plain.endswith("╮") and len(fr[0].plain) == 100


def test_failed_refresh_shows_error_and_marks_stale_not_silent():
    st, ctx = demo_store("macro")
    st["rates"].set_err("timeout after 10s", ctx.now)
    r = ui.render_panel(ui.PANEL_BY_ID["curve"], st, 100, ctx)
    assert r.state == "stale"
    txt = r.plain()
    assert "FETCH FAILED" in txt and "timeout after 10s" in txt and "STALE" in txt


def test_error_without_data_shows_no_numbers():
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True)
    st = ui.Store()
    p = ui.Payload("rates")
    p.set_err("HTTP 503", ctx.now)
    st["rates"] = p
    r = ui.render_panel(ui.PANEL_BY_ID["curve"], st, 100, ctx)
    assert r.state == "error" and "FETCH FAILED" in r.plain() and "HTTP 503" in r.plain()
    assert not any(ch.isdigit() for ch in r.lines[0].plain.replace("503", ""))


def test_loading_placeholder_is_glyphs_only():
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True)
    r = ui.render_panel(ui.PANEL_BY_ID["curve"], ui.Store(), 60, ctx, t=1.0)
    assert r.state == "loading" and all(set(ln.plain) <= set(ui.GLYPHS + " ") for ln in r.lines)


def test_meta_age_and_warnings():
    d = J("forecast_QQQ")
    m = ui.meta_of("forecast:QQQ", d)
    assert m["as_of"] == d["as_of"] and m["warnings"] == d["warnings"] and not m["stale"]
    q = J("markets")
    q["warnings"] = ["SPY: STALE quote 25 min old"]
    assert ui.meta_of("markets", q)["stale"] is True
    assert ui.fmt_age(30) == "30s" and ui.fmt_age(600) == "10m" and ui.fmt_age(7200) == "2h" and ui.fmt_age(3 * 86400) == "3d"
    assert ui.meta_of("macro", J("macro"))["as_of"].startswith(J("macro")["asof"])


# ------------------------------------------------------------------ tag strip (text only from mt read)
def test_tag_strip_uses_read_text_only():
    st = ui.Store()
    p = ui.Payload("read:market")
    p.set_ok(J("read_market"), ui.DEMO_NOW)
    lines = [x.plain for x in ui.tag_strip(p, "home", 120)]
    assert lines[0].endswith(J("read_market")["headline"])
    assert any(l.startswith("[NO EDGE]") for l in lines) or any(l.startswith("[TESTED]") for l in lines)
    for l in lines[1:]:
        assert l.split(":", 1)[1].strip() in [b["text"] for b in J("read_market")["bullets"]]
    assert len(lines) <= 4
    q = ui.Payload("read:market")
    q.set_err("mt read not available", ui.DEMO_NOW)
    assert "n/a" in ui.tag_strip(q, "home", 80)[0].plain


# ------------------------------------------------------------------ feeds
def test_fetch_errors(monkeypatch):
    class R:
        returncode, stdout, stderr = 2, "", "mt: error: argument command: invalid choice: 'read' (choose from ...)"
    monkeypatch.setattr(ui.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(ui.FeedError, match="read not available"):
        ui.run_mt(["read", "--market"], 5)

    def boom(*a, **k):
        raise ui.subprocess.TimeoutExpired("mt", 5)
    monkeypatch.setattr(ui.subprocess, "run", boom)
    with pytest.raises(ui.FeedError, match="timeout after 5s"):
        ui.run_mt(["macro"], 5)
    with pytest.raises(ui.FeedError, match="no --demo fixture"):
        ui.fetch_feed("forecast:ZZZZ", demo=True)


def test_feed_args_and_timeouts():
    assert ui.feed_args("forecast:SPY") == ["forecast", "SPY"]
    assert ui.feed_args("read:market") == ["read", "--market"] and ui.feed_args("read:QQQ") == ["read", "QQQ"]
    assert ui.feed_args("insider:NVDA")[:2] == ["insider", "NVDA"]
    assert ui.DEFAULT_TIMEOUT == 10 and ui.TIMEOUTS["verify"] > 10


# ------------------------------------------------------------------ layout
def test_panel_grid_pairs_cleanly():
    """In the 2-column grid a spanning panel must start a fresh row: non-span runs must have even length."""
    for tab in ui.TABS:
        run = 0
        for p in [q for q in ui.PANELS if q.tab == tab]:
            if p.span:
                assert run % 2 == 0, (tab, p.pid)
                run = 0
            else:
                run += 1


def test_layout_widths_and_columns():
    for width in (80, 100, 119, 120, 140):
        for tab in ("home", "markets", "flows", "forecast", "s1", "macro"):
            lines = ui.render_once(tab, width, demo=True)
            assert max(len(l.plain) for l in lines[3:]) <= width, (tab, width)
    narrow = ui.render_once("home", 119, demo=True)
    assert all(l.plain.count("╭") <= 1 for l in narrow)
    wide = ui.render_once("home", 120, demo=True)
    assert any(l.plain.count("╭") == 2 for l in wide)
    # every line of a frame is exactly the frame width
    r = ptext("s1_full", 70)
    fr = ui.frame("S1", r, 74)
    assert {len(l.plain) for l in fr} == {74}


def test_no_number_truncated_at_80_cols():
    st, ctx = demo_store("markets")
    t = ui.render_panel(ui.PANEL_BY_ID["quotes"], st, 76, ctx).plain()
    for q in J("markets")["rows"]:
        assert ui.f_px(q["price"]) in t and ui.f_pct(q["change_pct"]) in t


# ------------------------------------------------------------------ NO_COLOR / CLI
def run_cli(*args, env=None):
    e = dict(os.environ, PYTHONPATH=str(ROOT), MT_CACHE="/tmp/mt-ui-test-cache")
    e.pop("NO_COLOR", None)
    e.update(env or {})
    return subprocess.run([sys.executable, "-m", "mt", *args], capture_output=True, text=True, timeout=60, env=e, cwd=str(ROOT))


def test_no_color_ascii_cli():
    p = run_cli("ui", "--once", "--demo", "--tab", "markets", "--width", "100", env={"NO_COLOR": "1"})
    assert p.returncode == 0, p.stderr
    assert "\x1b" not in p.stdout
    assert not (set(p.stdout) & BLOCKS), set(p.stdout) & BLOCKS
    assert "739.18" in p.stdout and "+0.04%" in p.stdout
    assert all(ord(c) < 128 or c in "│Δ…⚠≥≤→÷" for c in p.stdout), {c for c in p.stdout if ord(c) >= 128}


def test_color_forced_has_24bit_escape():
    p = run_cli("ui", "--once", "--demo", "--tab", "home", "--width", "100", env={"MT_COLOR": "1", "COLORTERM": "truecolor"})
    assert p.returncode == 0 and "\x1b[" in p.stdout and "38;2;" in p.stdout


def test_cli_rejects_bad_tab():
    p = run_cli("ui", "--once", "--demo", "--tab", "nope")
    assert p.returncode == 1 and "unknown tab" in p.stderr


def test_golden_once_demo_markets():
    p = run_cli("ui", "--once", "--demo", "--tab", "markets", "--width", "120", env={"MT_COLOR": "0"})
    assert p.returncode == 0, p.stderr
    gold = (FIX / "golden_markets_120.txt").read_text()
    assert p.stdout == gold


# ------------------------------------------------------------------ Textual app (headless)
def _run(coro):
    return asyncio.run(coro)


def test_app_all_tabs_render_and_animation_never_touches_data():
    App = ui.make_app_class()
    DP = ui._APP["classes"]["DataPanel"]

    async def go():
        app = App(tab="home", demo=True, no_anim=False)
        async with app.run_test(size=(140, 46)) as pilot:
            await pilot.pause(0.2)
            for i, tab in enumerate(ui.TABS, 1):
                if tab in ("calendar", "macro", "s1"):      # these are covered by the pure-render tests above
                    continue
                await pilot.press(str(i))
                await pilot.pause(0.05)
            await app.workers.wait_for_complete()
            await pilot.pause(0.1)
            await pilot.press("5")
            await pilot.pause(0.1)
            states = {w.panel.pid: ui.render_panel(w.panel, app.store, 80, app.ctx).state for w in app.query(DP)
                      if w.panel.tab in ("home", "markets", "flows", "forecast", "verify", "screen")}
            assert states and all(s in ("ok", "stale") for s in states.values()), states
            panels = [w for w in app.query(DP) if ui.render_panel(w.panel, app.store, 80, app.ctx).state in ("ok", "stale")]
            assert len(panels) >= 12                                     # panels holding real data (placeholders may animate)
            before = {w.panel.pid: w._r(100).plain() for w in panels}
            banner = app.query_one(ui._APP["classes"]["Banner"])
            app.anim_tick(0.2)
            deco_before = banner.render().plain
            for k in range(40):
                assert app.anim_tick(0.1 * k) is True
            after = {w.panel.pid: w._r(100).plain() for w in panels}
            assert before == after                                      # data widgets untouched by animation
            app.anim_tick(0.6)
            assert banner.render().plain != deco_before                 # decorative banner does animate
            assert app.screen.has_class("wide")
        return True
    assert _run(go())


def test_app_narrow_layout_and_pause_below_80x24():
    App = ui.make_app_class()

    async def go():
        app = App(tab="markets", demo=True)
        async with app.run_test(size=(100, 40)) as pilot:
            await pilot.pause(0.5)
            assert not app.screen.has_class("wide")
        app = App(tab="markets", demo=True)
        async with app.run_test(size=(70, 20)) as pilot:
            await pilot.pause(0.3)
            assert app.paused is True and app.anim_tick(1.0) is False
        return True
    assert _run(go())


def test_animation_budget_and_switches(monkeypatch):
    App = ui.make_app_class()
    assert ui.FPS_MAX <= 12

    async def go():
        monkeypatch.setattr(ui, "BUDGET_S", -1.0)                       # every frame "too slow"
        app = App(tab="home", demo=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.3)
            app.anim.enabled, app.anim.slow = True, 0
            app.anim_tick(1.0)
            app.anim_tick(1.1)
            assert app.anim.enabled is False and app.anim.reason == "slow terminal"
            assert app.anim_tick(2.0) is False                          # stays off
        return True
    assert _run(go())
    monkeypatch.setenv("MT_ANIM", "0")
    assert ui.anim_allowed(False) is False
    monkeypatch.delenv("MT_ANIM")
    assert ui.anim_allowed(True) is False and ui.anim_allowed(False) is True
    monkeypatch.setenv("NO_COLOR", "1")
    assert ui.anim_allowed(False) is False


def test_app_symbol_input_changes_forecast():
    App = ui.make_app_class()

    async def go():
        app = App(tab="forecast", demo=True)
        async with app.run_test(size=(140, 46)) as pilot:
            await pilot.pause(0.2)
            await app.workers.wait_for_complete()
            await pilot.press("slash")
            for ch in "spy":
                await pilot.press(ch)
            await pilot.press("enter")
            await pilot.pause(0.15)
            await app.workers.wait_for_complete()
            assert app.ctx.sym == "SPY"
            w = app.query_one("#p-f_vol")
            assert "SPY" in w._r(80).plain() and ui.f_lvl(J("forecast_SPY")["vol_ann_pct"], 2) in w._r(80).plain()
            await pilot.press("slash")
            for ch in "zzzz":
                await pilot.press(ch)
            await pilot.press("enter")
            await pilot.pause(0.15)
            await app.workers.wait_for_complete()
            r = ui.render_panel(w.panel, app.store, 80, app.ctx)
            assert r.state == "error" and "no --demo fixture" in r.plain()
        return True
    assert _run(go())


def test_help_screen_opens_and_closes():
    App = ui.make_app_class()

    async def go():
        app = App(tab="home", demo=True)
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause(0.3)
            await pilot.press("question_mark")
            await pilot.pause(0.2)
            assert len(app.screen_stack) == 2
            await pilot.press("escape")
            await pilot.pause(0.2)
            assert len(app.screen_stack) == 1
            assert app.anim_tick(0.5) in (True, False)                  # decor timer survives a modal
        return True
    assert _run(go())
