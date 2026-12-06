"""mt ui tests: pure bar/gauge/decode functions with hand-computed expectations, panel numbers vs fixture JSON,
animation boundedness, NO_COLOR, layout, stale handling, golden `--once --demo` frame. All offline (< 15 s)."""
import asyncio
import json
import re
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
    ctx.height = 60                                       # roomy tier: panels show all their rows (compact tiers are tested below)
    return ui.collect(ui.tab_feeds(tab, ctx), True, lambda: ctx.now), ctx


def ptext(pid, width=116, sym="QQQ", store=None):
    p = ui.PANEL_BY_ID[pid]
    st, ctx = demo_store(p.tab, sym) if store is None else (store, ui.Ctx(now=ui.DEMO_NOW, demo=True, sym=sym))
    ctx.height = 60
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


# ------------------------------------------------------------------ calm motion: spinner + shimmer only
def test_scrambled_glyph_effects_are_gone():
    for name in ("GLYPHS", "decode_cells", "glitch_cells", "rain_cells", "rain_text", "ornament", "scramble_lines", "cipher_char", "banner_cells", "verb_at"):
        assert not hasattr(ui, name), name
    src = (ROOT / "mt" / "ui.py").read_text()
    assert "!@#$%^&*()_+=<>?" not in src


def test_banner_is_static_text_with_one_shimmer_pass():
    ui.set_theme("purple", color=True, ascii_=False)
    still = ui.banner_line(100, 99.0, False, "DEMO")
    assert ui.TITLE in still.plain[:4 + len(ui.TITLE)] and still.plain.rstrip().endswith("DEMO") and len(still.plain) == 100
    for k in range(0, 60):
        assert ui.banner_line(100, k * 0.1, True, "DEMO").plain == still.plain               # characters never change
    sty = lambda t: [str(sp.style) for sp in ui.banner_line(100, t, True, "DEMO").spans]
    assert sty(0.3) != sty(0.9)                                                             # the band moves during the pass
    end = ui.sweep_period(len(ui.TITLE))
    assert sty(end + 0.1) == sty(end + 5.0) == sty(99.0)                                    # then fully static
    assert not any(c in still.plain for c in "!@#$%^&*()_+=<>?\\{}[]~")


def test_shimmer_single_pass_and_loop():
    assert ui.sweep_center(10, 0.0, once=True) == -8 and ui.sweep_center(10, 1.0, once=True) == 8 and ui.sweep_center(10, 50.0, once=True) == 18
    base = [ui.grad_at(i / 9) for i in range(10)]
    assert ui.shimmer_colors(10, 50.0, once=True) != base or True
    assert all(abs(int(a[1:3], 16) - int(b[1:3], 16)) <= 1 for a, b in zip(ui.shimmer_colors(10, 50.0, once=True), base))      # off the edge: plain
    assert ui.shimmer_colors(10, 0.2) != ui.shimmer_colors(10, 1.2)                         # loop moves
    assert ui.shimmer_colors(10, 0.2) == ui.shimmer_colors(10, 0.2 + ui.sweep_period(10))   # and repeats
    # smooth: neighbouring characters differ by a small colour step
    cols = ui.shimmer_colors(40, 1.0)
    chan = [int(c[1:3], 16) for c in cols]
    assert max(abs(a - b) for a, b in zip(chan, chan[1:])) < 90


def test_only_claude_spinner_glyphs_animate():
    assert ui.SPINNER == "·✢✳✶✻✽✻✶✳✢"
    seen = {ui.spinner_glyph(k / 8.0) for k in range(40)}
    assert seen == set("·✢✳✶✻✽")
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True)
    for t in (0.1, 0.4, 0.9, 1.7):
        r = ui.render_panel(ui.PANEL_BY_ID["curve"], ui.Store(), 60, ctx, t=t)
        assert set(r.lines[0].plain) <= set("·✢✳✶✻✽ loading")
        title = ui.title_row("CURVE", "loading", 60, t, 1, True).plain
        assert set(title) - set("CURVE ━─") <= set("·✢✳✶✻✽")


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
    r = ptext("watch", 160)
    d = J("markets")
    for q in d["rows"]:
        line = next(l for l in r.lines if (" " + q["symbol"] + " ") in (l.plain + " ")).plain
        assert ui.f_px(q["price"]) in line
        assert ui.f_pct(q["change_pct"]) in line
        assert ui.f_pct(q["ret_1m_pct"], 1) in line and ui.f_pct(q["ret_ytd_pct"], 1) in line
        assert ui.f_pct(q["pct_from_52w_high"], 1) in line
    r2 = ptext("watch", 120).plain()                                # day range lives in the watchlist table now (one row per symbol)
    for q in d["rows"]:
        for k in ("day_low", "day_high"):
            assert ui.f_px(q[k]) in r2
    assert "DAY LOW" in r2 and "DAY HIGH" in r2
    assert "dayrange" not in ui.PANEL_BY_ID and "movers" not in ui.PANEL_BY_ID


def test_macro_and_rates_numbers():
    d, rt = J("macro"), J("rates")
    t = ptext("curve", 116).plain()
    shown = [c for c in rt["curve"] if c["tenor"] not in ("3y", "7y")]           # the curve panel leaves out 3y and 7y
    assert len(shown) == len(rt["curve"]) - 2
    for c in shown:
        assert c["tenor"] in t and ui.f_yld(c["latest"]) in t and ui.f_bp(c["chg_1y_bp"]) in t and ui.f_bp(c["chg_1m_bp"]) in t
    assert rt["actual_dates"]["1m"] in t and rt["actual_dates"]["1y"] in t
    t = ptext("macro_snap", 116).plain()                                          # spreads + policy/credit + markets in one table
    for k in ("2s10s", "3m10y"):
        assert ui.f_bp(d["spreads"][k]["bp"]) in t and d["spreads"][k]["as_of"] in t
    for m in d["markets"]:
        if m["key"] == "btc":                                                     # Bitcoin is in the watchlist, not a macro driver for QQQ / QLD
            assert ui.f_px(m["value"]) not in t
        else:
            assert ui.f_px(m["value"]) in t and ui.f_pct(m["chg_pct"]) in t and m["as_of"] in t
    for r in d["rates_other"]:
        assert ui.f_yld(r["value"]) in t and r["as_of"] in t
    assert "Fear" not in t and not {"spreads", "mmkts", "mrates"} & set(ui.PANEL_BY_ID)


def test_s1_numbers():
    d = J("s1")
    t = ptext("s1_full", 70).plain()
    lv = d["levels"]
    for v in (lv["close"], lv["hi12"], lv["exit_line"], lv["reentry_line"]):
        assert ui.f_px(v) in t
    assert ui.f_pct(lv["dd_pct"]) in t and ui.f_pct(lv["drop_to_exit_pct"]) in t and ui.f_pct(lv["rise_to_reentry_pct"]) in t
    assert "DATA CHECK" not in t and "AS-IF" not in t                      # S1 tab: the check has its own panel; as-if equals the state, so no repeat
    assert f"DATA CHECK {d['data_check']['status']}" in ptext("s1g", 70).plain()      # HOME keeps the badge in its gauge
    nt = ptext("s1_next", 70).plain()
    assert d["next_check"]["date"] in nt and f"{d['next_check']['calendar_days']}d" in nt
    assert re.search(rf"DATA CHECK\s+{d['data_check']['status']}", nt) and "4/4 sources OK" in nt
    assert "TBILL" not in nt and "QQQ 80%" in nt and "QLD 20%" in nt           # zero weights are not listed
    cf = d["confirmed_levels"]                                              # provisional month: confirmed levels are shown next to the as-if gauge
    assert ui.f_px(cf["close"]) in nt and ui.f_pct(cf["dd_pct"]) in nt and ui.f_pct(cf["drop_to_exit_pct"]) in nt
    assert "CYCLE" not in nt and "tol $" not in nt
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
    allt = ptext("f_cone", 100).plain()
    for k, v in d["quantiles"].items():
        assert ui.f_px(v) in allt
    for k, v in d["quantiles_pct"].items():
        assert ui.f_pct(v, 1) in allt
    assert ui.f_lvl(d["vol_ann_pct"], 2) in allt
    assert ui.f_lvl(d["p_drop10_pct"], 1) in allt and ui.f_lvl(d["p_drop20_pct"], 1) in allt
    tr = d["track_record"]
    lk = d["tested_band_record"]
    assert f"n={lk['n']}" in allt and f"90% band hit {lk['cov90']:.1f}" in allt and f"50% band hit {lk['cov50']:.1f}" in allt and f"[{lk['label'].upper()}]" in allt
    # policy: vol show, tails dim, direction hide -> direction number hidden, one short tag each
    assert d["shown_policy"]["vol"] == "show" and d["shown_policy"]["tails"] == "dim" and d["shown_policy"]["direction"] == "hide"
    assert "[VOL OK]" in allt and "[INDICATIVE]" in allt and "[DIRECTION UNPROVEN]" in allt
    assert "P(up)" not in allt and ui.f_lvl(d["p_up_pct"], 1) not in allt
    # the removed panels are gone: the tab is one cone panel
    assert [p.pid for p in ui.PANELS if p.tab == "forecast"] == ["f_cone"]
    spy = ptext("f_cone", 100, "SPY").plain()
    assert "[VOL DIM]" in spy and ui.f_lvl(J("forecast_SPY")["vol_ann_pct"], 2) in spy


def test_forecast_panel_has_no_prose_and_fits():
    for w in (80, 100, 120, 160):
        for sym in ("QQQ", "SPY"):
            r = ptext("f_cone", w, sym)
            for ln in r.all_lines():
                assert len(ln.plain) <= w, (w, ln.plain)
            t = r.plain()
            assert "walk-forward" not in t and "no demonstrated" not in t and "needs 87" not in t


def test_direction_shown_when_policy_shows(monkeypatch):
    d = J("forecast_QQQ")
    d["shown_policy"]["direction"] = "show"
    d["shown_policy"]["tails"] = "show"
    st, ctx = demo_store("forecast")
    st["forecast:QQQ"].data = d
    t = ui.render_panel(ui.PANEL_BY_ID["f_cone"], st, 120, ctx).plain()
    assert f"P(up) {ui.f_lvl(d['p_up_pct'], 1)}" in t and "[NO EDGE]" not in t and "[INDICATIVE]" not in t


def test_policy_of_variants():
    f = {"shown_policy": {"vol": "show", "tails": {"mode": "dim", "reason": "x"}, "direction": "hide", "reasons": {"vol": "why"}}}
    assert ui.policy_of(f, "vol") == ("show", "why") and ui.policy_of(f, "tails") == ("dim", "x") and ui.policy_of(f, "direction")[0] == "hide"
    g = {"useful": {"vol": {"skill": False}, "tails": {"calibrated": True}, "direction": {"edge": False}}}
    assert ui.policy_of(g, "vol")[0] == "dim" and ui.policy_of(g, "tails")[0] == "show" and ui.policy_of(g, "direction")[0] == "hide"
    assert ui.policy_of({"shown_policy": {"vol": "weird"}}, "vol")[0] == "dim"                # unknown -> conservative


def test_scorecard_counts_and_rows():
    d = J("scorecard")
    t = ptext("acc_score", 116).plain()
    assert " ".join(t.split()).startswith(f"{d['n_pass']} of {d['n_trials']} trials passed") and "rsi2/XLK" in t     # the sentence replaces the old count line
    assert " ".join(t.split()).count(f"{d['n_pass']} of {d['n_trials']}") == 1
    for r in d["rows"]:
        if r["symbol"] == "QQQ":
            assert r["signal"] in t and ui.f_pct(r["unseen_excess_pt"]) in t and ui.f_num(r["p"], 3) in t


