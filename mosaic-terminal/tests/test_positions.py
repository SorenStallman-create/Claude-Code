"""Offline tests for mt/positions.py (`mt pos`): P&L, exit-line distance, drawdown, missing-file message, 80 columns.

Hand-checked scenario (entry 2026-11-02, no dividends so adj == close):
  QQQ  open 700 | closes Oct30 690, Nov2 700, Nov3 710, Nov4 639, Nov5 770     live 770
  SPY  open 600 | closes Oct30 595, Nov2 610, Nov3 600, Nov4 540, Nov5 630
  QLD  open  80 | closes Oct30  78, Nov2  82, Nov3  90, Nov4  70, Nov5 100     live 100
  holdings 6 QQQ (cost 4200) + 10 QLD (cost 800) = 5000 cost, 5620 value.
"""
import datetime as dt
import json
import re
from pathlib import Path

import pytest

from mt import market, mosaic, positions as P
from mt.core import MTError

D = dt.date
DATES = [D(2026, 10, 30), D(2026, 11, 2), D(2026, 11, 3), D(2026, 11, 4), D(2026, 11, 5)]


def _bars(closes, entry_open):
    out = []
    for d, c in zip(DATES, closes):
        o = entry_open if d == D(2026, 11, 2) else c
        out.append({"t": dt.datetime(d.year, d.month, d.day, 14, 30), "o": o, "h": c, "l": c, "c": c, "v": 1, "adj": c})
    return out


def bars_map():
    return {"QQQ": _bars([690, 700, 710, 639, 770], 700.0), "SPY": _bars([595, 610, 600, 540, 630], 600.0),
            "QLD": _bars([78, 82, 90, 70, 100], 80.0)}


def quote(sym, px, chg, state="closed", age=5.0, **kw):
    return {"symbol": sym, "price": px, "change": chg, "change_pct": round(chg / (px - chg) * 100, 4), "market_state": state,
            "age_min": age, "warnings": [], "as_of": "2026-11-05 21:00 UTC", **kw}


def quotes(**kw):
    return {"QQQ": quote("QQQ", 770.0, 10.0, **kw), "SPY": quote("SPY", 630.0, 5.0, **kw), "QLD": quote("QLD", 100.0, 4.0, **kw)}


HOLD = {"QQQ": 6, "QLD": 10, "cost": {"QQQ": 4200.0, "QLD": 800.0}, "entry_date": "2026-11-02"}


def s1_stub(state="IN", exit_line=616.0, live=770.0):
    return {"state": state, "state_date": "2026-10-30", "provisional": False, "qqq_live": live, "as_of": "2026-11-05",
            "levels": {"close": live, "exit_line": exit_line, "reentry_line": 700.0},
            "next_check": {"date": "2026-11-30", "weekday": "Mon", "fill_date": "2026-12-01"}, "warnings": []}


def view(hold=HOLD, q=None, s1=None, **kw):
    return P.positions_view(hold, q or quotes(), bars_map(), s1 or s1_stub(), now=dt.datetime(2026, 11, 5, 21, 5), **kw)


def render(d, capsys):
    P.render_positions(d)
    return capsys.readouterr().out


# ---------------------------------------------------------------- P&L
def test_pnl_weights_and_day_change():
    d = view()
    pos = {r["symbol"]: r for r in d["positions"]}
    assert pos["QQQ"]["value"] == 4620.0 and pos["QQQ"]["pnl"] == 420.0 and pos["QQQ"]["pnl_pct"] == 10.0
    assert pos["QLD"]["value"] == 1000.0 and pos["QLD"]["pnl"] == 200.0 and pos["QLD"]["pnl_pct"] == 25.0
    assert pos["QQQ"]["weight_pct"] == 82.21 and pos["QLD"]["weight_pct"] == 17.79    # 4620/5620, 1000/5620
    assert pos["QQQ"]["day_chg"] == 60.0 and pos["QLD"]["day_chg"] == 40.0            # shares x per-share change
    t = d["totals"]
    assert t["value"] == 5620.0 and t["cost"] == 5000.0 and t["pnl"] == 620.0 and t["pnl_pct"] == 12.4
    assert t["day_chg"] == 100.0 and t["day_chg_pct"] == round(100 / 5520 * 100, 2)   # vs prior-close value 5520
    assert d["positions"][0]["cost"] == 4200.0


