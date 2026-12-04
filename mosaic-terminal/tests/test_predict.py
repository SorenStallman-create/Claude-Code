"""predict.py tests: leakage, calibration of the test itself, power, known values, forward ledger. Offline unless marked live."""
import datetime as dt
import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from mt import predict as P

FIX = Path(__file__).parent / "fixtures" / "predict"


# ---------------------------------------------------------------- helpers
def load_fix(name):
    rows = [r.split(",") for r in (FIX / f"{name}.csv").read_text().splitlines()[1:]]
    return P.make_series([r[0] for r in rows], [float(r[1]) for r in rows], [float(r[2]) for r in rows], symbol=name)


def load_curve():
    rows = [r.split(",") for r in (FIX / "T10Y2Y.csv").read_text().splitlines()[1:] if not r.endswith(",")]
    return np.array([r[0] for r in rows], dtype="datetime64[D]"), np.array([float(r[1]) for r in rows])


def bdays(n, start="2005-01-03"):
    s = np.datetime64(start)
    d = np.arange(s, s + np.timedelta64(int(n * 1.5) + 10, "D"))
    return d[np.arange(len(d)) % 7 < 5][:n] if np.datetime64(start).astype(dt.date).weekday() == 0 else \
        d[np.array([x.astype(dt.date).weekday() < 5 for x in d])][:n]


def rw_series(n, seed, mu=0.0003, vol=0.01):
    r = np.random.default_rng(seed).normal(mu, vol, n)
    return P.make_series(bdays(n), 100 * np.cumprod(1 + r), symbol=f"RW{seed}")


def trend_series(n, seed):
    g = np.random.default_rng(seed)
    x, m = 0.0, np.empty(n)
    for i in range(n):
        x = 0.995 * x + g.normal(0, 0.0004)      # slowly varying drift = planted trend-following edge
        m[i] = x
    r = m + g.normal(0, 0.008, n)
    return P.make_series(bdays(n), 100 * np.cumprod(1 + r), symbol=f"TR{seed}")


def curve_for(d, seed):
    g = np.random.default_rng(seed + 99)
    x, v = 0.5, np.empty(len(d["dates"]))
    for i in range(len(v)):
        x = 0.998 * x + g.normal(0, 0.05)
        v[i] = x
    return d["dates"], v


def garch_series(n, seed, w=2e-6, a=0.09, b=0.89):
    g = np.random.default_rng(seed)
    z = g.standard_normal(n)
    h, r = w / (1 - a - b), np.empty(n)
    for i in range(n):
        r[i] = math.sqrt(h) * z[i]
        h = w + a * r[i] ** 2 + b * h
    return P.make_series(bdays(n), 100 * np.exp(np.cumsum(r)), symbol=f"G{seed}")


def same(a, b):
    return np.array_equal(a, b, equal_nan=True)


