"""mt.risk: offline tests on synthetic series (no network)."""
import math

import numpy as np
import pytest

from mt import predict as P
from mt import risk as R


def bdays(n, start="2000-01-03"):
    d = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(int(n * 1.5) + 10, "D"))
    return np.array([x for x in d if x.astype("datetime64[D]").astype(object).weekday() < 5])[:n]


def series(n=3500, seed=1, vol=0.01, sym="SYN"):
    rng = np.random.default_rng(seed)
    v = vol * np.exp(0.6 * np.cumsum(rng.normal(0, 0.05, n)) % 1.5)          # slowly varying vol
    r = rng.normal(0.0003, 1, n) * v
    return P.make_series(bdays(n), 100 * np.exp(np.cumsum(r)), symbol=sym)


def test_realized_mdd_matches_brute_force():
    rng = np.random.default_rng(0)
    A = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 200)))
    h = 21
    got = R.realized_mdd(A, h)
    for t in (0, 50, 150, 178):
        w = A[t:t + h + 1]
        pk, mdd = w[0], 0.0
        for x in w[1:]:
            pk = max(pk, x)
            mdd = max(mdd, 1 - x / pk)
        assert got[t] == pytest.approx(mdd)
    assert np.isnan(got[-h:]).all() and np.isfinite(got[-h - 1])


def test_probs_valid_monotone_in_threshold_and_horizon():
    d = series()
    n = len(d["dates"])
    for v in R.VARIANTS:
        H21, H63 = R.prepare(d, 21), R.prepare(d, 63)
        p21, p63 = R.probs_at(H21, n - 1, v), R.probs_at(H63, n - 1, v)
        assert np.all((p21 >= 0) & (p21 <= 1))
        assert p21[0] >= p21[1] >= p21[2]
        assert np.all(p63 >= p21 - 1e-12) or v == "V2"     # longer window can only add drawdown in V1; V2 conditions on different samples
    assert R.p_v1(R.prepare(d, 63), n - 1)[0] >= R.p_v1(R.prepare(d, 21), n - 1)[0] - 1e-9


def test_no_leakage_future_prices_do_not_change_origin_probability():
    d = series(3300)
    t = 3000
    d2 = dict(d)
    adj = d["adj"].copy()
    adj[t + 1:] *= np.exp(np.cumsum(np.random.default_rng(5).normal(-0.02, 0.05, len(adj) - t - 1)))      # wreck the future
    d2["adj"], d2["close"] = adj, adj.copy()
    for h in (21, 63):
        for v in R.VARIANTS:
            a = R.probs_at(R.prepare(d, h), t, v)
            b = R.probs_at(R.prepare(d2, h), t, v)
            np.testing.assert_allclose(a, b)
        np.testing.assert_allclose(R.baseline_at(R.prepare(d, h), t), R.baseline_at(R.prepare(d2, h), t))


def test_higher_vol_gives_higher_drawdown_probability():
    rng = np.random.default_rng(3)
    r = rng.normal(0.0003, 0.008, 3000)
    lo, hi = r.copy(), r.copy()
    lo[-40:] = rng.normal(0, 0.004, 40)
    hi[-40:] = rng.normal(0, 0.03, 40)
    out = []
    for rr in (lo, hi):
        d = P.make_series(bdays(3000), 100 * np.exp(np.cumsum(rr)))
        out.append(R.p_v1(R.prepare(d, 21), 2999)[1])
    assert out[1] > out[0]


def test_regime_labels_and_cutoffs():
    assert R.regime_label(10) == "low" and R.regime_label(25) == "normal" and R.regime_label(74.9) == "normal"
    assert R.regime_label(75) == "high" and R.regime_label(95) == "crisis" and R.regime_label(float("nan")) is None
    sig = np.linspace(0.005, 0.02, 1500)
    assert R.regime_pct(sig, 1499, 0) == pytest.approx(100.0)       # top of its own trailing window
    assert math.isnan(R.regime_pct(sig, 300, 0))                    # < 500 bars of history


