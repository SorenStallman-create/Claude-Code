"""mt next: offline, synthetic closes. Rule port, quintiles, ledger idempotence, scoring, leak checks, late entries, live ledger
prices, track-record guards, CLI, MCP, and the Calibration panel rendered by the real calibration.js under node."""
import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import pytest

from mt import drops
from mt import next as nx
from mt import paths
from mt.core import MTError

T = 200
NS = 70
NODE = shutil.which("node")
CALIBRATION_JS = Path(nx.__file__).resolve().parent / "app" / "static" / "calibration.js"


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


def _entry(as_of, scores, logged_utc=None):
    """A ledger entry as `mt next log` writes it: logged on the evening of its as_of session, before the next session opens."""
    return {"as_of": as_of, "scores": scores, "logged_utc": logged_utc or f"{as_of}T21:30:00Z"}


def _chart_payload(n=40):
    """A Yahoo chart payload with n consecutive sessions from 2026-01-05, noon UTC each day, closes 100, 101, ..."""
    days = np.busday_offset(np.datetime64("2026-01-05"), np.arange(n), roll="forward")
    ts = [int((d - np.datetime64("1970-01-01")) / np.timedelta64(1, "s")) + 12 * 3600 for d in days]
    return {"chart": {"result": [{"meta": {"symbol": "AAA", "gmtoffset": 0}, "timestamp": ts,
                                   "indicators": {"quote": [{"close": [100.0 + i for i in range(n)]}]}}]}}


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
    """Leak check 1: the scores at an as_of never see later bars. A name whose bars run past the as_of is stale against the modal
    last date, so it is dropped, and its future bars (whatever they are) change nothing."""
    w = _world()
    k = T - 5
    a = nx.analyze(_cut(w, k))
    assert a["asof"] != nx.analyze(w)["asof"]
    want = {r["sym"]: r["score"] for r in a["rows"]}
    for scale in (7.0, 0.01):
        ahead = {**_cut(w, k), "AHEAD": (w["S00"][0], np.r_[w["S00"][1][:k], w["S00"][1][k:] * scale])}
        b = nx.analyze(ahead)
        assert b["asof"] == a["asof"] and {r["sym"]: r["score"] for r in b["rows"]} == want
        assert any("stale" in x for x in b["warnings"])


def test_scoring_uses_only_the_next_close_and_stored_scores(tmp_path):
    """Leak check 2: a day's realised result depends only on as_of and the next close; later bars and today's data cannot change it,
    and the logged scores (not a recomputation from newer data) are what is scored."""
    w = _world(revert=0.5)
    k = T - 20
    e = _entry(str(_dates()[k - 1]), {r["sym"]: r["score"] for r in nx.analyze(_cut(w, k))["rows"]})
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
            e = _entry(str(_dates()[k - 1]), {r["sym"]: r["score"] for r in nx.analyze(_cut(w, k))["rows"]})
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


def _run_cli(monkeypatch, w, *argv, loader=None):
    """Run `mt next` on the synthetic world w. The logging clock is the evening of w's last bar, as the 16:40 job would be."""
    last = max(str(d[-1]) for d, _ in w.values())
    monkeypatch.setattr(nx, "_now", lambda: f"{last}T21:30:00Z")
    monkeypatch.setattr(nx, "load_closes", loader or (lambda s, ttl=None: w[s]))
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


def test_cumulative_tolerates_missing_ic():
    """A track record that went through JSON can hold ic null: it is skipped (never a crash), and n < 3 gives no t-stat."""
    c = nx.cumulative([{"ic": None, "top_n": 4, "top_beat_median": 2}, {"ic": 0.1, "top_n": 4, "top_beat_median": 3}])
    assert c["n_days"] == 2 and c["mean_ic"] == pytest.approx(0.1) and c["ic_t"] is None and c["hit_n"] == 8


