"""tools/meancenter/run.py: offline tests of its pure functions on synthetic data (no network, no real ledger)."""
import importlib.util
import json
import math
import shutil
from pathlib import Path

import numpy as np
import pytest

from mt import predict as P

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("meancenter_run", ROOT / "tools" / "meancenter" / "run.py")
MC = importlib.util.module_from_spec(spec)
spec.loader.exec_module(MC)


def bdays(n, start="2002-01-07"):
    d = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(int(n * 1.5) + 10, "D"))
    return np.array([x for x in d if x.astype("datetime64[D]").astype(object).weekday() < 5])[:n]


def series(n, seed, skew=True, vol=0.01, sym="SYN"):
    rng = np.random.default_rng(seed)
    r = rng.normal(0.0004, vol, n)
    if skew:                                     # rare crashes -> negative skew of the 21d sums
        r = r - (rng.random(n) < 0.01) * rng.uniform(0.04, 0.09, n)
    return P.make_series(bdays(n), 100 * np.exp(np.cumsum(r)), symbol=sym)


# ---------------------------------------------------------------- integrity
def test_prereg_hash_matches_file():
    assert MC.verify_prereg() == MC.sha256_file(ROOT / "tools" / "meancenter" / "PREREG.md")


def test_prereg_tamper_is_refused(tmp_path):
    for f in ("PREREG.md", "PREREG.sha256"):
        shutil.copy(ROOT / "tools" / "meancenter" / f, tmp_path / f)
    (tmp_path / "PREREG.md").write_text((tmp_path / "PREREG.md").read_text() + "\nedited after the fact\n")
    with pytest.raises(SystemExit):
        MC.verify_prereg(tmp_path)


def test_reference_is_predict_v3_candidate_is_live_v4_and_they_differ_only_in_center():
    assert MC.CAND == P.METHOD and P.VERSION == "predict-v4"   # adopted after KEEP
    assert {k: v for k, v in P.METHOD.items() if k != "center"} == {k: v for k, v in MC.REF.items() if k != "center"}
    assert {k: v for k, v in MC.CAND.items() if k != "center"} == MC.REF and MC.CAND["center"] == "mean"


# ---------------------------------------------------------------- the candidate itself
def test_pinball_sum_is_five_times_predict_pinball():
    y = np.array([0.02, -0.05])
    Q = np.array([[-0.08, -0.03, 0.0, 0.03, 0.08], [-0.07, -0.02, 0.01, 0.04, 0.09]])
    assert np.allclose(MC.pinball_sum(y, Q), [5 * P.pinball(y[0], Q[0]), 5 * P.pinball(y[1], Q[1])])


def test_centering_shifts_all_quantiles_equally_and_leaves_drift_alone():
    d = series(3000, 1)
    prep = P.fhs_prepare(d, 21, "blend")
    t = 2500
    fr, fc = P.forecast_at(prep, t, 21, MC.REF), P.forecast_at(prep, t, 21, MC.CAND)
    Ys = prep["Y"][:t - 21 + 1]
    Ys = Ys[~np.isnan(Ys)]
    assert np.mean(Ys) < np.median(Ys)                                 # negative skew in this fixture
    assert fr["shift"] == fc["shift"]                                  # drift term identical
    diff = fc["qlog"] - fr["qlog"]
    expect = prep["sig"][t] * math.sqrt(21) * (np.median(Ys) - np.mean(Ys))
    assert np.allclose(diff, expect) and expect > 0                    # same constant shift at every level, upward
    assert fr["med_Y"] == pytest.approx(np.median(Ys)) and fc["med_Y"] == pytest.approx(np.mean(Ys))


def test_symmetric_data_makes_candidate_nearly_identical():
    d = series(3600, 2, skew=False)
    r = MC.symbol_rows(d, start="2010-01-01")
    assert len(r["y"]) > 40
    b = MC.boot_stats(r["M"], P.boot_idx(len(r["M"]), 300, 3, 1))
    assert abs(b["pinball_skill_pct"]) < 1.5


def test_no_lookahead_future_prices_do_not_change_a_past_forecast():
    d = series(3000, 3)
    t = 2400
    a = P.forecast_at(P.fhs_prepare(P.slice_series(d, t + 1), 21, "blend"), t, 21, MC.CAND)["qlog"]
    d2 = dict(d)
    d2["adj"], d2["close"] = d["adj"].copy(), d["close"].copy()
    d2["adj"][t + 1:] *= 3.0
    d2["close"][t + 1:] *= 3.0
    b = P.forecast_at(P.fhs_prepare(d2, 21, "blend"), t, 21, MC.CAND)["qlog"]
    assert np.allclose(a, b)


# ---------------------------------------------------------------- aggregation and statistics
def fake_rows():
    def mk(dates, lr, lc):
        M = np.zeros((len(dates), len(MC.COLS)))
        M[:, MC.CI["Lr"]], M[:, MC.CI["Lc"]] = lr, lc
        return {"dates": np.array(dates, dtype="datetime64[D]"), "y": np.zeros(len(dates)), "M": M}
    return {"A": mk(["2020-01-31", "2020-02-28"], [1.0, 2.0], [1.0, 2.0]), "B": mk(["2020-01-31"], [3.0], [5.0])}


def test_month_means_are_equal_weight_across_symbols():
    months, M = MC.month_means(fake_rows(), ["A", "B"])
    assert months == ["2020-01", "2020-02"]
    assert M[0, MC.CI["Lr"]] == 2.0 and M[0, MC.CI["Lc"]] == 3.0 and M[1, MC.CI["Lr"]] == 2.0


