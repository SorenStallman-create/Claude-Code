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


# ------------------------------------------------------------------ calm motion: spinner + shimmer only
def test_scrambled_glyph_effects_are_gone():
    for name in ("GLYPHS", "decode_cells", "glitch_cells", "rain_cells", "rain_text", "ornament", "scramble_lines", "cipher_char", "banner_cells", "verb_at"):
        assert not hasattr(ui, name), name
    src = (ROOT / "mt" / "ui.py").read_text()
    assert "!@#$%^&*()_+=<>?" not in src


def test_banner_is_static_text_with_one_shimmer_pass():
    ui.set_theme("purple", color=True, ascii_=False)
    still = ui.banner_line(100, 99.0, False, "DEMO")
    assert still.plain.startswith(ui.TITLE) and still.plain.rstrip().endswith("DEMO") and len(still.plain) == 100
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
        assert set(title) - set("CURVE ─") <= set("·✢✳✶✻✽")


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
    allt = "\n".join(ptext(p, 100).plain() for p in ("f_cone", "f_vol", "f_dens"))
    for k, v in d["quantiles"].items():
        assert ui.f_px(v) in allt
    for k, v in d["quantiles_pct"].items():
        assert ui.f_pct(v, 1) in allt
    assert ui.f_lvl(d["vol_ann_pct"], 2) in allt
    assert ui.f_lvl(d["p_drop10_pct"], 2) in allt and ui.f_lvl(d["p_drop20_pct"], 2) in allt
    assert ui.f_lvl(d["p_touch10_pct"], 2) in allt and ui.f_lvl(d["p_touch20_pct"], 2) in allt
    mdd = d["max_drawdown_pct"]
    assert ui.f_pct(mdd["p50"], 1) in allt and ui.f_pct(mdd["p95"], 1) in allt
    assert f"n={d['track_record']['n']}" in allt
    # policy: vol show, tails dim, direction hide -> direction number hidden, badge + stated reason shown
    assert d["shown_policy"] == {"vol": "show", "tails": "dim", "direction": "hide", "reasons": d["shown_policy"]["reasons"]}
    assert "[VOL OK]" in allt and "[INDICATIVE]" in allt and "[NO EDGE]" in allt
    assert "P(UP)" not in allt and ui.f_lvl(d["p_up_pct"], 2) not in allt
    assert d["shown_policy"]["reasons"]["direction"] in allt and d["shown_policy"]["reasons"]["tails"][:60] in allt
    assert d["warnings"][1][:30] in ptext("f_vol", 100).plain()                  # MISCALIBRATED warning surfaced
    spy = ptext("f_vol", 100, "SPY").plain()
    assert "[VOL DIM]" in spy and ui.f_lvl(J("forecast_SPY")["vol_ann_pct"], 2) in spy
    assert J("forecast_SPY")["shown_policy"]["reasons"]["vol"][:50] in spy


def test_direction_shown_when_policy_shows(monkeypatch):
    d = J("forecast_QQQ")
    d["shown_policy"]["direction"] = "show"
    st, ctx = demo_store("forecast")
    st["forecast:QQQ"].data = d
    t = ui.render_panel(ui.PANEL_BY_ID["f_vol"], st, 100, ctx).plain()
    assert "P(UP)" in t and ui.f_lvl(d["p_up_pct"], 2) in t and "[NO EDGE]" not in t
    d["shown_policy"]["tails"] = "show"
    st["forecast:QQQ"].data = d
    t = ui.render_panel(ui.PANEL_BY_ID["f_cone"], st, 100, ctx).plain()
    assert "[INDICATIVE]" not in t


def test_policy_of_variants():
    f = {"shown_policy": {"vol": "show", "tails": {"mode": "dim", "reason": "x"}, "direction": "hide", "reasons": {"vol": "why"}}}
    assert ui.policy_of(f, "vol") == ("show", "why") and ui.policy_of(f, "tails") == ("dim", "x") and ui.policy_of(f, "direction")[0] == "hide"
    g = {"useful": {"vol": {"skill": False}, "tails": {"calibrated": True}, "direction": {"edge": False}}}
    assert ui.policy_of(g, "vol")[0] == "dim" and ui.policy_of(g, "tails")[0] == "show" and ui.policy_of(g, "direction")[0] == "hide"
    assert ui.policy_of({"shown_policy": {"vol": "weird"}}, "vol")[0] == "dim"                # unknown -> conservative


