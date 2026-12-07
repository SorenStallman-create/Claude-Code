"""Offline tests for mt/mosaic.py (S1 signal, data checks, NYSE calendar, holdings drift, arms ledger).

Fixtures live in tests/fixtures/mosaic/:
  qqq_month_ends.csv   every QQQ month-end price close 1999-03..2026-12 (Yahoo, plain close)
  qqq_daily_2026.csv   daily closes 2025-12-01..2026-12-02
  ledger_snippet.csv   rows of arms A, D0, D4, E, I0 from model01/forward_c2sleeve/log.csv

Run offline:  pytest tests/test_mosaic.py
Run live too: MT_LIVE=1 pytest tests/test_mosaic.py -m live   (network; skipped by default)
The reference-script comparison is skipped when MOSAIC_HOME/model01/saber_live/saber_signal.py is missing.
"""
import csv
import datetime as dt
import importlib.util
import io
import json
import os
import shutil
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from mt import mosaic as M

pytestmark = pytest.mark.filterwarnings("ignore::pytest.PytestUnknownMarkWarning")
live = pytest.mark.skipif(os.environ.get("MT_LIVE") != "1", reason="set MT_LIVE=1 to run live network tests")

FIX = Path(__file__).parent / "fixtures" / "mosaic"
D = dt.date


def _csv(name):
    with open(FIX / name, newline="") as fh:
        return list(csv.DictReader(fh))


def month_end_fixture():
    return [(D.fromisoformat(r["date"]), float(r["close"])) for r in _csv("qqq_month_ends.csv")]


def daily_fixture():
    return {D.fromisoformat(r["date"]): float(r["close"]) for r in _csv("qqq_daily_2026.csv")}


def closes_fixture(upto=None):
    """Full history: month-end bars before the daily fixture starts, real daily bars after it."""
    daily = daily_fixture()
    first = min(daily)
    out = {d: c for d, c in month_end_fixture() if d < first}
    out.update(daily)
    return {d: c for d, c in out.items() if upto is None or d <= upto}


def et(y, m, d, hh=12, mm=0):
    return dt.datetime(y, m, d, hh, mm)


def meta_for(closes, now=None):
    last = max(closes)
    t = int(dt.datetime(last.year, last.month, last.day, 21, 0, tzinfo=dt.timezone.utc).timestamp())
    return {"regularMarketPrice": closes[last], "regularMarketTime": t, "gmtoffset": -18000, "_null_close_dates": []}


def full_second(closes, **over):
    s = {"yahoo_q2": {"closes": dict(closes), "error": None}, "nasdaq": {"closes": dict(closes), "error": None}}
    s.update(over)
    return s


def s1_at(now, upto, second="same", local=None, closes=None, meta=None):
    cl = closes if closes is not None else closes_fixture(upto)
    sec = full_second(cl) if second == "same" else second
    return M.compute_s1(now=now, closes=cl, meta=meta or meta_for(cl), second=sec,
                        local=local if local is not None else ({}, []))


# ---------------------------------------------------------------- NYSE calendar
@pytest.mark.parametrize("y,m,expect,why", [
    (2026, 10, D(2026, 10, 30), "month-end Sat Oct 31 -> Fri"),
    (2026, 5, D(2026, 5, 29), "month-end Sun May 31 -> Fri"),
    (2024, 3, D(2024, 3, 28), "Good Friday Mar 29 2024 + weekend -> Thu"),
    (2018, 3, D(2018, 3, 29), "Good Friday Mar 30 2018 + weekend -> Thu"),
    (2026, 12, D(2026, 12, 31), "Thu Dec 31 2026"),
    (2027, 12, D(2027, 12, 31), "Jan 1 2028 is a Saturday: no observance, Dec 31 trades"),
    (2024, 11, D(2024, 11, 29), "day after Thanksgiving (half day) is the last session"),
    (2026, 11, D(2026, 11, 30), "Mon Nov 30 2026"),
])
def test_last_session_of_month(y, m, expect, why):
    assert M.last_session_of_month(y, m) == expect, why


def test_month_end_on_good_friday_itself():
    # Good Friday on a month-end day: March 31 2013 was a Sunday, April 2 2021: construct from the rule instead
    gf = M._easter(2026) - dt.timedelta(2)
    assert gf == D(2026, 4, 3) and not M.is_session(gf)
    assert M._easter(2027) - dt.timedelta(2) == D(2027, 3, 26)
    # a month whose last calendar day is Good Friday: March 2015? (Mar 31 2015 was Tue). Use 2002: Good Friday Mar 29
    assert not M.is_session(D(2002, 3, 29)) and M.last_session_of_month(2002, 3) == D(2002, 3, 28)


