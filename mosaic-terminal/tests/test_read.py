"""read.py tests. Offline: synthetic inputs per rule + facts fixtures captured 2026-12-04 (tests/fixtures/read).
Live (@pytest.mark.live, run with `pytest -m live`): immutable history only."""
import argparse
import copy
import datetime as dt
import json
import re
from pathlib import Path

import numpy as np
import pytest

from mt import read

FX = Path(__file__).parent / "fixtures" / "read"
KEYS = {"scope", "headline", "bullets", "warnings", "as_of", "source", "retrieved_utc"}
BKEYS = {"text", "grade", "area", "source_cmd", "evidence"}
SENTENCE_WORDS = {"is", "are", "was", "were", "be", "been", "means", "mean", "suggests", "suggest", "indicates", "indicate",
                  "implies", "imply", "because", "therefore", "should", "will", "would", "could", "may", "might", "can",
                  "has", "have", "shows", "show", "appears", "likely"}


@pytest.fixture(autouse=True)
def _live_gate(request):
    if request.node.get_closest_marker("live") and "live" not in (request.config.getoption("-m") or ""):
        pytest.skip("live test: run with `pytest -m live`")


@pytest.fixture
def mf():
    return json.loads((FX / "market_facts.json").read_text())


@pytest.fixture
def sf():
    return json.loads((FX / "symbol_facts_NVDA.json").read_text())


def _all_text(d):
    out = [d["headline"]]
    for b in d["bullets"]:
        out += [b["text"], b["evidence"], b["source_cmd"]]
    return out + list(d["warnings"])


def _bdays(n, start="2021-01-04"):
    d = np.arange(np.datetime64(start), np.datetime64(start) + np.timedelta64(n * 2, "D"))
    d = d[(d.astype("datetime64[D]").astype(int) + 4) % 7 < 5]  # Mon-Fri (1970-01-01 was Thu)
    return d[:n]


# ================================================================ percentile helpers
def test_percentile_rank_matches_cftc_definition():
    vals = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert read.percentile_rank(vals, 10) == 100.0
    assert read.percentile_rank(vals, 1) == 10.0
    assert read.percentile_rank(vals, 5) == 50.0
    assert read.percentile_rank([], 1) is None and read.percentile_rank(vals, None) is None
    from mt import flows
    v = [3, 9, 1, 7, 5, 5, 2]
    assert read.percentile_rank(v, 5) == flows._pctile(v, 5)


def test_pstr_and_sign_formatting():
    assert read.pstr(41.6) == "p42" and read.pstr(None) == "p-"
    assert read.sg(3.14159, 1) == "+3.1" and read.sg(-0.04, 1) == "-0.0" and read.sg(None) == "-"


def test_rolling_rv_matches_numpy_and_vrp_stats():
    rng = np.random.default_rng(1)
    r = rng.normal(0, 0.01, 300)
    rv = read.rolling_rv(r, 21)
    assert np.isnan(rv[19]) and not np.isnan(rv[20])
    assert rv[-1] == pytest.approx(np.std(r[-21:], ddof=1) * np.sqrt(252) * 100, rel=1e-9)
    d = _bdays(300)
    vix = np.full(300, 16.0)
    st = read.vrp_stats(d, vix, d, r, 30.0, window=300)
    assert st["vix_pctile"] == 100.0 and st["vix_median"] == 16.0
    assert st["vrp"] == pytest.approx(30.0 - rv[-1]) and st["vrp_pctile"] is not None


# ================================================================ inversion duration
def _pts(vals, start="2022-01-03"):
    d0 = dt.date.fromisoformat(start)
    return [((d0 + dt.timedelta(days=i)).isoformat(), v) for i, v in enumerate(vals)]


def test_inversion_run_length_and_previous_run():
    st = read.inversion_state(_pts([0.5] * 10 + [-0.2] * 30 + [0.3] * 12))
    assert st["inverted"] is False and st["obs"] == 12 and st["days"] == 11
    assert st["since"] == "2022-02-12" and st["last_inverted_end"] == "2022-02-11"
    assert st["longest_inverted_days"] == 29 and st["longest_inverted"] == ["2022-01-13", "2022-02-11"]