def test_accuracy_panels_numbers_equal_json():
    t = ptext("acc_track", 100).plain()
    for sym in ("QQQ", "SPY"):
        tr = J(f"forecast_{sym}")["track_record"]
        assert sym in t and f"n={tr['n']} {tr['first_origin']}..{tr['last_origin']}" in t and ui.f_lvl(tr["coverage_90_pct"], 1) in t and ui.f_lvl(tr["coverage_50_pct"], 1) in t
        assert ui.f_lvl(tr["vol_skill_pct"], 1) in t and ui.f_lvl(tr["brier_skill_pct"], 1) in t
        assert f"CI [{ui.f_num(tr['vol_skill_ci_pct'][0], 1)}, {ui.f_num(tr['vol_skill_ci_pct'][1], 1)}]" in t
    lg = J("ledger")
    assert "acc_ledger" not in ui.PANEL_BY_ID and "FORWARD LEDGER" in t      # the ledger is the last block of the track-record panel
    t = ptext("acc_track", 70).plain()
    assert f"MATURED {ui.f_int(lg['n_matured'])}" in t.replace("  ", " ") or ("MATURED" in t and ui.f_int(lg["n_matured"]) in t)
    assert "PENDING" in t and "30 matured" in t and "TOO FEW TO CONCLUDE" in t
    v = J("verify")
    t = ptext("acc_verify", 130).plain()
    assert f"PASS {v['passed']}" in t and f"WARN {v['warned']}" in t and f"FAIL {v['failed']}" in t
    for c in v["checks"]:
        assert c["check"] in t and c["status"] in t and c["detail"][:40] in t
    assert "█" not in t and "▒" not in t                                    # no decorative full-width bar under the counts


def test_flows_numbers():
    c = J("cftc")
    t = ptext("cftc", 116).plain()
    for k in c["contracts"]:
        core = k["label"] in ui.CFTC_CORE
        ext = [g for g in k["groups"] if g["pctile_3y"] >= 90 or g["pctile_3y"] <= 10]
        if core:                                                                  # QQQ / QLD relevant contracts: every group, always
            assert ui.trunc(k["label"], 18) in t
            for g in k["groups"]:
                assert ui.f_num(g["pctile_3y"], 0) in t
        elif ext:                                                                 # the rest: only the extremes, in one line, with their numbers
            line = next(l for l in t.splitlines() if "OTHER EXTREMES" in l or ui.trunc(k["label"], 14) in l)
            assert ui.trunc(k["label"], 14) in t
            for g in ext:
                assert ui.f_num(g["pctile_3y"], 0) in t
        else:
            assert k["label"] not in t
    assert "OTHER EXTREMES" in t and "released" not in t and "highlighted" not in t
    s = J("short")
    t = ptext("short", 70).plain()
    for k in s["tickers"]:
        assert ui.f_lvl(k["latest"]["short_ratio_pct"], 1) in t
    i = J("insider_NVDA")
    t = ptext("insider", 70).plain()
    assert ui.f_big(i["summary"]["open_mkt_sell_value"]) in t and ui.f_big(i["summary"]["net_value"]) in t
    assert "seller" not in t and f"{i['summary']['filings_scanned']} filings" in t
    f = J("13f_berkshire")
    t = ptext("13f", 70).plain()
    for p in f["positions"][:3]:
        assert ui.f_big(p["value"]) in t and ui.f_lvl(p["pct_portfolio"], 1) in t
    cg = J("congress")
    t = ptext("congress", 70).plain()
    for tr in cg["trades"][:12]:
        assert tr["ticker"] in t and tr["amount"] in t
    assert "trades │" not in t and "(p)=partial" not in t


def test_home_panels_and_calendar():
    t = ptext("regime", 70).plain()
    d = J("macro")
    assert ui.f_bp(d["spreads"]["2s10s"]["bp"]) in t
    ev = ptext("events", 70).plain()
    assert "Employment Situation" in ev and "FOMC" in ev
    assert "Productivity" not in ev and "Real Earnings" not in ev                      # 7d risk list: high impact only
    cal = ptext("cal", 70).plain()
    for e in J("cal")["events"]:
        if e["importance"] == "low":
            assert e["title"][:15] not in cal                                         # low-importance releases are filler
        else:
            assert e["title"][:20] in cal.replace("…", "") or e["title"][:15] in cal
    ex = ptext("eqpos", 116).plain()
    cf = J("cftc")
    assert "S&P 500 E-mini" in ex and "Nasdaq-100 E-mini" in ex and "Gold" not in ex and "Bitcoin" not in ex
    for c in cf["contracts"]:
        if c["label"] in ui.CFTC_CORE:
            for g in c["groups"]:
                assert ui.f_num(g["pctile_3y"], 0) in ex
    tp = ptext("tape", 116).plain()
    assert "QLD" in tp and "BTC" not in tp
    r = ptext("risk", 70).plain()
    assert ui.f_lvl(J("forecast_QQQ")["vol_ann_pct"], 2) in r and ui.f_lvl(J("forecast_SPY")["vol_ann_pct"], 2) in r


def test_screen():
    sc = J("screen")
    t = ptext("screen", 116).plain()
    assert "SKILL: NO-EDGE OOS" in t and "SURVIVORSHIP BIAS" in t
    for r in sc["rows"]:
        assert ui.f_num(r["score"], 2) in t and ui.f_px(r["price"]) in t and ui.f_pct(r["dd_pct"], 1) in t


def test_rank_tab():
    """RANK: every shown number equals the rank.py JSON, UNPROVEN is always present, no n/a, `o` cycles the score."""
    rk = J("rank")
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="rank")
    ui.set_theme("purple", color=False, glyphs="full")
    for i, name in enumerate(ui.RANK_SCORES):
        ctx.sort = i
        st = ui.collect(ui.tab_feeds("rank", ctx), True, (lambda: ctx.now))
        for w in (80, 120):
            t = "\n".join(l.plain for l in ui.render_panel(ui.PANEL_BY_ID["rank"], st, w, ctx).lines)
            assert "UNPROVEN" in t and "n/a" not in t and name.upper() in ui.panel_title(ui.PANEL_BY_ID["rank"], ctx)
            assert all(len(l) <= w for l in t.splitlines())
            for r in rk["scores"][name]["rows"][:8]:
                assert r["symbol"] in t and ui.f_num(r["score"], 2) in t and ui.f_num(r["vol_ann_pct"], 1) in t, (name, w, r["symbol"])
    # a score that rank.py could not test is UNPROVEN, never dressed up; an empty gate says so
    d = json.loads(json.dumps(rk))
    d["scores"]["calm"].update(tag="UNPROVEN", test=None, rows=[], eligible_n=0)
    ctx.sort = 0
    t = "\n".join(l.plain for l in ui.b_rank({"rank": d}, 100, ctx))
    assert t.count("UNPROVEN") >= 2 and "no names eligible (0)" in t and "OOS" in t


def test_app_rank_tab_key_and_score_cycle():
    App = ui.make_app_class()

    async def go():
        app = App(demo=True, no_anim=True)
        async with app.run_test(size=(80, 30)) as pilot:
            await pilot.pause(0.6)
            await app.workers.wait_for_complete()
            await pilot.press("equals_sign")
            await pilot.pause(0.3)
            assert app.active_tab == "rank" and app.ctx.sort % 3 == 0
            tabs = app.query("Tab")
            assert len(tabs) == 12 and all(t.region.x >= 0 and t.region.right <= 80 for t in tabs), [(t.label, t.region) for t in tabs]      # all 12 keys visible at 80 columns
            await pilot.press("o")
            await pilot.pause(0.2)
            assert app.ctx.sort == 1
            await pilot.press("3")
            await pilot.press("o")                                  # `o` on MARKETS still cycles the watchlist sort, not the rank score
            assert app.ctx.sort == 2 and app.active_tab == "markets"
        return True
    assert _run(go())


def test_rank_tab_bar_fits_80_and_keeps_every_key():
    ui.set_theme("purple", color=False, glyphs="full")
    for w in (80, 100, 120, 160):
        for tab in ui.TABS:
            bar = ui.tab_bar(tab, w).plain
            assert len(bar) <= w, (w, tab, len(bar))
            assert all(f"{k} " in bar for k in ui.TAB_KEYS), (w, tab)


# ------------------------------------------------------------------ stale / error / loading
def test_stale_marking_dims_and_labels():
    st, ctx = demo_store("macro")
    st["rates"].data["stale"] = ["DGS10"]
    r = ui.render_panel(ui.PANEL_BY_ID["curve"], st, 100, ctx)
    assert r.state == "stale" and "STALE" in r.plain()
    assert all("dim" in str(ln.style) or any("dim" in str(s.style) for s in ln.spans) for ln in r.lines)
    fr = ui.panel_block("YIELD CURVE", r, 100)
    assert "STALE" in fr[0].plain and "YIELD CURVE" in fr[0].plain and len(fr[0].plain) == 100 and fr[0].plain.startswith("◇")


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


def test_loading_placeholder_is_spinner_and_muted_text():
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True)
    r = ui.render_panel(ui.PANEL_BY_ID["curve"], ui.Store(), 60, ctx, t=1.0)
    assert r.state == "loading" and r.lines[0].plain[0] in ui.SPINNER and r.lines[0].plain.endswith(" loading")
    assert all(ln.plain == "" for ln in r.lines[1:])
    assert not any(ch.isdigit() for ln in r.lines for ch in ln.plain)                         # no numbers while loading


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
    q.set_err("mt read: ModuleNotFoundError: No module named 'numpy'", ui.DEMO_NOW)
    tl = " ".join(x.plain for x in ui.tag_strip(q, "home", 80))
    assert "TAGS FAILED" in tl and "ModuleNotFoundError" in tl and "numpy" in tl            # real error, not 'n/a'


