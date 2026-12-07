"""Positions view: holdings P&L, S1 signal distance, drawdown and return vs QQQ / SPY. One screen, 80 columns.

  mt pos [--s1-default] [--fresh] [--json]

Holdings come from the user-local file (mosaic.HOLDINGS_FILE, format of mosaic.load_holdings):
  {"QQQ": 6, "QLD": 10, "cost": {"QQQ": 4171.92, "QLD": 837.0}, "cash": 0, "entry_date": "2026-11-02"}
cost = TOTAL USD basis per ticker; cash and entry_date are optional. Without a file the command prints the path and this
format; it never invents holdings. `--s1-default` uses the known S1 entry (6 QQQ + 10 QLD, Nov 2 2026 open) and says so.

Pure core: positions_view(holdings, quotes, bars_map, s1, now=None) -> dict (no network, no clock but `now`).
  holdings  raw holdings dict (above) or None; quotes {SYM: market.quote_one row} (a list of rows also works);
  bars_map  {SYM: market.bars()[1]} daily bars with adjusted close in "adj" (falls back to "c"); s1 mosaic.compute_s1() dict.
Drawdown math: drawdown(series) -> (current_dd_pct, max_dd_pct) over a list of values, peak-to-trough, in percent.

--json shape (every key always present; unknown values are null):
  source, as_of, retrieved_utc, warnings[]            provenance; warnings include STALE (quote > 20 min old in session)
  holdings   {origin: file path | "s1-default" | null, entry_date, message}   message set when there is no file
  positions  [{symbol, shares, cost, last, value, pnl, pnl_pct, day_chg, day_chg_pct, weight_pct, market_state, age_min}]
  totals     {value, cost, pnl, pnl_pct, day_chg, day_chg_pct, cash}
  s1         {state, state_as_of, provisional, qqq_last, exit_line, exit_dist_pct (live vs line, +above), exit_dist_usd
              (per QQQ share), exit_dist_pos_usd (estimated position $ change at the line; QQQ 1x, QLD 2x),
              reentry_line, reentry_dist_pct, next_check, next_check_weekday, fill_date,
              same (live == last close and the bar is final), bar_state, rule ("month-end close"),
              live, close}: each {price, as_of, above_pct (+ above the exit line), fall_pct (fall from that price that hits
              the line), usd_per_share}; both from mosaic.line_bases, so `mt s1`, `mt read` and this view cannot disagree.
              The exit_dist_* keys above are the LIVE basis (kept for compatibility). The S1 rule tests the month-end CLOSE.
  drawdown   {since_entry, trailing_1y}: each {start, pos, QQQ, SPY, gap_vs_qqq_pts, gap_vs_spy_pts}
              with pos/QQQ/SPY = {ret_pct, dd_pct (current, from peak), max_dd_pct} or null
              since_entry: return from entry-day open (position: from cost basis); trailing_1y: from first bar of the
              window, position = CURRENT shares replayed over the window (hypothetical, not a record); adjusted closes.
"""
import datetime as dt
import textwrap

from . import market, mosaic
from .core import DOWN, UP, MTError, color, emit, header

S1_DEFAULT = {"QQQ": 6, "QLD": 10, "cost": {"QQQ": round(6 * 695.32, 2), "QLD": round(10 * 83.70, 2)},
              "entry_date": "2026-11-02"}
DEFAULT_ENTRY = "2026-11-02"
STALE_MIN = 20
BETA = {"QQQ": 1.0, "QQQM": 1.0, "QLD": 2.0}   # exposure to a QQQ move, for the estimated position $ at the exit line
NO_FILE_FORMAT = ('{"QQQ": 6, "QLD": 10, "cost": {"QQQ": 4171.92, "QLD": 837.00}, "cash": 0, "entry_date": "2026-11-02"}'
                  "  (cost = total USD per ticker)")


# ---------------------------------------------------------------- pure math
def drawdown(series):
    """(current drawdown %, max drawdown %) of a value series, both <= 0. Peak includes the first point."""
    peak, worst = None, 0.0
    for v in series:
        peak = v if peak is None or v > peak else peak
        worst = min(worst, v / peak - 1.0)
    if not series:
        return None, None
    return round((series[-1] / peak - 1.0) * 100, 2), round(worst * 100, 2)


