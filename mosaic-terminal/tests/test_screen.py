"""screen.py tests: factor math on hand-computed examples, z/winsor edge cases, leakage/truncation invariance, point-in-time facts
(a planted later-filed fact is never used), IC/spread estimators on planted signal and pure noise, JSON contract, determinism, ledger.
Offline fixtures in tests/fixtures/screen (12 real names x 300 bars + saved companyfacts); @pytest.mark.live tests hit the network."""
import datetime as dt
import json
import math
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

from mt import core
from mt import predict as P
from mt import screen as S

FX = Path(__file__).parent / "fixtures" / "screen"
O = dt.date.toordinal


# ---------------------------------------------------------------- isolation + helpers
@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(core, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("MT_COLOR", "0")


def fixture_world(facts=True):
    meta = json.loads((FX / "meta.json").read_text())
    rows = {}
    for line in (FX / "prices.csv").read_text().splitlines()[1:]:
        s, d, c, a, v = line.split(",")
        rows.setdefault(s, []).append((d, float(c), float(a), float(v) if v else np.nan))
    series = {}
    for s, r in rows.items():
        series[s] = {"symbol": s, "dates": np.array([x[0] for x in r], dtype="datetime64[D]"), "close": np.array([x[1] for x in r]),
                     "adj": np.array([x[2] for x in r]), "volume": np.array([x[3] for x in r]), "name": meta[s]["name"],
                     "splits": [tuple(x) for x in meta[s]["splits"]], "warnings": []}
    syms = [s for s in series if s != "SPY"]
    comp = json.loads((FX / "facts_compact.json").read_text()) if facts else {}
    return {"syms": syms, "series": series, "errors": {}, "facts": {s: comp.get(s) for s in syms}, "bench": series["SPY"], "bench_sym": "SPY"}


def bdays(n, start="2007-01-01"):
    d = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(int(n * 1.5) + 10, "D"))
    wd = (d.astype("datetime64[D]").astype(int) + 4) % 7          # 1970-01-01 was a Thursday
    return d[wd < 5][:n]


def synth_world(n_names=24, n_days=1500, seed=1, signal=0.0):
    """Random-walk universe; `signal` plants a persistent per-name drift (a known, detectable edge)."""
    g = np.random.default_rng(seed)
    dates = bdays(n_days)
    series = {}
    drift = g.normal(0, 1, n_names)
    for j in range(n_names):
        r = g.normal(0.0003 + signal * drift[j] * 0.0002, 0.012, n_days)
        px = 50 * np.cumprod(1 + r)
        series[f"S{j:02d}"] = {"symbol": f"S{j:02d}", "dates": dates, "close": px, "adj": px.copy(), "volume": np.full(n_days, 5e6),
                               "name": f"Synth {j}", "splits": [], "warnings": []}
    b = 100 * np.cumprod(1 + g.normal(0.0003, 0.01, n_days))
    series["SPY"] = {"symbol": "SPY", "dates": dates, "close": b, "adj": b.copy(), "volume": np.full(n_days, 5e7), "name": "SPY", "splits": [],
                     "warnings": []}
    syms = [s for s in series if s != "SPY"]
    return {"syms": syms, "series": series, "errors": {}, "facts": {s: None for s in syms}, "bench": series["SPY"], "bench_sym": "SPY"}


def truncate_world(w, i, facts_cut=None):
    """The same world as it looked at grid row i: every series cut at that date, facts filed after it removed."""
    last = w["bench"]["dates"][i]
    series = {}
    for s, d in w["series"].items():
        k = int(np.searchsorted(d["dates"], last, side="right"))
        series[s] = {**d, "dates": d["dates"][:k], "close": d["close"][:k], "adj": d["adj"][:k], "volume": d["volume"][:k]}
    facts = {}
    D = int(last.astype(dt.date).toordinal())
    for s, c in w["facts"].items():
        if c is None or facts_cut is False:
            facts[s] = c
            continue
        facts[s] = {**c, "tags": {t: [r for r in v if r[3] <= D] for t, v in c["tags"].items()}, "cover": [r for r in c["cover"] if r[2] <= D]}
    return {**w, "series": series, "facts": facts, "bench": series["SPY"]}


# ---------------------------------------------------------------- universe + parsing
def test_universe_lists():
    assert 100 <= len(S.UNIVERSES["all"]) <= 125
    assert len(set(S.UNIVERSES["all"])) == len(S.UNIVERSES["all"])
    assert set(S.SP100) <= set(S.UNIVERSES["all"])
    assert "BRK-B" not in S.UNIVERSES["all"] and "GOOG" not in S.UNIVERSES["all"]
    assert "survivorship" in S.UNIVERSE_NOTE.lower()
    assert S.resolve_universe("custom", ["aapl", "msft", "AAPL"]) == ("custom", ["AAPL", "MSFT"])
    with pytest.raises(core.MTError):
        S.resolve_universe("custom")


def test_parse_weights():
    assert S.parse_weights("mom=1, quality=2,val") == {"mom12_1": 1.0, "quality": 2.0, "value": 1.0}
    with pytest.raises(core.MTError):
        S.parse_weights("nonsense=1")
    with pytest.raises(core.MTError):
        S.parse_weights("mom=abc")