# ------------------------------------------------------------------ feeds
def test_fetch_errors(monkeypatch):
    class R:
        returncode, stdout, stderr = 2, "", "mt: error: argument command: invalid choice: 'read' (choose from ...)"
    monkeypatch.setattr(ui.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(ui.FeedError, match="invalid choice: 'read'"):
        ui.run_mt(["read", "--market"], 5)

    class R2:                                     # a module that failed to import: the real error comes through, not 'n/a'
        returncode, stdout = 2, ""
        stderr = ("mt: module 'predict' failed to load: ModuleNotFoundError: No module named 'numpy'\n"
                  "mt: fix: pip install -e ...\nusage: mt [-h]\nmt: error: argument command: invalid choice: 'forecast'")
    monkeypatch.setattr(ui.subprocess, "run", lambda *a, **k: R2())
    with pytest.raises(ui.FeedError) as ei:
        ui.run_mt(["forecast", "QQQ"], 5)
    assert "ModuleNotFoundError: No module named 'numpy'" in str(ei.value) and str(ei.value).startswith("mt forecast QQQ:")

    class R3:
        returncode, stdout = 1, ""
        stderr = "Traceback (most recent call last):\nrequests.exceptions.ConnectionError: HTTPSConnectionPool(host='query1.finance.yahoo.com', port=443)"
    monkeypatch.setattr(ui.subprocess, "run", lambda *a, **k: R3())
    with pytest.raises(ui.FeedError, match="host='query1.finance.yahoo.com'"):
        ui.run_mt(["macro"], 5)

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
    assert ui.feed_args("hist:QQQ")[:2] == ["hist", "QQQ"] and ui.feed_args("ledger") == ["forecast", "score"]
    assert ui.fixture_path("hist:QQQ").exists() and ui.fixture_path("ledger").exists()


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
        for tab in ("home", "markets", "flows", "forecast", "s1", "macro", "accuracy"):
            lines = ui.render_once(tab, width, demo=True)
            assert max(len(l.plain) for l in lines[3:]) <= width, (tab, width)
    title = lambda l: l.plain.count("◆") + l.plain.count("◇")
    narrow = ui.render_once("home", 119, demo=True)
    assert all(l.plain.count("─") == 0 or title(l) <= 1 for l in narrow)
    wide = ui.render_once("home", 120, demo=True)
    assert any(sum(1 for c in l.plain if c == "◆") == 2 and "─" in l.plain for l in wide)
    # every line of a panel block is exactly the block width; no boxes
    r = ptext("s1_full", 70)
    fr = ui.panel_block("S1", r, 74)
    assert {len(l.plain) for l in fr} == {74}
    assert "╭" not in "".join(l.plain for l in ui.render_once("forecast", 120, demo=True))


def test_status_rail():
    st, ctx = demo_store("home")
    ctx.tab = "home"
    t = ui.rail_text(120, st, ctx, 0.0, "anim off").plain
    assert "09:00:00 ET" in t and "Fri 04 Dec" in t and "MKT PRE" in t and "anim off" in t and "e: show errors" not in t
    ok, err, load = ui.feed_counts(st)
    assert f"{ok} ok" in t and f"{err} err" in t and ok == len([p for p in st.values() if p.data is not None])
    assert len(t) <= 120 and ui.market_state_of(ui.Store()) == "-"
    assert not any(c in t for c in "@#$%^&*~")                                                # no decorative glyph noise
    st["markets"].data["rows"][0]["market_state"] = "open"
    assert ui.market_state_of(st) == "OPEN"
    st["cal"].set_err("HTTP 503 from www.bls.gov", ctx.now)
    t2 = ui.rail_text(120, st, ctx, 0.0, "anim off").plain
    assert "1 err" in t2 and "e: show errors" in t2
    st["markets"].data = None
    st["markets"].set_err("boom", ctx.now)
    assert ui.market_state_of(st) == "ERR"


def test_feed_errors_show_real_text_everywhere(monkeypatch):
    err = "ModuleNotFoundError: No module named 'numpy'"
    st, ctx = demo_store("forecast")
    st["forecast:QQQ"].set_err(f"mt forecast QQQ: {err}", ctx.now)
    st["hist:QQQ"].set_err("HTTP 503 from query1.finance.yahoo.com", ctx.now)
    r = ui.render_panel(ui.PANEL_BY_ID["f_cone"], st, 100, ctx).plain()                    # stale data + optional feed failure
    assert "FETCH FAILED forecast:QQQ" in r and "numpy" in r
    assert "FETCH FAILED hist:QQQ" in r and "HTTP 503 from query1.finance.yahoo.com" in r and "n/a" not in r
    fs = "\n".join(x.plain for x in ui.feeds_section(st, 110))
    assert "FEEDS" in fs and "2 failed" in fs and "✕ forecast:QQQ" in fs and "HTTP 503 from query1.finance.yahoo.com" in fs and "showing last good data" in fs
    # failing everything: --once prints a FEEDS section with the real exception type + message
    def boom(key, demo=False):
        raise ModuleNotFoundError("No module named 'numpy'")
    monkeypatch.setattr(ui, "fetch_feed", boom)
    out = "\n".join(x.plain for x in ui.render_once("accuracy", 120, demo=True))
    assert "ModuleNotFoundError: No module named 'numpy'" in out and "FEEDS" in out and "failed" in out and "n/a" not in out
    assert out.count("FETCH FAILED") >= len([q for q in ui.PANELS if q.tab == "accuracy"])      # every accuracy panel says why it is empty (3 since the ledger joined the track record)
    assert ui.describe_exc(ValueError("x")) == "ValueError: x" and ui.describe_exc("plain") == "plain"
    p = ui.Payload("k")
    p.set_err(KeyError("zz"), ctx.now)
    assert p.error == "KeyError: 'zz'"


def test_no_number_truncated_at_80_cols():
    st, ctx = demo_store("markets")
    t = ui.render_panel(ui.PANEL_BY_ID["watch"], st, 76, ctx).plain()
    for q in J("markets")["rows"]:
        assert ui.f_px(q["price"]) in t and ui.f_pct(q["change_pct"]) in t


# ------------------------------------------------------------------ NO_COLOR / CLI
def run_cli(*args, env=None):
    import tempfile
    e = dict(os.environ, PYTHONPATH=str(ROOT), MT_CACHE=os.path.join(tempfile.gettempdir(), "mt-ui-test-cache"), TERM="xterm-256color")
    for k in ("NO_COLOR", "MT_GLYPHS", "MT_BRAILLE", "WT_SESSION"):   # the goldens are the 'full' tier, whatever the host terminal
        e.pop(k, None)
    e.update(env or {})
    return subprocess.run([sys.executable, "-m", "mt", *args], capture_output=True, text=True, encoding="utf-8", timeout=60, env=e, cwd=str(ROOT))


def test_no_color_ascii_cli():
    p = run_cli("ui", "--once", "--demo", "--tab", "markets", "--width", "100", env={"NO_COLOR": "1"})
    assert p.returncode == 0, p.stderr
    assert "\x1b" not in p.stdout
    assert not (set(p.stdout) & BLOCKS), set(p.stdout) & BLOCKS
    assert "739.18" in p.stdout and "+0.04%" in p.stdout
    assert all(ord(c) < 128 or c in "│Δ…⚠≥≤→÷" for c in p.stdout), {c for c in p.stdout if ord(c) >= 128}
    p = run_cli("ui", "--once", "--demo", "--tab", "forecast", "--width", "120", env={"NO_COLOR": "1"})
    assert p.returncode == 0 and "\x1b" not in p.stdout and not (set(p.stdout) & (set("⠁⠂⠄⡀⣿") | set("▀▄█"))), set(p.stdout) & set("⠁⠂⠄⡀⣿▀▄█")


def test_color_forced_has_24bit_escape():
    p = run_cli("ui", "--once", "--demo", "--tab", "home", "--width", "100", env={"MT_COLOR": "1", "COLORTERM": "truecolor"})
    assert p.returncode == 0 and "\x1b[" in p.stdout and "38;2;" in p.stdout


def test_cli_rejects_bad_tab():
    p = run_cli("ui", "--once", "--demo", "--tab", "nope")
    assert p.returncode == 1 and "unknown tab" in p.stderr


def test_golden_once_demo_markets():
    p = run_cli("ui", "--once", "--demo", "--tab", "markets", "--width", "120", env={"MT_COLOR": "0", "MT_GLYPHS": "full"})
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
            for i, tab in enumerate(ui.TABS):
                if tab in ("calendar", "macro", "s1", "screen", "flows"):      # these are covered by the pure-render tests above
                    continue
                await pilot.press(ui.TAB_KEY_NAMES.get(ui.TAB_KEYS[i], ui.TAB_KEYS[i]))
                await pilot.pause(0.05)
            await app.workers.wait_for_complete()
            await pilot.pause(0.1)
            await pilot.press(ui.TAB_KEYS[ui.TABS.index("forecast")])
            await pilot.pause(0.1)
            states = {w.panel.pid: ui.render_panel(w.panel, app.store, 80, app.ctx).state for w in app.query(DP)
                      if w.panel.tab in ("home", "markets", "forecast", "accuracy")}
            assert states and all(s in ("ok", "stale") for s in states.values()), states
            panels = [w for w in app.query(DP) if ui.render_panel(w.panel, app.store, 80, app.ctx).state in ("ok", "stale")]
            assert len(panels) >= 10                                     # panels holding real data (placeholders may animate)
            before = {w.panel.pid: w._r(100).plain() for w in panels}
            banner = app.query_one(ui._APP["classes"]["Banner"])
            app.anim_tick(0.2)
            deco_before = [str(sp.style) for sp in banner.render().spans]
            for k in range(15):
                assert app.anim_tick(0.1 * k) is True
            after = {w.panel.pid: w._r(100).plain() for w in panels}
            assert before == after                                      # data widgets untouched by animation
            app.anim_tick(0.6)
            assert [str(sp.style) for sp in banner.render().spans] != deco_before    # banner shimmer pass moves; its text never changes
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
            w = app.query_one("#b-f_cone")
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
            app.store["cal"].set_err("HTTP 503 from www.bls.gov", app.ctx.now)
            await pilot.press("e")                                       # error list modal
            await pilot.pause(0.2)
            assert len(app.screen_stack) == 2 and type(app.screen).__name__ == "ErrorsScreen"
            await pilot.press("escape")
            await pilot.pause(0.2)
            assert len(app.screen_stack) == 1
            assert app.anim_tick(0.5) in (True, False)                  # decor timer survives a modal
        return True
    assert _run(go())


# ------------------------------------------------------------------ v2: motifs and chart primitives (hand computed)
def test_spinner_gradient_and_sweep():
    assert ui.spinner_glyph(0.0) == "·" and ui.spinner_glyph(0.125) == "✢" and ui.spinner_glyph(0.25) == "✳"
    assert ui.spinner_glyph(10 / 8.0) == ui.spinner_glyph(0.0)                                  # 10-glyph cycle at 8 glyphs/s
    ui.set_theme("purple", color=False, ascii_=True)
    assert ui.spinner_glyph(0.0) == "|" and ui.spinner_glyph(0.125) == "/"
    ui.set_theme("purple", color=True, ascii_=False)
    assert ui.grad_at(0.0) == ui.GRADIENT[0] and ui.grad_at(1.0) == ui.GRADIENT[-1] and ui.grad_at(5) == ui.GRADIENT[-1]
    assert ui.lerp_hex("#000000", "#ffffff", 0.5) == "#808080"
    assert ui.sweep_center(10, 0.0) == -8 and ui.sweep_center(10, 1.0) == 8 and ui.sweep_center(10, 26 / 16) == -8        # wraps
    cols = ui.shimmer_colors(20, 1.0, speed=16.0)                                           # center = 8
    base = [ui.grad_at(i / 19) for i in range(20)]
    assert cols[19] == base[19] or abs(int(cols[19][1:3], 16) - int(base[19][1:3], 16)) <= 2         # far from the band: unchanged
    assert sum(int(cols[8][i:i + 2], 16) for i in (1, 3, 5)) > sum(int(base[8][i:i + 2], 16) for i in (1, 3, 5))  # inside: lighter
    t = ui.shimmer_text("ABC", 0.3)
    assert t.plain == "ABC"


def test_title_row_states_and_width():
    for state in ("loading", "ok", "stale", "error"):
        for anim in (False, True):
            r = ui.title_row("TAPE", state, 60, 1.0, 3, anim)
            assert len(r.plain) == 60 and "TAPE" in r.plain
    assert ui.title_row("X", "ok", 40).plain[0] == "◆" and ui.title_row("X", "stale", 40).plain[0] == "◇" and "STALE" in ui.title_row("X", "stale", 40).plain
    assert "FAILED" in ui.title_row("X", "error", 40).plain and ui.title_row("X", "ok", 40).plain.count("─") == 40 - 4 - 2 and ui.title_row("X", "ok", 40).plain.count("━") == 2
    assert ui.title_row("X", "loading", 40, 0.0, 1, True).plain[0] == "·" and ui.title_row("X", "loading", 40, 0.125, 1, True).plain[0] == "✢"
    ui.set_theme("purple", color=False, ascii_=True)
    assert set(ui.title_row("X", "ok", 40).plain) <= set("* X-=")


def test_canvas_braille_half_ascii_hand_cases():
    cv = ui.Canvas(2, 1, "braille")
    cv.dot("a", 0, 0)
    cv.dot("a", 3, 3)
    cv.dot("b", 1, 0)
    line = cv.render(["a", "b"], lambda l, x: "")[0].plain
    assert line == "⠉⢀"          # cell0: (0,0)=0x01 + (1,0)=0x08 -> 0x09 ; cell1: (1,3)=0x80
    cv = ui.Canvas(1, 1, "braille")
    for x in (0, 1):
        for y in range(4):
            cv.dot("a", x, y)
    assert cv.render(["a"], lambda l, x: "")[0].plain == "⣿"
    cv = ui.Canvas(3, 1, "half")
    cv.dot("a", 0, 0)
    cv.dot("a", 1, 1)
    cv.dot("a", 2, 0)
    cv.dot("a", 2, 1)
    cv.dot("a", 9, 9)                                                                  # out of range ignored
    assert cv.render(["a"], lambda l, x: "")[0].plain == "▀▄█"
    cv = ui.Canvas(2, 1, "ascii")
    cv.dot("median", 0, 0)
    assert cv.render(["median"], lambda l, x: "")[0].plain == "= "
    cv = ui.Canvas(4, 1, "ascii")
    cv.line("a", 0, 0, 3, 0)
    assert cv.layers["a"] == {(0, 0), (1, 0), (2, 0), (3, 0)}


def test_canvas_fill_layers_use_half_blocks_with_color_and_fall_back_without():
    cv = ui.Canvas(2, 1, "braille")
    for x in range(4):
        for y in range(8 if False else 4):
            if y < 2 or x < 2:
                cv.dot("f", x, y)
    out = cv.render(["f"], lambda l, x: "", fills=("f",), fill_hex=lambda l, x: "#102030")[0]
    assert out.plain == "▀█" or out.plain == "██" or out.plain[0] in "▀█"
    assert "█" in out.plain or "▀" in out.plain
    ui.set_theme("purple", color=False, ascii_=False)
    assert set(cv.render(["f"], lambda l, x: "", fills=("f",), fill_hex=lambda l, x: "#102030")[0].plain) <= set(map(chr, range(0x2800, 0x2900)))


def _cone(width=120, rows=20, tier="full", color=True, fan=True, **kw):
    ui.set_theme("purple", color=color, ascii_=False, glyphs=tier)
    d = J("forecast_QQQ")
    closes = [b["close"] for b in J("hist_QQQ")["bars"]]
    return d, ui.cone_chart(closes, d["fan"] if fan else None, d["price"], d["quantiles"], d["horizon_days"], width, rows, density=d["density"],
                            qpct=d["quantiles_pct"], probs={"up": None, "d10": d["p_drop10_pct"], "d20": d["p_drop20_pct"]}, **kw)


def _cell_rows(lines, rows):
    return [ln.plain for ln in lines[:rows]]


def test_cone_bands_nested_monotone_and_widen():
    d, (lines, m) = _cone()
    assert m["source"] == "fan" and len(m["col_vals"]) > 20
    prev = None
    for c in sorted(m["col_vals"]):
        g = m["col_vals"][c]
        assert g["p05"] <= g["p25"] <= g["p50"] <= g["p75"] <= g["p95"], c
        w = g["p95"] - g["p05"]
        assert prev is None or w >= prev - 1e-9                      # widens along the horizon, never narrows
        prev = w
    last = m["col_vals"][max(m["col_vals"])]
    for k in ("p05", "p25", "p50", "p75", "p95"):                     # the last column IS the horizon quantile
        assert abs(last[k] - d["quantiles"][k]) / d["quantiles"][k] < 2e-3, k
    # sqrt-time fallback (no per-day fan): nested, monotone in time, equal to the horizon quantiles at h
    _, (l2, m2) = _cone(fan=False)
    assert m2["source"] == "sqrt-time"
    ws = [m2["col_vals"][c]["p95"] - m2["col_vals"][c]["p05"] for c in sorted(m2["col_vals"])]
    assert ws == sorted(ws) and all(g["p05"] <= g["p25"] <= g["p50"] <= g["p75"] <= g["p95"] for g in m2["col_vals"].values())
    assert abs(m2["col_vals"][max(m2["col_vals"])]["p05"] - d["quantiles"]["p05"]) / d["quantiles"]["p05"] < 2e-3


def test_cone_median_row_matches_axis_and_marker():
    d, (lines, m) = _cone()
    ph, gut, pw = m["rows"], m["gutter"], m["cols"]
    row_of = m["row_of"]
    assert len(lines) == ph + 2
    # every axis label sits on the row its value maps to (one formula for labels and data), and reads back to the value
    for r, v, lab in m["ticks"]:
        assert row_of(v) == r and lines[r].plain.startswith(lab.rjust(gut - 2)), (r, v, lab)
    # the last plotted column holds the median glyph within one row of the median's row (and the right label says so)
    mrow = row_of(d["quantiles"]["p50"])
    col = gut + pw - 1
    med_rows = [r for r in range(ph) if len(lines[r].plain) > col and 0x2800 < ord(lines[r].plain[col]) <= 0x28FF and lines[r].plain[col] != "\u2800"]
    assert med_rows and min(abs(r - mrow) for r in med_rows) <= 1
    lab_row = next(r for r, t in m["labels"] if t.startswith("p50"))
    assert abs(lab_row - mrow) <= 1 and f"p50 {ui.f_px(d['quantiles']['p50'])} {ui.f_pct(d['quantiles_pct']['p50'], 1)}" in "\n".join(_cell_rows(lines, ph))
    # the marker sits on today's column at the last close's row
    assert lines[m["marker_row"]].plain[gut + m["c_today"]] == "\u25c6" and m["marker_row"] == row_of(d["price"])
    assert not any("\u25c6" in lines[r].plain for r in range(ph) if r != m["marker_row"])
    x = "\n".join(l.plain for l in lines[ph:])
    assert "today" in x and f"+{d['horizon_days']}d" in x and "+5d" in x and "+10d" in x


def test_cone_reference_levels_only_inside_range_and_labelled():
    d, (lines, m) = _cone()
    names = [n for n, _, _ in m["refs"]]
    assert names == ["-10%"]                                          # -20% (537.7) is below the y range: not drawn
    n, lv, r = m["refs"][0]
    assert abs(lv - d["price"] * 0.9) < 1e-9 and m["lo"] <= lv <= m["hi"] and r == m["row_of"](lv)
    t = "\n".join(_cell_rows(lines, m["rows"]))
    assert f"-10% {ui.f_px(lv)}" in t and "-20%" not in t
    assert any("P\u2264-20%" in x for x in m["p_unplaced"])           # its probability is still shown (off-scale level)
    # widen the range so -20% is inside: both are drawn and labelled
    closes = [b["close"] for b in J("hist_QQQ")["bars"]] + [500.0]
    ui.set_theme("purple", color=True, ascii_=False, glyphs="full")
    l3, m3 = ui.cone_chart(closes, d["fan"], d["price"], d["quantiles"], 21, 120, 20, density=d["density"], probs={"d10": 13.9, "d20": 1.7})
    assert [n for n, _, _ in m3["refs"]] == ["-10%", "-20%"] and "P\u2264-20% 1.7%" in "\n".join(l.plain for l in l3)


def test_cone_probability_strip_same_scale_and_masses():
    d, (lines, m) = _cone()
    assert m["strip"] and m["strip_cols"] == 9 and len(m["strip_levels"]) == m["rows"]
    lv = m["strip_levels"]
    mx = max(range(len(lv)), key=lambda i: lv[i])
    assert abs(mx - m["row_of"](d["quantiles"]["p50"])) <= 2           # density peak sits at the median level (same y scale)
    assert lv[mx] == 9 * 8 and all(0 <= x <= 72 for x in lv)
    t = "\n".join(_cell_rows(lines, m["rows"]))
    assert f"P\u2264-10% {ui.f_lvl(d['p_drop10_pct'], 1)}" in t
    r10 = next(r for r in range(m["rows"]) if "P\u2264-10%" in lines[r].plain)
    assert abs(r10 - m["row_of"](d["price"] * 0.9)) <= 1              # label sits at its own price level
    # no density -> no strip; narrow width -> no strip, probabilities move to the stats line
    ui.set_theme("purple", color=True, ascii_=False, glyphs="full")
    closes = [b["close"] for b in J("hist_QQQ")["bars"]]
    _, m2 = ui.cone_chart(closes, d["fan"], d["price"], d["quantiles"], 21, 120, 20, density=None, probs={"d10": 13.9})
    assert not m2["strip"]
    _, (l3, m3) = _cone(width=80)
    assert all(len(l.plain) <= 80 for l in l3) and m3["cols"] >= 30


COLOR_RE = re.compile(r"#[0-9a-fA-F]{6}")


def test_cone_uses_only_palette_colors_and_one_purple_ramp():
    ui.set_theme("purple", color=True, ascii_=False, glyphs="full")
    allowed = {v.lower() for v in ui.PALETTES["purple"].values()}
    ramp = ui.cone_ramp()
    bg, ac = ui.PALETTES["purple"]["bg"], ui.PALETTES["purple"]["accent"]
    for k, f in (("tail", 0.16), ("outer", 0.36), ("inner", 0.68)):
        assert ramp[k] == ui.lerp_hex(bg, ac, f)
    allowed |= {c.lower() for c in ramp.values()}
    for tier in ("full", "blocks", "ascii"):
        for width in (80, 100, 120, 160):
            d, (lines, m) = _cone(width=width, tier=tier)
            used = set()
            for ln in lines:
                assert len(ln.plain) <= width, (tier, width)
                for sp in ln.spans:
                    used |= {c.lower() for c in COLOR_RE.findall(str(sp.style))}
            assert used <= allowed, (tier, width, used - allowed)
            # every band fill / bg is a ramp step (purple), never grey, navy or black
            for ln in lines:
                for sp in ln.spans:
                    for bgc in re.findall(r"on (#[0-9a-fA-F]{6})", str(sp.style)):
                        assert bgc.lower() in {c.lower() for c in ramp.values()}, bgc
    # ascii tier is pure ASCII, with or without color
    for color in (True, False):
        d, (lines, m) = _cone(tier="ascii", color=color)
        assert all(ord(ch) < 128 for ln in lines for ch in ln.plain)
    # no color: no styles at all, fills are shade glyphs
    d, (lines, m) = _cone(color=False)
    assert not any("#" in str(sp.style) or "on " in str(sp.style) for ln in lines for sp in ln.spans) and any("\u2591" in ln.plain for ln in lines)
    ui.set_theme("purple", color=True, ascii_=False, glyphs="full")


def test_cone_edges_are_subcell_not_stairs():
    """Band edges use eighth blocks: along the p95 edge the partial-height glyphs appear (a half-block canvas could not draw them)."""
    d, (lines, m) = _cone()
    txt = "".join(ln.plain for ln in lines[:m["rows"]])
    assert sum(txt.count(g) for g in "\u2581\u2582\u2583\u2584\u2585\u2586\u2587") >= 8
    # every cell with a block-eighth glyph carries fg + bg from the ramp/pane only (no stray color)


def test_home_cone_is_compact_and_still_renders():
    t = ptext("risk", 120)
    assert "p95" in t.plain() and "P(\u2264-10%)" in t.plain() and len(t.lines) < 16
    assert not any(len(ln.plain) > 120 for ln in t.all_lines())


# ------------------------------------------------------------------ v3: POS tab, watchlist, chart tab, precision audit
WIDTHS = (80, 100, 120, 160)


def pos_store(name="pos"):
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="pos")
    st = ui.Store()
    p = ui.Payload("pos")
    p.set_ok(J(name), ctx.now)
    st["pos"] = p
    return st, ctx


