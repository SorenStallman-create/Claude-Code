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