def _stats(series, start=None):
    """series: values in time order. start (optional) is prepended as the entry point. -> {ret_pct, dd_pct, max_dd_pct}."""
    s = ([start] if start else []) + list(series)
    if len(s) < 2 or not s[0]:
        return None
    dd, mdd = drawdown(s)
    return {"ret_pct": round((s[-1] / s[0] - 1) * 100, 2), "dd_pct": dd, "max_dd_pct": mdd}


def _px(b):
    return b["adj"] if b.get("adj") is not None else b["c"]


def _by_date(bars):
    return {b["t"].date(): b for b in bars}


def _entry_open(bars, entry):
    """Adjusted entry-day open (first bar on/after entry): o scaled by adj/c. -> (date, value) or (None, None)."""
    for b in sorted(bars, key=lambda x: x["t"]):
        if b["t"].date() >= entry:
            o = b.get("o") or b["c"]
            return b["t"].date(), o * (_px(b) / b["c"])
    return None, None


def _pos_series(shares, bars_map, start):
    """Daily value of the held shares on dates (>= start) where every held symbol has a bar. -> [(date, value)]."""
    maps = {s: _by_date(bars_map.get(s) or []) for s in shares}
    if not maps or any(not m for m in maps.values()):
        return []
    dates = sorted(set.intersection(*(set(m) for m in maps.values())))
    return [(d, sum(sh * _px(maps[s][d]) for s, sh in shares.items())) for d in dates if d >= start]


def _window(shares, bars_map, start, entry_mode, cost_total):
    """Stats for pos / QQQ / SPY from `start` on. entry_mode: first point is the entry open (and cost basis) instead of a close."""
    out, ret = {}, {}
    for key, bars in (("QQQ", bars_map.get("QQQ")), ("SPY", bars_map.get("SPY"))):
        if not bars:
            out[key] = None
            continue
        pts = [(d, _px(b)) for d, b in sorted(_by_date(bars).items()) if d >= start]
        if entry_mode:
            _, o = _entry_open(bars, start)
            out[key] = _stats([v for _, v in pts], start=o) if o else None
        else:
            out[key] = _stats([v for _, v in pts])
    pos = None
    if shares:
        ps = _pos_series(shares, bars_map, start)
        if entry_mode:
            if cost_total:
                pos = _stats([v for _, v in ps], start=cost_total)
            elif ps:
                opens = [_entry_open(bars_map[s], start)[1] for s in shares]
                pos = _stats([v for _, v in ps], start=sum(sh * o for sh, o in zip(shares.values(), opens))) \
                    if all(opens) else None
        else:
            pos = _stats([v for _, v in ps])
    out["pos"] = pos
    for k, name in (("QQQ", "gap_vs_qqq_pts"), ("SPY", "gap_vs_spy_pts")):
        out[name] = (round(pos["ret_pct"] - out[k]["ret_pct"], 2) if pos and out.get(k) else None)
    return out


# ---------------------------------------------------------------- view
def _parse(holdings):
    """raw holdings dict -> ({SYM: shares}, {SYM: total cost}, cash, entry_date str|None)."""
    shares, cost = {}, {}
    rc = holdings.get("cost") or {}
    for k, v in holdings.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or k in ("cost", "cash", "tbill", "note"):
            continue
        s = k.upper()
        shares[s] = shares.get(s, 0) + v
        c = rc.get(k, rc.get(s))
        if c:
            cost[s] = cost.get(s, 0.0) + float(c)
    cash = float(holdings.get("cash") or 0) + float(holdings.get("tbill") or 0)
    return shares, cost, cash, holdings.get("entry_date")


def _quote_map(quotes):
    if isinstance(quotes, dict):
        return {k.upper(): v for k, v in quotes.items()}
    return {str(q.get("symbol", "")).upper(): q for q in quotes or []}


def _r(x, d=2):
    return None if x is None else round(x, d)