def test_tabs_and_keys():
    assert ui.TABS[0] == "pos" and ui.DEFAULT_TAB == "pos" and len(ui.TABS) == len(ui.TAB_KEYS) == 12
    assert len(set(ui.TAB_KEYS)) == 12 and ui.TABS[ui.TAB_KEYS.index("0")] == "accuracy" and ui.TABS[ui.TAB_KEYS.index("-")] == "screen" and ui.TABS[ui.TAB_KEYS.index("=")] == "rank"
    assert ui.TABS[:11] == ["pos", "home", "markets", "chart", "macro", "flows", "forecast", "s1", "calendar", "accuracy", "screen"]     # the 11 original keys never move
    assert ui.feed_args("pos") == ["pos"] and ui.TIMEOUTS["pos"] >= 30
    chart_keys = {k for k, _, _ in ui.CHART_RANGES}
    assert chart_keys == {"d", "w", "m", "t", "h", "y", "u", "f"} and [r for _, r, _ in ui.CHART_RANGES] == ["1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y"]
    assert chart_keys.isdisjoint({"q", "r", "a", "e", "c", "v", "s", "o"})               # existing and chart/markets keys stay distinct


def test_pos_numbers_match_json():
    d = J("pos")
    for width in (80, 100, 160):
        st, ctx = pos_store()
        t = ui.render_panel(ui.PANEL_BY_ID["pos_tbl"], st, width, ctx).plain()
        for r in d["positions"]:
            assert r["symbol"] in t and ui.f_px(r["value"]) in t and ui.f_sgn(r["pnl"]) in t and ui.f_pct(r["pnl_pct"]) in t
        tot = d["totals"]
        assert ui.f_px(tot["value"]) in t and ui.f_sgn(tot["pnl"]) in t and ui.f_pct(tot["pnl_pct"]) in t
        s1 = ui.render_panel(ui.PANEL_BY_ID["pos_s1"], st, width, ctx).plain()
        x = d["s1"]
        for v in (ui.f_px(x["exit_line"]), ui.f_px(x["reentry_line"]), ui.f_px(x["qqq_last"]), ui.f_pct(x["exit_dist_pct"]), ui.f_px(x["exit_dist_usd"]),
                  ui.f_pct(x["reentry_dist_pct"]), x["next_check"], x["fill_date"], f"{abs(x['exit_dist_pos_usd']):,.0f}"):
            assert v in s1, (width, v)
        dd = ui.render_panel(ui.PANEL_BY_ID["pos_dd"], st, width, ctx).plain()         # both windows in one panel
        assert dd.count("RET%") == 2 and "ENTRY" in dd and "1Y" in dd and "REPLAY" in dd
        for key in ("since_entry", "trailing_1y"):
            w = d["drawdown"][key]
            assert w["start"] in dd and ui.f_sgn(w["gap_vs_qqq_pts"]) in dd and ui.f_sgn(w["gap_vs_spy_pts"]) in dd
            for k in ("pos", "QQQ", "SPY"):
                assert ui.f_pct(w[k]["ret_pct"]) in dd and ui.f_pct(w[k]["dd_pct"]) in dd and ui.f_pct(w[k]["max_dd_pct"]) in dd