def test_cut_and_split_by_month():
    months = [f"2020-{m:02d}" for m in range(1, 11)]
    k, cut = MC.global_cut(months)
    assert (k, cut) == (6, "2020-07")
    assert MC.split_months(["2020-03", "2020-08", "2020-09"], cut) == 1


def test_boot_stats_detects_a_real_gain_and_a_null():
    rng = np.random.default_rng(0)
    n = 80
    M = np.zeros((n, len(MC.COLS)))
    base = rng.uniform(1, 2, n)
    M[:, MC.CI["Lr"]] = base
    M[:, MC.CI["Lc"]] = base * 0.9
    idx = P.boot_idx(n, 500, 3, 5)
    b = MC.boot_stats(M, idx)
    assert b["pinball_skill_pct"] == pytest.approx(10.0) and b["pinball_ci95"][0] > 9
    M[:, MC.CI["Lc"]] = base
    b0 = MC.boot_stats(M, idx)
    assert b0["pinball_skill_pct"] == 0.0 and b0["pinball_ci95"] == [0.0, 0.0]


def blk(skill, lo, hi, c90r, c90c, c50r, c50c):
    return {"pinball_skill_pct": skill, "pinball_ci95": [lo, hi], "cov90_ref": c90r, "cov90_cand": c90c, "cov50_ref": c50r, "cov50_cand": c50c}


def test_decide_follows_the_registered_rule():
    good = {"develop": blk(1.5, 0, 3, 80, 84, 40, 44), "unseen": blk(2, 0.5, 3.5, 83, 87, 43, 46)}
    cls_ok = {"index_etfs": {"unseen": blk(1, -1, 3, 0, 0, 0, 0)}, "stocks": {"unseen": blk(2, 1, 3, 0, 0, 0, 0)}}
    assert MC.decide(good, cls_ok)["verdict"] == "KEEP"
    def with_(**kw):
        u = dict(good["unseen"]); dv = dict(good["develop"]); u.update(kw.get("u", {})); dv.update(kw.get("dv", {}))
        return {"develop": dv, "unseen": u}
    assert MC.decide(with_(u={"pinball_ci95": [-0.1, 3]}), cls_ok)["verdict"] == "REJECT"                       # rule 1
    assert MC.decide(with_(dv={"pinball_skill_pct": -0.2}), cls_ok)["verdict"] == "REJECT"                       # rule 2
    assert MC.decide(with_(u={"cov90_ref": 83, "cov90_cand": 84.5}), cls_ok)["verdict"] == "REJECT"             # rule 3: not within 3, only 1.5 closer
    assert MC.decide(with_(u={"cov90_ref": 83, "cov90_cand": 85.0}), cls_ok)["verdict"] == "KEEP"              # exactly 2 closer
    assert MC.decide(with_(u={"cov90_ref": 89, "cov90_cand": 92.5}), cls_ok)["verdict"] == "KEEP"              # within +/-3 although not closer
    assert MC.decide(with_(u={"cov50_ref": 46, "cov50_cand": 46}), cls_ok)["verdict"] == "REJECT"              # rule 4: equal is not closer
    bad = {"index_etfs": {"unseen": blk(-3, -5, -0.5, 0, 0, 0, 0)}, "stocks": cls_ok["stocks"]}
    r = MC.decide(good, bad)
    assert r["verdict"] == "REJECT" and r["negative_classes"] == ["index_etfs"]                                 # rule 5


# ---------------------------------------------------------------- end to end on synthetic series (no network, tmp ledger)
def test_analyze_render_and_main_on_synthetic_series(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    syms = {"QQQ": series(3600, 11, sym="QQQ"), "SPY": series(3600, 12, sym="SPY"), "IWM": series(3600, 13, sym="IWM"),
            "AAA": series(3600, 14, sym="AAA"), "BBB": series(3600, 15, sym="BBB"), "SHORT": series(400, 16, sym="SHORT")}

    def fake_load(s):
        if s not in syms:
            raise P.MTError(f"{s}: no data")
        return dict(syms[s])
    real = MC.symbol_rows
    monkeypatch.setattr(P, "load_series", fake_load)
    monkeypatch.setattr(MC, "ETFS", ["QQQ", "SPY", "IWM"])
    monkeypatch.setattr(MC, "STOCKS", ["AAA", "BBB", "SHORT", "MISSING"])
    monkeypatch.setattr(MC, "symbol_rows", lambda d, h=MC.H, start="2012-01-01": real(d, h, start))
    for f in ("PREREG.md", "PREREG.sha256"):
        shutil.copy(ROOT / "tools" / "meancenter" / f, tmp_path / f)
    MC.main(folder=tmp_path, record=True)
    out = json.loads((tmp_path / "results.json").read_text())
    assert set(out["dropped"]) == {"SHORT", "MISSING"}                     # too short / unavailable are dropped and reported
    res = out["results"]
    assert res["decision"]["verdict"] in ("KEEP", "REJECT") and set(res["classes"]) == {"index_etfs", "stocks"}
    assert res["n_develop_months"] + res["n_unseen_months"] == res["n_months"]
    assert abs(res["n_develop_months"] / res["n_months"] - 0.6) < 0.02
    assert "Verdict" in (tmp_path / "RESULTS.md").read_text()
    assert len([r for r in P.read_trials() if r.get("signal") == "forecast:meancenter_v1"]) == 1
    MC.main(folder=tmp_path, record=True)                                   # re-running is not a second trial
    assert len([r for r in P.read_trials() if r.get("signal") == "forecast:meancenter_v1"]) == 1