def test_logged_before_means_before_the_target_session_opens():
    """A log stamp counts only when it is before 09:30 New York on the target session: 14:30 UTC in winter, 13:30 UTC in summer."""
    assert nx._logged_before("2026-01-05T14:29:59Z", "2026-01-05") and not nx._logged_before("2026-01-05T14:30:00Z", "2026-01-05")
    assert nx._logged_before("2026-07-01T13:29:59Z", "2026-07-01") and not nx._logged_before("2026-07-01T13:30:00Z", "2026-07-01")
    assert nx._logged_before("2026-01-04T21:30:00Z", "2026-01-05")          # the evening of as_of, as the 16:40 job logs
    assert not nx._logged_before(None, "2026-01-05") and not nx._logged_before("yesterday", "2026-01-05")


def test_late_entries_are_excluded_not_scored():
    """A prediction logged after its target session opened (a missed job run later on stale data, say) is not a forward test:
    it is listed as late, never counted in the record, and the status says so."""
    w = _world(revert=0.5)
    k = T - 20
    as_of, nd = str(_dates()[k - 1]), str(_dates()[k])
    sc = {r["sym"]: r["score"] for r in nx.analyze(_cut(w, k))["rows"]}
    late = _entry(as_of, sc, logged_utc=f"{nd}T15:00:00Z")                  # 11:00 New York on the target day
    assert nx.score_entry(late, w) == {"as_of": as_of, "scored_on": nd, "late": True}
    out = nx.score_all(entries=[late], loader=lambda s: w[s])
    assert out["n_matured"] == 0 and out["n_late"] == 1 and out["late"] == [as_of] and out["cumulative"]["n_days"] == 0
    mixed = nx.score_all(entries=[_entry(as_of, sc), late], loader=lambda s: w[s])
    assert mixed["n_matured"] == 1 and mixed["n_late"] == 1
    paths.atomic_write_text(nx.track_path(), json.dumps(mixed))
    st = nx.status()
    assert st["n_late"] == 1 and st["n_scored_days"] == 1 and any("excluded" in x for x in st["warnings"])


def test_ledger_prices_are_live_never_saved(monkeypatch):
    """The forward ledger never reads a saved copy: one can hold today's bar from before the close, or days-old data during an
    outage. ttl=0 means no cache read, no stale fallback and no cache write."""
    seen = []

    def fake_get_json(url, params=None, **kw):
        seen.append(kw.get("ttl"))
        return _chart_payload(40)
    monkeypatch.setattr(drops, "get_json", fake_get_json)
    dates, close = nx.load_closes_live("AAA")
    assert seen == [0] and len(dates) == 40 and close[-1] == pytest.approx(139.0)


def test_ledger_never_falls_back_to_a_saved_copy(monkeypatch):
    """Yahoo unreachable: the cached reader serves a saved copy of ANY age (stale_ok), which is how a prediction could be logged on
    stale prices after its target session. The ledger's live loader must refuse instead."""
    from mt import core
    p = core._cache_path(drops.YF.format("AAA"), {"range": "2y", "interval": "1d"})
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(_chart_payload(40)))
    old = time.time() - 3 * 86400
    os.utime(p, (old, old))

    def offline(*a, **k):
        raise MTError("connection refused")
    monkeypatch.setattr(core, "_fetch", offline)
    assert len(drops.load_closes("AAA")[0]) == 40          # the display path (1 h cache) happily shows the saved copy...
    with pytest.raises(MTError):                             # ...the forward ledger must not
        nx.load_closes_live("AAA")


def test_ledger_outage_logs_nothing(monkeypatch):
    """Yahoo unreachable on the daily job: `mt next log` writes no entry (its scores would rest on whatever prices it could get)."""
    w = _world()

    def down(url, params=None, **kw):
        raise MTError("connection refused")
    monkeypatch.setattr(drops, "get_json", down)
    monkeypatch.setattr(nx, "resolve_universe", lambda k, s: ("all", list(w)))
    from mt.launcher import is_network_error
    with pytest.raises(MTError) as exc:
        nx.cmd_next(argparse.Namespace(json=True, universe="all", symbols=None, action="log"))
    assert "connection refused" in str(exc.value) and is_network_error(str(exc.value))   # the daily job retries this kind
    assert nx.read_ledger() == []


