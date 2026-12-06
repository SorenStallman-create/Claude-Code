"""Tax lots, monthly scorecard, forward record, held risk, calendar, journal endpoint: offline."""
import datetime as dt
import json
import sys
import types

import numpy as np
import pytest

from mt import positions as pos
from mt import predict as P
from mt.app import server, tracker
from tests.test_app import call, isolated, jget, srv, _series  # noqa: F401


def test_lots_default_and_tax():
    raw = dict(pos.S1_DEFAULT)
    lots = tracker.lots_from_holdings(raw)
    assert [(x["sym"], x["shares"], x["date"]) for x in lots] == [("QQQ", 6.0, "2026-11-02"), ("QLD", 10.0, "2026-11-02")]
    v = tracker.lots_view(lots, {"QQQ": 700.0, "QLD": 80.0}, dt.date(2026, 12, 6))
    q, l = v["lots"]
    assert q["days_held"] == 34 and q["term"] == "ST" and q["days_to_lt"] == 366 - 34
    assert q["pnl"] == pytest.approx(6 * 700 - 4171.92, abs=0.01)
    assert q["tax"] == pytest.approx(q["pnl"] * 0.2975, abs=0.01)
    assert l["pnl"] < 0 and l["tax"] < 0                      # loss -> tax saved
    assert v["totals"]["net"] == pytest.approx(v["totals"]["value"] - v["totals"]["tax"], abs=0.02)


def test_lots_long_term_and_file_compat():
    raw = {"lots": [{"sym": "qqq", "shares": 2, "cost_usd": 800, "date": "2025-01-02"}, {"sym": "QQQ", "shares": 1, "cost_usd": 700, "date": "2026-06-01"}], "cash": 5}
    v = tracker.lots_view(tracker.lots_from_holdings(raw), {"QQQ": 1000}, dt.date(2026, 12, 6))
    assert [r["term"] for r in v["lots"]] == ["LT", "ST"]
    assert v["lots"][0]["tax"] == pytest.approx(1200 * 0.2075)
    pi = tracker.positions_input(raw)
    assert pi["QQQ"] == 3 and pi["cost"]["QQQ"] == 1500 and pi["entry_date"] == "2025-01-02"
    # plain format untouched
    plain = {"QQQ": 6, "cost": {"QQQ": 100}}
    assert tracker.positions_input(plain) == plain
    assert pos._parse(raw)[0] == {}                              # old reader ignores "lots" without error


def _bars(start, n, mult, seed):
    r = np.random.default_rng(seed).normal(0.0005, 0.01, n)
    px = 100 * np.cumprod(1 + r) * mult
    out, d = [], dt.datetime.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5:
            i = len(out)
            out.append({"t": d, "o": px[i] * 0.999, "c": px[i], "adj": px[i]})
        d += dt.timedelta(days=1)
    return out


def test_live_scorecard_months():
    bm = {"QQQ": _bars("2026-11-02", 25, 1, 1), "SPY": _bars("2026-11-02", 25, 1, 2), "QLD": _bars("2026-11-02", 25, 1, 3)}
    sh = {"QQQ": 6, "QLD": 10}
    cost = 6 * bm["QQQ"][0]["o"] + 10 * bm["QLD"][0]["o"]
    sc = tracker.live_scorecard(sh, cost, bm, dt.date(2026, 11, 2), today=dt.date(2026, 12, 4))
    assert [m["month"] for m in sc["months"]] == ["2026-11", "2026-12"]
    m1, m2 = sc["months"]
    assert not m1["partial"] and m2["partial"]
    assert m1["gap_spy_pt"] == pytest.approx(m1["pos_pct"] - m1["spy_pct"], abs=0.011)
    # cumulative of two months equals compounded months
    assert (1 + m1["pos_pct"] / 100) * (1 + m2["pos_pct"] / 100) - 1 == pytest.approx(m2["cum_pos_pct"] / 100, abs=2e-4)
    assert any("too few" in w or "closed month" in w for w in sc["warnings"])


def test_backtest_monthly_stats():
    st = tracker.backtest_monthly_stats(["a", "b", "c", "d"], [1, 2, -5, 3], [0, 3, 0, 1], [None, 1, 1, 1])
    assert st["vs_qqq"]["pct_ahead"] == 50.0 and st["vs_qqq"]["worst_month"] == "c" and st["vs_qqq"]["worst_gap_pt"] == -5
    assert st["vs_spy"]["n"] == 3