# ---------------------------------------------------------------- z-scores
def test_zscore_hand_computed():
    z = S.zscore_cs([1, 2, 3, 4, 5])
    assert np.allclose(z, [-2, -1, 0, 1, 2] / np.sqrt(2.5))


def test_zscore_edge_cases():
    assert np.isnan(S.zscore_cs([1.0, 2.0])).all()                       # < 3 finite -> nothing to rank on
    assert np.isnan(S.zscore_cs([1.0, np.nan, 2.0, np.nan])).all()
    assert (S.zscore_cs([5, 5, 5, 5]) == 0).all()                         # zero spread -> 0, not NaN or inf
    z = S.zscore_cs([1, 2, np.nan, 4, np.inf])
    assert np.isnan(z[2]) and np.isnan(z[4]) and np.isfinite(z[[0, 1, 3]]).all()   # inf is missing, not a huge value
    x = np.r_[np.random.default_rng(0).normal(0, 1, 60), 1e6]            # one absurd value
    z = S.zscore_cs(x)
    assert z.max() == 3.0 and np.abs(z).max() <= 3.0                      # winsorized at +3
    assert 0.5 < z[:60].std() < 1.5                                        # the outlier does not flatten everyone else
    assert S.zscore_cs([]).size == 0


def test_combine_components_and_composite():
    a = np.array([1, 2, 3, 4, 5, 6.0])
    b = np.array([6, 5, 4, 3, np.nan, np.nan])
    c = S.combine_components([a, b])
    assert np.isfinite(c).all() and c[0] == c[0]
    assert abs(c.mean()) < 1e-9 and abs(c.std(ddof=1) - 1) < 1e-9
    Z = {"mom12_1": np.array([1.0, 2.0, np.nan]), "trend": np.array([3.0, np.nan, np.nan]), "value": np.array([5.0, 1.0, 7.0])}
    s = S.composite_score(Z, {"mom12_1": 1, "trend": 1, "value": 2})
    assert s[0] == pytest.approx((1 + 3 + 10) / 4)                        # weighted mean over what the name has
    assert s[1] == pytest.approx((2 + 2) / 3)
    assert np.isnan(s[2])                                                 # one factor only: below MIN_FACTORS
    assert S.composite_score({"value": np.array([1.0, 2.0])}, {"value": 1})[1] == 2.0   # a one-factor weight set needs one


# ---------------------------------------------------------------- factor math (hand computed)
def _alt_series(n=300, sign_amp=0.01):
    """log returns alternate +-amp: sample stdev is known exactly."""
    lr = np.array([sign_amp if k % 2 == 0 else -sign_amp for k in range(n)])
    lr[0] = 0.0
    return 100 * np.exp(np.cumsum(lr))


def test_factor_math_hand_computed():
    n = 300
    t = np.arange(n)
    A = np.column_stack([100 * 1.001 ** t, _alt_series(n)])
    i = n - 1
    f = S.tech_raw(A, i)
    # mom12_1 = A[i-21] / A[i-252] - 1
    assert f["mom12_1"][0] == pytest.approx(1.001 ** (i - 21) / 1.001 ** (i - 252) - 1)
    # rev1m = -(A[i] / A[i-21] - 1)
    assert f["rev1m"][0] == pytest.approx(-(1.001 ** 21 - 1))
    # trend = ln(px / SMA200) + 0.05 * sign(SMA50 - SMA200): rising series -> SMA50 > SMA200
    s200 = np.mean([100 * 1.001 ** k for k in range(i - 199, i + 1)])
    assert f["trend"][0] == pytest.approx(math.log(100 * 1.001 ** i / s200) + 0.05)
    # lowvol = -stdev(252 daily log returns) * sqrt(252)
    lr = np.diff(np.log(A[i - 252:i + 1, 1]))
    import statistics
    assert f["lowvol"][1] == pytest.approx(-statistics.stdev(lr.tolist()) * math.sqrt(252))
    assert f["lowvol"][0] == pytest.approx(0.0, abs=1e-12)               # constant growth has zero realized vol
    # a falling series gets the negative flag
    B = np.column_stack([100 * 0.999 ** t])
    sB = np.mean([100 * 0.999 ** k for k in range(i - 199, i + 1)])
    assert S.tech_raw(B, i)["trend"][0] == pytest.approx(math.log(100 * 0.999 ** i / sB) - 0.05)


def test_factor_needs_252_bars_and_nan_propagates():
    A = np.column_stack([100 * 1.001 ** np.arange(300)] * 2)
    assert all(np.isnan(v).all() for v in S.tech_raw(A, 250).values())
    A[100, 1] = np.nan                                                    # a hole inside the window kills that name only
    f = S.tech_raw(A, 299)
    assert np.isfinite(f["mom12_1"][0]) and np.isnan(f["lowvol"][1])