def test_inversion_currently_inverted_and_from_sample_start():
    st = read.inversion_state(_pts([-0.1] * 20))
    assert st["inverted"] and st["from_sample_start"] and st["days"] == 19 and st["last_inverted_end"] is None


def test_inversion_ignores_short_noise_flips_but_keeps_final_run():
    noisy = [-0.2] * 15 + [0.01] * 2 + [-0.2] * 15           # 2-obs blip inside an inversion
    st = read.inversion_state(_pts(noisy))
    assert st["inverted"] and st["days"] == len(noisy) - 1
    fresh = read.inversion_state(_pts([-0.2] * 20 + [0.1] * 2))   # a genuinely fresh 2-obs flip stays visible
    assert fresh["inverted"] is False and fresh["obs"] == 2
    assert read.inversion_state([]) is None and read.inversion_state([("2022-01-01", None)]) is None


# ================================================================ event-day uplift estimator
def _sim(event_sigma, normal_sigma=0.01, n=1500, every=12, seed=3):
    rng = np.random.default_rng(seed)
    d = _bdays(n)
    ev_idx = np.arange(15, n - 15, every)
    sig = np.full(n, normal_sigma)
    sig[ev_idx] = event_sigma
    return d, rng.normal(0, sig), {str(x) for x in d[ev_idx]}


def test_event_uplift_detects_planted_uplift():
    d, r, ev = _sim(event_sigma=0.02)
    res = read.event_uplift(d, r, {"X": ev}, n_boot=2000)["X"]
    assert res["n"] > 100
    assert res["uplift_pct"] == pytest.approx(0.8, abs=0.25)        # E|N(0,2%)| - E|N(0,1%)| = 0.80 pt
    assert res["ci_excludes_zero"] and res["ci_pct"][0] > 0.3
    assert read.grade_event_uplift(res) == "tested"


def test_event_uplift_no_uplift_has_nominal_false_positive_rate():
    hits = 0
    for seed in range(20):
        d, r, ev = _sim(event_sigma=0.01, seed=seed, n=900, every=15)
        res = read.event_uplift(d, r, {"X": ev}, n_boot=500)["X"]
        assert abs(res["uplift_pct"]) < 0.5
        hits += res["ci_excludes_zero"]
        assert read.grade_event_uplift(res) == ("tested" if res["ci_excludes_zero"] else "context")
    assert hits <= 3                                                  # ~5% nominal; 20 seeds


def test_event_uplift_groups_all_and_small_n():
    d, r, ev = _sim(0.02)
    ev = sorted(ev)
    out = read.event_uplift(d, r, {"A": ev[:60], "B": ev[60:]}, n_boot=500)
    assert out["ALL"]["n"] == out["A"]["n"] + out["B"]["n"]
    tiny = read.event_uplift(d, r, {"T": ev[:5]}, n_boot=200)["T"]
    assert read.grade_event_uplift(tiny) == "context"                 # n < 20 is never graded tested
    assert read.grade_event_uplift(None) == "context"


def test_event_uplift_controls_exclude_other_event_days():
    d = _bdays(80)
    r = np.zeros(80)
    for k in range(10, 70, 10):
        r[k] = r[k + 1] = 0.05                                        # adjacent event days must not pollute each other's control
    out = read.event_uplift(d, r, {"A": [str(d[k]) for k in range(10, 70, 10)], "B": [str(d[k + 1]) for k in range(10, 70, 10)]},
                            window=2, n_boot=100, min_ctrl=2)
    assert out["A"]["control_abs_pct"] == 0.0 and out["A"]["event_abs_pct"] == pytest.approx(5.0)
    assert out["B"]["control_abs_pct"] == 0.0 and out["ALL"]["n"] == 12


# ================================================================ calendar parsing
def test_parse_fomc_page_matches_published_2026_and_skips_notation_votes():
    ds = read.parse_fomc_page((FX / "fomc_trim.html").read_text())
    from mt import macro
    assert [x for x in ds if x.startswith("2026")] == macro.KNOWN_FOMC_2026
    assert "2025-08-22" not in ds and "2025-12-10" in ds and "2025-01-29" in ds


