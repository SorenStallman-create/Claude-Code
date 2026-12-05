"""rank.py tests (offline): ordering, calm gate, ES approximation, point-in-time vol panel, tag/bottom-line honesty, JSON keys, CLI registration."""
import json

import numpy as np
import pytest

from mt import cli, core, rank as R


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setattr(core, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setenv("MT_COLOR", "0")


def row(sym, vol, comp, ok=True):
    return {"symbol": sym, "vol_ann_pct": vol, "composite": comp, "vol_verified": ok, "p05_pct": -5.0, "p50_pct": 0.5, "p95_pct": 6.0,
            "p_drop10_pct": 3.0, "es5_to_vol": 2.0, "track": {"vol_skill_pct": 10.0, "vol_skill_ci_pct": [1, 20], "coverage_90_pct": 90.0, "n": 200}}


ROWS = [row("A", 30, 1.0), row("B", 15, 0.2), row("C", 20, -0.5, ok=False), row("D", 10, None), row("E", 25, 0.9, ok=False)]


def test_order_calm_gate_and_direction():
    o = R.order(ROWS, "calm")
    assert [r["symbol"] for r in o] == ["D", "B", "A"]            # unverified C, E excluded; lowest vol first
    assert [r["rank"] for r in o] == [1, 2, 3]


def test_order_qual_risk_and_composite():
    assert [r["symbol"] for r in R.order(ROWS, "qual_risk")][:3] == ["E", "A", "B"]       # .9/25 > 1/30 > .2/15
    assert "D" not in [r["symbol"] for r in R.order(ROWS, "composite")]               # no composite -> not ranked
    assert R.order(ROWS, "composite")[0]["symbol"] == "A"


def test_vol_ok_gate():
    t = {"vol_skill_ci_pct": [2.0, 30.0], "coverage_90_pct": 89.0}
    assert R.vol_ok(t)[0]
    assert not R.vol_ok({**t, "vol_skill_ci_pct": [-1.0, 30.0]})[0]
    assert not R.vol_ok({**t, "coverage_90_pct": 85.0})[0]
    assert not R.vol_ok(None)[0]


def test_es5_normal_close_to_theory():
    h, vol = 21, 20.0
    sd = vol * np.sqrt(h / 252)
    edges = np.linspace(-4 * sd, 4 * sd, 41)
    from math import erf, sqrt
    cdf = lambda x: 0.5 * (1 + erf(x / (sd * sqrt(2))))
    c = np.array([cdf(edges[i + 1]) - cdf(edges[i]) for i in range(40)])
    es = R.es5_to_vol({"edges_pct": edges.tolist(), "counts": (c / c.sum()).tolist(), "mass_in_range": float(c.sum())}, vol, h)
    assert 1.9 < es < 2.3                                             # normal ES5 = 2.06 sd
    assert R.es5_to_vol({}, vol, h) is None


def test_blend_vol_point_in_time():
    g = np.random.default_rng(0)
    r = g.normal(0, 0.01, 600)
    A = np.cumprod(1 + r)[:, None]
    V = R.blend_vol_panel(A, [400, 599])
    assert 0.007 < V[0, 0] < 0.014
    A2 = A.copy()
    A2[500:] *= 3.0                                                   # future shock must not change the value at 400
    assert R.blend_vol_panel(A2, [400])[0, 0] == pytest.approx(V[0, 0])
    assert np.isnan(R.blend_vol_panel(A, [100])[0, 0])


def fake_tests(tag):
    res = {"valid": True, "tag": tag, "verdict": "PASS" if tag != "no-edge" else "FAIL", "p_bonferroni": 0.5, "vol_ratio_unseen": 0.7,
           "unseen": {"excess_pt_yr": -1.0, "p": 0.9, "ic": 0.0, "n": 50}, "develop": {"excess_pt_yr": 0.5}}
    return {"results": {"calm": dict(res), "qual_risk": dict(res)}, "trials": 2}


def test_assemble_honest_when_nothing_beats():
    o = R.assemble(ROWS, fake_tests("no-edge"), {"tag": "no-edge", "p": 0.5}, 5, "2026-12-04", "all", 21, [])
    assert set(o["scores"]) == {"calm", "qual_risk", "composite"}
    assert all(s["tag"] in ("no-edge", "UNPROVEN") for s in o["scores"].values())
    assert "Nothing here beat" in o["bottom_line"]
    assert all(r["tag"] == "no-edge" for r in o["scores"]["calm"]["rows"])
    for k in ("rank", "symbol", "score", "tag", "vol_ann_pct", "p05_pct", "p95_pct", "p_drop10_pct", "es5_to_vol", "track"):
        assert k in o["scores"]["calm"]["rows"][0]
    json.dumps(o)


def test_assemble_unproven_without_tests_and_weak_flows():
    o = R.assemble(ROWS, None, None, 5, "d", "all", 21, [])
    assert {s["tag"] for s in o["scores"].values()} == {"UNPROVEN"}
    o2 = R.assemble(ROWS, fake_tests("weak"), {"tag": "no-edge"}, 5, "d", "all", 21, [])
    assert o2["scores"]["calm"]["tag"] == "weak" and "Passed the walk-forward bar" in o2["bottom_line"]


def test_registered_in_cli():
    assert "rank" in cli.MODULES
