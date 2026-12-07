"""pead.py tests: synthetic EDGAR facts and prices only, no network. Covers SUE math, Q4 derivation, point-in-time (`filed`, later restatements
ignored), split adjustment, strictly-after-filing entry, t-distribution p, quarter-clustered spread estimator on planted signal and noise,
cost deduction, the pre-registered pass bar and the live `pead_signal` contract."""
import datetime as dt
import math

import numpy as np
import pytest

from mt import pead as PD

O = dt.date.toordinal


def D(y, m, d):
    return dt.date(y, m, d)


def synth_facts(years=range(2010, 2016), eps_fn=None, extra=None):
    """Calendar-year company: 10-Q filed ~40 days after quarter end, 10-K filed Feb 25. EPS of quarter i (0-based) from eps_fn(i)."""
    eps_fn = eps_fn or (lambda i: 1.0 + 0.1 * i + (0.05 if i % 3 == 0 else -0.03 * (i % 2)))
    units, i = [], 0
    qe = [(1, 1, 3, 31), (4, 1, 6, 30), (7, 1, 9, 30), (10, 1, 12, 31)]
    for y in years:
        vals = [eps_fn(i + k) for k in range(4)]
        for k, (sm, sd, em, ed) in enumerate(qe[:3]):
            end = D(y, em, ed)
            filed = (end + dt.timedelta(days=40)).isoformat()
            units.append({"start": D(y, sm, sd).isoformat(), "end": end.isoformat(), "val": vals[k], "filed": filed, "form": "10-Q", "fp": f"Q{k + 1}"})
            if k == 2:   # 9M YTD
                units.append({"start": D(y, 1, 1).isoformat(), "end": end.isoformat(), "val": sum(vals[:3]), "filed": filed, "form": "10-Q", "fp": "Q3"})
        units.append({"start": D(y, 1, 1).isoformat(), "end": D(y, 12, 31).isoformat(), "val": sum(vals), "filed": D(y + 1, 2, 25).isoformat(),
                      "form": "10-K", "fp": "FY"})
        i += 4
    units += extra or []
    return {"facts": {"us-gaap": {"EarningsPerShareDiluted": {"units": {"USD/shares": units}}}}}


# ---------------------------------------------------------------- SUE math
def test_sue_from_hand_computed():
    e = [1.0, 1.1, 1.0, 1.2, 1.1, 1.3, 1.2, 1.2, 1.4, 1.2, 1.4, 1.3, 1.9]
    d = np.array(e[4:]) - np.array(e[:-4])
    sd = np.std(d[:8], ddof=1)
    sue, dq = PD.sue_from(e)
    assert dq == pytest.approx(e[12] - e[8])
    assert sue == pytest.approx((e[12] - e[8]) / sd)


def test_sue_excludes_current_diff_from_std_and_floors_std():
    flat = [1.0] * 12 + [1.5]
    sue, d = PD.sue_from(flat)
    assert d == pytest.approx(0.5) and sue == pytest.approx(0.5 / PD.STD_FLOOR)


# ---------------------------------------------------------------- facts -> events
def test_events_use_filed_date_and_derive_q4():
    cf = synth_facts()
    evs = PD.build_events(cf)
    assert evs, "20+ quarters must give events"
    ends = [dt.date.fromordinal(e["end"]) for e in evs]
    assert ends[0] == D(2013, 3, 31)                      # 12 prior quarters needed -> first event is quarter index 12
    for e in evs:
        end, filed = dt.date.fromordinal(e["end"]), dt.date.fromordinal(e["filed"])
        assert filed > end
        if end.month == 12:
            assert filed == D(end.year + 1, 2, 25)        # Q4 comes with the 10-K, not the period end
        else:
            assert filed == end + dt.timedelta(days=40)
    q4 = [e for e in evs if dt.date.fromordinal(e["end"]).month == 12][0]
    fn = lambda i: 1.0 + 0.1 * i + (0.05 if i % 3 == 0 else -0.03 * (i % 2))
    idx = 4 * (dt.date.fromordinal(q4["end"]).year - 2010) + 3
    assert q4["eps"] == pytest.approx(fn(idx))             # FY minus 9M YTD recovers the quarter


def test_too_short_history_gives_no_event():
    assert PD.build_events(synth_facts(years=range(2010, 2013))) == []


def test_point_in_time_later_restatement_not_used():
    base = PD.build_events(synth_facts())
    target = base[0]
    # a restatement of the year-ago quarter filed AFTER the target filing date (huge change) must not move the target's SUE
    yago_end = D(2012, 3, 31)
    late = {"start": D(2012, 1, 1).isoformat(), "end": yago_end.isoformat(), "val": 9.99,
            "filed": (dt.date.fromordinal(target["filed"]) + dt.timedelta(days=5)).isoformat(), "form": "10-Q", "fp": "Q1"}
    again = PD.build_events(synth_facts(extra=[late]))
    assert again[0]["sue"] == pytest.approx(target["sue"])
    # ...but the SAME restatement filed before the target filing date is used
    early = dict(late, filed=(dt.date.fromordinal(target["filed"]) - dt.timedelta(days=5)).isoformat())
    changed = PD.build_events(synth_facts(extra=[early]))
    assert changed[0]["sue"] != pytest.approx(target["sue"])