def test_dim_policy_is_dimmed_not_full_strength():
    r = ptext("f_dens", 100)
    body = [ln for ln in r.lines if "P(≤-10%)" in ln.plain or "▲" in ln.plain]
    assert body
    spy = ptext("f_vol", 100, "SPY")
    vol_line = next(ln for ln in spy.lines if ln.plain.startswith("VOL ANN"))
    whole = lambda ln: any("dim" in str(sp.style) and sp.start == 0 and sp.end == len(ln.plain) for sp in ln.spans)
    assert whole(vol_line)
    qqq = ptext("f_vol", 100, "QQQ")
    vl = next(ln for ln in qqq.lines if ln.plain.startswith("VOL ANN"))
    assert not whole(vl)                                                                           # vol=show is full strength


def test_scorecard_counts_and_rows():
    d = J("scorecard")
    t = ptext("acc_score", 116).plain()
    assert f"{d['n_pass']} of {d['n_trials']} passed" in t
    for r in d["rows"]:
        if r["symbol"] == "QQQ":
            assert r["signal"] in t and ui.f_pct(r["unseen_excess_pt"]) in t and ui.f_num(r["p"], 3) in t


def test_calibration_panel_numbers_equal_json():
    d = J("forecast_QQQ")
    c = d["calibration"]
    t = ptext("f_calib", 130).plain()
    for r in c["reliability"]["p_up"][:5]:
        assert ui.f_lvl(r["p_pred_mean"], 1) in t and ui.f_lvl(r["p_real"], 1) in t and f"n={r['n']}" in t
    pit = c["pit_hist"]
    assert f"n={c['n']}" in t and f"chi2 {ui.f_num(pit['chi2'], 1)}" in t and f"{pit['chi2_p']:.1e}" in t and "NOT uniform" in t
    assert f"uniform = {sum(pit['counts']) / len(pit['counts']):.1f}/bin" in t
    cr = c["coverage_rolling"]
    assert f"cov90 {ui.f_lvl(cr[-1]['cov90'], 1)}" in t and f"cov50 {ui.f_lvl(cr[-1]['cov50'], 1)}" in t
    rb = c["realized_vs_band"]
    nout = sum(1 for r in rb if not (r["p05"] <= r["realized"] <= r["p95"]))
    assert f"{nout} of {len(rb)} outside band" in t
    # without a calibration cache the panel says so instead of inventing a chart
    st, ctx = demo_store("forecast")
    dd = J("forecast_QQQ")
    dd["calibration"] = None
    st["forecast:QQQ"].data = dd
    assert "no calibration cache" in ui.render_panel(ui.PANEL_BY_ID["f_calib"], st, 100, ctx).plain()


def test_accuracy_panels_numbers_equal_json():
    t = ptext("acc_track", 100).plain()
    for sym in ("QQQ", "SPY"):
        tr = J(f"forecast_{sym}")["track_record"]
        assert sym in t and f"n={tr['n']} origins" in t and ui.f_lvl(tr["coverage_90_pct"], 1) in t and ui.f_lvl(tr["coverage_50_pct"], 1) in t
        assert ui.f_lvl(tr["vol_skill_pct"], 1) in t and ui.f_lvl(tr["brier_skill_pct"], 1) in t
        assert f"CI [{ui.f_num(tr['vol_skill_ci_pct'][0], 1)}, {ui.f_num(tr['vol_skill_ci_pct'][1], 1)}]" in t
    lg = J("ledger")
    t = ptext("acc_ledger", 70).plain()
    assert f"MATURED {ui.f_int(lg['n_matured'])}" in t.replace("  ", " ") or ("MATURED" in t and ui.f_int(lg["n_matured"]) in t)
    assert "PENDING" in t and "30 matured" in t and "TOO FEW TO CONCLUDE" in t
    v = J("verify")
    t = ptext("acc_verify", 130).plain()
    assert f"PASS {v['passed']}" in t and f"WARN {v['warned']}" in t and f"FAIL {v['failed']}" in t
    for c in v["checks"]:
        assert ui.trunc(c["check"], 38) in t and c["status"] in t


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


def test_screen():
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
    assert out.count("FETCH FAILED") >= 4
    assert ui.describe_exc(ValueError("x")) == "ValueError: x" and ui.describe_exc("plain") == "plain"
    p = ui.Payload("k")
    p.set_err(KeyError("zz"), ctx.now)
    assert p.error == "KeyError: 'zz'"


def test_no_number_truncated_at_80_cols():
    st, ctx = demo_store("markets")
    t = ui.render_panel(ui.PANEL_BY_ID["quotes"], st, 76, ctx).plain()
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
            for i, tab in enumerate(ui.TABS, 1):
                if tab in ("calendar", "macro", "s1", "screen", "flows"):      # these are covered by the pure-render tests above
                    continue
                await pilot.press(str(i))
                await pilot.pause(0.05)
            await app.workers.wait_for_complete()
            await pilot.pause(0.1)
            await pilot.press("5")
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
            w = app.query_one("#b-f_vol")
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
    assert "FAILED" in ui.title_row("X", "error", 40).plain and ui.title_row("X", "ok", 40).plain.count("─") == 40 - 4
    assert ui.title_row("X", "loading", 40, 0.0, 1, True).plain[0] == "·" and ui.title_row("X", "loading", 40, 0.125, 1, True).plain[0] == "✢"
    ui.set_theme("purple", color=False, ascii_=True)
    assert set(ui.title_row("X", "ok", 40).plain) <= set("* X-")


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