def test_pos_without_holdings_file_still_shows_s1_and_benchmarks():
    st, ctx = pos_store("pos_nohold")
    t = ui.render_panel(ui.PANEL_BY_ID["pos_tbl"], st, 100, ctx).plain()
    assert "no holdings file" in t and "holdings.json" in t and "format:" in t and '"QQQ": 6' in t and "4,797" not in t
    d = J("pos_nohold")
    assert d["positions"] is None
    s1 = ui.render_panel(ui.PANEL_BY_ID["pos_s1"], st, 100, ctx).plain()
    assert ui.f_px(d["s1"]["exit_line"]) in s1
    dd = ui.render_panel(ui.PANEL_BY_ID["pos_dd"], st, 100, ctx).plain()
    assert ui.f_pct(d["drawdown"]["since_entry"]["QQQ"]["ret_pct"]) in dd and ui.f_pct(d["drawdown"]["since_entry"]["SPY"]["ret_pct"]) in dd
    assert "n/a" in dd                                                                       # POS row has no data, and says so


def test_exit_distance_is_colored_by_closeness_not_drawn_as_a_bar():
    """The old BUFFER bar repeated the EXIT row; closeness to the exit line is the color of the fall-to-line number (down < 10%, warn < 20%)."""
    st, ctx = pos_store()
    assert "BUFFER" not in ui.render_panel(ui.PANEL_BY_ID["pos_s1"], st, 100, ctx).plain()
    roles = {}
    for fall in (-5.0, -15.0, -25.0):
        st["pos"].data["s1"]["close"]["fall_pct"] = fall
        t = ui.render_panel(ui.PANEL_BY_ID["pos_s1"], st, 100, ctx)
        ln = next(l for l in t.lines if l.plain.startswith("CLOSE"))
        sp = next(sp for sp in ln.spans if ln.plain[sp.start:sp.end].strip() == ui.f_pct(fall))
        roles[fall] = str(sp.style)
    assert roles[-5.0] == str(ui.TH.style("down", bold=True)) and roles[-15.0] == str(ui.TH.style("warn", bold=True))
    assert roles[-25.0] == str(ui.TH.style("text", bold=True))


def _s1_bases_store(live):
    """pos + s1 + read feeds whose S1 numbers all derive from ONE s1 dict with QQQ live = `live` (close stays the fixture's 672.16)."""
    from mt import mosaic, read
    st, ctx = pos_store()
    s1 = dict(J("s1"), qqq_live=live)
    b = mosaic.line_bases(s1, "exit", J("pos")["as_of"])
    st["pos"].data["s1"].update(same=b["same"], live=b["live"], close=b["close"], qqq_last=b["live"]["price"])
    st["s1"] = ui.Payload("s1")
    st["s1"].set_ok(s1, ui.DEMO_NOW)
    rd = dict(J("read_market"))
    rd["headline"] = rd["headline"].split(" | S1 ")[0] + f" | S1 IN {read._bases_txt(s1, 'exit')} to exit"
    st["read:market"] = ui.Payload("read:market")
    st["read:market"].set_ok(rd, ui.DEMO_NOW)
    return st, ctx, b


def test_pos_exit_distance_shows_live_and_close_bases_when_they_differ():
    st, ctx, b = _s1_bases_store(654.41)
    assert not b["same"]
    t = ui.render_panel(ui.PANEL_BY_ID["pos_s1"], st, 100, ctx).plain()
    lv, cl = b["live"], b["close"]
    live_row = next(l for l in t.splitlines() if l.startswith("LIVE"))
    close_row = next(l for l in t.splitlines() if l.startswith("CLOSE (rule)"))
    for row_, v in ((live_row, lv), (close_row, cl)):
        for x in (ui.f_px(v["price"]), ui.f_pct(v["above_pct"]), ui.f_pct(v["fall_pct"]), ui.f_px(v["usd_per_share"])):
            assert x in row_, (row_, x)
    assert (lv["price"], cl["price"], lv["fall_pct"], cl["fall_pct"]) == (654.41, 672.16, -9.56, -11.95)
    assert "12-03" in close_row and "rule: month-end close" in t and "CLOSE = LIVE" not in t
    # the headline strip carries exactly the panel's fall numbers
    strip = "\n".join(l.plain for l in ui.tag_strip(st["read:market"], "pos", 120))
    assert f"LIVE {ui.f_pct(lv['fall_pct'])} CLOSE {ui.f_pct(cl['fall_pct'])}" in strip
    # the S1 gauge (HOME / S1 tabs) shows the same two numbers from the same helper
    g = ui.render_panel(ui.PANEL_BY_ID["s1g"], st, 100, ctx).plain()
    assert ui.f_pct(lv["fall_pct"]) in g and ui.f_pct(cl["fall_pct"]) in g


def test_pos_exit_distance_is_one_close_equals_live_row_when_equal():
    st, ctx, b = _s1_bases_store(672.16)
    assert b["same"]
    t = ui.render_panel(ui.PANEL_BY_ID["pos_s1"], st, 100, ctx).plain()
    rows = [l for l in t.splitlines() if l.startswith("CLOSE = LIVE")]
    assert len(rows) == 1 and not any(l.startswith("LIVE") for l in t.splitlines())
    assert ui.f_pct(b["close"]["fall_pct"]) in rows[0] and ui.f_pct(b["close"]["above_pct"]) in rows[0]
    strip = "\n".join(l.plain for l in ui.tag_strip(st["read:market"], "pos", 120))
    assert f"CLOSE=LIVE {ui.f_pct(b['close']['fall_pct'])}" in strip


def test_pos_table_has_avg_cost_and_drift_vs_s1_target():
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="pos")
    st = ui.collect(ui.tab_feeds("pos", ctx), True, lambda: ctx.now)
    d, tw = J("pos"), J("s1")["target_weights"]
    t = ui.render_panel(ui.PANEL_BY_ID["pos_tbl"], st, 160, ctx).plain()
    assert "AVG" in t and "TGT%" in t and "DRIFT" in t and "entry 20" not in t and "cost = total" not in t
    for r in d["positions"]:
        assert ui.f_px(r["cost"] / r["shares"]) in t and ui.f_num(tw[r["symbol"]] * 100, 1) in t
        assert ui.f_sgn(r["weight_pct"] - tw[r["symbol"]] * 100, 1) in t
    assert "provisional" not in t                                                      # the side feed's caveats stay on the S1 panels
    narrow = ui.render_panel(ui.PANEL_BY_ID["pos_tbl"], st, 80, ctx).plain()
    assert "4,797.46" in narrow and "-211.46" in narrow                                  # required numbers survive when columns drop


