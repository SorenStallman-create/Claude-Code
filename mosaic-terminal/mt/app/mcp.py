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
S1_KEEP = ("as_of", "retrieved_utc", "state", "state_date", "state_changed_at_last_month_end", "state_asif", "provisional", "provisional_month",
           "asif_differs", "qqq_last_close", "qqq_live", "bar_state", "levels", "confirmed_levels", "next_check", "target_weights", "warnings")


def t_s1_state(a):
    d = _server().ep_s1({})
    out = {k: d[k] for k in S1_KEEP if k in d}
    lv, cl = d.get("levels") or {}, d.get("confirmed_levels") or {}
    out["exit"] = {"line": lv.get("exit_line"), "distance_pct": lv.get("drop_to_exit_pct"), "hi12": lv.get("hi12"), "confirmed_line": cl.get("exit_line"),
                   "note": "QQQ month-end close at or below the line triggers OUT; distance = fall needed from the latest close"}
    out["reentry"] = {"line": lv.get("reentry_line"), "distance_pct": lv.get("rise_to_reentry_pct"), "confirmed_line": cl.get("reentry_line"),
                      "note": "OUT -> IN needs a month-end close above the 10-month-end average; distance = rise needed (negative = already above)"}
    out["data_check"] = (d.get("data_check") or {}).get("status")
    if a.get("full"):
        out["month_ends"] = d.get("month_ends")
        out["data_check_detail"] = d.get("data_check")
    out["source"] = "Yahoo Finance QQQ daily closes via mt.mosaic.compute_s1 (rule description, not a forecast)"
    return out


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
    return {"entry": e, "source": "decision journal (local file)", "as_of": e.get("ts_utc")}


def t_journal_list(a):
    from . import journal
    if a.get("id"):
        e = journal.get(str(a["id"]))
        return {"entries": [e], "n": 1, "source": "decision journal (local file)", "as_of": e.get("ts_utc")}
    lim = max(1, min(int(a.get("limit", 20)), 200))
    q, since = str(a.get("q") or "").lower(), str(a.get("since") or "")
    rows = journal.list(limit=100000, kind=a.get("kind") or None, sym=a.get("sym") or None)
    rows = [e for e in rows if (not q or q in (e.get("text", "") + " " + " ".join(e.get("tags") or [])).lower()) and (not since or e.get("ts_utc", "") >= since)][:lim]
    return {"entries": rows, "n": len(rows), "source": "decision journal (local file)", "as_of": None}


# ---------------------------------------------------------------- agent-oriented tools
Q_KEEP = ("price", "change_pct", "ret_1w_pct", "ret_1m_pct", "ret_3m_pct", "ret_ytd_pct", "pct_from_52w_high", "wk52_low", "wk52_high",
          "market_state", "age_min", "stale", "currency", "as_of")
RANGES = ("1mo", "3mo", "6mo", "1y", "5y", "max")


def _r2(v, k=2):
    return round(v, k) if isinstance(v, (int, float)) else v


def _compact_quote(q):
    if q.get("error"):
        return {"sym": q.get("symbol"), "error": q["error"]}
    out = {"sym": q.get("symbol"), **{k: _r2(q.get(k), 4 if k == "price" else 2) if not isinstance(q.get(k), (str, bool)) else q.get(k) for k in Q_KEEP}}
    if q.get("warnings"):
        out["warnings"] = q["warnings"][:2]
    return out


def _syms(a):
    syms = a.get("syms") or a.get("sym")
    if isinstance(syms, str):
        syms = syms.split(",")
    syms = [str(s).strip().upper() for s in (syms or []) if str(s).strip()]
    if not syms:
        raise MTError("syms required")
    return list(dict.fromkeys(syms))[:40]


