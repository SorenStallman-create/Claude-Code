"""Mosaic as an MCP server (stdio, JSON-RPC 2.0, newline-delimited, no third-party deps). `mt mcp`.
stdout carries protocol messages only; all logging goes to stderr. Tools call the same functions the app's JSON API uses."""
import json
import sys

from mt import __version__
from mt.core import MTError

PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
LATEST = PROTOCOLS[0]
MAX_LIST = 80          # lists longer than this are summarised (no long series in tool results)

HONESTY = ("Honesty rules: Mosaic has found no proven direction edge. Only a backtest verdict of PASS supports calling a model predictive; "
           "INCONCLUSIVE means too few trades to judge and FAIL means no edge. Report the verdict, the unseen-period stats and the warnings "
           "as returned. This server never places orders and has no brokerage access.")


def log(*a):
    print("[mosaic-mcp]", *a, file=sys.stderr, flush=True)


def _slim(x):
    if isinstance(x, dict):
        return {k: _slim(v) for k, v in x.items()}
    if isinstance(x, list):
        if len(x) > MAX_LIST and not any(isinstance(i, (dict, list)) for i in x[:3]):
            return {"omitted_series": len(x)}
        return [_slim(i) for i in x[:MAX_LIST]] + ([{"omitted_items": len(x) - MAX_LIST}] if len(x) > MAX_LIST else [])
    return x


def _server():
    from . import server
    return server


# ---------------------------------------------------------------- tool handlers (args dict -> data)
def t_s1_state(a):
    return _server().ep_s1({})


def t_holdings(a):
    d = _server().ep_positions({})
    return d


def t_scorecard(a):
    return _server().ep_scorecard({})


def t_quote(a):
    syms = a.get("syms")
    if isinstance(syms, list):
        syms = ",".join(str(s) for s in syms)
    if not syms:
        raise MTError("syms required")
    q = _server().ep_quote({"syms": str(syms)})
    return {"quotes": q, "source": "Yahoo Finance (unofficial; can be delayed ~15 min)", "as_of": None}


def t_models_list(a):
    return {"models": _server().ep_models({}), "source": "model lab (local plugin folder)", "as_of": None}


def t_model_code(a):
    from . import lab
    if not a.get("id"):
        raise MTError("id required")
    return {"id": a["id"], "code": lab.model_code(a["id"]), "source": "model lab (local plugin folder)", "as_of": None}


def t_model_add(a):
    from . import lab
    name, code = str(a.get("name", "")).strip(), a.get("code")
    if not name or not isinstance(code, str) or not code.strip():
        raise MTError("name and code required")
    row = lab.add_plugin_code(name, code)
    return {"added": row, "next": "run mosaic_backtest on it; adding a model is not evidence of anything", "source": "model lab (local plugin folder)", "as_of": None}


def _q(a, *keys):
    return {k: str(a[k]) for k in keys if a.get(k) is not None}


def t_backtest(a):
    d = _server().ep_backtest(_q(a, "model", "sym", "start", "cost_bps", "cash"))
    d = dict(d)
    d.pop("series", None)
    d.pop("monthly", None)
    return d


def t_robust(a):
    return _server().ep_robust(_q(a, "model", "sym", "paths", "start", "cash"))


def t_forecast(a):
    return _server().ep_forecast(_q(a, "sym", "h"))


def t_risk(a):
    return _server().ep_risk(_q(a, "sym"))


def t_journal_add(a):
    from . import journal
    tags = a.get("tags")
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    e = journal.add(a.get("kind", "note"), a.get("text"), sym=a.get("sym"), model=a.get("model"), tags=tags, link=a.get("link"), author="claude")
    return {"entry": e, "source": "decision journal (local file)", "as_of": None}


def t_journal_list(a):
    from . import journal
    rows = journal.list(limit=max(1, min(int(a.get("limit", 20)), 200)), kind=a.get("kind") or None, sym=a.get("sym") or None)
    return {"entries": rows, "n": len(rows), "source": "decision journal (local file)", "as_of": None}


def _s(props, req=()):
    return {"type": "object", "properties": props, "required": list(req)}


STR, INT, NUM = {"type": "string"}, {"type": "integer"}, {"type": "number"}
KIND = {"type": "string", "enum": ["note", "decision", "trade", "review"]}
SYM = {"type": "string", "description": "ticker, e.g. QQQ"}

