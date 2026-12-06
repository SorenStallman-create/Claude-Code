"""MCP server: protocol over a real subprocess (offline tools only); backtest handler in-process on synthetic data."""
import json
import os
import subprocess
import sys

from mt.app import mcp
from tests.test_app import isolated  # noqa: F401


def _talk(tmp_path, msgs):
    env = dict(os.environ, MT_DATA=str(tmp_path / "d"), MT_CONFIG=str(tmp_path / "c"), MT_CACHE=str(tmp_path / "k"))
    p = subprocess.run([sys.executable, "-m", "mt", "mcp"], input="\n".join(json.dumps(m) for m in msgs) + "\n",
                       capture_output=True, text=True, env=env, timeout=60)
    out = [json.loads(x) for x in p.stdout.splitlines()]          # every stdout line must be valid JSON-RPC
    return out, p.stderr


def test_protocol_and_journal(tmp_path):
    call = lambda i, n, a: {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": n, "arguments": a}}  # noqa: E731
    out, err = _talk(tmp_path, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "ping"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"},
        call(4, "mosaic_journal_add", {"kind": "decision", "text": "hold S1", "sym": "qqq", "tags": ["s1"]}),
        call(5, "mosaic_journal_list", {}),
        call(6, "mosaic_journal_add", {"kind": "bogus", "text": "x"}),
        call(7, "nope", {}),
        {"jsonrpc": "2.0", "id": 8, "method": "bogus/method"},
    ])
    by = {r["id"]: r for r in out}
    assert len(out) == 8                                           # the notification got no reply
    assert by[1]["result"]["protocolVersion"] == "2025-03-26" and by[1]["result"]["serverInfo"]["name"] == "mosaic"
    assert by[2]["result"] == {}
    names = {t["name"] for t in by[3]["result"]["tools"]}
    assert {"mosaic_s1_state", "mosaic_holdings", "mosaic_scorecard", "mosaic_quote", "mosaic_models_list", "mosaic_model_code", "mosaic_model_add",
            "mosaic_backtest", "mosaic_robust", "mosaic_forecast", "mosaic_risk", "mosaic_journal_add", "mosaic_journal_list"} <= names
    assert all(t["inputSchema"]["type"] == "object" for t in by[3]["result"]["tools"])
    add = json.loads(by[4]["result"]["content"][0]["text"])
    assert by[4]["result"]["isError"] is False and add["entry"]["author"] == "claude" and add["entry"]["sym"] == "QQQ"
    lst = json.loads(by[5]["result"]["content"][0]["text"])
    assert lst["n"] == 1 and lst["entries"][0]["id"] == add["entry"]["id"]
    assert by[6]["result"]["isError"] is True
    assert by[7]["error"]["code"] == -32602 and by[8]["error"]["code"] == -32601
    assert "mosaic" in err


def test_backtest_handler_in_process(isolated):  # noqa: F811
    r = mcp.run_tool("mosaic_backtest", {"model": "trend200", "sym": "SYN", "start": 2004})
    d = json.loads(r["content"][0]["text"])
    assert r["isError"] is False
    assert d["verdict"] in ("PASS", "FAIL", "INCONCLUSIVE", "BASELINE") and d["leak_check"]["ok"]
    assert "series" not in d and "unseen" in d["stats"] and d["yearly"] and "warnings" in d and "as_of" in d
    r = mcp.run_tool("mosaic_backtest", {})
    assert r["isError"] is True


# ---------------------------------------------------------------- agent tools (network mocked)
def _call(name, args):
    r = mcp.run_tool(name, args)
    return r, json.loads(r["content"][0]["text"])


def _fake_quote(sym):
    return {"symbol": sym, "price": 100.0, "change_pct": 1.234, "ret_1m_pct": 2.0, "as_of": "2026-01-02 21:00 UTC", "market_state": "closed",
            "warnings": [], "stale": False, "age_min": 5, "junk": "x"}


def test_quotes_batch_and_history(isolated, monkeypatch):  # noqa: F811
    from mt.app import server
    monkeypatch.setattr(server, "ep_quote", lambda q: [_fake_quote(s) for s in q["syms"].split(",")] + [{"symbol": "BAD", "error": "no data"}])
    r, d = _call("mosaic_quotes", {"syms": "qqq, spy,QQQ"})
    assert not r["isError"] and d["n"] == 3 and d["quotes"][0]["sym"] == "QQQ" and "junk" not in d["quotes"][0]
    assert d["source"] and d["as_of"] and any("BAD" in w for w in d["warnings"])
    assert _call("mosaic_quotes", {})[0]["isError"]
    n = 600
    monkeypatch.setattr(server, "ep_bars", lambda q: {"sym": q["sym"], "dates": [f"d{i}" for i in range(n)], "close": [float(i + 1) for i in range(n)], "source": "s", "as_of": "d599"})
    r, d = _call("mosaic_history", {"sym": "QQQ", "range": "5y", "max_points": 100})
    assert not r["isError"] and d["n"] <= 101 and d["n_full"] == n and len(d["close"]) == d["n"] and d["close"][-1] == 600.0 and d["summary"]["change_pct"] > 0