def test_score_never_shrinks_or_blanks_the_record(monkeypatch):
    """A partial or total outage during `mt next score` keeps the last complete record instead of overwriting it with fewer days."""
    w = _world(revert=0.5)
    k = T - 3
    _run_cli(monkeypatch, _cut(w, k), "log", "--json")       # as_of dates[k-1]
    _run_cli(monkeypatch, _cut(w, k + 1), "log", "--json")   # as_of dates[k]
    _run_cli(monkeypatch, w, "score", "--json")              # both matured: the record now holds 2 days
    before = nx.track_path().read_bytes()
    assert json.loads(before)["cumulative"]["n_days"] == 2
    part = {s: w[s] for s in list(w)[:10]}                    # 10 of 70 names answer: too few per day, so nothing matures

    def partial(s, ttl=None):
        if s in part:
            return part[s]
        raise MTError("connection refused")

    def down(s, ttl=None):
        raise MTError("connection refused")
    with pytest.raises(MTError, match="kept the last record"):
        _run_cli(monkeypatch, w, "score", loader=partial)
    with pytest.raises(MTError, match="no prices could be loaded"):
        _run_cli(monkeypatch, w, "score", loader=down)
    assert nx.track_path().read_bytes() == before


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_calibration_panel_renders_escaped_and_never_colour_only():
    """The Forecast view's Calibration panel, rendered by the real calibration.js under node: the IC is real markup with its sign
    and a word (not shown as text), hostile strings from the server are escaped, and the tag says what the numbers are."""
    script = """
import { calibrationView } from '@URL@';
const base = { source: 'mt next ledger', as_of: '2026-12-09', target_days: 60 };
const cases = {
  normal: { ...base, data: { has_data: true, n_scored_days: 18, days_to_go: 42, hit_rate_pct: 52.8, hit_n: 171, mean_ic: 0.011, ic_t: 0.6, proven: false, verdict: null, warnings: ['mock data'] } },
  negative: { ...base, data: { has_data: true, n_scored_days: 18, days_to_go: 42, hit_rate_pct: 40, hit_n: 10, mean_ic: -0.01, ic_t: -0.4, proven: false } },
  hostile: { ...base, data: { has_data: true, n_scored_days: 60, days_to_go: 0, hit_rate_pct: 50, hit_n: 5, mean_ic: 0.02, ic_t: 2.5, proven: true, verdict: '<img src=x onerror=alert(1)>', warnings: ['<script>alert(2)</script>'] } },
  nodata: { ...base, data: { has_data: false, message: '<b>x</b>', warnings: [] } },
  empty: { ...base },
};
const out = {};
for (const [k, env] of Object.entries(cases)) out[k] = String(calibrationView(env).html);
console.log(JSON.stringify(out));
""".replace("@URL@", CALIBRATION_JS.as_uri())
    r = subprocess.run([NODE, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert '<span class="gain">+0.011</span> (positive)' in out["normal"] and "&lt;span" not in out["normal"]
    assert "UNPROVEN until 60 scored days" in out["normal"] and "18 of 60" in out["normal"]
    assert '<span class="loss">−0.010</span> (negative)' in out["negative"]
    assert "MEASURED" in out["hostile"] and "<img" not in out["hostile"] and "&lt;img src=x onerror=alert(1)&gt;" in out["hostile"]
    assert "<script" not in out["hostile"] and "&lt;script&gt;alert(2)&lt;/script&gt;" in out["hostile"]
    assert "No scored days yet" in out["nodata"] and "<b>x</b>" not in out["nodata"] and "&lt;b&gt;x&lt;/b&gt;" in out["nodata"]
    assert "No scored days yet" in out["empty"]