def test_half_day_month_end_is_still_the_check_day():
    last = M.last_session_of_month(2024, 11)
    assert last == D(2024, 11, 29) and M.early_close(last)
    assert M.next_session(last) == D(2024, 12, 2)
    # check is only due after 16:15 ET even though the market closed at 13:00
    before = M.next_check(et(2024, 11, 29, 14, 0))
    after = M.next_check(et(2024, 11, 29, 16, 30))
    assert before["date"] == after["date"] == "2024-11-29"
    assert before["early_close"] and not before["due_now"] and after["due_now"]
    assert before["fill_date"] == "2024-12-02"


def test_holidays_2026_2027():
    h26 = M.holidays(2026)
    assert D(2026, 4, 3) in h26 and D(2026, 7, 3) in h26 and D(2026, 6, 19) in h26 and D(2026, 11, 26) in h26
    assert D(2026, 12, 25) in h26 and D(2026, 9, 7) in h26 and D(2026, 5, 25) in h26 and D(2026, 1, 19) in h26
    h27 = M.holidays(2027)
    assert D(2027, 12, 24) in h27 and D(2027, 7, 5) in h27 and D(2027, 6, 18) in h27 and D(2027, 3, 26) in h27
    assert D(2027, 1, 1) in h27
    assert D(2021, 12, 31) not in M.holidays(2021) and D(2022, 1, 1) not in M.holidays(2022)  # Sat Jan 1: no observance
    assert M.early_close(D(2026, 12, 24)) and M.early_close(D(2026, 11, 27)) and not M.early_close(D(2026, 12, 23))


def test_next_check_and_fill_for_known_months():
    # matches RUNBOOK: Fri 10-30 -> Mon 11-02; Mon 11-30 -> 12-01; Thu 12-31 -> Mon 2027-01-04
    assert (M.next_check(et(2026, 10, 25))["date"], M.next_check(et(2026, 10, 25))["fill_date"]) == ("2026-10-30", "2026-11-02")
    assert (M.next_check(et(2026, 11, 2))["date"], M.next_check(et(2026, 11, 2))["fill_date"]) == ("2026-11-30", "2026-12-01")
    nc = M.next_check(et(2026, 12, 3))
    assert (nc["date"], nc["fill_date"], nc["weekday"], nc["fill_weekday"]) == ("2026-12-31", "2027-01-04", "Thu", "Mon")


def test_next_check_rolls_after_check_day():
    assert M.next_check(et(2026, 12, 31, 10))["date"] == "2026-12-31"
    assert M.next_check(et(2026, 12, 31, 17))["due_now"] is True
    assert M.next_check(et(2027, 1, 1, 9))["date"] == "2027-01-29"       # Jan 1 2027 holiday, still January


# ---------------------------------------------------------------- bar state (market hours, US/Eastern)
@pytest.mark.parametrize("now,last_bar,state", [
    (et(2026, 12, 2, 11, 0), D(2026, 12, 2), "intraday"),     # Wed during the session
    (et(2026, 12, 2, 16, 5), D(2026, 12, 2), "intraday"),     # closed but inside the 16:15 settling window
    (et(2026, 12, 2, 16, 30), D(2026, 12, 2), "final"),
    (et(2026, 12, 3, 2, 0), D(2026, 12, 2), "final"),         # overnight
    (et(2026, 12, 5, 12, 0), D(2026, 12, 4), "final"),        # Saturday
    (et(2026, 12, 3, 17, 0), D(2026, 12, 2), "stale"),        # Thu evening, Thursday bar missing
    (et(2026, 11, 30, 9, 0), D(2026, 11, 27), "final"),       # Monday pre-market, Fri half-day bar
    (et(2026, 12, 28, 12, 0), D(2026, 12, 24), "final"),      # Fri Dec 25 holiday: Thu Dec 24 is last session
])
def test_bar_state(now, last_bar, state):
    assert M.bar_state(last_bar, now)[0] == state


def test_market_status_labels():
    assert M.market_status(et(2026, 12, 2, 10)).startswith("OPEN")
    assert "settling" in M.market_status(et(2026, 12, 2, 16, 5))
    assert "after close" in M.market_status(et(2026, 12, 2, 17))
    assert "non-session" in M.market_status(et(2026, 12, 5, 11))
    assert M.market_status(et(2026, 11, 27, 12, 30)).startswith("OPEN")          # half day closes at 13:00
    assert "settling" in M.market_status(et(2026, 11, 27, 14))                   # closed, but check waits for 16:15