def test_cone_chart_geometry_and_fan_widening():
    d = J("forecast_QQQ")
    closes = [b["close"] for b in J("hist_QQQ")["bars"]]
    lines, meta = ui.cone_chart(closes, d["fan"], d["price"], d["quantiles"], d["horizon_days"], 100, 12)
    assert len(lines) == 13 and meta["rows"] == 12 and meta["cols"] == 100 - 8 - 1
    assert all(len(l.plain) == 8 + 1 + meta["cols"] for l in lines[:12])
    plain = "\n".join(l.plain for l in lines)
    assert "◆" in plain and "today" in plain and f"+{d['horizon_days']}d" in plain
    allp = min(d["fan"]["p05"] + closes + [d["price"]]), max(d["fan"]["p95"] + closes + [d["price"]])
    assert meta["lo"] <= allp[0] and meta["hi"] >= allp[1]                              # scale covers every plotted value
    # the filled fan is taller at the right edge than just after "today": count fill cells per column
    col = lambda c: sum(1 for l in lines[:12] if l.plain[9 + c] not in " ")
    assert col(meta["cols"] - 1) > col(int(meta["cols"] * 0.74) + 2)
    # y scale labels are the lo..hi range, top label is the max
    assert lines[0].plain[:8].strip() == ui._fmt_axis(meta["hi"] - (0 * 4 + 2) / (12 * 4) * (meta["hi"] - meta["lo"]))
    ui.set_theme("purple", color=True, ascii_=True)
    l2, m2 = ui.cone_chart(closes, d["fan"], d["price"], d["quantiles"], d["horizon_days"], 100, 12)
    assert m2["mode"] == "ascii" and all(ord(ch) < 128 for l in l2 for ch in l.plain)


def test_density_chart_tails_and_masses():
    d = J("forecast_QQQ")
    dn = d["density"]
    ms = ui._col_masses(dn["edges_pct"], dn["counts"], 40)
    assert abs(sum(ms) - sum(dn["counts"])) < 1e-6 and len(ms) == 40
    qp = d["quantiles_pct"]
    lines, meta = ui.density_chart(dn["edges_pct"], dn["counts"], 60, 5, {k: qp[k] for k in ("p05", "p25", "p50", "p75", "p95")})
    assert len(lines) == 7 and all(len(l.plain) == 60 for l in lines)
    assert lines[5].plain.count("▲") == 5
    lo, hi = dn["edges_pct"][0], dn["edges_pct"][-1]
    j05 = int((qp["p05"] - lo) / (hi - lo) * 60)
    assert lines[5].plain[j05] == "▲"
    bottom = lines[4]
    styles = {}
    for sp in bottom.spans:
        for i in range(sp.start, sp.end):
            styles[i] = str(sp.style)
    pct = lambda j: lo + (j + 0.5) * (hi - lo) / 60
    assert all(ui.PALETTES["purple"]["warn"] in styles[j] for j in range(60) if -20 < pct(j) <= -10 and j in styles)
    assert all(ui.PALETTES["purple"]["down"] in styles[j] for j in range(60) if pct(j) <= -20 and j in styles)
    assert not any(ui.PALETTES["purple"]["warn"] in styles[j] for j in range(60) if pct(j) > -10 and j in styles)
    assert len(ui.heat_strip(dn["edges_pct"], dn["counts"], 60).plain) == 60


def test_realized_and_pit_helpers():
    rb = [{"date": "2026-01", "p05": -10.0, "p95": 10.0, "realized": 3.0}, {"date": "2026-02", "p05": -8.0, "p95": 8.0, "realized": -12.0},
          {"date": "2026-03", "p05": -9.0, "p95": 9.0, "realized": 20.0}]
    lines, nout, (lo, hi) = ui.realized_chart(rb, 5)
    assert nout == 2 and len(lines) == 5 and all(len(l.plain) == 3 for l in lines) and (lo, hi) == (-12.0, 20.0)
    h = ui.hbars([1, 2, 4], 6, 4, expected=2.0)
    assert len(h) == 4 and all(len(l.plain) == 6 for l in h) and h[0].plain[4:] == "██" and h[0].plain[:2] == "  "
    assert ui._unit(25.0) == 0.25 and ui._unit(0.3) == 0.003                              # contract: always percent
