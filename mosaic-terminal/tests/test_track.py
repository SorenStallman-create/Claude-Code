"""mt/track.py: offline tests on synthetic series (no network, cache dir redirected to tmp)."""
import json

import numpy as np
import pytest

from mt import cli, predict as P, track as T


def bdays(n, start="2000-01-03"):
    d = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(int(n * 1.5) + 10, "D"))
    return np.array([x for x in d if x.astype("datetime64[D]").astype(object).weekday() < 5])[:n]


def series(n=4500, seed=1, vol=0.01, sym="SYN"):
    r = np.random.default_rng(seed).normal(0.0004, vol, n)
    return P.make_series(bdays(n), 100 * np.exp(np.cumsum(r)), symbol=sym)


@pytest.fixture(scope="module")
def built():
    ser = {f"S{i}": series(seed=i, sym=f"S{i}") for i in range(5)}
    return T.build(list(ser), loader=lambda s: ser[s]), ser


@pytest.fixture
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_CACHE", str(tmp_path))
    return tmp_path


def test_default_universe():
    s = T.DEFAULT_SYMBOLS
    assert len(s) == len(set(s)) == 59 and {"SPY", "QQQ", "IWM", "DIA"} <= set(s)


@pytest.mark.parametrize("c90,c50,want", [(90, 50, "calibrated"), (87, 45, "calibrated"), (93, 55, "calibrated"),
                                         (86.9, 50, "narrow"), (93.1, 50, "wide"), (90, 44, "narrow"), (90, 56, "wide"),
                                         (80, 60, "narrow")])
def test_label(c90, c50, want):
    assert T.label_for(c90, c50) == want


def test_trailing_vol_and_tercile():
    r = np.concatenate([[np.nan], np.random.default_rng(0).normal(0, 0.01, 999)])
    rv = T.trailing_vol(r)
    assert np.isnan(rv[:21]).all() and abs(rv[500] - np.std(r[480:501])) < 1e-12 or abs(rv[500] - np.std(r[480:501], ddof=0)) < 1e-12
    r2 = r.copy()
    r2[900:] *= 5                                    # vol jumps late: high tercile at the end, and it cannot change earlier terciles
    rv2 = T.trailing_vol(r2)
    assert T.vol_tercile(rv2, 999) == 2
    assert T.vol_tercile(rv2, 600) == T.vol_tercile(rv, 600)
    assert T.vol_tercile(rv, 100) == -1              # too little own history


def test_tercile_uses_only_past():
    r = np.concatenate([[np.nan], np.random.default_rng(3).normal(0, 0.01, 1199)])
    rv = T.trailing_vol(r)
    r2 = r.copy()
    r2[800:] *= 10                                   # future change must not move the origin-600 bucket
    assert T.vol_tercile(rv, 600) == T.vol_tercile(T.trailing_vol(r2), 600)


def test_drawdown():
    c = np.array([100.0, 120.0, 108.0, 90.0])
    assert T.drawdown_at(c, 3) == pytest.approx(0.25)
    assert T.drawdown_at(c, 1) == 0.0
    assert T.drawdown_at(np.r_[200.0, np.full(300, 100.0)], 300) == 0.0      # the 200 is older than the 252-bar window


def test_origin_records_match_evaluate():
    d = series(seed=5)
    rec = T.origin_records(d)
    ev = P.evaluate(d, 21, 5, n_boot=50, arrays=True)
    assert len(rec["in90"]) == ev["n_origins"]
    assert np.array_equal(rec["in90"].astype(bool), ev["_arrays"]["in90"])
    assert np.array_equal(rec["in50"].astype(bool), ev["_arrays"]["in50"])
    assert rec["pin"].mean() == pytest.approx(ev["quantiles"]["pinball"]["model"])
    assert rec["pinb"].mean() == pytest.approx(ev["quantiles"]["pinball"]["baseline_unconditional"])
    assert set(np.unique(rec["volr"])) <= {-1, 0, 1, 2}


def test_no_lookahead_in_records():
    """Truncating the data after the last origin's horizon leaves earlier origins' outcomes unchanged; changing the future changes nothing before it."""
    d = series(seed=7)
    full = T.origin_records(d)
    k = len(d["dates"]) - 400
    cut = P.slice_series(d, k)
    part = T.origin_records(cut)
    m = len(part["in90"]) - 1                         # all but the origins whose outcome sits near the cut
    for key in ("in90", "in50", "pin", "pinb", "volr", "dd"):
        assert np.allclose(full[key][:m], part[key][:m])


