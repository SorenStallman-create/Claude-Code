"""mt next: offline, synthetic closes. Rule port, quintiles, ledger idempotence, scoring, leak check, CLI, MCP."""
import argparse
import json

import numpy as np
import pytest

from mt import next as nx
from mt import paths
from mt.core import MTError

T = 200
NS = 70


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("MT_DATA", str(tmp_path / "data"))
    monkeypatch.setenv("MT_CONFIG", str(tmp_path / "config"))
    monkeypatch.setenv("MT_CACHE", str(tmp_path / "cache"))


def _dates(n=T):
    return np.busday_offset(np.datetime64("2026-01-05"), np.arange(n), roll="forward")


def _world(n=T, ns=NS, seed=1, revert=0.0):
    """Factor-structured returns; with revert > 0 the day after a big own move partly reverses (a learnable effect)."""
    rng = np.random.default_rng(seed)
    f = rng.normal(0, 0.008, (3, n))
    load = rng.normal(0, 1, (ns, 3))
    r = 0.0003 + load @ f + rng.normal(0, 0.01, (ns, n))
    for t in range(1, n):
        r[:, t] -= revert * (r[:, t - 1] - r[:, t - 1].mean())
    c = 100 * np.cumprod(1 + r, axis=1)
    d = _dates(n)
    return {f"S{i:02d}": (d, c[i]) for i in range(ns)}


def _cut(series, k):
    return {s: (d[:k], c[:k]) for s, (d, c) in series.items()}


def test_p11_matches_reference_port():
    """Independent re-statement of traders/p11.py on a small matrix must agree exactly."""
    rng = np.random.default_rng(5)
    ret = rng.normal(0, 0.01, (60, 150))
    got = nx.p11_scores(ret)
    R = ret[:, -120:] - ret[:, -120:].mean(0, keepdims=True)
    sd = R.std(1, ddof=1)
    Z = R / sd[:, None]
    C = Z @ Z.T / 120
    np.fill_diagonal(C, -np.inf)
    exp = np.empty(60)
    yz = R[:, -1] / sd
    for i in range(60):
        pi = np.argsort(-C[i])[:20]
        w = np.clip(C[i, pi], 0, None)
        w = w / w.sum()
        exp[i] = (w * yz[pi]).sum() - yz[i]
    assert np.allclose(got, exp)


def test_p11_too_few_names_is_nan():
    assert np.isnan(nx.p11_scores(np.random.default_rng(0).normal(0, 0.01, (30, 150)))).all()


def test_quintiles_balanced_and_ordered():
    q = nx.quintiles(np.arange(100.0))
    assert [int((q == k).sum()) for k in range(1, 6)] == [20] * 5 and q[0] == 1 and q[-1] == 5
    assert nx.quintiles(np.array([1.0, np.nan, 2.0]))[1] == 0


def test_analyze_fields_and_tags():
    o = nx.analyze(_world(), "all", 75)
    assert o["evidence"] == "UNPROVEN forward until 60 scored days" and o["market_direction"] == "no skill (base rate)"
    assert o["tradeable"] is False and "NOT tradeable" in o["validation"] and "119" in o["validation"]
    assert o["asof"] == str(_dates()[-1]) and o["universe_n"] == NS and o["universe_total"] == 75
    rows = o["rows"]
    assert [r["rank"] for r in rows] == list(range(1, NS + 1))
    assert set(rows[0]) == {"sym", "score", "rank", "quintile", "expected_vs_median"}
    s = [r["score"] for r in rows]
    assert s == sorted(s, reverse=True) and rows[0]["quintile"] == 5 and rows[-1]["quintile"] == 1
    assert rows[0]["expected_vs_median"] == "ABOVE" and rows[-1]["expected_vs_median"] == "BELOW"


def test_stale_dropped_and_too_few():
    w = _world()
    w["OLD"] = (_dates()[:-1], w["S00"][1][:-1])
    o = nx.analyze(w)
    assert o["universe_n"] == NS and any("stale" in x for x in o["warnings"])
    with pytest.raises(MTError):
        nx.analyze(_world(ns=10))


def test_scores_use_only_data_through_asof():
    """Leak check 1: scores at date t are identical whether or not later bars exist (and garbage after t changes nothing)."""
    w = _world()
    k = T - 5
    a = nx.analyze(_cut(w, k))
    b = nx.analyze(w)
    assert a["asof"] != b["asof"]
    junk = {s: (d, np.r_[c[:k], c[k:] * 7.0]) for s, (d, c) in w.items()}
    c2 = nx.analyze(_cut(junk, k))
    assert {r["sym"]: r["score"] for r in a["rows"]} == {r["sym"]: r["score"] for r in c2["rows"]}


def test_scoring_uses_only_the_next_close_and_stored_scores(tmp_path):
    """Leak check 2: a day's realised result depends only on as_of and the next close; later bars and today's data cannot change it,
    and the logged scores (not a recomputation from newer data) are what is scored."""
    w = _world(revert=0.5)
    k = T - 20
    e = {"as_of": str(_dates()[k - 1]), "scores": {r["sym"]: r["score"] for r in nx.analyze(_cut(w, k))["rows"]}}
    base = nx.score_entry(e, w)
    assert base["scored_on"] == str(_dates()[k])
    later = {s: (d, np.r_[c[:k + 1], c[k + 1:] * 3.0]) for s, (d, c) in w.items()}          # wreck everything after the next close
    assert nx.score_entry(e, later) == base
    assert nx.score_entry(e, _cut(w, k)) is None                                               # next close not there yet: not matured
    assert nx.score_entry(e, _cut(w, k + 1)) == base