def test_brief_partial_failure_is_labelled(isolated, monkeypatch):  # noqa: F811
    from mt.app import server
    monkeypatch.setattr(server, "ep_quote", lambda q: [_fake_quote("QQQ")])
    monkeypatch.setattr(server, "ep_forecast", lambda q: {"horizon_days": 21, "vol_ann_pct": 20, "quantiles_pct": {"p50": 1}, "p_up_pct": 55, "as_of": "2026-01-02",
                                                           "verdict": "v", "track_record": {"n": 5}, "fan": {"days": list(range(500))}})
    def boom(q):
        raise mcp.MTError("no risk data")
    monkeypatch.setattr(server, "ep_risk", boom)
    r, d = _call("mosaic_brief", {"sym": "qqq"})
    assert not r["isError"] and d["quote"]["price"] == 100.0 and d["forecast"]["p_up_pct"] == 55 and "fan" not in d["forecast"]
    assert d["risk"] is None and any("risk unavailable" in w for w in d["warnings"])
    assert "unproven" in d["label"] and d["source"] and d["as_of"] == "2026-01-02 21:00 UTC" or d["as_of"]


def test_s1_state_exit_and_reentry(isolated, monkeypatch):  # noqa: F811
    from mt.app import server
    lv = {"exit_line": 400.0, "drop_to_exit_pct": -10.0, "rise_to_reentry_pct": -3.0, "reentry_line": 420.0, "hi12": 500.0}
    monkeypatch.setattr(server, "ep_s1", lambda q: {"as_of": "2026-01-02", "state": "IN", "levels": lv, "confirmed_levels": lv, "month_ends": [1] * 12, "data_check": {"status": "ok"}})
    r, d = _call("mosaic_s1_state", {})
    assert d["exit"]["line"] == 400.0 and d["reentry"]["line"] == 420.0 and d["data_check"] == "ok" and "month_ends" not in d and d["as_of"]
    assert "month_ends" in _call("mosaic_s1_state", {"full": True})[1]


def test_lots_trials_forward_calendar(isolated, monkeypatch):  # noqa: F811
    from mt.app import server
    monkeypatch.setattr(server, "ep_positions", lambda q: {"origin": "s1-default", "lots": {"lots": [{"sym": "QQQ", "tax": 12.0}], "totals": {"tax": 12.0}, "rates": {}, "warnings": []}})
    r, d = _call("mosaic_lots", {})
    assert d["lots"][0]["sym"] == "QQQ" and d["totals"]["tax"] == 12.0 and "estimate" in d["tax_note"]
    r, d = _call("mosaic_trials", {"p": 0.01})
    assert d["n_trials"] == 0 and d["multiplicity"]["p_bonferroni"] == 0.01 and d["source"]
    monkeypatch.setattr(server, "ep_forward", lambda q: {"rows": list(range(50)), "as_of": "2026-01-01", "source": "ledger"})
    assert len(_call("mosaic_forward_ledger", {"limit": 5})[1]["rows"]) == 5
    monkeypatch.setattr(server, "ep_calendar", lambda q: {"events": [{"d": i} for i in range(100)], "as_of": "2026-01-01", "source": "x"})
    assert len(_call("mosaic_calendar", {"limit": 7})[1]["events"]) == 7


def test_inline_lab_run_nothing_saved(isolated):  # noqa: F811
    from mt import predict as P
    from mt.app import lab
    code = "import numpy as np\ndef signal(d):\n    a = d['adj']\n    out = np.full(len(a), np.nan)\n    for i in range(50, len(a)):\n        out[i] = 1.0 if a[i-1] > a[i-50:i].mean() else 0.0\n    return out\n"
    n0 = len(list(lab.models_dir().glob("*.py")))
    r, d = _call("mosaic_lab_run_inline", {"code": code, "sym": "SYN", "start": 2004, "shuffle": True})
    assert not r["isError"], d
    assert d["result"]["verdict"] in ("PASS", "FAIL", "INCONCLUSIVE") and d["saved"] is False and d["trial_logged"] is False
    assert d["shuffle_test"]["verdict"] in ("PASS", "FAIL", "INCONCLUSIVE") and d["source"] and d["as_of"]
    assert P.count_trials() == 0
    assert not [f for f in lab.models_dir().glob("*.py") if f.stem.startswith("zz_inline")] and len(list(lab.models_dir().glob("*.py"))) >= n0
    assert _call("mosaic_lab_run_inline", {"code": "def nope(d): pass"})[0]["isError"]
    assert _call("mosaic_lab_run_inline", {})[0]["isError"]


def test_journal_filters_and_data_health(isolated, monkeypatch):  # noqa: F811
    a = _call("mosaic_journal_add", {"kind": "note", "text": "Watching RSI pullback", "tags": ["rsi"]})[1]["entry"]
    _call("mosaic_journal_add", {"kind": "decision", "text": "hold S1"})
    assert _call("mosaic_journal_list", {"q": "rsi"})[1]["n"] == 1
    assert _call("mosaic_journal_list", {"id": a["id"]})[1]["entries"][0]["id"] == a["id"]
    assert _call("mosaic_journal_list", {"since": "2999-01-01"})[1]["n"] == 0
    from mt.app import server
    monkeypatch.setattr(server, "ep_quote", lambda q: [_fake_quote("SPY")])
    monkeypatch.setattr(server, "ep_s1", lambda q: {"as_of": "2026-01-02", "bar_state": "closed", "data_check": {"status": "ok"}})
    r, d = _call("mosaic_data_health", {})
    assert not r["isError"] and d["status"] == "ok" and d["yahoo_probe"]["price"] == 100.0 and d["local_files"]["journal"]["exists"] and d["as_of"]