# ---------------------------------------------------------------- the S1 rule
def _me(vals):
    return [(D(2000 + i // 12, i % 12 + 1, 28), v) for i, v in enumerate(vals)]


def test_first_month_with_12_points():
    assert M.replay(_me([100.0] * 11)) == []
    h = M.replay(_me([100.0] * 12))
    assert len(h) == 1 and h[0][1] == "IN"


def test_start_state_rules():
    # dd <= -20% and close <= 10m avg -> starts OUT
    assert M.replay(_me([100.0] * 11 + [70.0]))[0][1] == "OUT"
    # dd <= -20% but close > 10m avg (high is older than 10 months) -> starts IN
    assert M.replay(_me([100.0, 100.0] + [10.0] * 9 + [79.0]))[0][1] == "IN"
    # -19% is not enough
    assert M.replay(_me([100.0] * 11 + [81.0]))[0][1] == "IN"


def test_exit_threshold_is_inclusive_despite_float_error():
    # 80/100 - 1 is -0.19999999999999996 in floating point; the rule says <= -20% so exactly 80.00 exits
    hist = M.replay(_me([100.0] * 12 + [80.0]))
    assert hist[-1][1] == "OUT"
    assert M.replay(_me([100.0] * 12 + [80.01]))[-1][1] == "IN"


def test_reentry_needs_close_above_avg_and_ignores_drawdown():
    vals = [100.0] * 12 + [70.0]                       # exits
    assert M.replay(_me(vals))[-1][1] == "OUT"
    # re-entry only needs close > mean of last 10 month-ends, even while still >20% below the high
    avg = sum((vals + [60.0])[-10:]) / 10
    assert avg > 60 and M.replay(_me(vals + [60.0]))[-1][1] == "OUT"
    v2 = vals + [60.0, 70.0, 80.0, 95.0, 120.0]
    h = M.replay(_me(v2))
    assert [x[1] for x in h][-1] == "IN"
    # equality does not re-enter: a close exactly equal to the 10-month average (incl. itself) stays OUT
    base = [100.0] * 12 + [70.0] + [50.0] * 9          # 22 months, OUT
    x = sum(base[-9:]) / 9                              # solves x == (sum(last 9) + x) / 10
    assert M.replay(_me(base))[-1][1] == "OUT"
    assert abs(x - (sum(base[-9:]) + x) / 10) < 1e-9
    assert M.replay(_me(base + [x]))[-1][1] == "OUT"
    assert M.replay(_me(base + [x + 0.01]))[-1][1] == "IN"


def test_golden_transitions_full_history():
    hist = M.replay(month_end_fixture())
    assert len(hist) == 323 and hist[0][0] == D(2000, 2, 29)
    trans, prev = [], None
    for d, st, _ in hist:
        if st != prev:
            trans.append((d.isoformat(), st))
            prev = st
    assert trans == [
        ("2000-02-29", "IN"), ("2000-05-31", "OUT"), ("2000-06-30", "IN"), ("2000-10-31", "OUT"),
        ("2003-02-28", "IN"), ("2003-03-31", "OUT"), ("2003-04-30", "IN"), ("2008-02-29", "OUT"),
        ("2008-05-30", "IN"), ("2008-09-30", "OUT"), ("2009-05-29", "IN"), ("2009-06-30", "OUT"),
        ("2009-07-31", "IN"), ("2022-04-29", "OUT"), ("2023-01-31", "IN")]
    assert hist[-1][1] == "IN" and hist[-1][0] == D(2026, 12, 2)


def _load_reference():
    ref = M.home() / "model01/saber_live/saber_signal.py"
    if not ref.exists():
        pytest.skip(f"reference script not found: {ref}")
    spec = importlib.util.spec_from_file_location("saber_ref", ref)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_replay_equals_reference_for_every_month():
    ref = _load_reference()
    me = month_end_fixture()
    mine, theirs = M.replay(me), ref.replay(me)
    assert len(mine) == len(theirs) == 323
    for a, b in zip(mine, theirs):
        assert a[0] == b[0] and a[1] == b[1], f"state differs at {a[0]}: {a[1]} vs {b[1]}"
        assert a[2]["hi12"] == b[3] and abs(a[2]["dd"] - b[4]) < 1e-12 and abs(a[2]["avg10"] - b[5]) < 1e-9


def test_month_ends_from_daily_bars_match_fixture_month_ends():
    cl = closes_fixture()
    me = M.month_ends(cl)
    fixture = dict(month_end_fixture())
    assert me[-1][0] == D(2026, 12, 2)                       # partial December
    for d, c in me[:-1]:
        assert fixture[d] == c


# ---------------------------------------------------------------- compute_s1 end to end (offline)
def test_s1_midmonth_numbers():
    d = s1_at(et(2026, 12, 3, 10, 0), D(2026, 12, 2))
    assert d["state"] == "IN" and d["state_date"] == "2026-11-30" and d["provisional"] is True
    assert d["state_asif"] == "IN" and d["asif_differs"] is False and d["bar_state"] == "final"
    lv = d["levels"]
    assert lv["hi12"] == 739.77 and lv["exit_line"] == 591.82 and lv["close"] == 666.26
    assert lv["exit_margin_pct"] == 12.58 and lv["drop_to_exit_pct"] == -11.17
    assert lv["reentry_line"] == 687.91 and lv["reentry_margin_pct"] == -3.15
    assert d["confirmed_levels"]["close"] == 658.15 and d["confirmed_levels"]["date"] == "2026-11-30"
    assert d["target_weights"] == {"QQQ": 0.8, "QLD": 0.2, "TBILL": 0.0}
    assert d["next_check"]["date"] == "2026-12-31" and d["next_check"]["fill_date"] == "2027-01-04"
    assert [m[0] for m in d["month_ends"]][-3:] == ["2026-10-30", "2026-11-30", "2026-12-02"]


def test_s1_month_end_day_before_and_after_the_close():
    cl = closes_fixture(D(2026, 11, 30))
    before = s1_at(et(2026, 11, 30, 15, 0), None, closes=cl)
    assert before["bar_state"] == "intraday" and before["provisional"] is True
    assert before["state_date"] == "2026-10-30"                  # the Nov 30 bar is NOT used for the confirmed state
    assert before["data_check"]["status"] == "WARN"
    after = s1_at(et(2026, 11, 30, 16, 30), None, closes=cl)
    assert after["bar_state"] == "final" and after["provisional"] is False
    assert after["state_date"] == "2026-11-30" and after["levels"]["close"] == 658.15
    assert after["levels"]["hi12"] == 739.77 and after["data_check"]["status"] == "OK"


@pytest.mark.parametrize("now", [et(2026, 10, 31, 12), et(2026, 11, 1, 20)])
def test_s1_month_end_on_a_weekend(now):
    d = s1_at(now, D(2026, 10, 30))
    assert d["provisional"] is False and d["state_date"] == "2026-10-30" and d["bar_state"] == "final"
    assert d["levels"]["close"] == 690.49 and d["levels"]["hi12"] == 739.77
    assert d["next_check"]["date"] == "2026-11-30" and d["data_check"]["status"] == "OK"


def test_s1_month_complete_even_if_data_lacks_the_calendar_last_session():
    # Nov 30 bar missing: Nov looks like it ended Nov 27; flagged as a calendar mismatch, never silently accepted
    cl = {k: v for k, v in closes_fixture(D(2026, 12, 2)).items() if k != D(2026, 11, 30)}
    d = s1_at(et(2026, 12, 3, 10), None, closes=cl, second="same")
    assert d["data_check"]["status"] == "WARN"
    assert any("calendar" in i and "2026-11-27" in i for i in d["data_check"]["issues"])


def test_data_check_ok_message_and_sources():
    d = s1_at(et(2026, 12, 3, 10), D(2026, 12, 2))
    dc = d["data_check"]
    assert dc["status"] == "OK" and dc["message"].startswith("DATA CHECK OK")
    assert set(dc["dates_checked"]) == {"2026-09-30", "2026-10-30", "2026-11-30", "2026-12-02"}
    assert dc["sources"]["nasdaq"]["status"] == "ok" and dc["sources"]["yahoo_q2"]["n_compared"] == 4
    assert dc["mismatches"] == [] and d["warnings"] == []


@pytest.mark.parametrize("delta,status", [(0.01, "OK"), (0.015, "OK"), (0.02, "FAIL"), (-0.05, "FAIL")])
def test_one_and_a_half_cent_tolerance(delta, status):
    cl = closes_fixture(D(2026, 12, 2))
    nq = dict(cl)
    nq[D(2026, 11, 30)] = round(nq[D(2026, 11, 30)] + delta, 4)
    d = s1_at(et(2026, 12, 3, 10), None, closes=cl, second=full_second(cl, nasdaq={"closes": nq, "error": None}))
    assert d["data_check"]["status"] == status
    if status == "FAIL":
        mm = d["data_check"]["mismatches"][0]
        assert mm["date"] == "2026-11-30" and "Nasdaq" in mm["what"]
        assert any(w.startswith("FAIL") for w in d["warnings"])
        assert "Do not trade" in d["warnings"][0]


def test_yahoo_query2_mismatch_and_local_file_mismatch_fail():
    cl = closes_fixture(D(2026, 12, 2))
    q2 = dict(cl)
    q2[D(2026, 12, 2)] += 0.5
    d = s1_at(et(2026, 12, 3, 10), None, closes=cl, second=full_second(cl, yahoo_q2={"closes": q2, "error": None}))
    assert d["data_check"]["status"] == "FAIL" and "query2" in d["data_check"]["mismatches"][0]["what"]
    loc = ({D(2026, 9, 30): 739.77 + 1.0}, ["x"])
    d2 = s1_at(et(2026, 12, 3, 10), D(2026, 12, 2), local=loc)
    assert d2["data_check"]["status"] == "FAIL" and "local" in d2["data_check"]["mismatches"][0]["what"]


def test_meta_price_vs_last_bar_when_final():
    cl = closes_fixture(D(2026, 12, 2))
    meta = meta_for(cl)
    meta["regularMarketPrice"] = cl[D(2026, 12, 2)] + 0.20
    d = s1_at(et(2026, 12, 3, 10), None, closes=cl, meta=meta)
    assert d["data_check"]["status"] == "FAIL"
    assert d["data_check"]["mismatches"][0]["what"].startswith("meta.regularMarketPrice")


def test_no_independent_source_is_partial_not_ok():
    cl = closes_fixture(D(2026, 12, 2))
    down = {"yahoo_q2": {"closes": cl, "error": None}, "nasdaq": {"closes": None, "error": "timeout"}}
    d = s1_at(et(2026, 12, 3, 10), None, closes=cl, second=down)
    assert d["data_check"]["status"] == "PARTIAL" and "only Yahoo query2" in d["data_check"]["message"]
    assert d["data_check"]["sources"]["nasdaq"]["status"] == "unavailable"
    both = {"yahoo_q2": {"closes": None, "error": "x"}, "nasdaq": {"closes": None, "error": "y"}}
    assert s1_at(et(2026, 12, 3, 10), None, closes=cl, second=both)["data_check"]["status"] == "PARTIAL"


def test_stale_bar_warns_and_names_the_unsettled_yahoo_bar():
    cl = closes_fixture(D(2026, 12, 2))
    meta = meta_for(cl)
    meta["_null_close_dates"] = ["2026-12-03"]
    d = s1_at(et(2026, 12, 3, 21, 0), None, closes=cl, meta=meta)
    assert d["bar_state"] == "stale" and d["data_check"]["status"] == "WARN"
    msg = d["warnings"][0]
    assert "STALE" in msg and "2026-12-03" in msg and "not published" in msg


def test_intraday_bar_is_excluded_from_confirmed_state():
    cl = closes_fixture(D(2026, 12, 2))
    d = s1_at(et(2026, 12, 2, 11, 0), None, closes=cl)
    assert d["bar_state"] == "intraday" and d["data_check"]["status"] == "WARN"
    assert d["state_date"] == "2026-11-30" and "intraday" in d["warnings"][0]
    assert "2026-12-02" not in d["data_check"]["dates_checked"]        # an unfinished bar is never "verified"


def test_flip_to_out_is_reported_as_asif_difference():
    cl = closes_fixture(D(2026, 12, 2))
    cl[D(2026, 12, 2)] = 580.0                                          # below the 591.82 exit line
    d = s1_at(et(2026, 12, 3, 10), None, closes=cl)
    assert d["state"] == "IN" and d["state_asif"] == "OUT" and d["asif_differs"] is True
    assert d["target_weights"]["TBILL"] == 0.0                          # the confirmed state still decides what to hold


# ---------------------------------------------------------------- JSON provenance + text rendering
def test_every_json_key_has_a_source_group_and_timestamp():
    d = s1_at(et(2026, 12, 3, 10), D(2026, 12, 2))
    d.pop("_closes")
    assert M.unstamped_keys(d) == []
    assert d["retrieved_utc"].endswith("Z") and len(d["retrieved_utc"]) == 20
    for name, g in d["sources"].items():
        assert g["source"] and g["as_of"] and g["fields"], name
    json.dumps(d, default=str)


def test_render_s1_prints_data_check_and_source_line():
    d = s1_at(et(2026, 12, 3, 10), D(2026, 12, 2))
    d.pop("_closes")
    buf = io.StringIO()
    with redirect_stdout(buf):
        M.render_s1(d)
    out = buf.getvalue().rstrip().splitlines()
    assert any(l.startswith("DATA CHECK OK") for l in out)
    assert out[-1].startswith("Source: Yahoo Finance") and "| as of 2026-12-02 close" in out[-1] and "| retrieved " in out[-1]
    cl = closes_fixture(D(2026, 12, 2))
    bad = s1_at(et(2026, 12, 3, 10), None, closes=cl,
                second=full_second(cl, nasdaq={"closes": {**cl, D(2026, 12, 2): 1.0}, "error": None}))
    bad.pop("_closes")
    buf = io.StringIO()
    with redirect_stdout(buf):
        M.render_s1(bad)
    assert "!! DATA CHECK FAIL" in buf.getvalue()


def test_verify_reference_parses_and_compares(tmp_path, monkeypatch):
    d = s1_at(et(2026, 12, 3, 10), D(2026, 12, 2))
    ref = tmp_path / "model01/saber_live"
    ref.mkdir(parents=True)
    body = ("print('Saber 1.0 signal  |  check close date 2026-12-02  |  QQQ PRICE close 666.26')\n"
            "print('  12-month high of month-end closes : %s   drawdown -9.94%%')\n"
            "print('  10-month average of month-end closes: %s')\n"
            "print('  STATE: %s   (previous month-end state: IN)')\n")
    (ref / "saber_signal.py").write_text(body % ("739.77", "687.91", "IN"))
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path))
    assert M.verify_reference(d)["ok"] is True
    (ref / "saber_signal.py").write_text(body % ("739.77", "687.91", "OUT"))
    assert M.verify_reference(d)["ok"] is False
    (ref / "saber_signal.py").write_text(body % ("739.77", "700.00", "IN"))
    assert M.verify_reference(d)["ok"] is False
    (ref / "saber_signal.py").unlink()

    def boom(*a, **k):
        raise M.MTError("offline")
    monkeypatch.setattr(M, "fetch_daily", boom)
    r = M.verify_reference(d)          # no reference script: in-package fallback, offline -> skipped (None), not an error
    assert r["ok"] is None and "in-package" in r["msg"]


def test_inpackage_reference_matches_rule():
    import datetime as dtm
    closes = {}
    for i in range(14):                 # 14 months, flat 100 then a final month at 70 (-30% from high): OUT
        m = i % 12 + 1
        y = 2025 + i // 12
        closes[dtm.date(y, m, 28)] = 100.0 if i < 13 else 70.0
    s1 = {"state_asif": "OUT", "as_of": "2026-02-28", "levels": {"hi12": 100.0, "reentry_line": 97.0}}
    r = M.inpackage_reference(s1, closes=closes)
    assert r["reference"]["state"] == "OUT" and r["ok"] is True


# ---------------------------------------------------------------- holdings drift (hand-computed)
def _stub(state="IN", qqq=600.0):
    tw = ({"QQQ": 0.8, "QLD": 0.2, "TBILL": 0.0} if state == "IN" else {"QQQ": 0.0, "QLD": 0.0, "TBILL": 1.0})
    return {"state": state, "qqq_live": qqq, "clock_et": "2026-12-03 10:00", "target_weights": tw}


def test_holdings_drift_hand_computed():
    # 10 QQQ @600 = 6000, 50 QLD @80 = 4000, cash 500 -> sleeve 10500
    raw = {"QQQ": 10, "QLD": 50, "cost": {"QQQ": 5500, "QLD": 3000}, "cash": 500}
    h = M.holdings_status(_stub(), raw, price_fn=lambda t: {"QLD": 80.0}[t])
    assert h["sleeve_value"] == 10500.0 and h["cash_usd"] == 500.0
    pos = {p["ticker"]: p for p in h["positions"]}
    assert pos["QQQ"]["value"] == 6000.0 and pos["QQQ"]["pnl"] == 500.0 and pos["QQQ"]["pnl_pct"] == 9.09
    assert pos["QLD"]["value"] == 4000.0 and pos["QLD"]["pnl"] == 1000.0 and pos["QLD"]["pnl_pct"] == 33.33
    assert pos["QQQ"]["weight_pct"] == 57.14 and pos["QLD"]["weight_pct"] == 38.1
    assert h["cost_basis"] == 8500.0 and h["pnl_total"] == 1500.0 and h["pnl_total_pct"] == 17.65
    dr = {x["bucket"]: x for x in h["drift"]}
    # target 80/20/0 of 10500 = 8400 / 2100 / 0
    assert dr["QQQ"]["weight_pct"] == 57.14 and dr["QQQ"]["drift_pts"] == -22.86 and dr["QQQ"]["trade_usd"] == 2400.0
    assert dr["QLD"]["weight_pct"] == 38.1 and dr["QLD"]["drift_pts"] == 18.1 and dr["QLD"]["trade_usd"] == -1900.0
    assert dr["TBILL"]["weight_pct"] == 4.76 and dr["TBILL"]["trade_usd"] == -500.0
    assert round(sum(x["trade_usd"] for x in h["drift"]), 6) == 0
    assert all(x["outside_1pct_band"] for x in h["drift"])


def test_holdings_band_boundary_is_exactly_one_point():
    # sleeve 10,000: QQQ 7,900 (79.0%) -> exactly 1.0 pt off: inside the band; 7,850 -> 1.5 pt: outside
    def run(q, l):
        raw = {"QQQ": q / 100.0, "QLD": l / 50.0}
        return {x["bucket"]: x for x in M.holdings_status(_stub(qqq=100.0), raw, price_fn=lambda t: 50.0)["drift"]}
    inside = run(7900, 2100)
    assert inside["QQQ"]["drift_pts"] == -1.0 and inside["QQQ"]["outside_1pct_band"] is False
    assert inside["QLD"]["drift_pts"] == 1.0 and inside["QLD"]["outside_1pct_band"] is False
    out = run(7850, 2150)
    assert out["QQQ"]["outside_1pct_band"] and out["QQQ"]["trade_usd"] == 150.0 and out["QLD"]["trade_usd"] == -150.0


def test_holdings_when_s1_is_out_and_without_cost():
    raw = {"QQQ": 5, "QLD": 10, "tbill": 200}
    h = M.holdings_status(_stub("OUT", 500.0), raw, price_fn=lambda t: 40.0)
    # 2500 + 400 + 200 = 3100; target 100% T-bills
    assert h["sleeve_value"] == 3100.0 and h["pnl_total"] is None and h["cost_basis"] is None
    dr = {x["bucket"]: x for x in h["drift"]}
    assert dr["QQQ"]["trade_usd"] == -2500.0 and dr["QLD"]["trade_usd"] == -400.0 and dr["TBILL"]["trade_usd"] == 2900.0
    assert dr["TBILL"]["weight_pct"] == 6.45 and dr["TBILL"]["target_pct"] == 100.0
    assert "T-bills" in h["action_hint"]


def test_holdings_qqqm_counts_as_the_qqq_leg_and_empty_is_an_error():
    h = M.holdings_status(_stub(), {"QQQM": 20, "QLD": 25}, price_fn=lambda t: {"QQQM": 200.0, "QLD": 80.0}[t])
    dr = {x["bucket"]: x for x in h["drift"]}
    assert h["sleeve_value"] == 6000.0 and dr["QQQ"]["weight_pct"] == 66.67 and dr["QLD"]["weight_pct"] == 33.33
    with pytest.raises(M.MTError):
        M.holdings_status(_stub(), {"cost": {}}, price_fn=lambda t: 1.0)


# ---------------------------------------------------------------- arms ledger
@pytest.fixture
def ledger(tmp_path, monkeypatch):
    dst = tmp_path / "model01/forward_c2sleeve"
    dst.mkdir(parents=True)
    shutil.copy(FIX / "ledger_snippet.csv", dst / "log.csv")
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path))
    return tmp_path