def test_amendments_and_other_forms_ignored():
    extra = [{"start": "2012-01-01", "end": "2012-03-31", "val": 50.0, "filed": "2012-04-01", "form": "8-K", "fp": "Q1"},
             {"start": "2012-01-01", "end": "2012-03-31", "val": 50.0, "filed": "2012-04-01", "form": "10-Q/A", "fp": "Q1"}]
    a = PD.build_events(synth_facts())
    b = PD.build_events(synth_facts(extra=extra))
    assert [e["sue"] for e in a] == pytest.approx([e["sue"] for e in b])


def test_split_adjustment_to_event_date_units():
    cf = synth_facts()
    base = PD.build_events(cf)
    # 2:1 split with ex-date after the year-ago filings but before the last event: history is halved, current EPS is already post-split
    last = base[-1]
    ex = last["filed"] - 200
    adj = PD.build_events(cf, splits=[(ex, 2.0)])
    older = [(a, b) for a, b in zip(adj, base) if b["filed"] < ex]
    assert all(a["sue"] == pytest.approx(b["sue"]) for a, b in older)       # splits after the event date never touch it
    newer = [(a, b) for a, b in zip(adj, base) if b["filed"] >= ex]
    assert newer and any(abs(a["sue"] - b["sue"]) > 1e-9 for a, b in newer)  # events after the split see split-adjusted history


# ---------------------------------------------------------------- returns and entry timing
def _world(n=300):
    dates = np.array([O(D(2020, 1, 1)) + k for k in range(n)])
    spy = 100 * np.exp(np.cumsum(np.full(n, 0.0002)))
    return dates, spy


def test_entry_is_first_close_strictly_after_filing_and_exit_h_later():
    dates, spy = _world()
    st = spy.copy()
    filed = int(dates[50])
    i0 = 51
    st[i0:] *= 1.0                                           # flat vs SPY from entry
    st[i0 + 21:] *= 1.10                                     # +10% jump exactly at exit index
    st[i0 + 21 - 1] = spy[i0 + 21 - 1]                        # day before exit still flat
    r = PD.event_returns(dates, spy, dates, st, filed)
    assert r[21] == pytest.approx(0.10 * spy[i0 + 21] / spy[i0], abs=1e-9)     # excess = stock ret - SPY ret
    # a jump ON the filing day itself is not captured (no same-day look-ahead)
    st2 = spy.copy()
    st2[50:] *= 1.20
    r2 = PD.event_returns(dates, spy, dates, st2, filed)
    assert r2[21] == pytest.approx(0.0, abs=1e-9)
    # ...but it is in the EAR window (ends on the filing day)
    assert r2["ear"] == pytest.approx(0.20 * spy[50] / spy[48], abs=1e-9)


def test_filing_on_nontrading_day_enters_next_trading_day():
    dates = np.array([O(D(2021, 3, 1)) + k for k in range(300) if (O(D(2021, 3, 1)) + k) % 7 not in (0, 6)])
    spy = np.linspace(100, 130, len(dates))
    st = spy.copy()
    sat = next(d for d in range(int(dates[10]), int(dates[10]) + 7) if d not in set(dates.tolist()))
    i0 = int(np.searchsorted(dates, sat, side="right"))
    st[i0:] *= 1.5
    r = PD.event_returns(dates, spy, dates, st, sat)
    assert r[21] == pytest.approx(0.0, abs=1e-9)             # the jump is at the entry bar itself: entry close already includes it
    st[i0 + 1:] *= 1.5
    assert PD.event_returns(dates, spy, dates, st, sat)[21] == pytest.approx(0.5 * spy[i0 + 21] / spy[i0], abs=1e-9)


def test_unmatured_horizon_is_nan():
    dates, spy = _world(80)
    r = PD.event_returns(dates, spy, dates, spy.copy(), int(dates[40]))
    assert math.isfinite(r[21]) and math.isnan(r[63])


# ---------------------------------------------------------------- statistics
def test_t_pvalue_known_values():
    assert PD.t_pvalue(2.0, 10) == pytest.approx(0.0734, abs=2e-4)
    assert PD.t_pvalue(2.042, 30) == pytest.approx(0.05, abs=2e-4)
    assert PD.t_pvalue(0.0, 5) == pytest.approx(1.0)
    assert PD.t_pvalue(-3.0, 20) == PD.t_pvalue(3.0, 20)


def _rows(effect, noise=0.02, seed=1, quarters=24, per=30):
    rng = np.random.default_rng(seed)
    rows = []
    for q in range(quarters):
        y, m = 2019 + q // 4, 1 + 3 * (q % 4)
        for k in range(per):
            sue = rng.normal()
            rows.append({"sym": f"S{k}", "filed": O(D(y, m, 10)) + k % 5, "sue": sue, "ear": rng.normal() * 0.02,
                         "ex": {"21": effect * np.sign(sue) + rng.normal() * noise, "63": float("nan")}})
    return rows