def test_build_structure(built):
    res, _ = built
    assert res["n_tickers"] == 5 and not res["skipped"]
    t = res["tickers"]["S0"]
    assert t["n"] >= 100 and t["label"] in ("calibrated", "narrow", "wide")
    assert 0 <= t["cov90"] <= 100 and t["first_origin"] < t["last_origin"]
    assert t["n_first"] + t["n_last"] == t["n"]
    assert res["pooled"]["all"]["n"] == sum(x["n"] for x in res["tickers"].values())
    assert res["pooled"]["first60"]["n"] + res["pooled"]["last40"]["n"] == res["pooled"]["all"]["n"]
    assert res["pooled"]["all"]["cov90_se"] > 0
    assert len(res["rolling"]) >= 2 and all(w["n"] >= T.MIN_WINDOW_ORIGINS for w in res["rolling"])
    assert set(res["regimes"]) == set(T.REGIMES)
    assert sum(res["regimes"][k]["n"] for k in ("vol_low", "vol_mid", "vol_high")) <= res["pooled"]["all"]["n"]
    assert res["regimes"]["dd_yes"]["n"] + res["regimes"]["dd_no"]["n"] == res["pooled"]["all"]["n"]
    json.dumps(res)                                   # JSON-clean (no numpy types)


def test_skipped_and_too_short():
    ser = {"A": series(seed=1), "SHORT": series(n=900, seed=2), "BAD": None}
    def loader(s):
        if ser[s] is None:
            raise T.MTError("no data")
        return ser[s]
    res = T.build(["A", "SHORT", "BAD"], loader=loader)
    assert list(res["tickers"]) == ["A"] and set(res["skipped"]) == {"SHORT", "BAD"}
    with pytest.raises(T.MTError):
        T.build(["BAD"], loader=loader)


def test_pooled_cluster_se_larger_when_correlated():
    n = 120
    dates = np.arange(np.datetime64("2010-01-31"), np.datetime64("2010-01-31") + np.timedelta64(n * 31, "D"), np.timedelta64(31, "D"))[:n]
    base = (np.random.default_rng(0).random(n) < 0.9).astype(float)
    mk = lambda x: {"in90": x, "in50": x, "lo05": 1 - x, "hi95": 1 - x, "dates": dates}   # noqa: E731
    same = T.pooled({f"T{i}": mk(base) for i in range(10)})                 # 10 perfectly correlated tickers
    ind = T.pooled({f"T{i}": mk((np.random.default_rng(i + 9).random(n) < 0.9).astype(float)) for i in range(10)})
    assert same["cov90_se"] > 2 * ind["cov90_se"]
    assert T.pooled({})["n"] == 0


def test_regime_flag():
    ok = {"n": 1000, "cov90": 90.5, "cov50": 50.0, "cov90_se": 1.0, "cov50_se": 1.0}
    assert T.regime_flag(ok) == "ok"
    assert T.regime_flag({**ok, "cov90": 80.0}).startswith("fails: 90% narrow")
    assert T.regime_flag({**ok, "cov90": 86.0, "cov90_se": 5.0}) == "ok"   # outside 87..93 but within noise
    assert T.regime_flag({"n": 0}) == "n/a"


def test_cache_roundtrip_and_lookup(cache, built):
    res, _ = built
    assert T.lookup("S0") is None and T.load_cache() is None            # absent
    T.save(res)
    assert (cache / "track.json").exists()
    lk = T.lookup("s0")
    t = res["tickers"]["S0"]
    assert lk == {"cov90": t["cov90"], "cov50": t["cov50"], "n": t["n"], "label": t["label"], "as_of": res["date"]}
    assert T.lookup("NOPE") is None
    (cache / "track.json").write_text("{not json")
    assert T.lookup("S0") is None


def test_cli_registered_and_runs(cache, built, monkeypatch, capsys):
    res, ser = built
    assert "track" in cli.MODULES
    monkeypatch.setattr(P, "load_series", lambda s: ser[s])
    assert cli.main(["forecast-table", "--symbols", "S0", "S1", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out["tickers"]) == {"S0", "S1"}
    assert not (cache / "track.json").exists()                          # custom list is not cached
    assert cli.main(["forecast-table", "--symbols", "S0", "S1"]) == 0
    txt = capsys.readouterr().out
    assert "per ticker" in txt and "price-only regimes" in txt and "Source:" in txt
    assert T.render_markdown(res).startswith("# Forecast track record")


def test_cli_uses_todays_cache(cache, built, monkeypatch, capsys):
    res, _ = built
    T.save(res)
    monkeypatch.setattr(P, "load_series", lambda s: (_ for _ in ()).throw(AssertionError("must not fetch")))
    day = T.dt.date.fromisoformat(res["date"])
    monkeypatch.setattr(T.dt, "date", type("D", (T.dt.date,), {"today": classmethod(lambda cls: day)}))
    assert cli.main(["forecast-table", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["date"] == res["date"]