def test_sizing_cap_floor_and_lag():
    sig = np.array([0.001, 0.005, 0.0095, 0.02, np.nan])
    w = R.vol_target_weight(sig)
    assert w[0] == R.CAP and w[1] == pytest.approx(min(1.5, 0.15 / (0.005 * math.sqrt(252)))) and np.isnan(w[4])
    assert np.nanmin(w) >= 0 and np.nanmax(w) <= R.CAP
    adj = 100 * np.cumprod(1 + np.random.default_rng(1).normal(0.0005, 0.01, 300))
    w = np.full(300, 0.5)
    w[100] = 1.0
    vt, bh, em, i = R.sizing_returns(adj, w, 50, 250)
    k = list(i).index(101)                                          # w set at close of 100 earns the return 100 -> 101
    assert vt[k] == pytest.approx(1.0 * (adj[101] / adj[100] - 1) - 5e-4 * 0.5)
    k2 = list(i).index(100)                                         # w[99]=0.5 earns return 99 -> 100, no cost
    assert vt[k2] == pytest.approx(0.5 * (adj[100] / adj[99] - 1))
    # changing a future price after day 150 cannot change the day-120 return
    adj2 = adj.copy()
    adj2[160:] *= 3
    vt2 = R.sizing_returns(adj2, w, 50, 250)[0]
    assert vt2[list(i).index(120)] == vt[list(i).index(120)]


def test_bootstrap_skill_detects_signal_and_null():
    rng = np.random.default_rng(2)
    M, S = 120, 6
    y = (rng.random((M, S, 1)) < 0.2).astype(float)
    base = 0.2
    good = 0.1 + 0.8 * y                                            # informative probabilities
    B = np.zeros((M, S, 6, 4))
    B[..., 0:1, 0] = (good - y) ** 2
    B[..., 0:1, 1] = (base - y) ** 2
    st = R.boot_skill(B[:, :, :1], "brier", draws=400)
    assert st["pooled"] > 0.3 and st["ci"]["0.05"][0] > 0 and st["n_pos"] == S
    B[..., 0:1, 0] = (base - y) ** 2 * 1.0
    st0 = R.boot_skill(B[:, :, :1], "brier", draws=400)
    assert abs(st0["pooled"]) < 1e-9


def test_eval_symbol_and_verdict_logic_on_synthetic():
    d = series(2800, seed=7)
    res = {"SYN": R.eval_symbol(d)}
    for h in R.HORIZONS:
        rec = res["SYN"][h]
        assert len(rec["t"]) > 100 and np.all(rec["d1"] > rec["d0"])
        assert np.all((rec["p1"] >= 0) & (rec["p1"] <= 1)) and np.all((rec["y"] == 0) | (rec["y"] == 1))
        assert np.all(rec["t"] + h <= len(d["dates"]) - 1)           # outcome realized
    tab = R.regime_table(res, "dev")["table"]
    assert [r["regime"] for r in tab] == list(R.REGIMES)
    assert R._strict_inc([1, 2, 3, 4]) and not R._strict_inc([1, 2, 2, 4]) and not R._strict_inc([1, None, 3, 4])
    good = {"brier": {"pooled": 0.1, "ci": {"0.05": [0.01, 0.2], str(0.05 / 3): [0.01, 0.2]}, "n_pos": 8, "n_sym": 9},
            "logloss": {"pooled": 0.1}, "cells": {}}
    assert R.prob_verdict(good, good)["pass"]
    bad = {"brier": {"pooled": 0.1, "ci": {"0.05": [-0.01, 0.2]}, "n_pos": 8, "n_sym": 9}, "logloss": {"pooled": 0.1}, "cells": {}}
    assert not R.prob_verdict(good, bad)["pass"]


def test_risk_report_structure_and_tags(monkeypatch):
    d = series(3000, seed=4, sym="SYN")
    rep = R.risk_report("SYN", d=d)
    assert rep["direction"] == "UNPROVEN"
    assert set(rep["prob_mdd_pct"]) == {"21", "63"} and set(rep["prob_mdd_pct"]["21"]) == {"5", "10", "20"}
    assert rep["regime"]["label"] in R.REGIMES
    assert 0 <= rep["sizing"]["scale"] <= R.CAP and rep["sizing"]["hint_only"]
    assert "record" in rep and isinstance(rep["record"], str)
    assert set(rep["tags"]) == {"probability", "regime", "sizing"}
    monkeypatch.setattr(R, "TESTED", {"selected": "V1", "prob": {"pass": False, "hold_skill": -0.02, "dev_skill": 0.03, "hold_pos": 3, "n_sym": 9, "cells": {}},
                                      "regime": {"pass": True}, "sizing": {"pass": False, "hold_sharpe_diff": -0.1, "hold_mdd_better": 7, "n_sym": 9}})
    rep = R.risk_report("SYN", d=d)
    assert rep["tags"] == {"probability": "NO-EDGE", "regime": "PASS", "sizing": "NO-EDGE"}
    assert any("NO-EDGE" in w for w in rep["warnings"]) and "-0.020 holdout" in rep["record"]
    assert "NO-EDGE" in R.render_risk(rep) and "UNPROVEN" in R.render_risk(rep)


def test_risk_report_short_history_raises():
    d = series(400)
    with pytest.raises(Exception):
        R.risk_report("SYN", d=d)