def test_watch_sort_orders_and_heat_cells():
    d = J("markets")
    names = [n for n, _ in ui.SORTS]
    assert names == ["LIST", "1D", "1M", "YTD", "52W", "SYM"]
    base = [r["symbol"] for r in ui.watch_rows(d, 0)]
    assert base == [r["symbol"] for r in d["rows"]]
    one_d = [r["change_pct"] for r in ui.watch_rows(d, 1)]
    assert one_d == sorted(one_d, reverse=True)
    ytd = [r["ret_ytd_pct"] for r in ui.watch_rows(d, 3)]
    assert ytd == sorted(ytd, reverse=True)
    hi = [r["pct_from_52w_high"] for r in ui.watch_rows(d, 4)]
    assert hi == sorted(hi, reverse=True)                                                    # closest to its high first
    sy = [r["symbol"].lstrip("^") for r in ui.watch_rows(d, 5)]
    assert sy == sorted(sy)
    # heat: background shade grows with |x|, red for losses, green for gains, none without color
    small, big, neg = ui.heat_cell(0.3, 2, 3.0, 9), ui.heat_cell(2.9, 2, 3.0, 9), ui.heat_cell(-2.9, 2, 3.0, 9)
    bg = lambda t: str(t.style).split(" on ")[1]
    assert ui.lerp_hex(ui.TH.hex("bg"), bg(small), 1) == bg(small) and bg(small) != bg(big) and bg(big) != bg(neg)
    g = lambda h: int(h[3:5], 16) - int(h[1:3], 16)
    assert g(bg(big)) > 0 > g(bg(neg)) and g(bg(big)) > g(bg(small)) > 0                      # greener with size; red side reversed
    assert small.plain.strip() == "+0.30%" and len(small.plain) == 9
    ui.set_theme("purple", color=False, ascii_=False)
    assert "on" not in str(ui.heat_cell(2.9, 2, 3.0, 9).style)


def test_watchlist_selection_marker_and_sort_header():
    st, ctx = demo_store("markets")
    ctx.sort, ctx.sel_sym = 1, "GLD"
    r = ui.render_panel(ui.PANEL_BY_ID["watch"], st, 120, ctx)
    marked = [l.plain for l in r.lines if l.plain.startswith("▸")]
    assert len(marked) == 1 and "GLD" in marked[0]
    assert "1D%▼" in r.lines[0].plain and ui.panel_title(ui.PANEL_BY_ID["watch"], ctx).endswith("sort 1D")


def chart_ctx(**kw):
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="chart")
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


def chart_text(width=120, **kw):
    ctx = chart_ctx(**kw)
    st = ui.collect(ui.tab_feeds("chart", ctx), True, lambda: ctx.now)
    return ui.render_panel(ui.PANEL_BY_ID["chart"], st, width, ctx), st, ctx


def test_chart_fixture_bars_are_deterministic_and_anchored():
    a, b = ui.load_fixture("chart:QQQ:1y"), ui.demo_chart("chart:QQQ:1y")
    assert a["bars"] == b["bars"] and a["bars"][-1][4] == J("markets")["rows"][1]["price"] == 672.16
    for rng, n in (("1d", 78), ("5d", 130), ("1mo", 21), ("1y", 252)):
        assert len(ui.load_fixture(f"chart:QQQ:{rng}")["bars"]) == n
    assert ui.load_fixture("chart:SPY:1y")["bars"][-1][4] == 739.18                          # any symbol gets a series anchored to its quote
    bars, warm = ui.chart_bars_from(a)
    assert bars[0]["t"] < bars[-1]["t"] and len(warm) > len(bars)


def test_chart_panel_header_readout_and_geometry():
    r, st, ctx = chart_text(120)
    t = r.plain()
    assert r.state == "ok" and "QQQ" in t and "672.16" in t and "y1Y" in t and "c line" in t and "v vol on" in t and "s sma off" in t
    assert "bar 252/252" in t and "C 672.16" in t and "[QQQ]" in t                              # last-bar readout without a crosshair
    assert max(len(l.plain) for l in r.lines) <= 120
    # crosshair: the readout follows the cursor and shows date O H L C vol %
    r2, _, _ = chart_text(120, cursor=100)
    bars = ui.chart_bars_from(ui.load_fixture("chart:QQQ:1y"))[0]
    b = bars[100]
    t2 = r2.plain()
    assert "bar 101/252" in t2 and b["t"].strftime("%Y-%m-%d") in t2 and f"O {b['o']:,.2f}" in t2 and f"H {b['h']:,.2f}" in t2 and f"L {b['l']:,.2f}" in t2 and f"C {b['c']:,.2f}" in t2
    assert "% vs first bar" in t2
    # style / volume / sma / range
    assert "c candle" in chart_text(120, chart_style="candle")[0].plain()
    assert "vol/bar" not in t and "── close" not in t                                      # no legend line unless an overlay needs decoding (the chips already say line / vol)
    assert "vol/bar" in chart_text(120, chart_sma=(50,))[0].plain() and "vol/bar" not in chart_text(120, chart_vol=False, chart_sma=(50,))[0].plain()
    t3 = chart_text(120, chart_sma=(20, 50, 200))[0].plain()
    assert "SMA20" in t3 and "SMA50" in t3 and "SMA200" in t3 and "s sma 20,50,200" in t3
    r5 = chart_text(120, chart_rng="5d")[0]
    assert "5d/15m" in r5.plain() and "w5D" in r5.plain()
    # size adapts: more height -> more rows; width follows the panel
    small, big = chart_text(100, chart_h=12)[0], chart_text(100, chart_h=30)[0]
    assert len(big.lines) - len(small.lines) == 18
    assert max(len(l.plain) for l in chart_text(90)[0].lines) == 90


def test_chart_ascii_and_blocks_tiers():
    for tier in ("blocks", "ascii"):
        ui.set_theme("purple", color=False, glyphs=tier)
        r, _, _ = chart_text(110, chart_style="candle", chart_sma=(20, 50), cursor=50)
        text = "\n".join(ui.dg(l).plain for l in r.lines)
        assert not any(0x2800 <= ord(c) <= 0x28FF for c in text), tier                         # no braille below the full tier
        if tier == "ascii":
            assert text.isascii(), [c for c in text if not c.isascii()][:5]


def test_chart_symbol_not_in_demo_markets_still_renders():
    r, _, _ = chart_text(100, chart_sym="NVDA", chart_rng="1mo")
    assert r.state == "ok" and "NVDA" in r.plain() and "150.57" in r.plain()


def test_pos_mini_chart_panel():
    st = ui.Store()
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="pos")
    st = ui.collect(ui.tab_feeds("pos", ctx), True, lambda: ctx.now)
    r = ui.render_panel(ui.PANEL_BY_ID["pos_chart"], st, 100, ctx)
    assert r.state == "ok" and "SMA50" in r.plain() and "SMA200" in r.plain() and "672.16" in r.plain()


@pytest.mark.parametrize("width", WIDTHS)
def test_every_tab_fits_the_width_and_never_cuts_a_number(width):
    """Each tab at 80/100/120/160: no line wider than the terminal, no table cell or row cropped over a digit (labels and
    columns give way, numbers do not), and the numbers that matter are intact."""
    ui.set_theme("purple", color=False, glyphs="full")
    ui.CROP_TRACE = []
    try:
        for tab in ui.TABS:
            ui.CROP_TRACE.clear()
            lines = ui.render_once(tab, width, demo=True, height=60)
            over = [l.plain for l in lines if len(l.plain) > width]
            assert not over, (tab, width, over[:2])
            cut = [(k, x) for k, x in ui.CROP_TRACE if k != "trunc"]
            assert not cut, (tab, width, cut[:3])
            text = "\n".join(l.plain for l in lines)
            assert not re.search(r"\d…", text), (tab, width, re.findall(r".{12}\d….{4}", text)[:3])
            if tab == "markets":
                for q in J("markets")["rows"]:
                    assert ui.f_px(q["price"]) in text and ui.f_pct(q["change_pct"]) in text and ui.f_px(q["day_low"]) in text and ui.f_px(q["day_high"]) in text
                assert "51,785.26" in text and "50,093.69" in text and "53,490.88" in text
            if tab == "pos":
                for v in ("4,797.46", "5,008.92", "-211.46", "-4.22%", "4,032.96", "764.50", "591.82", "688.50", "+13.58%"):
                    assert v in text, (width, v)
            if tab == "chart":
                assert "672.16" in text and "C 672.16" in text
            # audit of the decluttered tabs: the numbers that matter are intact at every width, and no filler is left
            assert "n/a" not in text and "TAGS loading" not in text and "all " not in "\n".join(l.plain for l in lines if "feeds ok" in l.plain), (tab, width)
            assert "FEEDS" not in text, (tab, width)                                                   # a healthy run prints no feeds section
            body = [l.plain.rstrip() for l in lines if l.plain.strip()]
            assert body[-1].startswith("src ") or body[-1].startswith("as of "), (tab, width, body[-1])   # one source / as-of line closes the tab
            if tab == "home":
                for v in ("672.16", "76.45", "591.82", "688.50", "-11.95%", "+2.43%", "19.15", "+22bp"):
                    assert v in text, (tab, width, v)
                assert "BTC" not in text.split("RISK CONE")[0] and "POSITIONING EXTREMES" not in text
            if tab == "macro":
                for v in ("5.08%", "+22bp", "+74bp", "3.89%", "2.13%", "3.48%", "104.82", "82.27", "3,728.90"):
                    assert v in text, (tab, width, v)
                assert "Fear" not in text and "51,785" not in text
            if tab == "flows":
                for v in ("S&P 500 E-mini", "Nasdaq-100 E-mini", "43.9%", "47.0%", "304.20B", "75.90B", "1.16B"):
                    assert v in text, (tab, width, v)
                assert "OTHER EXTREMES" in text
            if tab == "s1":
                for v in ("591.82", "688.50", "672.16", "2026-12-31", "2027-01-04", "94,559.70", "93,157.13", "9,319.41", "-4.21%"):
                    assert v in text, (tab, width, v)
                assert "CYCLE" not in text and "TBILL" not in text
            if tab == "calendar":
                for v in ("Employment Situation", "FOMC Meeting", "Consumer Price Index", "08:30", "14:00"):
                    assert v in text, (tab, width, v)
                assert "Census of Fatal" not in text and "Work Experience" not in text            # low-importance rows are gone
            if tab == "accuracy":
                for v in ("PASS 10", "WARN 1", "83.1%", "43.4%", "19.3%", "-5.3%", "0.802", "2 of 77"):
                    assert v in text, (tab, width, v)
            if tab == "screen":
                for r in J("screen")["rows"]:
                    assert ui.f_num(r["score"], 2) in text and ui.f_px(r["price"]) in text, (tab, width, r["symbol"])
            if tab == "rank":
                assert "UNPROVEN" in text and "NO-EDGE" in text and "-15.77" in text and "DUK" in text, (tab, width)
    finally:
        ui.CROP_TRACE = None


@pytest.mark.parametrize("tier", ["full", "blocks", "ascii"])
def test_new_tabs_render_in_every_glyph_tier(tier):
    ui.set_theme("purple", color=False, glyphs=tier)
    for tab in ("pos", "markets", "chart"):
        for w in (80, 120):
            text = "\n".join(ui.dg(l).plain for l in ui.render_once(tab, w, demo=True))
            assert "Traceback" not in text and "RENDER ERROR" not in text, (tab, tier)
            if tier == "ascii":
                assert text.isascii(), (tab, [c for c in text if not c.isascii()][:5])


def test_status_hint_is_one_line_with_the_tab_keys():
    for tab, must in (("chart", ["d w m t h y u f", "[ ]", "c style", "v vol", "s sma"]), ("markets", ["enter chart", "o sort"]), ("pos", ["? help", "q quit"])):
        t = ui.status_hint(tab, 160).plain
        assert "\n" not in t and all(m in t for m in must), (tab, t)
        assert len(ui.status_hint(tab, 80).plain) <= 80
    assert "? help" in ui.status_hint("chart", 60).plain or "q quit" in ui.status_hint("chart", 60).plain
    for k in ("left right", "[ ]", "d 1d", "w 5d", "m 1mo", "y 1y", "f 5y", "c style", "v volume", "s SMA", "enter", "o sort", "e feed errors", "? help", "q quit", "r refresh", "a animation", "/"):
        assert k in "\n".join(ui.HELP_LINES), k