def test_fund_components_hand_computed_with_split():
    snap = {"rev_end": O(dt.date(2026, 9, 30)), "rev": 1000.0, "rev_prev": 800.0, "gp": 400.0, "oi": 200.0, "ni": 400.0, "ocf": 500.0,
            "capex": 100.0, "assets": 2000.0, "shares_end": O(dt.date(2026, 10, 23)), "shares": 100.0, "shares_kind": "cover"}
    D = O(dt.date(2026, 12, 3))
    c, why = S.fund_components(snap, 10.0, D, [(O(dt.date(2026, 11, 15)), 4.0)])      # 4:1 split after the share count date
    assert why == ""
    assert c["gpa"] == pytest.approx(0.2) and c["opm"] == pytest.approx(0.2) and c["growth"] == pytest.approx(0.25)
    mc = 10.0 * 100 * 4                                                              # 4000: shares re-expressed in today's split units
    assert c["ey"] == pytest.approx(400 / mc) and c["fcfy"] == pytest.approx(400 / mc)
    c2, _ = S.fund_components(snap, 10.0, D, [(O(dt.date(2026, 10, 1)), 4.0)])        # split BEFORE the count date: no change
    assert c2["ey"] == pytest.approx(400 / 1000)
    old_sh = S.fund_components({**snap, "shares_end": snap["rev_end"] - 200}, 10.0, D, [])[0]   # a years-old share count is not a market cap
    assert math.isnan(old_sh["ey"]) and old_sh["gpa"] == pytest.approx(0.2)
    assert math.isnan(S.fund_components({**snap, "shares": 0.0}, 10.0, D, [])[0]["ey"])
    stale, why = S.fund_components({**snap, "rev_end": D - 400}, 10.0, D, [])
    assert why == "stale" and all(math.isnan(v) for v in stale.values())
    assert S.fund_components(None, 10.0, D, [])[1] == "none"


# ---------------------------------------------------------------- point-in-time fundamentals
def _fact(s, e, v, filed, form="10-Q", fp="Q1"):
    d = {"end": e, "val": v, "accn": "x", "fy": 2025, "fp": fp, "form": form, "filed": filed}
    if s:
        d["start"] = s
    return d


def planted_facts():
    rev = [
        _fact("2024-01-01", "2024-12-31", 1000, "2025-02-15", "10-K", "FY"),     # FY2024
        _fact("2024-01-01", "2024-03-31", 200, "2025-05-05"),                    # prior-year Q1 (comparative)
        _fact("2025-01-01", "2025-03-31", 300, "2025-05-05"),                    # Q1 2025
        _fact("2024-01-01", "2024-06-30", 400, "2025-08-05", fp="Q2"),
        _fact("2025-01-01", "2025-06-30", 700, "2025-08-05", fp="Q2"),
        _fact("2024-01-01", "2024-12-31", 5000, "2025-12-01", "10-K/A", "FY"),   # restatement filed LATER
        _fact("2025-01-01", "2025-09-30", 99999, "2025-10-01", fp="Q3"),         # planted: filed after the as-of dates below
    ]
    other = lambda v: [_fact("2024-01-01", "2024-12-31", v, "2025-02-15", "10-K", "FY")]
    return {"entityName": "PLANT", "cik": 1, "facts": {"us-gaap": {
        "Revenues": {"units": {"USD": rev}},
        "GrossProfit": {"units": {"USD": other(400)}},
        "Assets": {"units": {"USD": [_fact(None, "2024-12-31", 3000, "2025-02-15", "10-K", "FY")]}},
    }, "dei": {}}}


def snaps_at(*days):
    comp = S.compact_facts(planted_facts())
    return S.pit_snapshots(comp, [O(d) for d in days])


def test_pit_planted_fact_filed_after_t_is_never_used():
    d = dt.date
    s = snaps_at(d(2025, 2, 14), d(2025, 2, 15), d(2025, 5, 4), d(2025, 5, 5), d(2025, 9, 30), d(2025, 10, 1), d(2025, 11, 30), d(2025, 12, 1))
    assert s[0] is None                                                   # day before the 10-K: nothing known
    assert s[1]["rev"] == 1000 and s[1]["rev_end"] == O(d(2024, 12, 31))  # filed == as-of date IS used
    assert s[2]["rev"] == 1000                                            # Q1 10-Q is filed 05-05: not known on 05-04
    assert s[3]["rev"] == 1000 + 300 - 200                                # FY + YTD - prior YTD
    assert s[4]["rev"] == 1000 + 700 - 400                                # Q2 10-Q known; the 99999 YTD filed 10-01 is not
    assert s[5]["rev"] == 1300                                            # 9M YTD filed 10-01 has no prior-year 9M: no TTM from it, never 99999
    assert s[6]["rev"] == 1300                                            # restatement filed 12-01 not known on 11-30
    assert s[7]["rev"] == 5000 + 700 - 400                                # known on its filing date, latest value wins


def test_pit_truncation_at_every_date_matches_incremental():
    """Snapshot at date D computed in one pass over many dates == snapshot computed with only rows filed <= D."""
    comp = S.compact_facts(planted_facts())
    days = sorted({r[3] for rows in comp["tags"].values() for r in rows})
    inc = S.pit_snapshots(comp, days)
    for D, snap in zip(days, inc):
        cut = {**comp, "tags": {t: [r for r in v if r[3] <= D] for t, v in comp["tags"].items()}}
        assert S.pit_snapshots(cut, [D])[0] == snap