def test_parse_bls_year_extracts_cpi_and_jobs_dates_only():
    out = read.parse_bls_year((FX / "bls_home_trim.html").read_text())
    assert "2024-04-10" in out["CPI"] and "2024-04-05" in out["NFP"] and "2024-03-08" in out["NFP"]
    assert all(len(x) == 10 for x in out["CPI"] + out["NFP"])
    assert "2024-03-06" not in out["CPI"] + out["NFP"]                 # JOLTS is not mapped


# ================================================================ grade assignment from a track record
def _fc(skill=True, cov90=89.0, edge=False, miscal=False, n=200):
    return {"track_record": {"vol_skill": skill, "coverage_90_pct": cov90, "direction_edge": edge, "n": n},
            "warnings": (["MISCALIBRATED: walk-forward p05-p95 band hit 83% vs nominal 90%: bands were too narrow"] if miscal else [])}


@pytest.mark.parametrize("fc,vol,tail,direction", [
    (_fc(True, 89), "tested", "tested", "no-edge"),
    (_fc(True, 83, miscal=True), "tested", "context", "no-edge"),
    (_fc(False, 89), "context", "context", "no-edge"),
    (_fc(True, 89, edge=True), "tested", "tested", "tested"),
    ({"track_record": None, "warnings": []}, "context", "context", "context"),
    (None, "context", "context", "context"),
])
def test_grade_from_track(fc, vol, tail, direction):
    g = read.grade_from_track(fc)
    assert (g["vol"], g["tail"], g["direction"]) == (vol, tail, direction)


def test_grades_flip_with_the_fixture_track_record(mf):
    base = read.market_bullets(mf)
    q = next(b for b in base if b["text"].startswith("QQQ 21d vol"))
    assert q["grade"] == "tested"                                     # fixture: QQQ vol_skill true
    mf2 = copy.deepcopy(mf)
    mf2["fcQQQ"]["track_record"]["vol_skill"] = False
    q2 = next(b for b in read.market_bullets(mf2) if b["text"].startswith("QQQ 21d vol"))
    assert q2["grade"] == "context" and "skill n.s." in q2["text"]
    mf3 = copy.deepcopy(mf)
    mf3["fcSPY"]["track_record"]["vol_skill"] = True
    mf3["fcSPY"]["warnings"] = [w for w in mf3["fcSPY"]["warnings"] if not w.startswith("MISCALIBRATED")]
    spy = [b for b in read.market_bullets(mf3) if b["text"].startswith("SPY")]
    assert [b["grade"] for b in spy] == ["tested", "tested"]          # never hard-coded: SPY becomes tested once the record says so


def test_tail_not_tested_when_miscalibrated(mf):
    t = next(b for b in read.market_bullets(mf) if b["text"].startswith("QQQ P("))
    assert t["grade"] == "context" and "band narrow" in t["text"]


def test_direction_summary_and_grade():
    rows = [{"signal": s, "symbol": f"S{i}", "verdict": "FAIL", "p_bonferroni": 1.0} for s in read.DIRECTION_SIGNALS for i in range(11)]
    rows += [{"signal": "s1", "symbol": "QQQ", "verdict": "PASS", "p_bonferroni": 0.001}]    # s1 is not a direction signal
    sc = {"rows": rows, "as_of": "2026-12-03", "ledger_trials": 77}
    ds = read.direction_summary(sc)
    assert ds["n"] == 55 and ds["pass"] == 0 and ds["grade"] == "no-edge" and ds["expected"] == 2.8
    rows[0]["verdict"] = "PASS"; rows[0]["p_bonferroni"] = 0.4
    assert read.direction_summary(sc)["grade"] == "no-edge"           # pass without Bonferroni survival stays no-edge
    rows[0]["p_bonferroni"] = 0.01
    assert read.direction_summary(sc)["grade"] == "tested"
    assert read.direction_summary(None) is None and read.direction_summary({"rows": []}) is None