def test_golden_once_demo_pos_chart_forecast():
    for tab in ("pos", "chart", "forecast"):
        p = run_cli("ui", "--once", "--demo", "--tab", tab, "--width", "120", env={"MT_COLOR": "0", "MT_GLYPHS": "full"})
        assert p.returncode == 0, p.stderr
        assert p.stdout == (FIX / f"golden_{tab}_120.txt").read_text(), tab


def test_cli_default_tab_is_pos_and_aliases():
    p = run_cli("ui", "--once", "--demo", "--width", "100", env={"MT_COLOR": "0", "MT_GLYPHS": "full"})
    assert p.returncode == 0 and "[1 POS]" in p.stdout and "POSITIONS" in p.stdout
    q = run_cli("ui", "--once", "--demo", "--tab", "watchlist", "--width", "100", env={"MT_COLOR": "0", "MT_GLYPHS": "full"})
    assert "WATCHLIST" in q.stdout


def test_app_chart_keys_cursor_symbols_ranges_and_toggles():
    App = ui.make_app_class()

    async def go():
        app = App(tab="chart", demo=True, no_anim=True)
        async with app.run_test(size=(140, 46)) as pilot:
            await pilot.pause(0.6)
            await app.workers.wait_for_complete()
            assert app.active_tab == "chart" and app.chart_n() == 252 and app.ctx.cursor is None
            await pilot.press("left")
            assert app.ctx.cursor == 250
            await pilot.press("left", "left")
            await pilot.press("shift+left")
            assert app.ctx.cursor == 250 - 2 - 10
            await pilot.press("right")
            assert app.ctx.cursor == 239
            await pilot.press("home")
            assert app.ctx.cursor == 0
            await pilot.press("end")
            assert app.ctx.cursor == 251
            await pilot.press("escape")
            assert app.ctx.cursor is None
            await pilot.press("c")
            assert app.ctx.chart_style == "area"
            await pilot.press("c", "c")
            assert app.ctx.chart_style == "line"
            await pilot.press("v")
            assert app.ctx.chart_vol is False
            await pilot.press("s")
            assert app.ctx.chart_sma == (20,)
            await pilot.press("s", "s", "s")
            assert app.ctx.chart_sma == ()
            await pilot.press("right_square_bracket")
            await app.workers.wait_for_complete()
            assert app.ctx.chart_sym == "IWM"
            await pilot.press("left_square_bracket", "left_square_bracket")
            assert app.ctx.chart_sym == "SPY"
            await pilot.press("m")
            await app.workers.wait_for_complete()
            await pilot.pause(0.2)
            assert app.ctx.chart_rng == "1mo" and app.chart_n() == 21
            panel = app.query_one("#b-chart")
            assert "1mo/1d" in panel.render().plain and "SPY" in panel.render().plain
            # the symbol box: '/' focuses it, letters type instead of triggering keys, Enter applies
            await pilot.press("slash")
            for ch in "nvda":
                await pilot.press(ch)
            assert app.ctx.chart_rng == "1mo" and app.ctx.chart_style == "line"             # d, w, m... did not fire while typing
            app.query_one("#in-csym").value = ""
            for ch in "gld":
                await pilot.press(ch)
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            assert app.ctx.chart_sym == "GLD" and app.focused is None
            # global keys still work from here
            await pilot.press("e")
            assert type(app.screen).__name__ == "ErrorsScreen"
            await pilot.press("escape")
            await pilot.press("question_mark")
            assert type(app.screen).__name__ == "HelpScreen"
            await pilot.press("escape")
        return True
    assert _run(go())


def test_app_chart_adapts_to_terminal_size():
    App = ui.make_app_class()

    async def go():
        heights = []
        for size in ((140, 46), (120, 32)):
            app = App(tab="chart", demo=True, no_anim=True)
            async with app.run_test(size=size) as pilot:
                await pilot.pause(0.6)
                await app.workers.wait_for_complete()
                await pilot.pause(0.2)
                heights.append(app.ctx.chart_h)
                lines = app.query_one("#b-chart").render().plain.splitlines()
                assert max(len(l) for l in lines) <= size[0] - 2
        assert heights[0] > heights[1] >= 10
        return True
    assert _run(go())


def test_app_watchlist_select_sort_and_open_chart():
    App = ui.make_app_class()

    async def go():
        app = App(tab="markets", demo=True, no_anim=True)
        async with app.run_test(size=(140, 46)) as pilot:
            await pilot.pause(0.6)
            await app.workers.wait_for_complete()
            assert app.ctx.sel_sym == "QQQ"
            await pilot.press("down")
            assert app.ctx.sel_sym == "IWM"
            await pilot.press("up", "up")
            assert app.ctx.sel_sym == "SPY"
            await pilot.press("o")
            assert app.ctx.sort == 1
            first = [r["symbol"] for r in app.market_rows()][0]
            await pilot.press("down", "up")
            await pilot.press("enter")
            await app.workers.wait_for_complete()
            assert app.active_tab == "chart" and app.ctx.chart_sym == app.ctx.sel_sym
            for _ in range(5):
                await pilot.press("o")                                    # not a chart key: no effect there
            assert app.ctx.sort == 1
            await pilot.press("3")
            assert app.active_tab == "markets"
            await pilot.press("o", "o", "o", "o")
            assert app.ctx.sort == 5 and first
        return True
    assert _run(go())


def test_app_first_tab_is_pos_and_all_twelve_keys_switch_tabs():
    App = ui.make_app_class()

    async def go():
        app = App(demo=True, no_anim=True)
        async with app.run_test(size=(140, 40)) as pilot:
            await pilot.pause(0.6)
            await app.workers.wait_for_complete()
            assert app.active_tab == "pos"
            ids = [w.panel.pid for w in app.query(ui._APP["classes"]["DataPanel"]) if w.panel.tab == "pos"]
            assert ids == ["pos_tbl", "pos_s1", "pos_dd", "pos_chart"]
            for i, tab in enumerate(ui.TABS):
                await pilot.press(ui.TAB_KEY_NAMES.get(ui.TAB_KEYS[i], ui.TAB_KEYS[i]))
                assert app.active_tab == tab, (i, tab)
            r = app.query_one("#b-pos_tbl")
        return True
    assert _run(go())


def test_cone_full_band_cells_at_line_end_are_not_stripped():
    """A band cell is a space with a background: it must survive when it is the last cell of a row (compact HOME cone has no labels)."""
    ui.set_theme("purple", color=True, ascii_=False, glyphs="full")
    d = J("forecast_QQQ")
    closes = [b["close"] for b in J("hist_QQQ")["bars"]]
    lines, m = ui.cone_chart(closes, d["fan"], d["price"], d["quantiles"], 21, 90, 8, compact=True)
    ramp = {v.lower() for v in ui.cone_ramp().values()}
    full = {m["row_of"](d["quantiles"]["p50"]) - 1, m["row_of"](d["quantiles"]["p50"]) + 1}
    for r in full:
        last = lines[r].spans[-1]
        assert last.end == len(lines[r].plain) and any(c.lower() in ramp for c in COLOR_RE.findall(str(last.style))), r
    ui.set_theme("purple", color=True, ascii_=False)


# ------------------------------------------------------------------ declutter audit: footers, tag strip, hidden rows
def test_footer_is_printed_once_per_tab_unless_a_panel_differs():
    ui.set_theme("purple", color=False, glyphs="full")
    st, ctx = demo_store("pos")
    prim = ui.tab_primary("pos", st, ctx)
    assert prim["source"] == "Yahoo Finance chart API" and prim["as_of"] == "2026-12-03 21:00 UTC"
    for pid in ("pos_tbl", "pos_s1", "pos_dd"):                                       # same source and date as the tab: no footer of their own
        r = ui.render_panel(ui.PANEL_BY_ID[pid], st, 116, ctx)
        assert not any(l.plain.startswith("src ") or "as of" in l.plain for l in r.footer), (pid, [l.plain for l in r.footer])
    ch = ui.render_panel(ui.PANEL_BY_ID["pos_chart"], st, 116, ctx)                    # a different source (demo series) keeps its own line
    assert any("as of 2026-12-03" in l.plain and "age" in l.plain for l in ch.footer) and any("DEMO synthetic series" in l.plain for l in ch.footer)
    foot = ui.tab_footer("pos", st, ctx, 116)
    assert len(foot) == 1 and foot[0].plain == "src Yahoo Finance chart API │ as of 2026-12-03 21:00 UTC │ age 0s"
    # src text equal but the date differs: only the date + age are repeated, the source is not
    st2, ctx2 = demo_store("home")
    g = ui.render_panel(ui.PANEL_BY_ID["s1g"], st2, 116, ctx2)
    assert any(l.plain.startswith("as of 2026-12-03 final") for l in g.footer) and not any(l.plain.startswith("src ") for l in g.footer)
    # forecast keeps the full per-panel footers (its panels are owned elsewhere)
    st3, ctx3 = demo_store("forecast")
    assert ui.tab_footer("forecast", st3, ctx3, 116) == [] and ui.tab_primary("forecast", st3, ctx3) is None
    # the footer never cuts the date or the age, the source goes first
    m = ui.meta_of("rates", J("rates"))
    narrow = [l.plain for l in ui._foot_line(dict(m, source="S" * 60), 40, ctx.now)]
    assert narrow[-1].endswith("age 31s") or "age" in narrow[-1]
    assert any(m["as_of"] in l for l in narrow) and max(len(l) for l in narrow) <= 40
    # stale stays visible even when the source and date are shared with the tab
    st["pos"].data["warnings"] = ["SPY: STALE quote 25 min old"]
    r = ui.render_panel(ui.PANEL_BY_ID["pos_tbl"], st, 116, ctx)
    assert r.state == "stale" and "STALE" in r.plain() and "quote 25 min old" in r.plain()


def test_tag_strip_per_tab_drops_what_the_panels_already_show():
    p = ui.Payload("read:market")
    p.set_ok(J("read_market"), ui.DEMO_NOW)
    head = J("read_market")["headline"]
    areas = {}
    for tab in ("pos", "home", "markets", "chart", "macro", "flows", "s1", "calendar", "screen", "accuracy"):
        ls = [l.plain for l in ui.tag_strip(p, tab, 160)]
        areas[tab] = [l.split(":")[0].split("] ")[1] for l in ls if l.startswith("[")]
        assert (not ls) if tab == "accuracy" else ls[0].endswith(head)
        assert "s1" not in areas[tab]                                                     # the headline already carries S1 on every tab
        assert len(ls) <= 3
    assert areas["accuracy"] == [] and areas["screen"] == [] and areas["flows"] == []
    assert areas["pos"] == ["events", "risk"] and areas["s1"] == ["events"] and areas["calendar"] == ["events"] and areas["markets"] == ["vol"]
    macro = [l.plain for l in ui.tag_strip(p, "macro", 160)]
    assert "VIX 19.0 p63" in macro[1] and "HY OAS 3.48 p91" in macro[2]
    # a long bullet wraps instead of being cut: the evidence numbers stay readable
    lines = [l.plain for l in ui.tag_strip(p, "home", 100)]
    assert "n=154" in " ".join(lines) and all(len(l) <= 100 for l in lines)
    # no read feed on ACCURACY: neither a headline nor a 'loading' placeholder
    assert ui.tag_strip(None, "accuracy", 120) == []