def arms_by_id(d):
    return {x["arm"]: x for x in d["arms"]}


def test_arms_numbers_basis_and_benchmark(ledger):
    d = M.compute_arms(now=et(2026, 12, 3, 10))
    a = arms_by_id(d)
    assert d["start_date"] == "2026-11-02" and d["ledger_status"] == "on schedule"
    assert d["latest_check"] == "2026-11-30" and d["expected_latest_check"] == "2026-11-30"
    assert a["A"]["equity_usd"] == 94559.70 and a["A"]["since_inception_pct"] == -5.44
    # QQQ: 695.32 open -> 658.15 close = -5.35% price only; with the same 10 bp entry cost as arm A it is -5.44%
    assert a["A"]["qqq_price_only_pct"] == -5.35 and a["A"]["qqq_since_inception_pct"] == -5.44
    assert a["A"]["excess_vs_qqq_pt"] == 0.0
    assert a["I"]["start_usd"] == 10000.0 and a["I"]["since_inception_pct"] == -6.81
    assert a["I"]["excess_vs_qqq_pt"] == round(-6.81 - -5.44, 2)
    assert a["D"]["subaccounts"] == 2 and a["D"]["subs_at_latest"] == 1       # D0 checked, D4 still on its start row
    assert a["E"]["state"] == "HALF"
    for x in d["arms"]:
        assert x["number_basis"] == "pre-fill close mark, price-only" and x["pre_fill"] is True
        assert x["mark_date"] == "2026-11-30"
    assert "price-only" in d["basis"]["distributions_taxes"] and "2026-11-02" in d["basis"]["qqq_same_basis"]
    assert any("post-fill row is not logged" in n for n in d["notes"])
    assert a["A"]["fills_unlogged"] == ["A"] and a["D"]["fills_unlogged"] == ["D0"]
    assert sorted(a["I"]["fills_unlogged"]) == ["I0"]