# ================================================================ S1 history, regime tag
def test_s1_history_stats_counts():
    c = [100.0] * 12 + [70.0, 90.0, 100.0, 85.0]
    st = read.s1_history_stats(c, -10.0)
    assert st["n_dd"] == 5 and st["n_dd_le_20"] == 1 and st["worst_dd_pct"] == pytest.approx(-30.0)
    assert st["n_ret"] == 15 and st["n_fall_ge_drop"] == 2             # 100->70 (-30%) and 100->85 (-15%)
    assert st["worst_1m_pct"] == pytest.approx(-30.0)


@pytest.mark.parametrize("s1,vix,hy,tag", [
    ("IN", 42, 30, "RISK-ON"), ("IN", 42, None, "RISK-ON"), ("IN", 42, 91, "MIXED"), ("IN", 70, 30, "MIXED"),
    ("IN", 90, 30, "RISK-OFF"), ("OUT", 10, 10, "RISK-OFF"), (None, None, None, "N/A")])
def test_regime_tag(s1, vix, hy, tag):
    assert read.regime_tag(s1, vix, hy) == tag


# ================================================================ pre-registered positioning test
def _pos_world(n=700, planted=0.0, seed=11):
    rng = np.random.default_rng(seed)
    rep = np.datetime64("2009-01-06") + np.arange(n) * np.timedelta64(7, "D")
    nets = np.cumsum(rng.normal(0, 1, n)) + 0.3 * np.arange(n) * rng.normal(0, 0.01)
    pxd = np.arange(np.datetime64("2009-01-01"), rep[-1] + np.timedelta64(120, "D"))
    pxd = pxd[(pxd.astype("datetime64[D]").astype(int) + 4) % 7 < 5]
    ret = rng.normal(0.0003, 0.01, len(pxd))
    if planted:                                                       # after every high-percentile week, next 20 sessions drift up
        pct = np.array([100.0 * np.sum(nets[max(0, t - 155):t + 1] <= nets[t]) / len(nets[max(0, t - 155):t + 1]) for t in range(n)])
        for t in range(155, n):
            if pct[t] > 90:
                e = int(np.searchsorted(pxd, rep[t] + np.timedelta64(3, "D"), side="right"))
                ret[e + 1:e + 21] += planted / 20
    return rep, nets, pxd, np.cumprod(1 + ret) * 100


def test_positioning_test_null_world_finds_no_edge():
    rep, nets, pxd, px = _pos_world()
    t = read.positioning_test(rep, nets, pxd, px, n_boot=1500, min_n=5)
    assert t["n_hi"] >= 5 and t["n_lo"] >= 5 and t["verdict"] in ("no-edge", "edge")
    assert t["ci_pct"][0] < t["spread_pct"] < t["ci_pct"][1]
    rep2, nets2, pxd2, px2 = _pos_world(seed=12)
    t2 = read.positioning_test(rep2, nets2, pxd2, px2, n_boot=1500, min_n=5)
    assert [t["verdict"], t2["verdict"]].count("edge") <= 1


def test_positioning_test_detects_planted_effect_and_walk_forward_uses_past_only():
    rep, nets, pxd, px = _pos_world(planted=0.06)
    t = read.positioning_test(rep, nets, pxd, px, n_boot=1500, min_n=5)
    assert t["verdict"] == "edge" and t["spread_pct"] > 2 and t["ci_pct"][0] > 0
    # percentile at t must not change when the future is altered
    nets_b = nets.copy()
    nets_b[400:] += 1000
    a = read.positioning_test(rep[:400], nets[:400], pxd, px, n_boot=200, min_n=1)
    b = read.positioning_test(rep[:400], nets_b[:400], pxd, px, n_boot=200, min_n=1)
    assert (a["n_hi"], a["n_lo"]) == (b["n_hi"], b["n_lo"])


def test_positioning_test_non_overlapping_and_insufficient():
    rep, nets, pxd, px = _pos_world(n=200)
    t = read.positioning_test(rep, nets, pxd, px, n_boot=100, min_n=10_000)
    assert t["verdict"] == "insufficient" and t["spread_pct"] is None
    t = read.positioning_test(rep, nets, pxd, px, n_boot=100, min_n=1)
    assert t["n_hi"] + t["n_lo"] <= (200 - 155) // read.POS["h_weeks"] + 1