def test_missing_cost_leaves_pnl_null_and_cash_counts_in_weights():
    d = view({"QQQ": 6, "QLD": 10, "cash": 380.0, "entry_date": "2026-11-02"})
    assert d["totals"]["pnl"] is None and d["positions"][0]["pnl"] is None
    assert d["totals"]["value"] == 6000.0 and d["positions"][0]["weight_pct"] == 77.0   # 4620/6000


def test_s1_default_entry_cost_is_about_5009():
    assert round(sum(P.S1_DEFAULT["cost"].values()), 2) == 5008.92
    d = view(dict(P.S1_DEFAULT), origin="s1-default")
    assert d["holdings"]["origin"] == "s1-default" and any("built-in S1 default" in w for w in d["warnings"])


# ---------------------------------------------------------------- S1 distance
def test_exit_distance_math():
    s = view()["s1"]
    assert s["exit_line"] == 616.0 and s["qqq_last"] == 770.0
    assert s["exit_dist_pct"] == 25.0                      # 770/616 - 1
    assert s["exit_dist_usd"] == 154.0                     # per QQQ share
    # a 20% QQQ fall to the line: 6 QQQ x 770 x -0.2 + 10 QLD x 100 x 2 x -0.2
    assert s["exit_dist_pos_usd"] == -1324.0
    assert s["reentry_line"] == 700.0 and s["reentry_dist_pct"] == 10.0
    assert s["state"] == "IN" and s["next_check"] == "2026-11-30" and s["fill_date"] == "2026-12-01"


def test_exit_distance_when_below_the_line():
    s = view(s1=s1_stub("OUT", exit_line=800.0))["s1"]
    assert s["exit_dist_pct"] == -3.75 and s["exit_dist_usd"] == -30.0 and s["state"] == "OUT"


# ---------------------------------------------------------------- drawdown
def test_drawdown_function_hand_checked():
    # peaks 100,110,110,121,121,121: dd 0,0,-10,0,-10,-4.9587 -> current -4.96, max -10
    assert P.drawdown([100, 110, 99, 121, 108.9, 115]) == (-4.96, -10.0)
    assert P.drawdown([5, 6, 7]) == (0.0, 0.0)
    assert P.drawdown([10, 5]) == (-50.0, -50.0)
    assert P.drawdown([]) == (None, None)


def test_since_entry_window_hand_checked():
    w = view()["drawdown"]["since_entry"]
    assert w["start"] == "2026-11-02"
    # QQQ from the 700 open: 700,700,710,639,770 -> ret 10.0, now at peak, max dd 639/710-1 = -10.0
    assert w["QQQ"] == {"ret_pct": 10.0, "dd_pct": 0.0, "max_dd_pct": -10.0}
    # SPY from the 600 open: 600,610,600,540,630 -> ret 5.0, max dd 540/610-1 = -11.48
    assert w["SPY"] == {"ret_pct": 5.0, "dd_pct": 0.0, "max_dd_pct": -11.48}
    # position from cost 5000: 5000,5020,5160,4534,5620 -> ret 12.4, max dd 4534/5160-1 = -12.13
    assert w["pos"] == {"ret_pct": 12.4, "dd_pct": 0.0, "max_dd_pct": -12.13}
    assert w["gap_vs_qqq_pts"] == 2.4 and w["gap_vs_spy_pts"] == 7.4


def test_trailing_1y_window_replays_current_shares():
    w = view()["drawdown"]["trailing_1y"]
    assert w["QQQ"] == {"ret_pct": 11.59, "dd_pct": 0.0, "max_dd_pct": -10.0}       # 690 -> 770
    assert w["pos"]["ret_pct"] == 14.23 and w["pos"]["max_dd_pct"] == -12.13        # 4920 -> 5620
    assert w["gap_vs_qqq_pts"] == round(14.23 - 11.59, 2)


def test_drawdown_uses_adjusted_close_when_present():
    bm = bars_map()
    for b in bm["QQQ"]:
        b["adj"] = b["c"] * 0.5
    d = P.positions_view(HOLD, quotes(), bm, s1_stub(), now=dt.datetime(2026, 11, 5, 21, 5))
    assert d["drawdown"]["since_entry"]["QQQ"]["ret_pct"] == 10.0     # entry open scaled by adj/c: ratio unchanged
    assert d["drawdown"]["since_entry"]["QQQ"]["max_dd_pct"] == -10.0