def t_quotes(a):
    rows = [_compact_quote(q) for q in _server().ep_quote({"syms": ",".join(_syms(a))})]
    asof = [r["as_of"] for r in rows if r.get("as_of")]
    return {"quotes": rows, "n": len(rows), "source": "Yahoo Finance (unofficial; can be delayed ~15 min)", "as_of": max(asof) if asof else None,
            "warnings": [f"{r['sym']}: {r['error']}" for r in rows if r.get("error")]}


def t_history(a):
    sym = _syms(a)[0]
    rng = str(a.get("range", "1y"))
    d = _server().ep_bars({"sym": sym, "range": rng})
    dates, close = d["dates"], d["close"]
    cap = max(10, min(int(a.get("max_points", 260)), 1000))
    if len(close) > cap:                    # even stride, always keep the last bar
        step = len(close) / cap
        ix = sorted({min(len(close) - 1, int(i * step)) for i in range(cap)} | {len(close) - 1})
        dates, close = [dates[i] for i in ix], [close[i] for i in ix]
    out = {"sym": sym, "range": rng, "n": len(close), "n_full": len(d["close"]), "dates": dates, "close": close, "source": d.get("source"), "as_of": d.get("as_of")}
    if close:
        out["summary"] = {"first": close[0], "last": close[-1], "change_pct": _r2((close[-1] / close[0] - 1) * 100), "high": max(close), "low": min(close)}
    return out


def _part(name, fn, warns):
    try:
        return fn()
    except MTError as e:
        warns.append(f"{name} unavailable: {e}")
    except Exception as e:  # noqa: BLE001
        warns.append(f"{name} unavailable: {type(e).__name__}: {e}")
    return None


def t_brief(a):
    sym, h = _syms(a)[0], int(a.get("h", 21))
    srv, warns = _server(), []
    q = _part("quote", lambda: _compact_quote(srv.ep_quote({"syms": sym})[0]), warns)
    f = _part("forecast", lambda: srv.ep_forecast({"sym": sym, "h": str(h)}), warns)
    r = _part("risk", lambda: srv.ep_risk({"sym": sym}), warns)
    fc = None
    if f:
        tr = f.get("track_record") or {}
        fc = {"horizon_days": f.get("horizon_days"), "vol_ann_pct": f.get("vol_ann_pct"), "quantiles_pct": f.get("quantiles_pct"), "p_up_pct": f.get("p_up_pct"),
              "p_drop10_pct": f.get("p_drop10_pct"), "p_drop20_pct": f.get("p_drop20_pct"), "verdict": f.get("verdict"), "useful": f.get("useful"),
              "track_record": {k: tr.get(k) for k in ("vol_skill", "direction_edge", "coverage_90_pct", "brier_skill_pct", "n", "last_origin")},
              "as_of": f.get("as_of")}
        warns += [w for w in (f.get("warnings") or []) if isinstance(w, str)][:3]
    rk = None
    if r:
        rk = {"vol_ann_pct": r.get("vol_ann_pct"), "regime": (r.get("regime") or {}).get("label"), "regime_percentile": (r.get("regime") or {}).get("percentile"),
              "cells": r.get("cells"), "sizing": (r.get("sizing") or {}).get("text"), "record": r.get("record"), "as_of": r.get("as_of")}
        warns += [w for w in (r.get("warnings") or []) if isinstance(w, str)][:3]
    asof = [x.get("as_of") for x in (q, fc, rk) if x and x.get("as_of")]
    return {"sym": sym, "quote": q, "forecast": fc, "risk": rk,
            "label": "Forecast is a calibrated return DISTRIBUTION; direction (p_up) is unproven unless useful.direction says otherwise. Risk is not direction. No orders are ever placed.",
            "source": "Yahoo Finance + mt.predict + mt.risk", "as_of": max(asof) if asof else None, "warnings": warns}


