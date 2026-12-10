"""mt drops: offline, synthetic closes."""
import numpy as np
import pytest

from mt import drops
from mt.core import MTError

N = 260
DATES = np.arange(np.datetime64("2026-01-01"), np.datetime64("2026-01-01") + np.timedelta64(N, "D"), dtype="datetime64[D]")


def _px(last_ret=0.0, trend=0.001, crash=False):
    c = 100 * np.exp(np.arange(N) * trend)
    if crash:
        c[-60:] = c[-60] * np.linspace(1, 0.7, 60)
    c[-1] = c[-2] * (1 + last_ret)
    return DATES, c


def _world(n_crash=0):
    s = {f"U{i:02d}": _px(-0.001 * (i + 1)) for i in range(25)}         # uptrend names, drops -0.1% .. -2.5%
    s["DOWN"] = (DATES, 100 * np.exp(-np.arange(N) * 0.002))             # below 200d mean: excluded
    s["DOWN"][1][-1] *= 0.9
    s["UP"] = _px(+0.02)                                                  # rose: excluded
    for i in range(n_crash):
        s[f"C{i}"] = _px(-0.005, crash=True)
    return s


def test_rank_rule_and_fields():
    o = drops.analyze(_world())
    assert o["evidence"] == "UNPROVEN: no edge found (tournament 2026-12-10, p1_panic)"
    assert o["asof"] == str(DATES[-1]) and o["state"] == "CALM" and o["breadth_panic"] < 0.15
    syms = [r["sym"] for r in o["rows"]]
    assert len(syms) == 20 and syms[0] == "U24" and "DOWN" not in syms and "UP" not in syms
    d = [r["drop_1d"] for r in o["rows"]]
    assert d == sorted(d) and all(x < 0 for x in d)
    r = o["rows"][0]
    assert r["rank"] == 1 and r["above_200d"] is True
    assert set(r) == {"sym", "drop_1d", "drop_5d", "off_20d_high", "above_200d", "vol_60d", "rank"}
    assert r["drop_1d"] == pytest.approx(-0.025) and r["off_20d_high"] < 0 and r["vol_60d"] >= 0
    assert [x["rank"] for x in o["rows"]] == list(range(1, 21))


def test_breadth_states():
    assert drops.state_of(0.149) == "CALM" and drops.state_of(0.15) == "STRESS"
    assert drops.state_of(0.30) == "STRESS" and drops.state_of(0.301) == "PANIC"
    o = drops.analyze(_world(n_crash=40))                                # 40 crashed names + DOWN (-10%) are >10% under their 60d high
    assert o["state"] == "PANIC" and o["breadth_panic"] == pytest.approx(41 / 67)


def test_stale_and_short_dropped():
    w = _world()
    w["OLD"] = (DATES[:-1], w["U00"][1][:-1])
    w["NEW"] = (DATES[-50:], w["U00"][1][-50:])
    o = drops.analyze(w)
    assert o["universe_n"] == 27 and len(o["warnings"]) == 2
    with pytest.raises(MTError):
        drops.analyze({"A": _px()})


def test_compute_and_cli_json(capsys, monkeypatch):
    w = _world()
    monkeypatch.setattr(drops, "load_closes", lambda s: w[s] if s in w else (_ for _ in ()).throw(MTError("no data")))
    monkeypatch.setattr(drops, "resolve_universe", lambda k, s: ("all", list(w) + ["MISSING"]))
    o = drops.compute(top=3)
    assert len(o["rows"]) == 3 and o["universe_total"] == 28 and any("MISSING" in x for x in o["warnings"]) and o["retrieved_utc"]
    import argparse
    a = argparse.Namespace(json=False, top=3, universe="all", symbols=None)
    drops.cmd_drops(a)
    out = capsys.readouterr().out
    assert "STATE: CALM" in out and "UNPROVEN" in out and "U24" in out


def test_mcp_tool_registered(monkeypatch):
    from mt.app import mcp
    assert any(t[0] == "mosaic_drops" for t in mcp.TOOLS)
    w = _world()
    monkeypatch.setattr(drops, "load_closes", lambda s: w[s])
    monkeypatch.setattr(drops, "resolve_universe", lambda k, s: ("all", list(w)))
    r = mcp.run_tool("mosaic_drops", {"top": 2})
    import json
    d = json.loads(r["content"][0]["text"])
    assert not r["isError"] and d["evidence"].startswith("UNPROVEN") and len(d["rows"]) == 2