def test_arms_stale_detection(ledger):
    # Dec 10: D4's p=4 check (Dec 4) is overdue; A, E, I (p=0) are fine
    d = M.compute_arms(now=et(2026, 12, 10, 10))
    a = arms_by_id(d)
    assert d["ledger_status"] == "STALE" and a["D"]["stale"] and not a["A"]["stale"]
    assert a["D"]["expected_check"] == "2026-12-04" and "D4" in a["D"]["behind"][0]
    assert any(n.startswith("LEDGER STALE") for n in d["notes"])
    # next month-end passed with no new rows: everything is stale
    d2 = M.compute_arms(now=et(2027, 1, 5, 10))
    assert all(x["stale"] for x in d2["arms"]) and d2["expected_latest_check"] == "2026-12-31"
    assert "1 session" not in d2["arms"][0]["behind"][0] and "last row 2026-11-30" in d2["arms"][0]["behind"][0]


def test_arms_check_day_itself_is_not_stale(ledger):
    d = M.compute_arms(now=et(2026, 12, 4, 10))          # Dec 4 = D4's check day; row is written tonight
    assert arms_by_id(d)["D"]["stale"] is False


def test_arms_single_arm_rows_and_bad_letter(ledger):
    d = M.compute_arms("D", now=et(2026, 12, 3, 10))
    assert [x["arm"] for x in d["arms"]] == ["D"] and len(d["arms"][0]["rows"]) == 3
    assert d["arms"][0]["rows"][0]["arm"] == "D0"
    with pytest.raises(M.MTError):
        M.compute_arms("B", now=et(2026, 12, 3, 10))        # B not in the snippet