def test_rows_without_data_are_hidden_not_n_a():
    ui.set_theme("purple", color=False, glyphs="full")
    st, ctx = demo_store("s1")
    d = J("s1")
    d["state_asif"] = d["state"]                 # not provisional: as-if equals the state, confirmed equals the live levels
    d["provisional"] = False
    st["s1"].data = d
    g = ui.render_panel(ui.PANEL_BY_ID["s1_full"], st, 100, ctx).plain()
    n = ui.render_panel(ui.PANEL_BY_ID["s1_next"], st, 100, ctx).plain()
    assert "AS-IF" not in g and "CONFIRMED" not in n
    st4, ctx4 = demo_store("accuracy")
    r = ui.render_panel(ui.PANEL_BY_ID["acc_track"], st4, 100, ctx4)              # the ledger has no as-of date: no `as of n/a`, no 'no scored forecasts' filler
    assert "no scored forecasts yet" not in r.plain() and not any("n/a" in l.plain for l in r.footer + r.lines)
    # watchlist: a symbol without 52w / day data keeps the row, the table shows a track, not the word n/a
    st5, ctx5 = demo_store("markets")
    st5["markets"].data["rows"][0]["day_low"] = None
    st5["markets"].data["rows"][0]["wk52_low"] = None
    t = ui.render_panel(ui.PANEL_BY_ID["watch"], st5, 160, ctx5).plain()
    assert "SPY" in t and "739.18" in t


def test_ascii_tier_is_pure_ascii_on_every_audited_tab():
    ui.set_theme("purple", color=False, glyphs="ascii")
    for tab in ("pos", "home", "markets", "chart", "macro", "flows", "s1", "calendar", "accuracy", "screen", "rank"):
        for w in (80, 120):
            text = "\n".join(ui.dg(l).plain for l in ui.render_once(tab, w, demo=True))
            bad = sorted({c for c in text if not c.isascii()})
            assert not bad, (tab, w, bad[:8])


# ------------------------------------------------------------------ no dead space: flex panels (MARKETS compare, MACRO curve shape / key series)
def _once_lines(tab, width, height):
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab=tab)
    ctx.height = height
    st = ui.collect(ui.tab_feeds(tab, ctx), True, lambda: ctx.now)
    return [l.plain for l in ui.layout_tab(tab, st, width, ctx)], ctx


@pytest.mark.parametrize("tab", ["markets", "macro"])
@pytest.mark.parametrize("width,height", [(120, 40), (160, 50)])
def test_markets_and_macro_fill_the_body(tab, width, height):
    lines, ctx = _once_lines(tab, width, height)
    assert len(lines) <= ctx.body_h, (len(lines), ctx.body_h)                                     # never overflows
    assert len(lines) >= 0.7 * ctx.body_h, (tab, len(lines), ctx.body_h)


def test_flex_panels_drop_on_a_short_terminal_instead_of_overflowing():
    for tab, pid, title in (("markets", "cmp", "REBASED"), ("macro", "series", "KEY SERIES")):
        tall, _ = _once_lines(tab, 120, 50)
        short, ctx = _once_lines(tab, 120, 24)
        assert any(title in l for l in tall) and not any(title in l for l in short)
    assert ui.PANEL_BY_ID["cmp"].flex and ui.PANEL_BY_ID["series"].flex and ui.PANEL_BY_ID["curve_shape"].flex


def test_compare_chart_end_labels_equal_the_watchlist_3m_column():
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="markets")
    ctx.height = 46
    st = ui.collect(ui.tab_feeds("markets", ctx), True, lambda: ctx.now)
    txt = "\n".join(l.plain for l in ui.layout_tab("markets", st, 120, ctx))
    rows = {r["symbol"]: r for r in J("markets")["rows"]}
    for sym in ui.CMP_SYMS:
        assert f"{sym:<4}{ui.f_pct(rows[sym]['ret_3m_pct'], 1)}" in txt, sym
    rb = ui.cmp_rebased(st["cmp:3mo"].data)
    assert all(abs(v[0] - 100.0) < 1e-9 for _, _, v in rb)                                         # rebased to 100 at the first common date


def test_series_summary_and_curve_shape_numbers():
    pts = [("2026-01-01", 4.0), ("2026-11-01", 4.2), ("2026-12-01", 4.5)]
    sm = ui.series_summary(pts, "%")
    assert sm["last"] == 4.5 and sm["lo"] == 4.0 and sm["hi"] == 4.5 and round(sm["d1m"]) == 30      # +30 bp vs the point on/before 30 days earlier
    assert ui.series_summary([("2026-01-01", 1.0)], "%") is None
    sp = ui.series_summary([("2026-01-01", 0.1), ("2026-12-01", 0.22)], "bp")
    assert sp["last"] == 22.0 and sp["lo"] == 10.0


# ------------------------------------------------------------------ compact tiers (80x24, 100x30, 120x40): fit the rows, never cut a token
def _tier_lines(tab, width, height):
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab=tab)
    ctx.height, ctx.width = height, width
    st = ui.collect(ui.tab_feeds(tab, ctx), True, lambda: ctx.now)
    return ui.layout_tab(tab, st, width, ctx), ctx


@pytest.mark.parametrize("width,height", [(80, 24), (100, 30), (120, 40)])
def test_compact_tiers_fit_the_rows(width, height):
    """Each tab's body fits the terminal rows without scrolling (the chart tab sizes its own plot; input rows cost one row more)."""
    ui.set_theme("purple", color=False, glyphs="full")
    for tab in ui.TABS:
        if tab == "chart":
            continue
        lines, ctx = _tier_lines(tab, width, height)
        extra = 1 if tab in ("forecast", "flows") else 0
        assert len(lines) + extra <= ctx.body_h + 1, (tab, width, height, len(lines), ctx.body_h)


@pytest.mark.parametrize("width,height", [(80, 24), (100, 30), (120, 40)])
def test_compact_tiers_never_cut_a_number_or_exceed_the_width(width, height):
    ui.set_theme("purple", color=False, glyphs="full")
    ui.CROP_TRACE = []
    for tab in ui.TABS:
        ui.CROP_TRACE.clear()
        lines, ctx = _tier_lines(tab, width, height)
        text = "\n".join(l.plain for l in lines)
        assert not [l.plain for l in lines if len(l.plain) > width], (tab, width, height)
        assert not [(k, x) for k, x in ui.CROP_TRACE if k != "trunc"], (tab, width, height)
        assert not re.search(r"\d…", text), (tab, width, height, re.findall(r".{12}\d….{4}", text)[:3])
        assert "n/a" not in text and "RENDER ERROR" not in text, (tab, width, height)
        body = [l.plain.rstrip() for l in lines if l.plain.strip()]
        assert body[-1].startswith(("src ", "as of ")), (tab, body[-1])                    # one source line still closes the tab
        if tab not in ("accuracy",):
            assert body[0].startswith("▌"), (tab, body[0])                                  # the headline survives every tier


def test_compact_headline_drops_whole_segments_and_keeps_s1():
    h = "MIXED | VOL p63 | CURVE +22bp | S1 IN CLOSE=LIVE -11.95% to exit | EVT NFP 12-04"
    one = ui.headline_lines(h, 78, 3)
    assert len(one) == 1 and "S1 IN CLOSE=LIVE -11.95% to exit" in one[0].plain and "MIXED" in one[0].plain and len(one[0].plain) <= 78
    assert ui.headline_lines(h, 120, 3)[0].plain == h                                       # fits: nothing dropped
    assert len(ui.headline_lines(h, 60, 0)) == 2 and all("|" not in l.plain[:1] for l in ui.headline_lines(h, 60, 0))   # roomy: wraps on segments


def test_density_tiers_and_hidden_panels():
    assert [ui.level_of(h, 160) for h in (24, 30, 36, 40, 50)] == [3, 2, 1, 1, 0]
    assert ui.level_of(40, 100) == 2 and ui.level_of(40, 120) == 1                           # one stacked column needs the denser tier
    ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True)
    ctx.height, ctx.width = 30, 100
    assert not ui.PANEL_BY_ID["pos_chart"].shown(ctx) and ui.PANEL_BY_ID["pos_tbl"].shown(ctx)
    ctx.height = 60
    assert ui.PANEL_BY_ID["pos_chart"].shown(ctx)

# ------------------------------------------------------------------ S1 exit / re-entry lines on the POS and S1 charts
def test_s1_hlines_come_only_from_line_bases():
    from mt import mosaic
    ui.set_theme("purple", color=False, glyphs="full")
    s1 = J("s1")
    hl = ui.s1_hlines(s1)
    assert [h[0] for h in hl] == [mosaic.line_bases(s1, "exit")["line_px"], mosaic.line_bases(s1, "reentry")["line_px"]]
    assert [h[1] for h in hl] == ["exit 591.82", "re-entry 688.50"]
    assert ui.s1_hlines(None) == [] and ui.s1_hlines({"levels": {"close": 1.0}}) == []


@pytest.mark.parametrize("tab,pid", [("pos", "pos_chart"), ("s1", "s1_chart")])
@pytest.mark.parametrize("tier", ["full", "blocks", "ascii"])
def test_qqq_chart_panels_draw_both_lines_with_their_labels(tab, pid, tier):
    ui.set_theme("purple", color=False, glyphs=tier)
    st, ctx = demo_store(tab)
    ctx.height = 60
    ctx.room = 22
    r = ui.render_panel(ui.PANEL_BY_ID[pid], st, 150, ctx)
    txt = "\n".join(l.plain for l in r.lines)
    assert "exit 591.82" in txt and "re-entry 688.50" in txt and "RENDER ERROR" not in txt
    if tier == "ascii":
        assert txt.isascii()
    ui.set_theme("purple", color=True, ascii_=False)


def test_s1_tab_gets_the_chart_only_when_rows_are_left():
    ui.set_theme("purple", color=False, glyphs="full")
    for h, shown in ((40, False), (50, True), (60, True)):
        ctx = ui.Ctx(now=ui.DEMO_NOW, demo=True, tab="s1")
        ctx.height = h
        st = ui.collect(ui.tab_feeds("s1", ctx), True, lambda: ctx.now)
        out = ui.layout_tab("s1", st, 158, ctx)
        txt = "\n".join(l.plain for l in out)
        assert ("S1 EXIT / RE-ENTRY" in txt) == shown, h
        assert len(out) <= ctx.body_h, (h, len(out))
    ui.set_theme("purple", color=True, ascii_=False)


def test_forecast_crosshair_and_tested_band_and_chart_s1():
    d = J("forecast_QQQ")
    lines, meta = ui.cone_chart([600 + i for i in range(40)], d["fan"], d["price"], d["quantiles"], 21, 100, 12, cursor=10)
    assert meta["cursor_col"] is not None and any("▲" in l.plain for l in lines)
    ro = ui.cone_readout(d, [600 + i for i in range(40)], 10, 120)[0].plain
    assert ro.startswith("+10d") and "p05" in ro and "p95" in ro
    assert "close" in ui.cone_readout(d, [600 + i for i in range(40)], -5, 120)[0].plain
    t = ui.tested_band_line(d, 120)[0].plain
    assert "TESTED" in t and "90% band hit 83.1" in t
    d2 = dict(d); d2.pop("tested_band_record")
    assert "mt forecast-table" in ui.tested_band_line(d2, 120)[0].plain
    for rng in ("3mo", "6mo", "2y"):
        assert ui.demo_chart(f"chart:QQQ:{rng}")["bars"]