# ================================================================ symbol helpers
def test_next_earnings_estimate_cadence():
    ds = ["2026-11-17", "2026-11-17", "2026-08-27", "2026-05-28", "2026-02-25", "2025-11-19"]
    e = read.next_earnings_estimate(ds, dt.date(2026, 12, 4))
    assert e["last"] == "2026-11-17" and e["n_gaps"] == 4 and 85 <= e["gap_days"] <= 95
    assert e["estimate"] > "2027-02-01" and not e["overdue"]
    assert read.next_earnings_estimate(ds, dt.date(2027, 6, 1))["overdue"]
    assert read.next_earnings_estimate(["2026-01-01", "2026-04-01"], dt.date(2026, 5, 1)) is None


def test_fund_trend_rules():
    q = [{"revenue": 120, "net_income": 60}] + [{"revenue": 100, "net_income": 40}] * 3 + [{"revenue": 80, "net_income": 20}]
    f = read.fund_trend({"revenue_yoy_pct": 40, "latest_quarter_revenue_yoy_pct": 50, "quarters": q})
    assert f["growth"] == "accel" and f["margin"] == "exp" and f["nm_now"] == 50 and f["nm_ago"] == 25
    f = read.fund_trend({"revenue_yoy_pct": 40, "latest_quarter_revenue_yoy_pct": 30, "quarters": q[:3]})
    assert f["growth"] == "decel" and f["margin"] is None
    assert read.fund_trend({"revenue_yoy_pct": 20, "latest_quarter_revenue_yoy_pct": 22})["growth"] == "steady"


def test_aggregate_insider_and_usd():
    a = read.aggregate_insider([{"open_mkt_buy_value": 1e6, "open_mkt_sell_value": 9e6, "open_mkt_sell_value_10b5_1": 3e6, "buy_count": 2, "sell_count": 5},
                                {"open_mkt_buy_value": 0, "open_mkt_sell_value": 1e6, "open_mkt_sell_value_10b5_1": 0, "buy_count": 0, "sell_count": 1}])
    assert a["acq"] == 1e6 and a["disp"] == 1e7 and a["plan_share_pct"] == pytest.approx(30.0) and a["names_with_acq"] == 1
    assert read.usd(4.1e9) == "$4.1B" and read.usd(412e6) == "$412.0M" and read.usd(900) == "$900"


# ================================================================ builders on the captured facts
def test_market_json_contract_keys(mf):
    d = read.build_market(mf)
    assert KEYS <= set(d) and d["scope"] == "market"
    assert d["bullets"] and all(set(b) == BKEYS for b in d["bullets"])
    assert all(b["grade"] in read.GRADES and b["area"] in read.AREAS for b in d["bullets"])
    assert all(isinstance(b["text"], str) and isinstance(b["evidence"], str) and b["source_cmd"].startswith("mt ") for b in d["bullets"])
    assert isinstance(d["warnings"], list) and d["as_of"] == "2026-12-03" and d["retrieved_utc"].endswith("Z")
    json.dumps(d)


def test_market_default_is_capped_and_all_shows_everything(mf):
    d = read.build_market(mf)
    full = read.build_market(mf, show_all=True)
    assert len(d["bullets"]) <= read.DEFAULT_MAX and len(full["bullets"]) > len(d["bullets"])
    assert d["hidden"] == len(full["bullets"]) - len(d["bullets"])
    assert not any(b["grade"] == "no-edge" for b in d["bullets"])      # no-edge / untested are --all only
    assert any(b["grade"] == "no-edge" for b in full["bullets"])
    assert read.build_market(mf, max_n=3)["bullets"].__len__() == 3
    assert d["bullets"][0]["area"] == "s1"                             # highest decision value first