def test_forward_record_small_n(isolated):
    d = isolated
    i = len(d["dates"]) - 60
    e = {"symbol": "SYN", "h": 21, "as_of": str(d["dates"][i]), "price": float(d["close"][i]),
         "q_logret": {"p05": -0.08, "p25": -0.03, "p50": 0.0, "p75": 0.03, "p95": 0.08}, "p_up": 0.55,
         "base_q_logret": {"p05": -0.09, "p25": -0.03, "p50": 0.0, "p75": 0.03, "p95": 0.09}, "base_p_up": 0.56}
    late = {**e, "as_of": str(d["dates"][-3])}
    out = tracker.forward_record([e, late], {"SYN": d})
    assert out["n_matured"] == 1 and out["n_pending"] == 1 and out["too_early"]
    assert "too early" in out["label"] and out["hit90"]["n"] == 1 and out["brier"]["coin"] in (0.25, 0.0 + out["brier"]["coin"])
    empty = tracker.forward_record([], {})
    assert empty["n_matured"] == 0 and empty["too_early"] and "hit90" not in empty


def test_portfolio_series_and_held_row():
    a, b = _series(900, 1), _series(900, 2, mu=0.0008)
    ps = tracker.portfolio_series({"A": a, "B": b}, {"A": 80, "B": 20})
    assert len(ps["dates"]) == 900 and ps["close"][0] == 100.0
    r = tracker.held_risk_row("X", {"symbol": "X", "cells": {"21d_10pct": {"p": 0.2, "base": 0.1}}, "regime": {"label": "high"}, "sizing": {"scale": 0.8}, "tags": {}})
    assert r["p21_10"] == 0.2 and r["regime"] == "high" and "direction" not in r


def test_calendar_merge():
    ics = [{"date": "2026-12-10", "title": "Consumer Price Index", "time_et": "08:30", "source": "BLS"},
           {"date": "2026-12-11", "title": "Some Minor Release", "time_et": None, "source": "BLS"}]
    fed = [{"date": "2026-12-16", "title": "FOMC Meeting", "time_et": "14:00", "source": "Fed"}]
    ev = tracker.calendar_events(dt.date(2026, 12, 6), dt.date(2026, 12, 20), ics, fed, ["2026-12-12"], "2026-12-18")
    assert [(e["date"], e["kind"]) for e in ev] == [("2026-12-10", "macro"), ("2026-12-12", "earnings"), ("2026-12-16", "macro"), ("2026-12-18", "earnings")]
    assert ev[-1]["est"]


def test_journal_endpoint_missing_and_present(srv, monkeypatch, tmp_path):
    import mt.app as _pkg
    monkeypatch.delattr(_pkg, "journal", raising=False)           # `from . import journal` checks the package attribute first
    monkeypatch.setitem(sys.modules, "mt.app.journal", None)     # forces ImportError
    st, j = jget(srv, "/api/journal")
    assert j["ok"] is False and "journal module missing" in j["error"]
    monkeypatch.delitem(sys.modules, "mt.app.journal")            # real module again (undo() would also drop the temp MT_DATA)
    import mt.app.journal  # noqa: F401  re-import binds the package attribute again
    monkeypatch.setenv("MT_DATA", str(tmp_path))                  # never touch the real journal
    st, _, _ = call(srv, "/api/journal", "POST", {"kind": "decision", "text": "hold"})
    assert st == 403                                              # no X-Mosaic header
    st, _, b = call(srv, "/api/journal", "POST", {"kind": "decision", "text": "hold S1", "sym": "qqq", "tags": "a, b"}, {"X-Mosaic": "1"})
    assert json.loads(b)["data"]["sym"] == "QQQ" and json.loads(b)["data"]["tags"] == ["a", "b"]
    st, _, b = call(srv, "/api/journal", "POST", {"kind": "bogus", "text": "x"}, {"X-Mosaic": "1"})
    assert json.loads(b)["ok"] is False
    st, j = jget(srv, "/api/journal?kind=decision&sym=QQQ")
    assert j["data"]["n"] == 1


def test_journal_module(isolated):
    from mt.app import journal
    from mt.core import MTError
    e = journal.add("note", "first", sym="spy")
    e2 = journal.add("review", "amend", link=e["id"], author="claude")
    assert e["author"] == "soren" and e["sym"] == "SPY" and e2["author"] == "claude"
    assert [x["id"] for x in journal.list()] == [e2["id"], e["id"]] and journal.get(e["id"])["text"] == "first"
    assert len(journal.path().read_text().splitlines()) == 2
    for bad in (("bogus", "x"), ("note", " "), ("note", "x" * 9000)):
        with pytest.raises(MTError):
            journal.add(*bad)
    with pytest.raises(MTError):
        journal.add("note", "x", sym="bad sym!")
    with pytest.raises(MTError):
        journal.add("note", "x", author="bot")


def test_scorecard_bt_endpoint(srv, monkeypatch):
    from mt.app import lab
    monkeypatch.setattr(lab, "load_qld", lambda: _series(1500, 9))
    st, j = jget(srv, "/api/scorecard_bt")
    assert j["ok"], j
    d = j["data"]
    assert d["n_months"] > 24 and d["stats"]["vs_qqq"]["n"] > 24 and d["stats"]["vs_spy"]["n"] > 24
    assert len(d["s1_pct"]) == len(d["months"]) == len(d["spy_pct"])