def test_pit_on_real_snippets_and_compaction():
    cf = json.loads((FX / "companyfacts_AAPL_snippet.json").read_text())
    comp = S.compact_facts(cf, 320193)
    assert comp["tags"] and comp["cover"] and all(len(r) == 4 for rows in comp["tags"].values() for r in rows)
    D = max(r[3] for rows in comp["tags"].values() for r in rows)
    snap = S.pit_snapshots(comp, [D])[0]
    assert 3e11 < snap["rev"] < 1e12 and snap["shares_kind"] == "cover" and 1e10 < snap["shares"] < 2e10
    early = S.pit_snapshots(comp, [O(dt.date(2025, 1, 2))])[0]
    assert early is None or early["rev_end"] < snap["rev_end"]
    # multi-class filer: no cover count in companyfacts -> weighted diluted shares
    g = S.compact_facts(json.loads((FX / "companyfacts_GOOGL_snippet.json").read_text()))
    gs = S.pit_snapshots(g, [max(r[3] for rows in g["tags"].values() for r in rows)])[0]
    assert gs["shares_kind"] == "wad" and 1e10 < gs["shares"] < 1.5e10
    # sparse filer: no usable TTM -> None -> NOFUND, never an exception
    x = S.compact_facts(json.loads((FX / "companyfacts_XOM_snippet.json").read_text()))
    S.pit_snapshots(x, [O(dt.date(2026, 12, 3))])


# ---------------------------------------------------------------- leakage / truncation invariance
def test_tech_factors_ignore_the_future():
    g = np.random.default_rng(3)
    A = 100 * np.cumprod(1 + g.normal(0, 0.01, (600, 30)), axis=0)
    i = 400
    base = S.tech_raw(A[:i + 1], i)
    A2 = A.copy()
    A2[i + 1:] = g.normal(1000, 500, A2[i + 1:].shape)                     # garbage after t
    for k, v in S.tech_raw(A2, i).items():
        assert np.array_equal(v, base[k], equal_nan=True)


def test_ranks_at_t_identical_when_data_after_t_is_appended():
    w = fixture_world()
    i = 270
    cut = truncate_world(w, i)
    kw = dict(weights={f: 1.0 for f in S.SCORE_FACTORS}, min_adv=0, top=0)
    full = S.compute_screen(w, "t", as_of_index=i, **kw)
    short = S.compute_screen(cut, "t", **kw)
    assert full["as_of"] == short["as_of"]
    pick = lambda o: [(r["symbol"], r["rank"], r["score"], tuple(r["factors"].items())) for r in o["rows"]]
    assert pick(full) == pick(short) and len(pick(full)) >= 10


def test_factor_panels_truncation_invariant():
    w = fixture_world()
    pan = S.build_panel(w["series"], w["bench"], w["syms"])
    ix = [260, 280, 299]
    Z = S.factor_panels(w, ix, pan)
    cut = truncate_world(w, 280)
    Zc = S.factor_panels(cut, [260, 280])
    for f in S.FACTORS:
        assert np.array_equal(Z[f][:2], Zc[f], equal_nan=True), f
    assert any(np.isfinite(Z[f]).any() for f in S.FUND)                    # the fundamentals really were exercised


def test_fixture_screen_is_deterministic_and_complete():
    w = fixture_world()
    wts = {f: 1.0 for f in S.SCORE_FACTORS}
    a = S.compute_screen(w, "fixture", wts, 20e6, 10)
    b = S.compute_screen(w, "fixture", wts, 20e6, 10)
    a.pop("retrieved_utc"), b.pop("retrieved_utc")
    assert P._py(a) == P._py(b)
    assert [r["rank"] for r in a["rows"]] == list(range(1, 11))
    sc = [r["score"] for r in a["_all_rows"]]
    assert sc == sorted(sc, reverse=True) and len(sc) == 12
    jpm = next(r for r in a["_all_rows"] if r["symbol"] == "JPM")
    assert "NOFUND" in jpm["flags"] and jpm["factors"]["quality"] is None  # banks: no gross profit -> quality dropped and flagged
    assert jpm["warnings"] and "quality" in jpm["warnings"][0]


# ---------------------------------------------------------------- JSON contract
ROW_KEYS = {"symbol", "name", "rank", "score", "factors", "price", "vol_ann_pct", "ret_1m_pct", "dd_pct", "warnings"}
SKILL_KEYS = {"tag", "ic", "icir", "spread_pct_yr", "p", "n_months", "oos", "survivorship_bias"}