CUTS = {"t_lo": -0.43, "t_hi": 0.43, "d_lo": -1.28, "d_hi": 1.28, "ear_med": 0.0}


def test_spread_detects_planted_effect_and_deducts_costs():
    rows = _rows(0.03)
    s = PD.spread_stats(rows, PD.sides("T1", CUTS), 21)
    assert s["n_cohorts"] == 24
    assert s["mean_gross"] == pytest.approx(0.06, abs=0.01)
    assert s["mean_net"] == pytest.approx(s["mean_gross"] - 0.004, abs=1e-12)    # 4 x 10 bp
    assert s["long_net"] == pytest.approx(0.03 - 0.002, abs=0.01)
    assert s["t"] > 5 and s["p"] < 1e-4
    assert s["ann_net_pt"] == pytest.approx(s["mean_net"] * 12 * 100)


def test_spread_on_pure_noise_is_insignificant_and_cost_negative():
    ts = []
    for seed in range(12):
        s = PD.spread_stats(_rows(0.0, noise=0.1, seed=seed), PD.sides("T1", CUTS), 21)
        ts.append(s["t"])
        assert s["mean_net"] < s["mean_gross"]
    assert sum(abs(t) > 2.6 for t in ts) <= 3
    assert abs(np.mean(ts)) < 1.5


def test_cohort_with_too_few_in_a_leg_is_dropped():
    rows = [r for r in _rows(0.03) if not (r["filed"] < O(D(2019, 4, 1)) and r["sue"] < 0)][:]
    keep_one = [r for r in _rows(0.03) if r["filed"] < O(D(2019, 4, 1)) and r["sue"] < CUTS["t_lo"]][:2]
    s = PD.spread_stats(rows + keep_one, PD.sides("T1", CUTS), 21)
    assert s["dropped_cohorts"] >= 1 and s["n_cohorts"] == 23


def test_unmatured_events_do_not_count():
    s = PD.spread_stats(_rows(0.03), PD.sides("T2", CUTS), 63)
    assert s["n_cohorts"] == 0 and math.isnan(s["t"])


def test_t4_needs_ear_confirmation():
    rows = _rows(0.0)
    for r in rows:
        r["ear"] = 0.05 if r["sue"] > 0 else -0.05
    f = PD.sides("T4", CUTS)
    assert all(f(r) == "L" for r in rows if r["sue"] >= CUTS["t_hi"])
    for r in rows:
        r["ear"] = -r["ear"]
    assert all(f(r) is None for r in rows)


def test_compute_cuts_and_bucket():
    rows = [{"sue": float(x), "ear": 0.01 * (x % 3 - 1)} for x in range(300)]
    c = PD.compute_cuts(rows)
    assert c["t_lo"] == pytest.approx(99.67, abs=0.1) and c["t_hi"] == pytest.approx(199.33, abs=0.1)
    assert PD.bucket_of(250.0, c) == "top" and PD.bucket_of(5.0, c) == "bottom" and PD.bucket_of(150.0, c) == "mid"
    assert PD.bucket_of(None, c) is None and PD.bucket_of(1.0, {"t_lo": None}) is None


def test_judge_pass_bar_every_condition_is_required():
    good = {"ann_net_pt": 2.0, "t": 3.5, "p": 0.001}
    assert PD.judge(good, 0.01)["pass"]
    assert not PD.judge(dict(good, ann_net_pt=0.9), 0.01)["pass"]          # below +1 pt/yr
    assert not PD.judge(dict(good, t=1.9, p=0.001), 0.01)["pass"]           # t < 2
    assert not PD.judge(good, -0.01)["pass"]                                # develop sample has the other sign
    assert not PD.judge(dict(good, p=0.02), 0.01)["pass"]                   # 4 x 0.02 = 0.08: fails Bonferroni
    assert PD.judge(dict(good, p=0.0124), 0.01)["p_bonferroni"] == pytest.approx(0.0496)


# ---------------------------------------------------------------- live read contract
def test_pead_signal_contract_and_days_since():
    cf = synth_facts()
    out = PD.pead_signal("TEST", today=D(2016, 6, 1), cf=cf, splits=[])
    for k in ("symbol", "sue", "bucket", "filed", "period_end", "days_since_filing", "record", "tag", "source", "as_of", "warnings", "eps"):
        assert k in out
    assert out["filed"] == "2016-02-25" and out["days_since_filing"] == (D(2016, 6, 1) - D(2016, 2, 25)).days
    assert out["tag"] == "NO-EDGE" and out["record"].startswith("NO-EDGE")
    assert out["bucket"] in ("top", "mid", "bottom")


def test_pead_signal_without_history_returns_none_not_error():
    out = PD.pead_signal("TEST", today=D(2016, 6, 1), cf=synth_facts(years=range(2010, 2012)), splits=[])
    assert out["sue"] is None and out["bucket"] is None and out["warnings"]