def test_no_holdings_still_has_benchmarks():
    d = P.positions_view(None, quotes(), bars_map(), s1_stub(), now=dt.datetime(2026, 11, 5, 21, 5))
    assert d["positions"] is None and d["totals"] is None
    assert d["drawdown"]["since_entry"]["pos"] is None and d["drawdown"]["since_entry"]["gap_vs_qqq_pts"] is None
    assert d["drawdown"]["since_entry"]["QQQ"]["ret_pct"] == 10.0


# ---------------------------------------------------------------- provenance and warnings
def test_stale_flag_only_in_session_and_json_keys():
    assert not any("STALE" in w for w in view()["warnings"])
    assert not any("STALE" in w for w in view(q=quotes(state="closed", age=900.0))["warnings"])
    d = view(q=quotes(state="open", age=25.0))
    assert any(w.startswith("STALE: QQQ quote 25 min old") for w in d["warnings"])
    assert {"source", "as_of", "retrieved_utc", "warnings", "holdings", "positions", "totals", "s1", "drawdown"} <= set(d)
    assert d["retrieved_utc"] == "2026-11-05T21:05:00Z" and d["as_of"] == "2026-11-05 21:00 UTC"
    json.dumps(d)                                                      # serialisable


def test_quote_error_falls_back_to_last_bar_with_warning():
    q = quotes()
    q["QLD"] = {"symbol": "QLD", "error": "no data"}
    d = view(q=q)
    assert any("QLD: quote failed" in w for w in d["warnings"]) and any("QLD: no live quote" in w for w in d["warnings"])
    assert {r["symbol"]: r for r in d["positions"]}["QLD"]["value"] == 1000.0


# ---------------------------------------------------------------- text, 80 columns
def test_render_fits_80_columns_and_ends_with_source(capsys):
    out = render(view(q=quotes(state="open", age=25.0)), capsys)
    lines = out.rstrip("\n").splitlines()
    assert max(len(ln) for ln in lines) <= 80, [ln for ln in lines if len(ln) > 80]
    tail = " ".join(lines[-3:])
    assert re.search(r"Source: .* \| as of 2026-11-05 21:00 UTC \| retrieved 2026-11-05T21:05:00Z$", tail)
    assert any(ln.startswith("STALE") for ln in lines)
    assert "S1 signal" in out and "exit line" in out and "next check" in out and "gap vs QQQ pts" in out


def test_render_numbers_are_right_aligned(capsys):
    lines = render(view(), capsys).splitlines()
    head = next(i for i, ln in enumerate(lines) if ln.startswith("Sym"))
    rows = lines[head:head + 4]                                       # header, QQQ, QLD, TOTAL
    assert len({len(r) for r in rows}) == 1                           # one fixed width
    col_end = [m.end() for m in re.finditer(r"\S+", rows[0])]
    for r in rows[1:]:
        cells = [m.end() for m in re.finditer(r"\S+", r)][1:]       # first column is the left-aligned label
        assert set(cells) <= set(col_end)                             # every cell ends on a header's right edge
    assert rows[1].split()[:2] == ["QQQ", "6"] and rows[2].split()[:2] == ["QLD", "10"]
    # decimals fixed: money 2dp, weight 1dp
    assert re.search(r"4,620\.00", rows[1]) and re.search(r"82\.2\s*$", rows[1])


def test_render_wide_portfolio_still_80_cols(capsys):
    hold = {"QQQ": 100, "QLD": 150, "cost": {"QQQ": 61234.56, "QLD": 8765.43}, "cash": 12345.67, "entry_date": "2026-11-02"}
    out = render(view(hold), capsys)
    assert max(len(ln) for ln in out.splitlines()) <= 80


# ---------------------------------------------------------------- command + missing file
def _wire(monkeypatch, tmp_path, holdings=None):
    f = tmp_path / "holdings.json"
    if holdings is not None:
        f.write_text(json.dumps(holdings))
    monkeypatch.setattr(mosaic, "HOLDINGS_FILE", f)
    monkeypatch.setattr(mosaic, "compute_s1", lambda *a, **k: dict(s1_stub(), _closes={}))
    monkeypatch.setattr(market, "quotes", lambda syms: [quotes()[s] for s in syms])
    monkeypatch.setattr(market, "bars", lambda sym, *a, **k: ({}, bars_map()[sym]))
    return f


def _args(**kw):
    import argparse
    return argparse.Namespace(json=kw.get("json", False), s1_default=kw.get("s1_default", False), fresh=False)