def test_reversal_world_gives_positive_ic_random_world_does_not():
    ics = {}
    for name, rev in (("rev", 0.8), ("rand", 0.0)):
        w = _world(ns=100, seed=9, revert=rev)
        days = []
        for k in range(T - 40, T - 1):
            e = {"as_of": str(_dates()[k - 1]), "scores": {r["sym"]: r["score"] for r in nx.analyze(_cut(w, k))["rows"]}}
            days.append(nx.score_entry(e, w))
        ics[name] = nx.cumulative(days)
    assert ics["rev"]["mean_ic"] > 0.15 and ics["rev"]["ic_t"] > 4
    assert abs(ics["rand"]["mean_ic"]) < 0.06


def test_cumulative_fields():
    c = nx.cumulative([{"ic": 0.1, "top_n": 14, "top_beat_median": 10}, {"ic": -0.1, "top_n": 14, "top_beat_median": 4},
                       {"ic": 0.05, "top_n": 14, "top_beat_median": 7}])
    assert c["n_days"] == 3 and c["hit_n"] == 42 and c["hit_rate"] == pytest.approx(21 / 42) and c["days_to_60"] == 57
    assert c["mean_ic"] == pytest.approx(0.05 / 3) and c["verdict"] == "UNPROVEN forward until 60 scored days"
    assert nx.cumulative([])["hit_rate"] is None


def test_ledger_idempotent_and_in_data_dir(tmp_path):
    o = nx.analyze(_world())
    e1, n1 = nx.log_entry(o)
    e2, n2 = nx.log_entry(o)
    assert (n1, n2) == (True, False) and len(nx.read_ledger()) == 1
    assert nx.ledger_path() == paths.data_dir() / "next_ledger.jsonl" and str(nx.ledger_path()).startswith(str(tmp_path / "data"))
    assert nx.read_ledger()[0]["scores"].keys() == {r["sym"] for r in o["rows"]}
    nx.log_entry({**o, "asof": "2099-01-01"})
    assert len(nx.read_ledger()) == 2


def _run_cli(monkeypatch, w, *argv):
    monkeypatch.setattr(nx, "load_closes", lambda s: w[s])
    monkeypatch.setattr(nx, "resolve_universe", lambda k, s: ("all", list(w)))
    a = argparse.Namespace(json="--json" in argv, universe="all", symbols=None, action=next((x for x in argv if x in ("log", "score", "status")), None))
    nx.cmd_next(a)


def test_cli_text_json_log_score_status(monkeypatch, capsys):
    w = _world(revert=0.5)
    k = T - 3
    _run_cli(monkeypatch, _cut(w, k))
    out = capsys.readouterr().out
    assert "UNPROVEN forward until 60 scored days" in out and "no skill (base rate)" in out and "NOT tradeable" in out
    _run_cli(monkeypatch, _cut(w, k), "--json")
    j = json.loads(capsys.readouterr().out)
    assert j["asof"] == str(_dates()[k - 1]) and len(j["rows"]) == NS and j["tradeable"] is False
    _run_cli(monkeypatch, _cut(w, k), "log", "--json")
    j = json.loads(capsys.readouterr().out)
    assert j["ledger"]["logged"] is True
    _run_cli(monkeypatch, _cut(w, k), "log", "--json")
    assert json.loads(capsys.readouterr().out)["ledger"]["logged"] is False
    with pytest.raises(MTError):                                       # nothing matured yet is pending, not an error
        nx.score_all(entries=[])
    _run_cli(monkeypatch, _cut(w, k), "score", "--json")
    j = json.loads(capsys.readouterr().out)
    assert j["n_matured"] == 0 and j["n_pending"] == 1
    _run_cli(monkeypatch, _cut(w, k + 2), "log", "--json")
    capsys.readouterr()
    _run_cli(monkeypatch, w, "score", "--json")                        # full history now: 2 days matured
    j = json.loads(capsys.readouterr().out)
    assert j["n_matured"] == 2 and j["n_pending"] == 0 and j["cumulative"]["n_days"] == 2
    _run_cli(monkeypatch, w, "status", "--json")
    s = json.loads(capsys.readouterr().out)
    assert s["n_logged"] == 2 and s["n_scored_days"] == 2 and s["cumulative"]["days_to_60"] == 58 and s["evidence"].startswith("UNPROVEN")
    assert len(s["days"]) == 2 and s["market_direction"] == "no skill (base rate)"
    _run_cli(monkeypatch, w, "status")
    assert "2 scored days of 60" in capsys.readouterr().out


def test_status_with_nothing_logged():
    s = nx.status()
    assert s["n_logged"] == 0 and s["n_scored_days"] == 0 and s["warnings"]


def test_never_writes_inside_repo(monkeypatch):
    nx.log_entry(nx.analyze(_world()))
    assert "mosaic-terminal/mt" not in str(nx.ledger_path())


def test_mcp_tool_registered(monkeypatch):
    from mt.app import mcp
    assert any(t[0] == "mosaic_next" for t in mcp.TOOLS)
    w = _world()
    monkeypatch.setattr(nx, "load_closes", lambda s: w[s])
    monkeypatch.setattr(nx, "resolve_universe", lambda k, s: ("all", list(w)))
    r = mcp.run_tool("mosaic_next", {})
    d = json.loads(r["content"][0]["text"])
    assert not r["isError"] and d["evidence"].startswith("UNPROVEN") and d["market_direction"] == "no skill (base rate)"
    assert len(d["rows"]) == 30 and not any("omitted" in str(x) for x in d["rows"])
    r = mcp.run_tool("mosaic_next", {"track": True})
    assert json.loads(r["content"][0]["text"])["n_logged"] == 0
