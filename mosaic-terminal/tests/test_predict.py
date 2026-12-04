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
    from mt import cli
    ap, skipped = cli.build()
    assert "predict" not in skipped
    a = ap.parse_args(["forecast", "log", "SPY", "QQQ", "--h", "10"])
    assert a.words == ["log", "SPY", "QQQ"] and a.h == 10
    assert ap.parse_args(["backtest", "trend200", "SPY", "--start", "2000"]).signal == "trend200"
    assert ap.parse_args(["forecast-eval", "SPY", "--start-year-min", "5"]).symbol == "SPY"
    assert ap.parse_args(["scorecard", "--symbols", "SPY", "QQQ"]).symbols == ["SPY", "QQQ"]


# ---------------------------------------------------------------- live
@pytest.mark.live
def test_live_forecast_spy_json_and_s1_state():
    p = subprocess.run([sys.executable, "-m", "mt", "forecast", "SPY", "--json"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr
    j = json.loads(p.stdout)
    assert j["quantiles"]["p05"] < j["price"] < j["quantiles"]["p95"] and j["track_record"]["n"] > 200
    assert 10 < j["vol_ann_pct"] < 60 and j["as_of"]
    q = subprocess.run([sys.executable, "-m", "mt", "backtest", "s1", "QQQ", "--json", "--boot", "200"], capture_output=True, text=True, timeout=120)
    assert q.returncode == 0, q.stderr
    bt = json.loads(q.stdout)
    s1 = subprocess.run([sys.executable, "-m", "mt", "s1", "--json"], capture_output=True, text=True, timeout=120)
    ref = json.loads(s1.stdout)
    assert bt["s1_crosscheck"]["match"]
    assert bt["s1_crosscheck"]["my_state_now"] == ref["state_asif"]
    assert bt["as_of"] == ref["as_of"]


@pytest.mark.live
def test_live_vol_forecast_has_skill_over_constant_vol():
    d = P.load_series("SPY")
    ev = P.evaluate(d, 21, 5, n_boot=300)
    assert ev["vol"]["qlike"]["skill_vs_const_ci_pct"][0] > 0
    assert 84 <= ev["quantiles"]["coverage_90"]["actual_pct"] <= 95