def positions_view(holdings, quotes, bars_map, s1, now=None, origin=None):
    """Everything `mt pos` prints. Pure: all inputs injected. holdings None -> positions null plus a message."""
    now = now or dt.datetime.now(dt.timezone.utc)
    qm = _quote_map(quotes)
    warns = list(s1.get("warnings") or [])
    shares, cost, cash, entry_s = _parse(holdings) if holdings else ({}, {}, 0.0, None)
    entry_s = entry_s or DEFAULT_ENTRY
    if holdings and not holdings.get("entry_date") and origin != "s1-default":
        warns.append(f"entry_date not in holdings file: using {DEFAULT_ENTRY}")
    entry = dt.date.fromisoformat(entry_s)

    for sym, q in qm.items():
        if q.get("error"):
            warns.append(f"{sym}: quote failed ({q['error']})")
            continue
        age = q.get("age_min")
        if q.get("market_state") in ("open", "24h") and age is not None and age > STALE_MIN:
            warns.append(f"STALE: {sym} quote {age:.0f} min old while market is {q['market_state']}")
        warns += [f"{sym}: {w}" for w in q.get("warnings") or [] if not w.startswith("STALE")]

    # ---- positions table
    rows, total_val, total_day = [], 0.0, 0.0
    for sym, sh in shares.items():
        q = qm.get(sym) or {}
        last = q.get("price")
        if last is None:
            bs = bars_map.get(sym) or []
            last = bs[-1]["c"] if bs else None
            warns.append(f"{sym}: no live quote, using last bar close")
        val = sh * last if last is not None else None
        chg = q.get("change")
        day = sh * chg if chg is not None else None
        c = cost.get(sym)
        rows.append({"symbol": sym, "shares": sh, "cost": _r(c), "last": _r(last, 4), "value": _r(val),
                     "pnl": _r(val - c) if val is not None and c else None,
                     "pnl_pct": _r((val / c - 1) * 100) if val is not None and c else None,
                     "day_chg": _r(day), "day_chg_pct": _r(q.get("change_pct")),
                     "weight_pct": None, "market_state": q.get("market_state"), "age_min": q.get("age_min")})
        total_val += val or 0.0
        total_day += day or 0.0
    total = total_val + cash
    for r in rows:
        r["weight_pct"] = _r(r["value"] / total * 100) if r["value"] is not None and total else None
    costed = bool(rows) and all(r["cost"] for r in rows)
    tcost = sum(r["cost"] for r in rows) if costed else None
    prev = total_val - total_day
    totals = {"value": _r(total), "cost": _r(tcost), "cash": _r(cash),
              "pnl": _r(total_val - tcost) if costed else None,
              "pnl_pct": _r((total_val / tcost - 1) * 100) if costed else None,
              "day_chg": _r(total_day), "day_chg_pct": _r(total_day / prev * 100) if rows and prev else None}

    # ---- S1 (every distance comes from mosaic.line_bases: one code path for live and close, shared with `mt s1` / `mt read`)
    lv, nc = s1["levels"], s1["next_check"]
    qq = qm.get("QQQ") or {}
    bases = mosaic.line_bases(s1, "exit", qq.get("as_of"))
    live = bases["live"]["price"]
    exit_line = lv["exit_line"]
    drop = exit_line / live - 1
    pos_usd = sum(sh * (qm.get(s, {}).get("price") or 0) * BETA[s] * drop for s, sh in shares.items() if s in BETA)
    s1v = {"state": s1["state"], "state_as_of": s1.get("state_date"), "provisional": bool(s1.get("provisional")),
           "qqq_last": _r(live), "exit_line": exit_line, "exit_dist_pct": bases["live"]["above_pct"],
           "exit_dist_usd": bases["live"]["usd_per_share"],
           "exit_dist_pos_usd": _r(pos_usd) if any(s in BETA for s in shares) else None,
           "reentry_line": lv["reentry_line"], "reentry_dist_pct": _r((live / lv["reentry_line"] - 1) * 100),
           "next_check": nc["date"], "next_check_weekday": nc["weekday"], "fill_date": nc["fill_date"],
           "same": bases["same"], "bar_state": bases["bar_state"], "rule": "month-end close",
           "live": bases["live"], "close": bases["close"]}

    # ---- drawdown vs benchmarks
    ref = bars_map.get("QQQ") or next((b for b in bars_map.values() if b), [])
    last_d = max((b["t"].date() for b in ref), default=None)
    dd = {"since_entry": {"start": entry_s, **_window(shares, bars_map, entry, True, tcost)},
          "trailing_1y": {"start": None, "pos": None, "QQQ": None, "SPY": None,
                          "gap_vs_qqq_pts": None, "gap_vs_spy_pts": None}}
    if last_d is None:
        warns.append("no bars: drawdown not computed")
    else:
        y1 = last_d - dt.timedelta(days=365)
        dd["trailing_1y"] = {"start": y1.isoformat(), **_window(shares, bars_map, y1, False, None)}
        if dd["since_entry"]["QQQ"] is None:
            warns.append(f"no QQQ bars on/after {entry_s}")

    q_asof = (qm.get("QQQ") or {}).get("as_of") or (last_d.isoformat() if last_d else s1.get("as_of"))
    msg = None
    if holdings is None:
        msg = (f"no holdings file: {mosaic.HOLDINGS_FILE}\nformat: {NO_FILE_FORMAT}\n"
               "--s1-default uses the built-in S1 entry instead")
    elif origin == "s1-default":
        warns.append("holdings: built-in S1 default entry (6 QQQ + 10 QLD, 2026-11-02 open), not a file")
    return {"source": f"{market.SRC}; S1 via mt.mosaic (QQQ plain close); drawdown on adjusted daily closes",
            "as_of": q_asof, "retrieved_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "warnings": warns,
            "holdings": {"origin": origin, "entry_date": entry_s if holdings else None, "message": msg},
            "positions": rows if holdings else None, "totals": totals if holdings else None,
            "s1": s1v, "drawdown": dd}