def test_missing_file_message_has_path_and_format(monkeypatch, tmp_path, capsys):
    f = _wire(monkeypatch, tmp_path)
    P.cmd_pos(_args())
    out = capsys.readouterr().out
    flat = " ".join(out.split())
    assert "no holdings file:" in out and str(f).replace(" ", "") in flat.replace(" ", "")
    assert '"QQQ": 6' in flat and '"cost"' in flat and "--s1-default" in flat
    assert "TOTAL" not in out and "S1 signal" in out and "gap vs QQQ" in out   # no table; S1 + benchmarks still shown
    assert max(len(ln) for ln in out.splitlines()) <= 80


def test_missing_file_json_is_null_not_fabricated(monkeypatch, tmp_path, capsys):
    f = _wire(monkeypatch, tmp_path)
    P.cmd_pos(_args(json=True))
    d = json.loads(capsys.readouterr().out)
    assert d["positions"] is None and d["totals"] is None and d["holdings"]["origin"] is None
    assert str(f) in d["holdings"]["message"]


def test_s1_default_flag_only_when_no_file(monkeypatch, tmp_path, capsys):
    _wire(monkeypatch, tmp_path)
    P.cmd_pos(_args(json=True, s1_default=True))
    d = json.loads(capsys.readouterr().out)
    assert d["holdings"]["origin"] == "s1-default"
    assert {r["symbol"]: r["shares"] for r in d["positions"]} == {"QQQ": 6, "QLD": 10}


def test_file_wins_over_s1_default(monkeypatch, tmp_path, capsys):
    f = _wire(monkeypatch, tmp_path, {"QQQ": 3, "cost": {"QQQ": 2000}, "entry_date": "2026-11-02"})
    P.cmd_pos(_args(json=True, s1_default=True))
    d = json.loads(capsys.readouterr().out)
    assert d["holdings"]["origin"] == str(f) and [r["symbol"] for r in d["positions"]] == ["QQQ"]


def test_registered_in_cli():
    from mt import cli
    assert "positions" in cli.MODULES
    ap, failed = cli.build()
    assert "positions" not in failed
    assert ap.parse_args(["pos", "--s1-default", "--json"]).func is P.cmd_pos


# ---------------------------------------------------------------- two labelled bases (live vs month-end close)
def _s1_live_ne_close():
    s = s1_stub(exit_line=591.82, live=654.41)
    s["levels"]["close"] = 672.16
    s["bar_state"], s["clock_et"] = "final", "2026-12-04 10:00"
    return s


def test_exit_distance_live_and_close_bases_differ():
    s = view(s1=_s1_live_ne_close())["s1"]
    assert (s["live"]["price"], s["live"]["above_pct"], s["live"]["fall_pct"], s["live"]["usd_per_share"]) == (654.41, 10.58, -9.56, 62.59)
    assert (s["close"]["price"], s["close"]["above_pct"], s["close"]["fall_pct"], s["close"]["usd_per_share"]) == (672.16, 13.58, -11.95, 80.34)
    assert s["close"]["as_of"] == "2026-11-05" and s["same"] is False and s["rule"] == "month-end close"
    assert s["exit_dist_pct"] == s["live"]["above_pct"] and s["exit_dist_usd"] == s["live"]["usd_per_share"]     # old keys = live basis, kept


def test_exit_distance_close_equals_live():
    s = view()["s1"]
    assert s["same"] is True and s["live"]["fall_pct"] == s["close"]["fall_pct"] == -20.0


def test_text_prints_both_bases_and_headline_uses_the_same_numbers(capsys):
    from mt import read
    s1 = _s1_live_ne_close()
    d = view(s1=s1)
    out = render(d, capsys)
    assert "LIVE  654.41  +10.58% above  fall -9.56% to line  $62.59/sh" in out
    assert "CLOSE 672.16 (11-05)  +13.58% above  fall -11.95% to line  $80.34/sh" in out and "rule: month-end close" in out
    assert max(len(ln) for ln in out.splitlines()) <= 80
    h = read._bases_txt(s1, "exit")
    assert h == f"LIVE {d['s1']['live']['fall_pct']:+.2f}% CLOSE {d['s1']['close']['fall_pct']:+.2f}%"
    out2 = render(view(), capsys)
    assert "CLOSE = LIVE 770.00" in out2 and "LIVE  " not in out2.replace("CLOSE = LIVE", "")
    assert read._bases_txt(s1_stub(), "exit") == "CLOSE=LIVE -20.00%"