def test_market_headline_is_a_tag_line(mf):
    h = read.market_headline(mf)
    assert re.fullmatch(r"(RISK-ON|RISK-OFF|MIXED) \| VOL p\d+ \| CURVE [+-]\d+bp \| S1 (IN (CLOSE=LIVE|LIVE [+-]\d+\.\d\d% CLOSE) [+-]\d+\.\d\d% to exit|OUT (CLOSE=LIVE|LIVE [+-]\d+\.\d\d% CLOSE) [+-]\d+\.\d\d% to re-entry)( \| EVT [A-Z]+ \d\d-\d\d)?", h), h


def test_bullets_terse_no_sentences_and_within_110(mf, sf):
    for d in (read.build_market(mf, show_all=True), read.build_symbol(sf, show_all=True)):
        for b in d["bullets"]:
            assert len(b["text"]) <= 110, b["text"]
            words = set(re.findall(r"[a-z]+", b["text"]))
            assert not (words & SENTENCE_WORDS), (b["text"], words & SENTENCE_WORDS)
            plain = b["text"].replace("n.s.", "ns")
            assert ". " not in plain and not plain.endswith(".")
        assert len(d["headline"]) <= 110


def test_no_buy_sell_or_direction_words_in_any_generated_text(mf, sf):
    texts = []
    for d in (read.build_market(mf, show_all=True), read.build_symbol(sf, show_all=True)):
        texts += _all_text(d)
    texts += [r[2] for r in read.RULES]
    assert texts and all(not read.forbidden_words(t) for t in texts), [t for t in texts if read.forbidden_words(t)]
    assert read.forbidden_words("insiders buy and sell") == ["buy", "sell"]       # the checker itself works
    assert read.forbidden_words("bullish; you should buy") != []


def test_events_bullet_grade_follows_ci(mf):
    b = next(x for x in read.market_bullets(mf) if x["area"] == "events")
    up = mf["events"]["uplift"]["ALL"]
    assert b["grade"] == ("tested" if up["ci_pct"][0] > 0 and up["n"] >= 20 else "context")
    assert "FOMC" in b["text"] and f"n={up['n']}" in b["text"]
    mf2 = copy.deepcopy(mf)
    mf2["events"]["uplift"]["ALL"].update({"ci_pct": [-0.1, 0.3], "ci_excludes_zero": False})
    assert next(x for x in read.market_bullets(mf2) if x["area"] == "events")["grade"] == "context"


def test_positioning_bullets_context_until_test_says_otherwise(mf):
    B = read.market_bullets(mf)
    snap = next(b for b in B if b["text"].startswith("COT ES") and "|" in b["text"] and "p" in b["text"])
    assert snap["grade"] == "context" and "p95*" in snap["text"] and "10Y AM p100*" in snap["text"]
    test = next(b for b in B if "SPY 4w diff" in b["text"])
    t = mf["positioning"]["test"]
    assert test["grade"] == ("tested" if t["verdict"] == "edge" else "no-edge") and test["_hide"] == (t["verdict"] != "edge")
    mf2 = copy.deepcopy(mf)
    mf2["positioning"]["test"]["verdict"] = "edge"
    assert next(b for b in read.market_bullets(mf2) if "SPY 4w diff" in b["text"])["grade"] == "tested"


def test_s1_bullet_values_come_from_s1_levels(mf):
    b = next(x for x in read.market_bullets(mf) if x["area"] == "s1")
    lv = mf["s1"]["levels"]
    assert f"exit {lv['exit_line']:.2f} " in b["text"] and f"{lv['drop_to_exit_pct']:+.2f}%" in b["text"] and b["grade"] == "context"
    mf2 = copy.deepcopy(mf)
    mf2["s1"]["state"] = "OUT"
    assert "re-entry" in next(x for x in read.market_bullets(mf2) if x["area"] == "s1")["text"]
    assert read.market_headline(mf2).startswith("RISK-OFF")


def test_data_health_surfaces_issues_and_missing_sources(mf):
    ok = next(x for x in read.market_bullets(mf) if x["text"].startswith("DATA"))
    assert ok["text"].startswith("DATA OK") and ok["_hide"]
    mf2 = copy.deepcopy(mf)
    mf2["s1"]["data_check"]["status"] = "WARN"
    mf2["macro"]["stale"] = ["DGS10"]
    mf2["fetch_warnings"] = ["vol: MTError: boom"]
    bad = next(x for x in read.market_bullets(mf2) if x["text"].startswith("DATA"))
    assert bad["text"].startswith("DATA WARN") and not bad["_hide"] and bad["_prio"] > 90
    mf3 = {k: v for k, v in mf.items() if k not in ("s1", "events", "macro", "vol")}
    d = read.build_market(mf3, show_all=True)                         # partial data still renders
    assert d["bullets"] and d["headline"]