# ---------------------------------------------------------------- render
def _n(x, d=2, sign=False):
    if x is None:
        return "-"
    return f"{x:+,.{d}f}" if sign else f"{x:,.{d}f}"


def _paint(text, v):
    return text if v is None or v == 0 else color(text, UP if v > 0 else DOWN)


def _grid(heads, rows, signed=(), sep=" "):
    """Right-aligned grid; first column left-aligned. rows: [(cells...)] of (text, raw) with raw used for color."""
    w = [max(len(h), *(len(r[i][0]) for r in rows)) for i, h in enumerate(heads)]
    out = [sep.join(h.ljust(w[i]) if i == 0 else h.rjust(w[i]) for i, h in enumerate(heads))]
    for r in rows:
        cells = []
        for i, (t, raw) in enumerate(r):
            pad = t.ljust(w[i]) if i == 0 else t.rjust(w[i])
            cells.append(_paint(pad, raw) if i in signed else pad)
        out.append(sep.join(cells))
    return out


def _wrap(text, width=80):
    return textwrap.fill(text, width, subsequent_indent="  ", break_long_words=True, break_on_hyphens=False)


def render_positions(d):
    h = d["holdings"]
    header(f"POS  {d['as_of']}" + (f"  entry {h['entry_date']}" if h["entry_date"] else ""))
    if d["positions"] is None:
        for ln in h["message"].splitlines():
            print(_wrap(ln))
    else:
        t = d["totals"]
        rows = [[(r["symbol"], 0), (_n(r["shares"], 0 if float(r["shares"]).is_integer() else 4), 0),
                 (_n(r["cost"]), 0), (_n(r["last"]), 0), (_n(r["value"]), 0),
                 (_n(r["pnl"], 2, True), r["pnl"]), (_n(r["pnl_pct"], 2, True), r["pnl_pct"]),
                 (_n(r["day_chg"], 2, True), r["day_chg"]), (_n(r["day_chg_pct"], 2, True), r["day_chg_pct"]),
                 (_n(r["weight_pct"], 1), 0)] for r in d["positions"]]
        if t["cash"]:
            rows.append([("CASH", 0), ("", 0), ("", 0), ("", 0), (_n(t["cash"]), 0), ("", 0), ("", 0), ("", 0), ("", 0),
                         (_n(t["cash"] / t["value"] * 100, 1), 0)])
        rows.append([("TOTAL", 0), ("", 0), (_n(t["cost"]), 0), ("", 0), (_n(t["value"]), 0),
                     (_n(t["pnl"], 2, True), t["pnl"]), (_n(t["pnl_pct"], 2, True), t["pnl_pct"]),
                     (_n(t["day_chg"], 2, True), t["day_chg"]), (_n(t["day_chg_pct"], 2, True), t["day_chg_pct"]),
                     ("100.0" if t["value"] else "-", 0)])
        for ln in _grid(["Sym", "Shares", "Cost", "Last", "Value", "P&L$", "P&L%", "Day$", "Day%", "Wt%"],
                        rows, signed=(5, 6, 7, 8)):
            print(ln)

    s = d["s1"]
    header("S1 signal")
    prov = " (provisional month)" if s["provisional"] else ""
    print(f"state {s['state']}{prov}  state as of {s['state_as_of']}  QQQ live {_n(s['qqq_last'])}")
    print(f"exit line     {_n(s['exit_line']):>9}  QQQ"
          + (f"  pos {_n(s['exit_dist_pos_usd'], 0, True)} $ est" if s["exit_dist_pos_usd"] is not None else ""))
    for ln in mosaic.basis_lines({"same": s["same"], "live": s["live"], "close": s["close"]}, "exit"):
        print(f"  {ln}")
    print(f"re-entry line {_n(s['reentry_line']):>9}  QQQ {_n(s['reentry_dist_pct'], 2, True)}% vs line")
    print(f"next check    {s['next_check']} {s['next_check_weekday']} after 16:15 ET  fill {s['fill_date']} open")

    dd = d["drawdown"]
    header("Return / drawdown (adjusted closes, % )")
    for key, title in (("since_entry", f"since entry {dd['since_entry']['start']}"),
                       ("trailing_1y", f"trailing 1y from {dd['trailing_1y']['start']}")):
        w = dd[key]
        print(title + ("  (entry open; pos from cost)" if key == "since_entry"
                       else "  (pos = current shares replayed)"))
        rows = []
        for name, k in (("POS", "pos"), ("QQQ", "QQQ"), ("SPY", "SPY")):
            x = w[k]
            rows.append([(name, 0), (_n(x and x["ret_pct"], 2, True), x and x["ret_pct"]),
                         (_n(x and x["dd_pct"]), 0), (_n(x and x["max_dd_pct"]), 0)])
        for name, k in (("gap vs QQQ pts", "gap_vs_qqq_pts"), ("gap vs SPY pts", "gap_vs_spy_pts")):
            rows.append([(name, 0), (_n(w[k], 2, True), w[k]),
                         ("", 0), ("", 0)])
        for ln in _grid(["", "Ret%", "DD%", "MaxDD%"], rows, signed=(1,)):
            print(ln)
    for w in d["warnings"]:
        print(_wrap(w if w.startswith(("WARN", "STALE")) else f"WARN {w}"))
    print(_wrap(f"Source: {d['source']} | as of {d['as_of']} | retrieved {d['retrieved_utc']}"))