def t_lots(a):
    d = _server().ep_positions({})
    lots = d.get("lots") or {}
    return {"lots": lots.get("lots", []), "totals": lots.get("totals"), "rates": lots.get("rates"), "positions_origin": d.get("origin"), "tax_note": "Tax is an estimate if every lot were sold today (flat ST/LT rates in tracker.py), not tax advice. Read-only; no orders.",
            "source": d.get("source") or "holdings file/S1 default + Yahoo quotes", "as_of": d.get("as_of"), "warnings": (d.get("warnings") or []) + (lots.get("warnings") or [])}


def t_calendar(a):
    q = _q(a, "from", "to", "imp", "sym")
    d = _server().ep_calendar(q)
    return {**d, "events": d.get("events", [])[:int(a.get("limit", 60))]}


def t_trials(a):
    from mt import predict as P
    rows = P.read_trials()
    n = P.count_trials()
    lim = max(1, min(int(a.get("limit", 20)), 100))
    keys = ("timestamp", "signal", "symbol", "start", "cost_bps", "cash", "unseen_excess_vs_matched_pt", "unseen_sharpe", "p", "verdict")
    recent = [{k: r.get(k) for k in keys} for r in rows[::-1][:lim]]
    out = {"n_trials": n, "recent": recent,
           "note": "Every distinct test counts: with n trials, a p-value must be judged against the multiple-testing (Bonferroni) level, p*n.",
           "source": f"trials ledger {P.trials_path()}", "as_of": rows[-1].get("timestamp") if rows else None}
    if a.get("p") is not None:
        out["multiplicity"] = P._py(P.multiplicity(float(a["p"]), max(n, 1)))
    return out


def t_forward(a):
    d = _server().ep_forward({})
    lim = max(1, min(int(a.get("limit", 15)), 100))
    d = dict(d)
    for k, v in list(d.items()):
        if isinstance(v, list) and len(v) > lim:
            d[k] = v[-lim:]
    d["note"] = "Forward ledger: forecasts logged before the outcome, scored on settled closes. Small n is anecdote, not proof."
    return d


def t_drops(a):
    from mt import drops
    return drops.compute(top=int(a.get("top", drops.K)))


def t_next(a):
    from mt import next as nx
    if a.get("track"):
        return nx.status()
    d = nx.compute()
    rows = d["rows"]
    d["rows"] = rows[:15] + rows[-15:] if len(rows) > 30 else rows
    d["rows_note"] = f"top 15 and bottom 15 of {len(rows)} names (run `mt next --json` for all)"
    return d