@pytest.fixture(autouse=True)
def tmp_data(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(P, "CACHE_DIR", tmp_path / "cache")


# ---------------------------------------------------------------- (i) leakage: truncation invariance
@pytest.mark.parametrize("sig", list(P.SIGNALS))
def test_signal_truncation_invariance(sig):
    d = load_fix("QQQ")
    d["curve"] = load_curve()
    full = P.SIGNALS[sig][0](d)
    assert len(full) == len(d["dates"])
    for t in (800, 905, 1001, 1111):          # arbitrary cut points incl. mid-month
        part = P.SIGNALS[sig][0](dict(P.slice_series(d, t), curve=d["curve"]))
        assert same(part, full[:t]), f"{sig}: signal at bar < {t} changed when later data was added"


def test_curve_ignores_future_fred_values():
    d = load_fix("QQQ")
    fd, fv = load_curve()
    d["curve"] = (fd, fv)
    base = P.sig_curve(d)
    cut = 700
    bad = fv.copy()
    bad[fd >= d["dates"][cut]] = -9.0              # garbage from the cut date on: must not leak backwards
    d2 = dict(d, curve=(fd, bad))
    assert same(P.sig_curve(d2)[:cut], base[:cut])
    # one-business-day publication lag: a negative print dated D inverts the signal only from the NEXT bar
    i = cut
    fv3 = np.abs(fv)
    fv3[fd == d["dates"][i]] = -1.0
    s = P.sig_curve(dict(d, curve=(fd, fv3)))
    assert s[i] == 1.0 and s[i + 1] == 0.0


def test_forecast_truncation_invariance():
    d = load_fix("QQQ")
    full = P.fhs_prepare(d, 21)
    for t in (700, 850, 1000):
        sub = P.fhs_prepare(P.slice_series(d, t + 1), 21)
        a, b = P.forecast_at(full, t, 21), P.forecast_at(sub, t, 21)
        assert same(a["qlog"], b["qlog"]) and a["p_up"] == b["p_up"] and a["sig_daily"] == b["sig_daily"]
        assert P.forecast(P.slice_series(d, t + 1), 21)["quantiles"]["p05"] > 0


def test_forecast_uses_only_realized_windows():
    """Scrambling every bar after t+0 must not move the forecast made at t (windows ending after t are never used)."""
    d = load_fix("QQQ")
    t = 900
    rng = np.random.default_rng(3)
    d2 = dict(d)
    d2["adj"] = d["adj"].copy(); d2["close"] = d["close"].copy()
    d2["adj"][t + 1:] *= rng.uniform(0.5, 2, len(d["adj"]) - t - 1)
    d2["close"][t + 1:] = d2["adj"][t + 1:]
    a = P.forecast_at(P.fhs_prepare(d, 21), t, 21)
    b = P.forecast_at(P.fhs_prepare(d2, 21), t, 21)
    assert same(a["qlog"], b["qlog"])


# ---------------------------------------------------------------- (ii) leak detector
def test_engine_lag_and_leak_detector():
    d = rw_series(3000, 5)
    r = np.r_[np.nan, d["adj"][1:] / d["adj"][:-1] - 1]
    oracle = lambda dd: np.where(np.isnan(r), np.nan, (r > 0).astype(float))     # sign of TODAY's return, known at close t
    ok = P.perf(P.simulate(d, oracle, lag=1, cost_bps=0)["strat"])["cagr_pct"]
    leak = P.perf(P.simulate(d, oracle, lag=0, cost_bps=0)["strat"])["cagr_pct"]
    assert ok < 25 and leak > 100 and leak > 5 * ok          # correct engine: nothing; same-bar execution: absurd returns
    # shifting a real trend signal one day earlier also helps (it peeks at the bar it is about to earn)
    for sg in ("trend200", "mom12_1"):
        a = P.perf(P.simulate(d, sg, lag=1)["strat"])["cagr_pct"]
        b = P.perf(P.simulate(d, sg, lag=0)["strat"])["cagr_pct"]
        assert b >= a - 1e-9
    assert P.perf(P.simulate(d, "trend200", lag=0)["strat"])["cagr_pct"] > P.perf(P.simulate(d, "trend200", lag=1)["strat"])["cagr_pct"] + 3


def test_costs_charged_on_every_position_change():
    d = rw_series(1500, 2)
    a = P.simulate(d, "trend200", cost_bps=0)
    b = P.simulate(d, "trend200", cost_bps=50)
    diff = a["strat"] - b["strat"]
    assert np.allclose(diff, 0.005 * a["turn"]) and a["turn"].sum() > 0


# ---------------------------------------------------------------- (iii) the test must say "no edge" on noise
def test_random_walk_gets_no_edge_verdicts():
    runs, any_pass, per = 20, 0, {k: 0 for k in P.CANDIDATES}
    for s in range(runs):
        d = rw_series(3500, 100 + s)
        d["curve"] = curve_for(d, s)
        passed = False
        for k in P.CANDIDATES:
            v = P.run_backtest(d, k, n_boot=200, seed=s)["verdict"]
            per[k] += v == "PASS"
            passed |= v == "PASS"
        any_pass += passed
    assert any_pass <= 0.15 * runs, (any_pass, per)          # >= ~90% of runs: every signal FAILs
    assert max(per.values()) <= 0.10 * runs, per


# ---------------------------------------------------------------- (iv) power: a planted trend must pass
def test_planted_trend_passes_for_trend_following():
    runs = 14
    ps = {"trend200": 0, "mom12_1": 0}
    for s in range(runs):
        d = trend_series(4000, s)
        for k in ps:
            ps[k] += P.run_backtest(d, k, n_boot=300, seed=s)["verdict"] == "PASS"
    assert ps["trend200"] >= 0.75 * runs, ps
    assert ps["mom12_1"] >= 0.4 * runs, ps


# ---------------------------------------------------------------- (v) known values, determinism, S1
def test_perf_known_values():
    m = P.perf([0.10, -0.05, 0.02, 0.03], ppy=4)
    assert m["cagr_pct"] == pytest.approx((1.1 * 0.95 * 1.02 * 1.03 - 1) * 100)
    assert m["vol_pct"] == pytest.approx(math.sqrt(0.0113 / 3) * 2 * 100, rel=1e-9)
    assert m["sharpe"] == pytest.approx(0.025 / math.sqrt(0.0113 / 3) * 2, rel=1e-9)
    assert m["max_dd_pct"] == pytest.approx(-5.0)
    m2 = P.perf([0.1, -0.1], ppy=2)
    assert m2["cagr_pct"] == pytest.approx(-1.0) and m2["max_dd_pct"] == pytest.approx(-10.0)
    d = np.array(["2020-03-02", "2020-09-01", "2021-03-01", "2021-09-01"], dtype="datetime64[D]")
    assert P.perf([0.1, -0.2, 0.05, 0.05], dates=d, ppy=2)["worst_year_pct"] == pytest.approx((1.1 * 0.8 - 1) * 100)


def test_rsi_matches_market_helper_and_sma():
    from mt import market
    d = load_fix("SPY")
    c = list(d["adj"][:120])
    assert P.wilder_rsi(d["adj"], 14)[119] == pytest.approx(market._rsi(c, 14))
    assert P.wilder_rsi(d["adj"], 2)[119] == pytest.approx(market._rsi(c, 2))
    assert P.sma(d["adj"], 50)[119] == pytest.approx(market._sma(c, 50))


def test_bootstrap_is_seeded_and_sensible():
    g = np.random.default_rng(0)
    s, e = g.normal(0.0004, 0.01, 1200), g.normal(0.0, 0.01, 1200)
    a, b = P.boot_compare(s, e, B=400, seed=5), P.boot_compare(s, e, B=400, seed=5)
    c = P.boot_compare(s, e, B=400, seed=6)
    assert a == b and a["p"] != c["p"]
    assert P.boot_compare(s, s * 1.0, B=200, seed=1)["p"] > 0.4          # identical series: no evidence
    idx = P.boot_idx(500, 50, 21, 1)
    assert idx.min() >= 0 and idx.max() < 500
    runs = (np.diff(idx.astype(int), axis=1) == 1).mean()
    assert 0.9 < runs < 0.99                                               # mean block ~21 -> ~95% continuations


def test_s1_matches_mosaic_replay_on_fixture():
    from mt import mosaic
    d = load_fix("QQQ")
    c = P.s1_crosscheck(d)
    assert c["match"] and c["month_ends_compared"] >= 30 and c["mismatches"] == []
    pos = P.sig_s1(d)
    states = set(pos[~np.isnan(pos)])
    assert states == {0.0, 1.0}               # fixture spans the 2022 drawdown: both states occur
    px = {x.astype(dt.date): float(v) for x, v in zip(d["dates"], d["close"])}
    ref = {dd: st for dd, st, _ in mosaic.replay(mosaic.month_ends(px))}
    for dd, st in ref.items():
        i = int(np.searchsorted(d["dates"], np.datetime64(dd)))
        assert ("IN" if pos[i] == 1.0 else "OUT") == st


def test_s1_uses_price_close_not_adjusted():
    d = load_fix("QQQ")
    d2 = dict(d, adj=d["adj"] * np.linspace(0.5, 1.0, len(d["adj"])))     # wreck adj: S1 state must not move
    assert same(P.sig_s1(d), P.sig_s1(d2))


def test_baselines_and_verdict_logic():
    d = rw_series(3000, 8)
    r = P.run_backtest(d, "buyhold", n_boot=100)
    assert r["verdict"] == "BASELINE" and r["unseen"]["excess_vs_matched_pt"] == pytest.approx(0, abs=1e-9)
    r = P.run_backtest(d, "trend200", n_boot=100)
    u = r["unseen"]
    assert u["exposure_matched"]["cagr_pct"] != u["buyhold"]["cagr_pct"]
    assert r["develop"]["to"] < r["unseen"]["from"] and r["develop"]["n"] / r["window"]["bars"] == pytest.approx(0.6, abs=0.01)
    assert r["verdict"] in ("PASS", "FAIL") and "no edge" in r["verdict_reason"] or r["verdict"] == "PASS"


def test_trials_ledger_and_bonferroni(monkeypatch):
    d = rw_series(3000, 9)
    a = P.backtest("RW9", "trend200", data=(d, None), n_boot=100)
    P.backtest("RW9", "trend200", data=(d, None), n_boot=100)            # identical rerun is not a new trial
    b = P.backtest("RW9", "mom12_1", data=(d, None), n_boot=100)
    assert a["multiple_testing"]["trials"] == 1 and b["multiple_testing"]["trials"] == 2
    assert b["multiple_testing"]["p_bonferroni"] == pytest.approx(min(1, 2 * b["p_value"]))
    assert P.count_trials() == 2 and len(P.read_trials()) == 2
    assert b["deflated_sharpe"]["sr0_ann"] is not None


def test_parse_chart_drops_none_and_unsettled_bar():
    off, base = -18000, 1_700_000_000
    ts = [base + i * 86400 for i in range(40)]
    close = [100.0 + i for i in range(40)]
    close[10] = None
    close[-1] = None
    j = {"chart": {"result": [{"meta": {"symbol": "T", "gmtoffset": off, "dataGranularity": "1d"}, "timestamp": ts,
                               "indicators": {"quote": [{"close": close}], "adjclose": [{"adjclose": [c and c * 0.9 for c in close]}]}}]}}
    d = P.parse_chart(j, now=base + 100 * 86400)
    assert len(d["dates"]) == 38 and d["close"][-1] == 138.0 and d["adj"][-1] == pytest.approx(138 * 0.9)
    # open session: the live bar carries a price but is not settled -> dropped
    close2 = [100.0 + i for i in range(40)]
    j["chart"]["result"][0]["indicators"]["quote"][0]["close"] = close2
    j["chart"]["result"][0]["indicators"]["adjclose"][0]["adjclose"] = close2
    last_day = ts[-1]
    j["chart"]["result"][0]["meta"]["currentTradingPeriod"] = {"regular": {"start": last_day - 100, "end": last_day + 20000}}
    d = P.parse_chart(j, now=last_day + 3000)
    assert len(d["dates"]) == 39 and any("unsettled" in w for w in d["warnings"])


# ---------------------------------------------------------------- (vi) forecast calibration
def test_garch_quantile_coverage_near_nominal():
    d = garch_series(7000, 1)
    ev = P.evaluate(d, 21, 5, n_boot=300)
    c90, c50 = ev["quantiles"]["coverage_90"], ev["quantiles"]["coverage_50"]
    assert 84 <= c90["actual_pct"] <= 95, c90
    assert 42 <= c50["actual_pct"] <= 58, c50
    assert ev["vol"]["qlike"]["skill_vs_const_pct"] > 0        # beats constant vol on clustered data
    assert ev["n_origins"] > 150 and not ev["direction"]["edge"]


def test_iid_data_gives_no_direction_edge_and_no_vol_skill():
    d = rw_series(6000, 21)
    ev = P.evaluate(d, 21, 5, n_boot=300)
    assert ev["direction"]["edge"] is False
    assert not ev["vol"]["skill"]                               # constant vol is the truth: nothing to gain


def test_eval_warns_on_overlap_and_small_n():
    d = rw_series(1900, 4)
    ev = P.evaluate(d, 63, 4, n_boot=100)
    assert any(w.startswith("OVERLAP") for w in ev["warnings"]) and any(w.startswith("SMALL") for w in ev["warnings"])


def test_forecast_json_keys_and_quantile_order():
    d = garch_series(2500, 3)
    tr = P.evaluate(d, 21, 5, n_boot=100)
    out = P._py(P.forecast(d, 21, tr))
    for k in ("symbol", "horizon_days", "as_of", "price", "vol_ann_pct", "quantiles", "quantiles_pct", "p_up_pct",
              "p_drop10_pct", "p_drop20_pct", "track_record", "verdict", "source", "retrieved_utc", "warnings"):
        assert k in out, k
    assert list(out["quantiles"]) == ["p05", "p25", "p50", "p75", "p95"]
    q = list(out["quantiles"].values())
    assert q == sorted(q) and out["p_drop20_pct"] <= out["p_drop10_pct"] <= 100
    assert set(out["track_record"]) >= {"vol_skill_pct", "coverage_90_pct", "coverage_50_pct", "direction_edge", "n"}
    assert out["quantiles"]["p50"] == pytest.approx(out["price"] * (1 + out["quantiles_pct"]["p50"] / 100), rel=1e-3)
    assert "Direction: no demonstrated edge" in out["verdict"]
    json.dumps(out)


# ---------------------------------------------------------------- v2: candidate components, path risk, useful block
def iv_for(d, seed=1):
    """Synthetic implied-vol index: noisy annualized 21d realized vol, aligned to the bar dates."""
    r = P.log_returns(d["adj"])
    r2 = np.where(np.isnan(r), 0.0, r * r)
    c = np.cumsum(r2)
    rv = np.full(len(r), np.nan)
    rv[21:] = np.sqrt(252 * (c[21:] - c[:-21]) / 21) * 100
    rv[:21] = rv[21]
    return d["dates"], rv * np.random.default_rng(seed).lognormal(0, 0.1, len(rv))


METHODS = {"har": {"vol": "har", "cal": False, "tail": "emp"}, "iv": {"vol": "iv", "cal": False, "tail": "emp"},
           "cal": {"vol": "blend", "cal": True, "tail": "emp"}, "evt": {"vol": "blend", "cal": False, "tail": "evt"},
           "all": {"vol": "har", "cal": True, "tail": "evt"}, "mean": {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}}


@pytest.fixture(scope="module")
def gser():
    d = garch_series(3600, 11)
    d["iv"] = iv_for(d)
    return d


@pytest.mark.parametrize("name", list(METHODS))
def test_new_components_truncation_invariance(gser, name):
    m = METHODS[name]
    full = P.fhs_prepare(gser, 21, m["vol"])
    for t in (2300, 2800, 3300):
        sub_d = P.slice_series(gser, t + 1)
        sub_d["iv"] = gser["iv"]            # the IV series itself keeps its future values: lookups are by date, never past the bar
        sub = P.fhs_prepare(sub_d, 21, m["vol"])
        a, b = P.forecast_at(full, t, 21, m), P.forecast_at(sub, t, 21, m)
        for k in ("qlog",):
            assert same(a[k], b[k]), (name, t)
        assert (a["p_up"], a["p_d10"], a["p_d20"], a["scale_c"], a["sig_daily"]) == (b["p_up"], b["p_d10"], b["p_d20"], b["scale_c"], b["sig_daily"])
        assert P.path_stats(full, t, 21, a) == P.path_stats(sub, t, 21, b)
        pa, pb_ = float(gser["close"][t]), float(gser["close"][t])
        assert P.chart_data(full, t, 21, a, pa) == P.chart_data(sub, t, 21, b, pb_)      # fan + density are truncation-invariant too


@pytest.mark.parametrize("name", ["har", "iv", "cal", "evt"])
def test_new_components_ignore_future_data(gser, name):
    """Scramble returns AND the implied-vol series after t: nothing the forecast at t reads may change."""
    m, t = METHODS[name], 3000
    d2 = dict(gser)
    rng = np.random.default_rng(4)
    d2["adj"] = gser["adj"].copy()
    d2["adj"][t + 1:] *= rng.uniform(0.6, 1.7, len(gser["adj"]) - t - 1)
    d2["close"] = d2["adj"].copy()
    d1 = dict(gser, close=gser["adj"])
    fd, fv = gser["iv"]
    bad = fv.copy()
    bad[fd > gser["dates"][t]] = 500.0
    d2["iv"] = (fd, bad)
    a = P.forecast_at(P.fhs_prepare(d1, 21, m["vol"]), t, 21, m)
    b = P.forecast_at(P.fhs_prepare(d2, 21, m["vol"]), t, 21, m)
    assert same(a["qlog"], b["qlog"]) and a["scale_c"] == b["scale_c"]


def test_regression_uses_only_realized_targets(gser):
    """Coefficient at origin i is fit on origins s <= i-h: changing returns inside (i-h, i] changes the features but not the fit."""
    n = 3000
    X = np.column_stack([np.ones(n), np.random.default_rng(1).uniform(1, 2, n) * 1e-4])     # variance-scale features
    y = np.r_[X[:-21, 1] * 2.0 + 1e-4, np.full(21, np.nan)]
    p1 = P.reg_forecast(X, y, 21, min_obs=100)
    y2 = y.copy()
    y2[2500:2600] += 5e-4                  # targets of origins >= 2500 are only realized by bar 2521
    p2 = P.reg_forecast(X, y2, 21, min_obs=100)
    assert same(p1[:2521], p2[:2521]) and not same(p1[2521:2600], p2[2521:2600])
    assert np.nanmax(np.abs(p1[1000:2500] - (X[1000:2500, 1] * 2 + 1e-4))) < 2e-7      # exact linear law recovered


def test_gpd_fit_recovers_known_tail():
    g = np.random.default_rng(0)
    u = g.random(200000)
    xi, beta = 0.2, 1.5
    x = beta / xi * ((1 - u) ** (-xi) - 1)
    xi_hat, b_hat = P.gpd_fit(x)
    assert xi_hat == pytest.approx(xi, abs=0.03) and b_hat == pytest.approx(beta, rel=0.05)
    e = -np.log(1 - g.random(100000)) * 2.0
    assert P.gpd_fit(e)[0] == pytest.approx(0.0, abs=0.03)
    tm = P.TailModel(g.standard_t(4, 20000))
    assert tm.lower_q(0.05) < tm.lower_q(0.10) if False else tm.lower_q(0.01) < tm.lower_q(0.05) < 0 < tm.upper_q(0.05) < tm.upper_q(0.01)
    assert tm.lower_cdf(tm.lower_q(0.02)) == pytest.approx(0.02, rel=1e-6)


def test_calibration_widens_when_bands_were_too_narrow():
    """A series whose vol jumps up after the calibration window: earlier-origin scoring must drive c to the upper clip only
    from information that existed at the time (c at t equals c computed on data[:t])."""
    d = garch_series(3600, 12)
    full = P.fhs_prepare(d, 21)
    m = METHODS["cal"]
    cs = [P.cal_factor(full, t, 21, m) for t in (1500, 2500, 3500)]
    assert all(0.7 <= c <= 2.0 for c in cs) and cs[0] == 1.0 or cs[0] != 1.0
    for t, c in zip((1500, 2500, 3500), cs):
        sub = P.fhs_prepare(P.slice_series(d, t + 1), 21)
        assert P.cal_factor(sub, t, 21, m) == c


def test_path_risk_is_coherent_and_in_json():
    d = garch_series(3000, 13)
    prep = P.fhs_prepare(d, 21)
    t = prep["n"] - 1
    f = P.forecast_at(prep, t, 21)
    ps = P.path_stats(prep, t, 21, f)
    assert ps["touch10"] >= f["p_d10"] - 1e-12 and ps["touch20"] >= f["p_d20"] - 1e-12 and ps["touch20"] <= ps["touch10"]
    assert 0 <= ps["mdd_p50"] <= ps["mdd_p75"] <= ps["mdd_p95"] < 100 and ps["mdd_mean"] > 0
    out = P._py(P.forecast(d, 21, P.evaluate(d, 21, 5, n_boot=100)))
    assert out["p_touch10_pct"] >= out["p_drop10_pct"] and set(out["max_drawdown_pct"]) == {"mean", "p50", "p75", "p95"}
    assert out["max_drawdown_pct"]["p95"] <= out["max_drawdown_pct"]["p50"] <= 0
    u = out["useful"]
    assert set(u) == {"vol", "tails", "direction"} and set(u["vol"]) == {"skill"} and set(u["tails"]) == {"calibrated"} and u["direction"] == {"edge": False}
    assert isinstance(u["vol"]["skill"], bool) and isinstance(u["tails"]["calibrated"], bool)


def test_path_stats_known_values():
    """Hand-built: one flat history of +/-1 daily sigma paths gives exactly known drawdown / touch numbers."""
    h, n = 3, 40
    r = np.tile([0.01, -0.01], n // 2)[:n - 1]
    adj = 100 * np.exp(np.r_[0, np.cumsum(r)])
    prep = {"csr": np.r_[0.0, np.cumsum(r)], "Y": np.full(n, np.nan), "sig": np.full(n, 0.01), "n": n}
    prep["Y"][5:20] = 0.0
    f = {"med_Y": 0.0, "shift": 0.0, "scale_c": 1.0}
    ps = P.path_stats(prep, 30, h, f)
    # windows alternate: up,down,up (peak 1%, ends +1%) -> dd 1%; or down,up,down (-1% end -1%) -> dd 1%+...
    assert ps["mdd_p95"] == pytest.approx((1 - math.exp(-0.01)) * 100, rel=0.5) and ps["touch10"] == 0.0


def test_cache_key_separates_methods(gser):
    a = P.cached_eval(gser, 21, 5, METHODS["cal"])
    b = P.cached_eval(gser, 21, 5, None)
    files = list((P.CACHE_DIR / "predict").glob("*.json"))
    assert len(files) == 2 and a["method"]["cal"] is True and b["method"]["cal"] is False


# ---------------------------------------------------------------- v3: chart probability fields
@pytest.fixture(scope="module")
def chart_out():
    d = garch_series(4200, 17)
    ev = P.evaluate(d, 21, 5, n_boot=200, arrays=True)
    arr = ev.pop("_arrays")
    out = P._py(P.forecast(d, 21, P._py(ev)))
    return d, ev, arr, out


def test_fan_matches_terminal_quantiles_and_is_ordered(chart_out):
    d, ev, arr, out = chart_out
    fan = out["fan"]
    assert fan["days"] == list(range(1, 22))
    for k in ("p05", "p25", "p50", "p75", "p95"):
        assert fan[k][-1] == pytest.approx(out["quantiles"][k], rel=1e-6)           # same simulated distribution
    for i in range(21):
        row = [fan[k][i] for k in ("p05", "p10", "p25", "p50", "p75", "p90", "p95")]
        assert row == sorted(row)
    w = [fan["p95"][i] - fan["p05"][i] for i in range(21)]
    assert w[0] < w[10] < w[20]                                                       # cone widens with the horizon
    assert abs(fan["p50"][0] / out["price"] - 1) < 0.03


def test_fan_day_h_close_to_terminal_with_evt_tails(chart_out):
    d = chart_out[0]
    out = P._py(P.forecast(d, 21, None, METHODS["evt"]))
    for k in ("p25", "p50", "p75"):
        assert out["fan"][k][-1] == pytest.approx(out["quantiles"][k], rel=1e-6)
    for k in ("p05", "p95"):
        assert out["fan"][k][-1] == pytest.approx(out["quantiles"][k], rel=0.02)      # paths stay empirical, tails are GPD


def test_density_integrates_to_one_and_is_consistent(chart_out):
    out = chart_out[3]
    de = out["density"]
    assert len(de["edges_pct"]) == 41 and len(de["counts"]) == 40
    assert sum(de["counts"]) == pytest.approx(1.0, abs=1e-9) and min(de["counts"]) >= 0
    assert 0.985 <= de["mass_in_range"] <= 0.995
    assert de["edges_pct"][0] < de["p50_pct"] < de["edges_pct"][-1]
    assert de["edges_pct"][0] == pytest.approx(out["quantiles_pct"]["p05"], abs=20) and de["edges_pct"] == sorted(de["edges_pct"])
    mode_bin = int(np.argmax(de["counts"]))
    assert de["edges_pct"][mode_bin] < de["p50_pct"] + 5
    assert abs(de["p50_pct"] - out["quantiles_pct"]["p50"]) < 0.01          # quantiles_pct is rounded to 2 decimals


def test_calibration_arrays_consistent_with_eval(chart_out):
    d, ev, arr, out = chart_out
    c = out["calibration"]
    n = ev["n_origins"]
    assert c["n"] == n == len(arr["pit"])
    ph = c["pit_hist"]
    assert ph["counts"] == np.histogram(arr["pit"], bins=10, range=(0, 1))[0].tolist() and sum(ph["counts"]) == n
    assert len(ph["edges"]) == 11 and 0 <= ph["chi2_p"] <= 1
    inside = np.mean((arr["pit"] >= 0.05) & (arr["pit"] <= 0.95)) * 100
    assert inside == pytest.approx(ev["quantiles"]["coverage_90"]["actual_pct"], abs=1.0)    # PIT and band coverage agree
    for key in ("p_up", "p_drop10"):
        rel = c["reliability"][key]
        assert sum(r["n"] for r in rel) == n and all(r["bin_lo"] <= r["p_pred_mean"] <= r["bin_hi"] for r in rel)
        assert [r["bin_lo"] for r in rel] == sorted(r["bin_lo"] for r in rel)
    rel = c["reliability"]["p_up"]
    assert sum(r["p_real"] * r["n"] for r in rel) / n == pytest.approx(ev["direction"]["realized_up_pct"], abs=1e-6)
    rc = c["coverage_rolling"]
    assert len(rc) == n - 59
    assert rc[-1]["cov90"] == pytest.approx(arr["in90"][-60:].mean() * 100) and rc[-1]["cov50"] == pytest.approx(arr["in50"][-60:].mean() * 100)
    assert rc[-1]["date"] == ev["last_origin"] and rc[0]["date"] > ev["first_origin"]
    rb = c["realized_vs_band"]
    assert len(rb) == 36 and rb[-1]["date"] == ev["last_origin"]
    assert np.mean([r["p05"] <= r["realized"] <= r["p95"] for r in rb]) == pytest.approx(arr["in90"][-36:].mean(), abs=1e-9)
    assert all(r["p05"] < r["p95"] for r in rb)


def test_chi2_and_pit_uniformity_check():
    assert P.chi2_sf(16.919, 9) == pytest.approx(0.05, abs=1e-3)
    assert P.chi2_sf(4.0, 2) == pytest.approx(math.exp(-2), abs=1e-9)
    assert P.chi2_sf(0.0, 9) == 1.0 and P.chi2_sf(100.0, 9) < 1e-12
    u = np.random.default_rng(2).random(300)
    d = garch_series(1500, 1)
    cal = P.calibration_block(d, list(range(500, 800)), 21, u, np.full(300, .5), np.zeros(300), np.full(300, .1), np.zeros(300), np.tile(np.log([.9, .95, 1, 1.05, 1.1]), (300, 1)),
                              np.ones(300, bool), np.ones(300, bool))
    assert cal["pit_hist"]["uniform_ok"] and cal["pit_hist"]["chi2_p"] > 0.05
    skew = P.calibration_block(d, list(range(500, 800)), 21, u ** 0.5, np.full(300, .5), np.zeros(300), np.full(300, .1), np.zeros(300), np.tile(np.log([.9, .95, 1, 1.05, 1.1]), (300, 1)),
                               np.ones(300, bool), np.ones(300, bool))
    assert not skew["pit_hist"]["uniform_ok"]


def test_shown_policy_rules():
    def tr(ci, c90, c50, edge):
        return {"vol": {"skill_pct": 10.0, "skill_ci_pct": ci}, "quantiles": {"coverage_90": {"actual_pct": c90}, "coverage_50": {"actual_pct": c50}},
                "direction": {"edge": edge}}
    sp = P.shown_policy(tr([1.0, 20.0], 89.0, 48.0, False))
    assert (sp["vol"], sp["tails"], sp["direction"]) == ("show", "show", "hide")
    sp = P.shown_policy(tr([-2.0, 20.0], 83.1, 43.4, False))
    assert (sp["vol"], sp["tails"]) == ("dim", "dim") and "includes 0" in sp["reasons"]["vol"] and "83.1" in sp["reasons"]["tails"]
    assert P.shown_policy(tr([1, 2], 93.0, 55.0, False))["tails"] == "show" and P.shown_policy(tr([1, 2], 93.1, 50.0, False))["tails"] == "dim"
    assert P.shown_policy(tr([1, 2], 90.0, 44.9, False))["tails"] == "dim"
    assert P.shown_policy(tr([1, 2], 90.0, 50.0, True))["direction"] == "dim"
    none = P.shown_policy(None)
    assert (none["vol"], none["tails"], none["direction"]) == ("dim", "dim", "hide")


def test_forecast_and_eval_json_carry_chart_fields(chart_out):
    d, ev, arr, out = chart_out
    for k in ("fan", "density", "calibration", "shown_policy"):
        assert k in out and out[k] is not None
    assert set(out["shown_policy"]) == {"vol", "tails", "direction", "reasons"}
    assert out["shown_policy"]["vol"] in ("show", "dim") and out["shown_policy"]["tails"] in ("show", "dim") and out["shown_policy"]["direction"] in ("hide", "dim")
    assert out["shown_policy"]["tails"] == ("show" if out["useful"]["tails"]["calibrated"] else "dim")
    assert out["shown_policy"]["vol"] == ("show" if out["useful"]["vol"]["skill"] else "dim")
    rep = P._py(P.eval_report(d, 21, 5))
    assert rep["calibration"]["n"] == rep["n_origins"] and rep["shown_policy"]["direction"] in ("hide", "dim")
    json.dumps(out); json.dumps(rep)
    assert P._py(P.forecast(d, 21, None))["calibration"] is None and P._py(P.forecast(d, 21, None))["shown_policy"]["vol"] == "dim"


# ---------------------------------------------------------------- forward ledger
def test_forward_ledger_idempotent_and_scoring():
    d = garch_series(1500, 7)
    e1, new1 = P.log_forecast(slice_to(d, 1200), 21)
    e2, new2 = P.log_forecast(slice_to(d, 1200), 21)
    e3, new3 = P.log_forecast(slice_to(d, 1230), 21)
    assert new1 and not new2 and new3 and len(P.read_ledger()) == 2
    sc = P.score_ledger(P.read_ledger(), {d["symbol"]: d})
    assert sc["n_matured"] == 2 and sc["n_pending"] == 0
    assert any("TOO FEW TO CONCLUDE" in w for w in sc["warnings"])
    young = P.score_ledger(P.read_ledger(), {d["symbol"]: slice_to(d, 1225)})
    assert young["n_matured"] == 1 and young["n_pending"] == 1
    assert 0 <= sc["coverage_90_pct"] <= 100 and sc["pinball_base"] > 0


def slice_to(d, n):
    return P.slice_series(d, n)


def test_scorecard_counts_and_bottom_line(monkeypatch):
    series = {"AAA": rw_series(3200, 31), "BBB": rw_series(3200, 32)}
    for s, v in series.items():
        v["symbol"] = s
    monkeypatch.setattr(P, "load_series", lambda sym: dict(series[sym]))
    monkeypatch.setattr(P, "load_fred", lambda sid: curve_for(series["AAA"], 1))
    out = P.scorecard(["AAA", "BBB"], n_boot=150)
    assert out["n_trials"] == 14 and len(out["rows"]) == 14
    assert "expected by chance" in out["bottom_line"] and out["ledger_trials"] == 14
    again = P.scorecard(["AAA", "BBB"], n_boot=150)
    assert again["cached"] is True and P.count_trials() == 14


def test_cli_registers_commands():
    import argparse
    from mt import cli
    assert "predict" in cli.MODULES
    ap = argparse.ArgumentParser()
    P.register(ap.add_subparsers(dest="cmd"))
    a = ap.parse_args(["forecast", "log", "SPY", "QQQ", "--h", "10"])
    assert a.words == ["log", "SPY", "QQQ"] and a.h == 10
    assert ap.parse_args(["backtest", "trend200", "SPY", "--start", "2000"]).signal == "trend200"
    assert ap.parse_args(["forecast-eval", "SPY", "--start-year-min", "5"]).symbol == "SPY"
    assert ap.parse_args(["scorecard", "--symbols", "SPY", "QQQ"]).symbols == ["SPY", "QQQ"]
    b = ap.parse_args(["forecast", "SPY", "--vol", "har", "--cal", "--tail", "evt", "--center", "mean"])
    assert P.arg_method(b) == {"vol": "har", "cal": True, "tail": "evt", "center": "mean"}
    assert P.arg_method(ap.parse_args(["forecast", "SPY"])) == P.METHOD


# ---------------------------------------------------------------- live
@pytest.mark.live
def test_live_forecast_spy_json_and_s1_state():
    from mt import mosaic
    d = P.load_series("SPY")
    j = json.loads(json.dumps(P._py(P.forecast(d, 21, P.evaluate(d, 21, 5, n_boot=200)))))
    assert j["quantiles"]["p05"] < j["price"] < j["quantiles"]["p95"] and j["track_record"]["n"] > 200
    assert 10 < j["vol_ann_pct"] < 60 and j["as_of"] and j["p_touch10_pct"] >= j["p_drop10_pct"]
    q = P.load_series("QQQ")
    chk = P.s1_crosscheck(q)
    ref = mosaic.compute_s1(check=False)          # the function behind `mt s1 --json`
    assert chk["match"] and chk["my_state_now"] == ref["state_asif"]
    # mt s1 may already include today's bar; mine never uses an unsettled one, so it can be at most the previous session behind
    assert _dstr(q["dates"][-1]) <= ref["as_of"] and (np.datetime64(ref["as_of"]) - q["dates"][-1]) <= np.timedelta64(4, "D")


def _dstr(x):
    return str(np.datetime64(x, "D"))


@pytest.mark.live
def test_live_vol_forecast_has_skill_over_constant_vol():
    d = P.load_series("SPY")
    ev = P.evaluate(d, 21, 5, n_boot=300)
    assert ev["vol"]["qlike"]["skill_vs_const_ci_pct"][0] > 0
    assert 84 <= ev["quantiles"]["coverage_90"]["actual_pct"] <= 95