def test_arms_missing_ledger_degrades(tmp_path, monkeypatch):
    monkeypatch.setenv("MOSAIC_HOME", str(tmp_path))
    d = M.compute_arms(now=et(2026, 12, 3, 10))
    assert d["available"] is False and "MOSAIC_HOME" in d["message"] and d["retrieved_utc"]
    assert M.unstamped_keys(d) == []


def test_arms_json_provenance_and_render(ledger):
    d = M.compute_arms(now=et(2026, 12, 10, 10))
    assert M.unstamped_keys(d) == [] and d["retrieved_utc"].endswith("Z")
    for name, g in d["sources"].items():
        assert g["source"] and g["as_of"], name
    buf = io.StringIO()
    with redirect_stdout(buf):
        M.render_arms(d)
    out = buf.getvalue()
    assert "!! LEDGER STALE" in out and "since 2026-11-02" in out and "QQQ same basis" in out
    assert "pre-fill close mark, price-only" in out and "Basis:" in out
    assert out.rstrip().splitlines()[-1].startswith("Source: ") and "as of mark 2026-11-30" in out.splitlines()[-1]


# ---------------------------------------------------------------- live (network)
@live
@pytest.mark.live
def test_live_s1_json_is_complete():
    d = M.compute_s1(fresh=True)
    d.pop("_closes")
    assert M.unstamped_keys(d) == []
    assert d["data_check"]["status"] in ("OK", "PARTIAL", "WARN")           # FAIL would mean real vendor disagreement
    assert d["data_check"]["sources"]["nasdaq"]["status"] in ("ok", "unavailable", "no overlap")
    assert d["state"] in ("IN", "OUT") and d["levels"]["exit_line"] == round(d["levels"]["hi12"] * 0.8, 2)


@live
@pytest.mark.live
def test_live_state_matches_reference_script():
    ref = M.home() / "model01/saber_live/saber_signal.py"
    if not ref.exists():
        pytest.skip("reference script missing")
    d = M.compute_s1(fresh=True, check=False)
    d.pop("_closes")
    v = M.verify_reference(d)
    assert v["ok"] is True, v


@live
@pytest.mark.live
def test_live_yahoo_daily_bars_not_monthly():
    cl, meta = M.fetch_daily("QQQ", "2026-01-01", ttl=0, min_bars=20)
    assert meta.get("dataGranularity") in (None, "1d") and len(cl) > 100