def t_data_health(a):
    from mt import predict as P
    from . import journal
    srv, out, warns = _server(), {}, []
    out["app"] = _part("health", lambda: srv.ep_health({}), warns)
    def probe():
        q = srv.ep_quote({"syms": "SPY"})[0]
        return {"sym": "SPY", "price": q.get("price"), "as_of": q.get("as_of"), "market_state": q.get("market_state"), "age_min": q.get("age_min"),
                "stale": q.get("stale"), "error": q.get("error")}
    out["yahoo_probe"] = _part("yahoo probe", probe, warns)
    def s1():
        d = srv.ep_s1({})
        return {"as_of": d.get("as_of"), "bar_state": d.get("bar_state"), "provisional": d.get("provisional"), "data_check": (d.get("data_check") or {}).get("status")}
    out["s1"] = _part("s1", s1, warns)
    files = {}
    for name, p in (("journal", journal.path()), ("trials", P.trials_path()), ("forecast_ledger", P.ledger_path())):
        try:
            files[name] = {"exists": p.exists(), "modified_utc": __import__("datetime").datetime.fromtimestamp(p.stat().st_mtime, __import__("datetime").timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if p.exists() else None}
        except OSError as e:
            files[name] = {"error": str(e)}
    out["local_files"] = files
    ok = bool(out["yahoo_probe"] and out["yahoo_probe"].get("price") is not None)
    out["status"] = "ok" if ok and not warns else ("degraded" if ok else "down")
    out["source"] = "live probes of Yahoo and local data files"
    out["as_of"] = (out.get("yahoo_probe") or {}).get("as_of")
    out["warnings"] = warns
    return out


def _shuffled(d, seed):
    """Same dates and return distribution, serial order destroyed: a timing edge should vanish."""
    import numpy as np
    from mt import predict as P
    adj = np.asarray(d["adj"], float)
    r = adj[1:] / adj[:-1] - 1.0
    r = np.random.default_rng(seed).permutation(r)
    p = np.r_[adj[0], adj[0] * np.cumprod(1.0 + r)]
    return P.make_series(d["dates"], p, symbol=d.get("symbol", "SYN"))


def _short(r):
    st = r.get("stats") or {}
    return {"verdict": r["verdict"], "reason": r["verdict_reason"], "p_value": r.get("p_value"), "power": r.get("power"), "leak_check": r.get("leak_check"),
            "unseen": st.get("unseen"), "develop": st.get("develop"), "window": r.get("window"), "split_date": r.get("split_date"), "after_tax": r.get("after_tax")}


def t_lab_inline(a):
    """Run signal(d) from inline source: temp plugin file -> lab.run(record=False) -> delete. Nothing saved, no trial logged."""
    import time
    from . import lab
    code = a.get("code")
    if not isinstance(code, str) or not code.strip():
        raise MTError("code required (Python defining signal(d))")
    if len(code) > 20000:
        raise MTError("code too long (max 20000 chars)")
    sym = (a.get("sym") or "QQQ").upper()
    start, cost = int(a.get("start", 2000)), float(a.get("cost_bps", 5))
    cash = a.get("cash", "tbill")
    mid = f"zz_inline_{time.time_ns()}"
    f = lab.models_dir() / f"{mid}.py"
    try:
        f.write_text(code, encoding="utf-8")
        plug = lab.load_plugin(f)
        lab.validate_plugin(plug)
        real = lab.run(mid, sym, start, cost, cash, tax=False, record=False)
        out = {"model": "inline", "sym": sym, "result": _short(real), "saved": False, "trial_logged": False,
               "warnings": [w for w in real.get("warnings", []) if isinstance(w, str)][:6], "source": real.get("source"), "as_of": real.get("as_of")}
        if a.get("shuffle"):
            data = lab.load_data(sym, "tbill" if cash == "tbill" else "zero")
            sh = lab.run(mid, sym, start, cost, cash, tax=False, record=False, data=(_shuffled(data[0], 7), data[1]))
            out["shuffle_test"] = {**_short(sh), "how": "daily returns randomly permuted (serial structure destroyed), same dates and cash",
                                   "read": "A real timing edge should disappear here. If this verdict is PASS too, suspect luck or leakage, not skill."}
        out["note"] = ("Exploratory run, not logged in the trials ledger. Every exploratory variant you try still inflates the real multiple-testing burden; "
                       "save with mosaic_model_add and run mosaic_backtest to make it count.")
        return out
    finally:
        f.unlink(missing_ok=True)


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
    ("mosaic_journal_list", "List decision journal entries, newest first. Filter by kind, sym, text/tag substring q, ISO since, or fetch one by id.",
     _s({"limit": INT, "kind": KIND, "sym": SYM, "q": STR, "since": {"type": "string", "description": "ISO timestamp/date, e.g. 2026-01-01"}, "id": STR}), t_journal_list),
    ("mosaic_quotes", "Batch compact quotes for up to 40 symbols in ONE call (price, day/1w/1m/3m/YTD %, 52w range, market state, staleness). May be delayed ~15 min.",
     _s({"syms": {"description": "comma-separated string or list of tickers", "type": ["string", "array"]}}, ["syms"]), t_quotes),
    ("mosaic_history", "Price history as compact arrays {dates, close} plus summary (change, high, low). Adjusted-for-nothing Yahoo closes; downsampled to max_points.",
     _s({"sym": SYM, "range": {"type": "string", "enum": list(RANGES), "description": "default 1y"}, "max_points": {"type": "integer", "description": "default 260, cap 1000"}}, ["sym"]), t_history),
    ("mosaic_brief", "One-call per-symbol brief: quote + calibrated return distribution (horizon h) + risk report, trimmed. Direction is unproven; distribution and risk are the tested parts. " + HONESTY,
     _s({"sym": SYM, "h": {"type": "integer", "description": "horizon in trading days, default 21"}}, ["sym"]), t_brief),
    ("mosaic_lots", "Tax lots only: per lot value, unrealized P&L, short/long term, days to long-term, estimated tax if sold today, and totals. Read-only estimate, not tax advice.", _s({}), t_lots),
    ("mosaic_calendar", "Macro (BLS, Fed) and optional earnings (pass sym) calendar. Earnings dates for the future are inferred from filing cadence, not confirmed.",
     _s({"from": {"type": "string", "description": "YYYY-MM-DD, default today"}, "to": {"type": "string", "description": "default today+14d"}, "imp": {"type": "string", "enum": ["low", "medium", "high"]},
         "sym": SYM, "limit": INT}), t_calendar),
    ("mosaic_lab_run_inline", "Test a trading idea from INLINE Python (define signal(d) -> exposure array 0..1 per bar; d has dates, close, adj; use only past data). Runs the full walk-forward test (60/40 split, 1-bar lag, costs, leak check) and returns the verdict WITHOUT saving the model or logging a trial. "
     "shuffle=true also runs it on return-shuffled data as a sanity test. Code runs locally in-process. " + HONESTY,
     _s({"code": STR, "sym": SYM, "start": INT, "cost_bps": NUM, "cash": {"type": "string", "enum": ["tbill", "zero"]}, "shuffle": {"type": "boolean"}}, ["code"]), t_lab_inline),
    ("mosaic_trials", "Multiple-testing ledger: number of distinct tests ever run plus the most recent trials with verdicts. Pass p to get the multiplicity-adjusted value.",
     _s({"limit": INT, "p": NUM}), t_trials),
    ("mosaic_forward_ledger", "Forward forecast ledger: forecasts logged before outcomes and their scored record so far.", _s({"limit": INT}), t_forward),
    ("mosaic_data_health", "Data freshness check: live Yahoo probe (SPY price, as_of, market state), S1 data cross-check status, local ledger/journal file presence. Call first if numbers look odd.", _s({}), t_data_health),
    ("mosaic_drops", "Market-breadth panic state (share of the large-cap universe >10% under its 60d high: CALM <15%, STRESS 15-30%, PANIC >30%) plus ranked 1-day drops among names above their 200d average (tournament rule t04). Evidence is always UNPROVEN: no edge found. A sort order, never a recommendation. Read-only.",
     _s({"top": INT}), t_drops),
    ("mosaic_next", "Automated 1-day relative-move scores for the large-cap universe (tournament rule p11, peer-relative vol-normalised reversal): score, quintile and expected side of the universe median for the NEXT session. UNPROVEN forward until 60 scored days; weak (sealed-test rank IC 0.015), NOT tradeable after costs and tax; market direction: no skill (base rate). track=true returns the forward track record (rank IC, top-quintile beat-median rate, n days) instead. Read-only.",
     _s({"track": {"type": "boolean"}}), t_next),
]
RAW = {"mosaic_history"}                     # tools whose result is deliberately a long array
HANDLERS = {n: h for n, _, _, h in TOOLS}


def tool_defs():
    return [{"name": n, "description": d, "inputSchema": s, "annotations": {"readOnlyHint": n not in ("mosaic_model_add", "mosaic_journal_add")}} for n, d, s, _ in TOOLS]


def run_tool(name, args):
    """-> MCP tool result dict. Tool failures are results with isError, not protocol errors."""
    try:
        from mt import predict as P
        data = HANDLERS[name](args or {})
        data = P._py(data) if name in RAW else _slim(P._py(data))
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