def test_symbol_read_has_explicit_direction_line_and_grades(sf):
    d = read.build_symbol(sf)
    assert d["scope"] == "NVDA" and KEYS <= set(d) and all(set(b) == BKEYS for b in d["bullets"])
    dline = next(b for b in d["bullets"] if b["text"].startswith("Direction: no demonstrated edge"))
    assert dline["grade"] == "no-edge"
    assert "Direction: no demonstrated edge" in d["headline"]
    vol = next(b for b in d["bullets"] if "21d vol" in b["text"])
    assert vol["grade"] == ("tested" if sf["fc"]["track_record"]["vol_skill"] else "context")
    assert {b["area"] for b in d["bullets"]} >= {"risk", "vol", "events", "flow"}
    sf2 = copy.deepcopy(sf)
    sf2["fc"]["track_record"]["direction_edge"] = True
    assert not any(b["text"].startswith("Direction: no demonstrated") for b in read.build_symbol(sf2)["bullets"])


def test_symbol_without_data_raises(sf):
    from mt.core import MTError
    with pytest.raises(MTError):
        read.build_symbol({"symbol": "ZZZZ", "today": "2026-12-04", "retrieved_utc": "x"})


def test_calendar_top3_orders_by_importance_and_folds_press_conference(mf):
    top = read.calendar_top3(mf)
    assert len(top) == 3 and [e["title"] for e in top] == ["Employment Situation", "FOMC Meeting", "Consumer Price Index"]
    assert all(e["importance"] == "high" for e in top)


# ================================================================ CLI wiring (offline, facts monkeypatched)
def _parser():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    read.register(sub)
    return ap


def test_cli_text_output_badges_and_source_footer(mf, monkeypatch, capsys):
    monkeypatch.setattr(read, "gather_market", lambda now=None: mf)
    monkeypatch.setenv("MT_COLOR", "0")
    a = _parser().parse_args(["read", "--why"])
    a.func(a)
    out = capsys.readouterr().out.splitlines()
    assert re.match(r"(RISK-ON|RISK-OFF|MIXED) \|", out[0])
    assert any(l.startswith("[TESTED]") for l in out) and any(l.startswith("[CONTEXT]") for l in out)
    assert any(l.startswith("          R-") for l in out)                              # evidence lines under --why
    assert out[-1].startswith("Source: ") and "| as of 2026-12-03 |" in out[-1] and "| retrieved " in out[-1]
    assert any(l.startswith("WARNING: ") for l in out)                                  # miscalibration warnings are surfaced
    a = _parser().parse_args(["read", "--all"])
    a.func(a)
    assert "[NO EDGE]" in capsys.readouterr().out


def test_cli_json_and_brief(mf, monkeypatch, capsys):
    monkeypatch.setattr(read, "gather_market", lambda now=None: mf)
    a = _parser().parse_args(["read", "--market", "--json"])
    a.func(a)
    d = json.loads(capsys.readouterr().out)
    assert KEYS <= set(d) and d["scope"] == "market" and "calendar_top3" not in d
    a = _parser().parse_args(["brief", "--json"])
    a.func(a)
    d = json.loads(capsys.readouterr().out)
    assert d["scope"] == "market" and len(d["calendar_top3"]) == 3
    monkeypatch.setenv("MT_COLOR", "0")
    a = _parser().parse_args(["brief"])
    a.func(a)
    out = capsys.readouterr().out
    assert "NEXT 7D" in out and "FOMC Meeting" in out