TOOLS = [
    ("mosaic_s1_state", "Current state of the S1 rule (month-end QQQ close: OUT to T-bills when <= 0.80 x the 12-month-end high, back IN above the 10-month-end average; IN = 80% QQQ + 20% QLD; exit/re-entry lines and distance, next check). Describes a rule, not a forecast. " + HONESTY, _s({}), t_s1_state),
    ("mosaic_holdings", "The user's positions and tax lots (value, unrealized P&L, days held, short/long term, tax if sold today). Read-only. " + HONESTY, _s({}), t_holdings),
    ("mosaic_scorecard", "Live month-by-month record since entry: position vs SPY and QQQ. A short record is context, not evidence. " + HONESTY, _s({}), t_scorecard),
    ("mosaic_quote", "Latest quotes for symbols (may be delayed ~15 min).", _s({"syms": {"description": "comma-separated string or list of tickers", "type": ["string", "array"]}}, ["syms"]), t_quote),
    ("mosaic_models_list", "List trading models in the lab (id, kind, default symbol, description).", _s({}), t_models_list),
    ("mosaic_model_code", "Source code of a lab model.", _s({"id": STR}, ["id"]), t_model_code),
    ("mosaic_model_add", "Add a model plugin (Python source, see docs/APP_CONTRACT.md plugin API) to the lab. Each backtest run counts as a trial in the multiple-testing ledger. " + HONESTY,
     _s({"name": STR, "code": STR}, ["name", "code"]), t_model_add),
    ("mosaic_backtest", "Walk-forward backtest with fixed 60/40 develop/unseen split, 1-bar lag, costs, leak check and after-tax figures. Returns verdict (PASS / FAIL / INCONCLUSIVE / BASELINE) with power, unseen and full stats, yearly table, warnings; long series omitted. "
     "Every run is logged as a trial. " + HONESTY,
     _s({"model": STR, "sym": {"type": "string", "description": "default QQQ or the model's own"}, "start": {"type": "integer", "description": "first year, default 2000"},
         "cost_bps": NUM, "cash": {"type": "string", "enum": ["tbill", "zero"]}}, ["model"]), t_backtest),
    ("mosaic_robust", "Robustness check: block-bootstrap synthetic paths vs the real path (beat rate, drawdown tail). " + HONESTY,
     _s({"model": STR, "sym": STR, "paths": {"type": "integer", "description": "default 500, cap 2000"}}, ["model"]), t_robust),
    ("mosaic_forecast", "Calibrated return-distribution forecast for a symbol and horizon (trading days) with its tested track record and the forward-ledger record. Distribution, not a direction call. " + HONESTY,
     _s({"sym": SYM, "h": {"type": "integer", "description": "horizon in trading days, 1..252, default 21"}}, ["sym"]), t_forecast),
    ("mosaic_risk", "Risk report for a symbol: drawdown odds, volatility regime, sizing hint. No direction. " + HONESTY, _s({"sym": SYM}, ["sym"]), t_risk),
    ("mosaic_journal_add", "Append an entry to the decision journal (author is recorded as claude). Append-only: to correct an entry add a new one with link = the old id. This only records; it never trades.",
     _s({"kind": KIND, "text": STR, "sym": SYM, "model": STR, "tags": {"type": ["array", "string"], "items": STR}, "link": {"type": "string", "description": "id of an earlier entry, or a URL"}}, ["kind", "text"]), t_journal_add),
    ("mosaic_journal_list", "List decision journal entries, newest first.", _s({"limit": INT, "kind": KIND, "sym": SYM}), t_journal_list),
]
HANDLERS = {n: h for n, _, _, h in TOOLS}


def tool_defs():
    return [{"name": n, "description": d, "inputSchema": s, "annotations": {"readOnlyHint": n not in ("mosaic_model_add", "mosaic_journal_add")}} for n, d, s, _ in TOOLS]


def run_tool(name, args):
    """-> MCP tool result dict. Tool failures are results with isError, not protocol errors."""
    try:
        from mt import predict as P
        data = HANDLERS[name](args or {})
        data = _slim(P._py(data))
        if isinstance(data, dict):
            data.setdefault("source", None)
            data.setdefault("as_of", None)
            data.setdefault("warnings", [])
        text = json.dumps(data, separators=(",", ":"), default=str, allow_nan=False)
        return {"content": [{"type": "text", "text": text}], "isError": False}
    except MTError as e:
        return {"content": [{"type": "text", "text": json.dumps({"error": str(e)})}], "isError": True}
    except Exception as e:  # noqa: BLE001
        log("tool", name, "failed:", repr(e))
        return {"content": [{"type": "text", "text": json.dumps({"error": f"{type(e).__name__}: {e}"})}], "isError": True}


def handle(msg):
    """One decoded JSON-RPC message -> response dict, or None for notifications."""
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        if isinstance(msg, dict) and "id" in msg and "method" not in msg:
            return None                    # a response from the client: nothing to do
        return {"jsonrpc": "2.0", "id": msg.get("id") if isinstance(msg, dict) else None, "error": {"code": -32600, "message": "Invalid Request"}}
    method, mid, p = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg:
        return None                        # notifications (notifications/initialized, cancelled, ...)

    def ok(r):
        return {"jsonrpc": "2.0", "id": mid, "result": r}

    def err(c, m):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": c, "message": m}}
    if method == "initialize":
        want = p.get("protocolVersion")
        return ok({"protocolVersion": want if want in PROTOCOLS else LATEST,
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": {"name": "mosaic", "title": "Mosaic Terminal", "version": __version__},
                   "instructions": "Mosaic: market data, the S1 rule, a model lab with walk-forward tests, and a decision journal. " + HONESTY})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": tool_defs()})
    if method == "tools/call":
        name = p.get("name")
        if name not in HANDLERS:
            return err(-32602, f"Unknown tool: {name}")
        args = p.get("arguments") or {}
        if not isinstance(args, dict):
            return err(-32602, "arguments must be an object")
        return ok(run_tool(name, args))
    return err(-32601, f"Method not found: {method}")


def serve(stdin=None, stdout=None):
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    log(f"mosaic {__version__} MCP server on stdio")
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        else:
            if isinstance(msg, list):      # batching was removed in 2025-06-18; answer each anyway
                resp = [r for r in (handle(m) for m in msg) if r] or None
            else:
                resp = handle(msg)
        if resp is not None:
            stdout.write(json.dumps(resp, separators=(",", ":"), default=str) + "\n")
            stdout.flush()


def main():
    try:
        serve()
    except KeyboardInterrupt:
        pass
    return 0