# ---------------------------------------------------------------- command
def cmd_pos(a):
    raw = mosaic.load_holdings()
    origin = str(mosaic.HOLDINGS_FILE) if raw is not None else None
    if raw is None and a.s1_default:
        raw, origin = dict(S1_DEFAULT), "s1-default"
    s1 = mosaic.compute_s1(a.fresh)
    s1.pop("_closes", None)
    syms = sorted({"QQQ", "SPY"} | (set(_parse(raw)[0]) if raw else set()))
    ttl = 0 if a.fresh else 30
    try:
        quotes = market.quotes(syms)
        bars_map = {s: market.bars(s, "1y", "1d", ttl=ttl)[1] for s in syms}
    except MTError as e:
        raise MTError(f"positions data: {e}")
    d = positions_view(raw, quotes, bars_map, s1, origin=origin)
    emit(a, d, render_positions)


def register(sub):
    p = sub.add_parser("pos", help="positions: P&L, S1 exit-line distance, drawdown and return vs QQQ/SPY")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--s1-default", action="store_true",
                   help="use the built-in S1 entry (6 QQQ + 10 QLD, 2026-11-02) when there is no holdings file")
    p.add_argument("--fresh", action="store_true", help="bypass the price caches")
    p.set_defaults(func=cmd_pos)