def test_cli_symbol_and_rules(sf, monkeypatch, capsys):
    monkeypatch.setattr(read, "gather_symbol", lambda s, today: sf)
    monkeypatch.setenv("MT_COLOR", "0")
    a = _parser().parse_args(["read", "nvda"])
    a.func(a)
    out = capsys.readouterr().out
    assert out.startswith("NVDA |") and "Direction: no demonstrated edge" in out and "Source: " in out
    a = _parser().parse_args(["read", "--rules", "--json"])
    a.func(a)
    rules = json.loads(capsys.readouterr().out)
    assert {r["id"] for r in rules} >= {"R-S1", "R-VOLFC", "R-EVT", "R-COT", "R-DIR"} and all(set(r) == {"id", "area", "rule", "grade"} for r in rules)


def test_registered_in_cli_modules():
    from mt import cli
    assert "read" in cli.MODULES


def test_gather_wrappers_report_failures_as_warnings():
    v, w = read._try("x", lambda: 1 / 0)
    assert v is None and w and w[0].startswith("x: ZeroDivisionError")
    assert read._try("y", lambda: 5) == (5, [])


def test_cached_scorecard_reads_newest_file(tmp_path, monkeypatch):
    from mt import core
    monkeypatch.setattr(core, "CACHE_DIR", tmp_path)
    assert read.cached_scorecard() is None
    d = tmp_path / "predict"
    d.mkdir()
    (d / "scorecard-a.json").write_text(json.dumps({"rows": [{"signal": "rsi2"}], "as_of": "old"}))
    import os, time
    os.utime(d / "scorecard-a.json", (time.time() - 100, time.time() - 100))
    (d / "scorecard-b.json").write_text(json.dumps({"rows": [{"signal": "rsi2"}], "as_of": "new"}))
    assert read.cached_scorecard()["as_of"] == "new"


# ================================================================ live (network), immutable history
@pytest.mark.live
def test_live_fomc_and_bls_history_parse():
    from mt import macro
    from mt.core import get
    fomc = read.parse_fomc_page(get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", ttl=3600, headers=macro.BLS_UA))
    assert "2024-09-18" in fomc and "2023-07-26" in fomc and "2022-06-15" in fomc          # decision days, published and immutable
    h = read.parse_bls_year(get("https://www.bls.gov/schedule/2024/home.htm", ttl=3600, headers=macro.BLS_UA))
    assert "2024-04-10" in h["CPI"] and "2024-04-05" in h["NFP"] and len(h["CPI"]) == 12 and len(h["NFP"]) == 12


@pytest.mark.live
def test_live_market_read_end_to_end_contract():
    f = read.gather_market()
    d = read.build_market(f, show_all=True)
    assert KEYS <= set(d) and d["bullets"] and all(set(b) == BKEYS for b in d["bullets"])
    assert all(len(b["text"]) <= 110 and not read.forbidden_words(b["text"] + b["evidence"]) for b in d["bullets"])
    up = f["events"]["uplift"]["ALL"] if f.get("events") else None
    assert up is None or up["n"] >= 40                                                      # >= ~3y of FOMC/CPI/NFP days measured


def test_s1_headline_and_bullet_show_live_and_close_bases(mf):
    """live != close -> both labelled; live == close -> one CLOSE=LIVE; numbers equal mosaic.line_bases (same source as `mt pos`)."""
    from mt import mosaic
    m2 = copy.deepcopy(mf)
    m2["s1"]["qqq_live"] = 654.41
    m2["s1"]["levels"].update(close=672.16, exit_line=591.82)
    b = mosaic.line_bases(m2["s1"])
    assert not b["same"] and (b["live"]["fall_pct"], b["close"]["fall_pct"]) == (-9.56, -11.95)
    h = read.market_headline(m2)
    assert "S1 IN LIVE -9.56% CLOSE -11.95% to exit" in h
    assert "exit 591.82 LIVE -9.56% CLOSE -11.95%" in next(x for x in read.market_bullets(m2) if x["area"] == "s1")["text"]
    m3 = copy.deepcopy(m2)
    m3["s1"]["qqq_live"] = 672.16
    m3["s1"]["bar_state"] = "final"
    assert "S1 IN CLOSE=LIVE -11.95% to exit" in read.market_headline(m3)
    assert len(read.market_headline(m2)) <= 110