def test_json_contract(monkeypatch, capsys):
    w = fixture_world()
    canned = {"skill": {"tag": "no-edge", "ic": 0.01, "icir": 0.05, "spread_pct_yr": 0.4, "excess_pct_yr": -1.0, "p": 0.41, "p_bonferroni": 1.0,
                        "n_months": 80, "oos": True, "survivorship_bias": True}, "survivors": [], "factors": {}, "_cache_date": "2026-12-04"}
    monkeypatch.setattr(S, "load_world", lambda syms, *a, **k: w)
    monkeypatch.setattr(S, "get_test", lambda *a, **k: canned)
    from mt import cli
    assert cli.main(["screen", "--json", "--top", "5", "--symbols"] + w["syms"] + ["--min-adv-usd", "0"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert {"as_of", "universe_n", "skill", "rows", "weights", "warnings", "source", "retrieved_utc"} <= set(out)
    assert SKILL_KEYS <= set(out["skill"]) and out["skill"]["tag"] in ("no-edge", "weak", "tested")
    assert out["skill"]["oos"] is True and out["skill"]["survivorship_bias"] is True
    assert len(out["rows"]) == 5 and out["universe_n"] == 12
    for r in out["rows"]:
        assert ROW_KEYS <= set(r)
        assert set(r["factors"]) == {"mom12_1", "trend", "lowvol", "quality", "growth", "value"}
        assert isinstance(r["warnings"], list)
    assert "rev1m" not in out["rows"][0]["factors"]                        # weight 0 by default
    assert out["weights"]["rev1m"] == 0 and set(out["weights"]) >= set(S.SCORE_FACTORS)
    assert [r["rank"] for r in out["rows"]] == [1, 2, 3, 4, 5]
    json.dumps(out)                                                       # strictly serializable, no NaN
    assert cli.main(["screen", "--top", "3", "--symbols"] + w["syms"] + ["--min-adv-usd", "0", "--weights", "mom=1,rev=1"]) == 0
    txt = capsys.readouterr().out
    assert "SKILL: NO-EDGE OOS" in txt and "survivorship-biased" in txt and "Source:" in txt and "weights mom=1 rev=1" in txt


def test_weights_override_and_factor_selection(monkeypatch, capsys):
    w = fixture_world()
    monkeypatch.setattr(S, "load_world", lambda syms, *a, **k: w)
    monkeypatch.setattr(S, "get_test", lambda *a, **k: {"skill": {"tag": "no-edge", "n_months": 0}, "survivors": [], "factors": {}})
    from mt import cli
    cli.main(["screen", "--json", "--symbols"] + w["syms"] + ["--min-adv-usd", "0", "--factors", "mom,trend", "--weights", "trend=3"])
    out = json.loads(capsys.readouterr().out)
    assert out["weights"]["mom12_1"] == 1 and out["weights"]["trend"] == 3 and out["weights"]["quality"] == 0
    assert "rev1m" not in out["rows"][0]["factors"] and len(out["rows"]) == 12


def test_adv_filter_and_stale_flags():
    w = fixture_world()
    wts = {f: 1.0 for f in S.SCORE_FACTORS}
    big = S.compute_screen(w, "t", wts, min_adv=1e15, top=0)
    assert big["universe_n"] == 0 and any("ADV" in x for x in big["warnings"])
    w2 = fixture_world()
    d = w2["series"]["KO"]                                                 # KO's last 2 bars missing: stale by 2 days but within the gap
    for k in ("dates", "close", "adj", "volume"):
        d[k] = d[k][:-2]
    o = S.compute_screen(w2, "t", wts, min_adv=0, top=0)
    ko = next(r for r in o["_all_rows"] if r["symbol"] == "KO")
    assert "STALE" in ko["flags"] and ko["warnings"][0].startswith("STALE")
    for k in ("dates", "close", "adj", "volume"):                          # now 8 days behind: dropped, with a warning
        w2["series"]["KO"][k] = w2["series"]["KO"][k][:-6]
    o = S.compute_screen(w2, "t", wts, min_adv=0, top=0)
    assert all(r["symbol"] != "KO" for r in o["_all_rows"]) and any("KO" in x for x in o["warnings"])


# ---------------------------------------------------------------- estimators
def test_spearman_hand_computed():
    assert S.spearman([1, 2, 3, 4, 5], [5, 6, 7, 8, 7]) == pytest.approx(8 / math.sqrt(95))
    assert S.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert S.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert math.isnan(S.spearman([1, 1, 1], [1, 2, 3]))
    assert S.spearman([1, 2, 3, 4], [1, 100, 101, 1000]) == pytest.approx(1.0)       # rank based: monotone nonlinear = 1


def planted(M=110, N=100, rho=0.1, seed=0, sig=0.06):
    g = np.random.default_rng(seed)
    S_ = g.normal(size=(M, N))
    mkt = g.normal(0.008, 0.04, (M, 1))
    R = mkt + sig * (rho * S_ + math.sqrt(1 - rho ** 2) * g.normal(size=(M, N)))
    return S_, R, mkt[:, 0]


def test_detects_planted_factor_with_ic_0p1():
    S_, R, mkt = planted(rho=0.1)
    r = S.cs_test(S_, R, spy=mkt, n_boot=1000)
    assert r["valid"] and 0.06 < r["full"]["ic"] < 0.14 and r["unseen"]["ic"] > 0.04
    assert r["unseen"]["ic_t"] > 2 and r["verdict"] == "PASS" and r["pass"]
    assert r["unseen"]["excess_pt_yr"] > 3 and r["unseen"]["spread_pt_yr"] > 5
    assert r["unseen"]["p"] < 0.01 and S.tag_for(r, 8) == "tested"
    assert r["develop"]["n"] + r["unseen"]["n"] == r["n_months"] and r["develop"]["n"] == round(0.6 * r["n_months"])


def test_planted_reversed_factor_fails_and_is_negative():
    S_, R, mkt = planted(rho=0.1)
    r = S.cs_test(-S_, R, spy=mkt, n_boot=500)
    assert not r["pass"] and r["unseen"]["ic"] < 0 and S.tag_for(r, 1) == "no-edge"


def test_pure_noise_says_no_edge_in_at_least_90_percent_of_runs():
    n_pass, ics = 0, []
    for seed in range(100):
        S_, R, mkt = planted(M=96, N=60, rho=0.0, seed=1000 + seed)
        r = S.cs_test(S_, R, spy=mkt, n_boot=300)
        n_pass += bool(r["pass"])
        ics.append(r["full"]["ic"])
    assert n_pass <= 10, f"{n_pass}/100 noise runs passed"
    assert abs(np.mean(ics)) < 0.01                                        # the estimator is unbiased on noise


def test_costs_turnover_and_benchmark_on_a_static_book():
    M, N = 16, 30
    g = np.random.default_rng(5)
    S_ = np.tile(np.arange(N, dtype=float), (M, 1))                       # same ranking every month: the top set never changes
    R = g.normal(0.01, 0.05, (M, N))
    r = S.cs_test(S_, R, min_names=10, n_boot=200, keep=True, cost_bps=10.0)
    rec = r["rec"]
    top = np.argsort(-S_[0])[:6]                                           # N=30 -> quintile = 6 names
    gross0 = R[0, top].mean()
    assert rec["top_g"][0] == pytest.approx(gross0)
    assert rec["top_g"][0] - rec["top_n"][0] == pytest.approx(0.001)       # first month: buy 100% at 10 bp
    assert rec["ew"][3] == pytest.approx(R[3].mean())
    # later months: only drift rebalancing is traded, a tiny fraction of the 10 bp-per-side full-turnover cost
    assert all(0 <= a - b < 0.0006 for a, b in zip(rec["top_g"][1:], rec["top_n"][1:]))
    assert np.isnan(rec["turn"][0]) and all(t < 0.06 for t in rec["turn"][1:])
    assert r["unseen"]["turnover_pct_mo"] < 6
    full_turn = S.cs_test(np.array([np.roll(np.arange(N, dtype=float), 7 * m) for m in range(M)]), R, min_names=10, n_boot=200, keep=True)
    assert np.nanmean(full_turn["rec"]["turn"]) > 0.5                      # a book that churns pays for it


def test_cs_test_needs_enough_months_and_names():
    S_, R, _ = planted(M=8)
    assert not S.cs_test(S_, R)["valid"]
    S_, R, _ = planted(M=60, N=10)
    assert not S.cs_test(S_, R)["valid"]                                   # fewer than MIN_NAMES names per month
    S_, R, _ = planted(M=60, N=10)
    assert S.cs_test(S_, R, min_names=8, n_boot=100)["valid"]


def test_verdict_requires_develop_sign_and_threshold():
    M, N = 100, 60
    g = np.random.default_rng(2)
    S_ = g.normal(size=(M, N))
    R = 0.04 * g.normal(size=(M, N))
    k = int(round(0.6 * M))
    R[:k] -= 0.06 * 0.2 * S_[:k]                                          # the opposite edge in the develop period
    R[k:] += 0.06 * 0.2 * S_[k:]                                          # a strong edge in the unseen period only
    r = S.cs_test(S_, R, n_boot=500)
    assert r["unseen"]["excess_pt_yr"] > 1 and r["unseen"]["p"] < 0.05 and r["unseen"]["ic"] > 0
    assert r["develop"]["excess_pt_yr"] < 0
    assert not r["pass"] and r["verdict"] == "FAIL" and any("develop" in x for x in r["reasons"])
    # and a threshold miss: a weak edge in both halves does not reach +1.0 pt/yr
    R2 = 0.06 * 0.004 * S_ + 0.04 * np.random.default_rng(3).normal(size=(M, N))
    r2 = S.cs_test(S_, R2, n_boot=500)
    assert not r2["pass"]


def test_tag_rules():
    base = {"valid": True, "pass": True, "unseen": {"p": 0.01}}
    assert S.tag_for(base, 1) == "tested" and S.tag_for(base, 4) == "tested"   # 0.04 < 0.05
    assert S.tag_for(base, 8) == "weak"                                        # 0.08 survives only before Bonferroni
    assert S.tag_for({**base, "pass": False}, 1) == "no-edge"
    assert S.tag_for({"valid": False}, 1) == "no-edge"


# ---------------------------------------------------------------- the full test on a synthetic world
def test_build_test_end_to_end_and_determinism(tmp_path):
    w = synth_world(n_names=24, n_days=1500, seed=4)
    a = P._py(S.build_test(w, "synth", start=2009, n_boot=300))
    b = P._py(S.build_test(w, "synth", start=2009, n_boot=300))
    for d in (a, b):
        d.pop("retrieved_utc"), d.pop("trials")
    assert a == b
    assert {"factors", "composite", "skill", "notes", "survivorship_bias"} <= set(a) and a["survivorship_bias"] is True
    assert set(a["factors"]) == set(S.FACTORS) and a["skill"]["oos"] is True and a["skill"]["survivorship_bias"] is True
    assert a["skill"]["tag"] in ("no-edge", "weak", "tested")
    for f in S.TECH:
        assert a["factors"][f]["valid"] and a["factors"][f]["verdict"] in ("PASS", "FAIL")
    for f in S.FUND:
        assert not a["factors"][f]["valid"]                                # no facts in this world -> not testable, said so
    assert any("survivorship" in n.lower() for n in a["notes"])
    json.dumps(a)
    # trials counted once per distinct test, a different start year adds a new family member
    tr = S.screen_trials()
    assert len(tr) == len(S.FACTORS) + 1
    S.build_test(w, "synth", start=2009, n_boot=100)
    assert len(S.screen_trials()) == len(tr)
    S.build_test(w, "synth", start=2010, n_boot=100)
    assert len(S.screen_trials()) == 2 * len(tr)


def test_synthetic_trend_world_detects_planted_cross_sectional_momentum():
    w = synth_world(n_names=40, n_days=2500, seed=9, signal=6.0)           # persistent per-name drift = strong 12-1 momentum edge
    t = S.build_test(w, "synth", start=2009, n_boot=500, record=False)
    m = t["factors"]["mom12_1"]
    assert m["valid"] and m["unseen"]["ic"] > 0.02 and m["unseen"]["excess_pt_yr"] > 1


def test_leak_free_in_the_full_test_future_data_cannot_change_past_months():
    w = synth_world(n_names=24, n_days=1500, seed=6)
    pan = S.build_panel(w["series"], w["bench"], w["syms"])
    flags = P.month_end_flags(pan["grid"])
    ix = [int(i) for i in np.where(flags & (np.arange(len(pan["grid"])) >= 252))[0]][:40]
    Z = S.factor_panels(w, ix, pan)
    cut = truncate_world(w, ix[25])
    Zc = S.factor_panels(cut, ix[:26])
    for f in S.FACTORS:
        assert np.array_equal(Z[f][:26], Zc[f], equal_nan=True)


def test_test_cache_and_skill_extraction(monkeypatch):
    w = synth_world(n_names=24, n_days=1500, seed=4)
    t1 = S.get_test(w, "synth", 2009, n_boot=200)
    p = S.test_cache_path("synth", w["syms"], 2009)
    assert p.exists()
    monkeypatch.setattr(S, "build_test", lambda *a, **k: pytest.fail("cache must be used"))
    t2 = S.get_test(w, "synth", 2009, n_boot=200)
    assert t1["skill"] == t2["skill"]
    assert S.latest_cached_test("synth", w["syms"], 2009)["skill"] == t1["skill"]
    assert S.latest_cached_test("other", w["syms"], 2009) is None
    # the screen's default weights: six equal when nothing survived, survivors when something did
    assert S.default_weights(t1)[0]["quality"] == 1.0 and S.default_weights(t1)[0]["rev1m"] == 0.0
    assert S.default_weights({"survivors": ["trend"]})[0] == {**{f: 0.0 for f in S.FACTORS}, "trend": 1.0}


# ---------------------------------------------------------------- forward ledger
def test_ledger_log_is_idempotent_and_scores_matured(monkeypatch):
    w = synth_world(n_names=24, n_days=400, seed=2)
    wts = {f: 1.0 for f in S.SCORE_FACTORS}
    i = 300
    full_dates = w["bench"]["dates"]
    cut = truncate_world(w, i)
    scr = S.compute_screen(cut, "synth", wts, min_adv=0, top=5)
    e1, new1 = S.log_ranking(scr, 5)
    e2, new2 = S.log_ranking(scr, 5)
    assert new1 and not new2 and e1["as_of"] == str(full_dates[i])
    assert len(S.read_ledger()) == 1 and len(S.read_ledger()[0]["ranked"]) == 24
    out = S.score_ledger(S.read_ledger(), cut["series"], cut["bench"])
    assert out["n_matured"] == 0 and out["n_pending"] == 1 and any("TOO FEW" in x for x in out["warnings"])
    out = S.score_ledger(S.read_ledger(), w["series"], w["bench"])           # now 99 bars later: matured
    assert out["n_matured"] == 1
    r = out["rows"][0]
    ranked = [x["symbol"] for x in S.read_ledger()[0]["ranked"]]
    ret = {s: w["series"][s]["adj"][i + 21] / w["series"][s]["adj"][i] - 1 for s in ranked}
    assert r["top_pct"] == pytest.approx(np.mean([ret[s] for s in ranked[:5]]) * 100)
    assert r["universe_pct"] == pytest.approx(np.mean(list(ret.values())) * 100)
    assert r["spy_pct"] == pytest.approx((w["bench"]["adj"][i + 21] / w["bench"]["adj"][i] - 1) * 100)
    assert r["excess_vs_universe_pt"] == pytest.approx(r["top_pct"] - r["universe_pct"])
    assert any("TOO FEW TO CONCLUDE" in x for x in out["warnings"])


def test_ledger_enough_entries_drops_the_too_few_warning():
    w = synth_world(n_names=24, n_days=500, seed=2)
    entries = []
    for k in range(13):
        i = 200 + 22 * k
        entries.append({"as_of": str(w["bench"]["dates"][i]), "universe": "synth", "top": 5,
                        "ranked": [{"symbol": s, "rank": n + 1, "score": 0.0} for n, s in enumerate(w["syms"])]})
    out = S.score_ledger(entries, w["series"], w["bench"])
    assert out["n_matured"] == 13 and not any("TOO FEW" in x for x in out["warnings"]) and out["n_independent"] == 13
    assert out["t_vs_universe"] is not None


def test_cmd_log_and_score_via_cli(monkeypatch, capsys):
    w = fixture_world()
    from mt import cli
    monkeypatch.setattr(S, "load_world", lambda syms, *a, **k: w)
    monkeypatch.setattr(S, "get_test", lambda *a, **k: {"skill": {"tag": "no-edge", "n_months": 0}, "survivors": [], "factors": {}})
    args = ["screen", "log", "--json", "--top", "4", "--symbols"] + w["syms"] + ["--min-adv-usd", "0"]
    assert cli.main(args) == 0
    j = json.loads(capsys.readouterr().out)
    assert j["ledger"]["logged"] is True
    assert cli.main(args) == 0 and json.loads(capsys.readouterr().out)["ledger"]["logged"] is False
    monkeypatch.setattr(S, "load_prices", lambda syms, bench_sym="SPY": (w["series"], {}))
    assert cli.main(["screen", "score", "--json"]) == 0
    sc = json.loads(capsys.readouterr().out)
    assert sc["n_matured"] == 0 and sc["n_pending"] == 1 and any("TOO FEW" in x for x in sc["warnings"])


# ---------------------------------------------------------------- rendering
def test_render_text_is_width_stable_without_color(capsys):
    w = fixture_world()
    o = P._py(S.compute_screen(w, "fixture", {f: 1.0 for f in S.SCORE_FACTORS}, 0, 8, {"skill": {"tag": "weak", "ic": 0.03, "icir": 0.2,
              "spread_pct_yr": 2.0, "excess_pct_yr": 1.5, "p": 0.03, "p_bonferroni": 0.24, "n_months": 80, "oos": True, "survivorship_bias": True},
              "survivors": [], "factors": {}, "_cache_date": "2026-12-04"}))
    o.pop("_all_rows")
    S.render_screen(o)
    lines = capsys.readouterr().out.splitlines()
    assert "\033" not in "\n".join(lines)
    assert lines[1].startswith("SKILL: WEAK OOS (IC +0.03, spread +2.0pt/yr, excess +1.5pt/yr, p 0.03")
    body = [ln for ln in lines if ln[:2].strip().isdigit()]
    assert len(body) == 8 and len({len(ln.rstrip()) for ln in body}) <= 3
    assert S.bar(2.0) == "████████" and S.bar(0.0) == "        " and len(S.bar(0.77)) == 8


def test_heat_and_bar():
    assert S.heat(None) is None and S.heat(float("nan")) is None
    assert S.heat(0.0) == S.HEAT_NEUTRAL and S.heat(5.0) == core.UP and S.heat(-5.0) == core.DOWN


# ---------------------------------------------------------------- live (network)
@pytest.mark.live
def test_live_prices_and_pit_facts_for_a_known_name():
    d = S.load_px("AAPL")
    assert len(d["dates"]) > 4000 and d["splits"] and d["volume"].size == len(d["dates"])
    comp = S.load_facts("AAPL", ttl=0)
    snap = S.pit_snapshots(comp, [O(dt.date(2020, 12, 31))])[0]
    assert snap["rev_end"] <= O(dt.date(2020, 12, 31)) and 2.5e11 < snap["rev"] < 3.2e11      # FY2020 revenue 274.5B, TTM at Q4 2020 10-K
    later = S.pit_snapshots(comp, [O(dt.date(2019, 6, 1))])[0]
    assert later["rev_end"] <= O(dt.date(2019, 6, 1))                       # nothing filed after 2019-06-01 leaks in


@pytest.mark.live
def test_live_small_universe_screen_runs(monkeypatch, capsys):
    from mt import cli
    syms = ["AAPL", "MSFT", "JPM", "XOM", "KO", "PG", "JNJ", "NVDA", "AMZN", "WMT", "HD", "CVX", "PFE", "MRK", "CSCO", "INTC", "ORCL", "PEP",
            "MCD", "DIS", "BA", "CAT", "GS", "T", "VZ", "UNH"]
    assert cli.main(["screen", "--json", "--top", "10", "--no-test", "--symbols"] + syms) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["universe_n"] >= 20 and out["rows"][0]["rank"] == 1 and out["skill"]["survivorship_bias"] is True


@pytest.mark.live
def test_live_screen_test_runs_end_to_end(capsys):
    from mt import cli
    syms = ["AAPL", "MSFT", "JPM", "XOM", "KO", "PG", "JNJ", "NVDA", "AMZN", "WMT", "HD", "CVX", "PFE", "MRK", "CSCO", "INTC", "ORCL", "PEP",
            "MCD", "DIS", "BA", "CAT", "GS", "T", "VZ", "UNH"]
    assert cli.main(["screen-test", "--json", "--start", "2012", "--boot", "300", "--symbols"] + syms) == 0
    t = json.loads(capsys.readouterr().out)
    assert t["survivorship_bias"] is True and t["factors"]["mom12_1"]["valid"] and t["skill"]["tag"] in ("no-edge", "weak", "tested")
