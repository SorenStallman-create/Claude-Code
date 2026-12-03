"""Mosaic project commands: S1 ("Saber 1") signal status, paper arms A-I ledger, one-screen morning view.

  mt s1 [--holdings] [--fresh] [--verify]   S1 state, exit/re-entry lines, next month-end check, targets
  mt arms [ARM]                             paper arms A-I from the Mosaic ledger (model01/forward_c2sleeve/log.csv)
  mt mosaic [--fresh]                       one-screen morning view

Read-only. Never places orders, never touches credentials. The S1 signal is self-contained (Yahoo chart API, plain
'close', not adjclose); the Mosaic folder (env MOSAIC_HOME, default /mnt/project-files) is only used for the arms
ledgers, doc pointers and the optional --verify cross-check against saber_live/saber_signal.py.

S1 rule (model01/LOCKED_MODELS.md, Saber 1.0): signal series = QQQ price close on the last session of each month.
IN -> OUT when close <= 0.80 x max(last 12 month-end closes, current included); OUT -> IN when close > mean(last 10
month-end closes, current included). Start state (first month with 12 points, 2000-02): OUT if dd <= -20% and
close <= avg, else IN. IN = 80% QQQ + 20% QLD, OUT = 100% T-bills. Orders fill at the next session open.
"""
import csv
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from .core import MTError, emit, fmt_num, fmt_pct, get_json, header, table

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    ET = None

YF = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
CONFIG = Path(os.environ.get("MT_CONFIG", Path.home() / ".config" / "mosaic-terminal"))
HOLDINGS_FILE = CONFIG / "holdings.json"

OUT_DD = -0.20
QQQ_W, QLD_W = 0.80, 0.20
BAND = 0.01          # rebalance band: 1% of sleeve (RUNBOOK section 5)
CHECK_AFTER = (16, 15)
LEDGER_REL = "model01/forward_c2sleeve/log.csv"
DOCS = [
    ("STATUS (read first)", "STATUS.md"),
    ("S1 runbook", "model01/saber_live/RUNBOOK.md"),
    ("S1 signal script", "model01/saber_live/saber_signal.py"),
    ("Live slice plan", "run-mode-2026-10-25/LIVE_SLICE_PLAN.md"),
    ("Run-mode ops", "run-mode-2026-10-25/OPS.md"),
    ("Locked models", "model01/LOCKED_MODELS.md"),
    ("Live-vs-backtest tracking", "model01/saber_live/FIDELITY_TRACKING.md"),
    ("Arms protocol", "model01/forward_c2sleeve/PROTOCOL.md"),
    ("Arms ledger", LEDGER_REL),
    ("Plain B1 forward log", "model01/forward_c3/log.md"),
    ("Map", "graph/MAP.md"),
]
ARM_NAMES = {
    "A": "plain B1 (100% QQQ)", "B": "B1 + 25% QLD", "C": "Saber = S1 (20% QLD)",
    "D": "C tranched x5 (shadow)", "E": "Bulwark v2 half-step", "F": "Saber v2 half-step x5",
    "G": "60% QLD x5 (paper only)", "H": "30% QLD x5", "I": "S2: S1, whole shares, $10k",
}
ARM_START = {"I": 10000.0}   # every other arm starts at $100,000 paper


def home():
    return Path(os.environ.get("MOSAIC_HOME", "/mnt/project-files"))


# ---------------------------------------------------------------- time / NYSE calendar
def now_et():
    if ET:
        return dt.datetime.now(ET).replace(tzinfo=None)
    u = dt.datetime.utcnow()      # fallback: fixed offsets with US DST rules
    y = u.year
    d = dt.date(y, 3, 8)
    d += dt.timedelta((6 - d.weekday()) % 7)           # 2nd Sunday March
    e = dt.date(y, 11, 1)
    e += dt.timedelta((6 - e.weekday()) % 7)           # 1st Sunday Nov
    dst = dt.datetime.combine(d, dt.time(7)) <= u < dt.datetime.combine(e, dt.time(6))
    return u - dt.timedelta(hours=4 if dst else 5)


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mo, da = divmod(h + l - 7 * m + 114, 31)
    return dt.date(y, mo, da + 1)


def _nth(y, m, wd, n):
    d = dt.date(y, m, 1)
    d += dt.timedelta((wd - d.weekday()) % 7)
    return d + dt.timedelta(7 * (n - 1))


def _last(y, m, wd):
    d = (dt.date(y, m, 28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    return d - dt.timedelta((d.weekday() - wd) % 7)


def _observed(d):
    if d.weekday() == 5:
        return d - dt.timedelta(1)
    if d.weekday() == 6:
        return d + dt.timedelta(1)
    return d


_HOL = {}


def holidays(y):
    """NYSE full-day closures for year y (standard schedule; ad-hoc closures like days of mourning are not known)."""
    if y in _HOL:
        return _HOL[y]
    h = {_nth(y, 1, 0, 3), _nth(y, 2, 0, 3), _easter(y) - dt.timedelta(2), _last(y, 5, 0),
         _observed(dt.date(y, 7, 4)), _nth(y, 9, 0, 1), _nth(y, 11, 3, 4), _observed(dt.date(y, 12, 25))}
    if y >= 2022:
        h.add(_observed(dt.date(y, 6, 19)))
    ny = dt.date(y, 1, 1)
    if ny.weekday() != 5:            # Saturday Jan 1: no observance (market is open the Friday before)
        h.add(_observed(ny))
    _HOL[y] = h
    return h


def is_session(d):
    return d.weekday() < 5 and d not in holidays(d.year)


def next_session(d):
    d += dt.timedelta(1)
    while not is_session(d):
        d += dt.timedelta(1)
    return d


def add_sessions(d, n):
    for _ in range(n):
        d = next_session(d)
    return d


def sessions_between(a, b):
    """number of sessions in (a, b]."""
    n, d = 0, a
    while d < b:
        d = next_session(d)
        n += 1
    return n


def last_session_of_month(y, m):
    d = (dt.date(y, m, 28) + dt.timedelta(days=4)).replace(day=1) - dt.timedelta(days=1)
    while not is_session(d):
        d -= dt.timedelta(1)
    return d


def early_close(d):
    """True when d is a scheduled 13:00 ET close (day after Thanksgiving, Dec 24, Jul 3 before a weekday Jul 4)."""
    if not is_session(d):
        return False
    if d == _nth(d.year, 11, 3, 4) + dt.timedelta(1):
        return True
    if d.month == 12 and d.day == 24:
        return True
    return d.month == 7 and d.day == 3 and dt.date(d.year, 7, 4).weekday() in (1, 2, 3, 4)


def month_checks(first_month, last_month):
    """[(year, month, last_session)] from first_month to last_month inclusive (both (y, m))."""
    out, (y, m) = [], first_month
    while (y, m) <= last_month:
        out.append((y, m, last_session_of_month(y, m)))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


# ---------------------------------------------------------------- data
def fetch_daily(tkr, start="1999-01-01", ttl=180):
    """{date: price close} + meta. Uses period1/period2 (range=max silently downgrades to MONTHLY bars).
    Plain 'close' (split-adjusted price), never adjclose."""
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    j = get_json(YF.format(tkr), {"period1": p1, "period2": 2000000000, "interval": "1d"}, ttl=ttl)
    try:
        r = j["chart"]["result"][0]
        off = r["meta"].get("gmtoffset", -18000)
        q = r["indicators"]["quote"][0]["close"]
        ts = r["timestamp"]
    except (KeyError, IndexError, TypeError):
        raise MTError(f"Yahoo returned no usable chart data for {tkr}")
    if r["meta"].get("dataGranularity") not in (None, "1d"):
        raise MTError(f"Yahoo gave {r['meta'].get('dataGranularity')} bars for {tkr}, need daily")
    out = {}
    for t, c in zip(ts, q):
        if c is None:
            continue
        out[(dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + off)).date()] = float(c)
    if len(out) < 300:
        raise MTError(f"too little history for {tkr} ({len(out)} bars)")
    return out, r["meta"]


def last_price(tkr, ttl=60):
    """Latest price for a holdings ticker (Yahoo regularMarketPrice)."""
    j = get_json(YF.format(tkr), {"range": "5d", "interval": "1d"}, ttl=ttl)
    try:
        r = j["chart"]["result"][0]
        px = r["meta"].get("regularMarketPrice")
        if px is None:
            px = [c for c in r["indicators"]["quote"][0]["close"] if c is not None][-1]
        return float(px)
    except (KeyError, IndexError, TypeError):
        raise MTError(f"no price for {tkr}")


# ---------------------------------------------------------------- S1 rule
def month_ends(closes):
    """[(date, close)] last session present in the data for each calendar month; the last one may be a partial month."""
    ds = sorted(closes)
    out = []
    for i, d in enumerate(ds):
        if i == len(ds) - 1 or (ds[i + 1].year, ds[i + 1].month) != (d.year, d.month):
            out.append((d, closes[d]))
    return out


def metrics(vals):
    c = vals[-1]
    hi = max(vals[-12:])
    avg = sum(vals[-10:]) / 10.0
    return {"close": c, "hi12": hi, "dd": c / hi - 1.0, "avg10": avg}


def replay(me):
    """State machine over month-end closes from the first month with 12 points. Returns [(date, state, metrics)]."""
    hist, state, vals = [], None, []
    for d, c in me:
        vals.append(c)
        if len(vals) < 12:
            continue
        m = metrics(vals)
        if state is None:
            state = "OUT" if (m["dd"] <= OUT_DD and c <= m["avg10"]) else "IN"
        elif state == "IN":
            state = "OUT" if m["dd"] <= OUT_DD else "IN"
        else:
            state = "IN" if c > m["avg10"] else "OUT"
        hist.append((d, state, m))
    return hist


def _lines(m):
    exit_line = m["hi12"] * (1 + OUT_DD)
    c = m["close"]
    return {
        "close": round(c, 2), "hi12": round(m["hi12"], 2), "dd_pct": round(m["dd"] * 100, 2),
        "exit_line": round(exit_line, 2),
        "exit_margin_pct": round((c / exit_line - 1) * 100, 2),      # how far above the exit line
        "drop_to_exit_pct": round((exit_line / c - 1) * 100, 2),     # fall needed to hit it
        "reentry_line": round(m["avg10"], 2),
        "reentry_margin_pct": round((c / m["avg10"] - 1) * 100, 2),  # negative = below the line
        "rise_to_reentry_pct": round((m["avg10"] / c - 1) * 100, 2),
    }


def next_check(now):
    """Next month-end check (last session of the month, after 16:15 ET) and the session its order fills at."""
    today = now.date()
    cand = last_session_of_month(today.year, today.month)
    due_now = cand == today and (now.hour, now.minute) >= CHECK_AFTER   # check day, close is final: check is due now
    if cand < today:
        y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        cand = last_session_of_month(y, m)
    fill = next_session(cand)
    return {
        "date": cand.isoformat(), "weekday": cand.strftime("%a"), "after_et": "16:15",
        "due_now": due_now, "early_close": early_close(cand),
        "calendar_days": (cand - today).days, "sessions": sessions_between(today, cand) if cand > today else 0,
        "fill_date": fill.isoformat(), "fill_weekday": fill.strftime("%a"), "fill_at": "open",
    }


def compute_s1(fresh=False):
    ttl = 0 if fresh else 180
    closes, meta = fetch_daily("QQQ", "1999-01-01", ttl)
    now = now_et()
    today = now.date()
    me = month_ends(closes)
    last_bar = me[-1][0]
    warns = []
    after_close = (now.hour, now.minute) >= CHECK_AFTER
    last_final = (last_bar == last_session_of_month(last_bar.year, last_bar.month)
                  and (last_bar < today or after_close))
    intraday = (last_bar == today and not after_close)
    if intraday:
        warns.append(f"last bar is TODAY ({last_bar}) before 16:15 ET: price is intraday")
    if is_session(today) and last_bar < today and now.hour >= 17:
        warns.append(f"no bar for today {today} yet (data lag?)")
    if (today - last_bar).days > 4:
        warns.append(f"latest bar {last_bar} is more than 4 days old: STALE data")

    conf_me = me if last_final else me[:-1]
    prov = None if last_final else me[-1]
    h_conf = replay(conf_me)
    h_asif = replay(me)
    if not h_conf:
        raise MTError("fewer than 12 month-end closes available")
    cd, cstate, cm = h_conf[-1]
    ad, astate, am = h_asif[-1]
    prev_state = h_conf[-2][1] if len(h_conf) > 1 else None
    state = cstate
    tw = ({"QQQ": QQQ_W, "QLD": QLD_W, "TBILL": 0.0} if state == "IN"
          else {"QQQ": 0.0, "QLD": 0.0, "TBILL": 1.0})
    lv = _lines(am)
    data = {
        "as_of": last_bar.isoformat(),
        "clock_et": now.strftime("%Y-%m-%d %H:%M"),
        "state": state,
        "state_date": cd.isoformat(),
        "state_changed_at_last_month_end": bool(prev_state and prev_state != state),
        "state_asif": astate,
        "provisional": prov is not None,
        "asif_differs": astate != state,
        "qqq_last_close": round(closes[last_bar], 2),
        "qqq_live": round(float(meta.get("regularMarketPrice") or closes[last_bar]), 2),
        "levels": lv,
        "confirmed_levels": dict(_lines(cm), date=cd.isoformat()),
        "next_check": next_check(now),
        "target_weights": tw,
        "month_ends": [[d.isoformat(), round(c, 2)] for d, c in me[-12:]],
        "warnings": warns,
    }
    if prov is not None:
        data["provisional_month"] = prov[0].strftime("%Y-%m")
    data["_closes"] = closes  # stripped before emit
    return data


# ---------------------------------------------------------------- holdings (optional, local, never committed)
def load_holdings():
    if not HOLDINGS_FILE.exists():
        return None
    try:
        raw = json.loads(HOLDINGS_FILE.read_text())
    except (OSError, ValueError) as e:
        raise MTError(f"cannot read {HOLDINGS_FILE}: {e}")
    return raw


def holdings_status(s1, raw):
    """Live P&L and drift vs the S1 target weights. raw = {"QQQ": sh, "QLD": sh, "cost": {"QQQ": usd, ...}, "cash": usd}.
    cost values are TOTAL USD cost basis per ticker (shares x avg price). QQQM counts as QQQ-equivalent."""
    cost = raw.get("cost") or {}
    pos, total = [], 0.0
    for k, v in raw.items():
        if k in ("cost", "cash", "tbill", "note") or not isinstance(v, (int, float)):
            continue
        tkr = k.upper()
        px = s1["qqq_live"] if tkr == "QQQ" else last_price(tkr)
        val = v * px
        cb = cost.get(k, cost.get(tkr))
        pos.append({"ticker": tkr, "shares": v, "price": round(px, 4), "value": round(val, 2),
                    "cost": cb, "pnl": round(val - cb, 2) if cb else None,
                    "pnl_pct": round((val / cb - 1) * 100, 2) if cb else None})
        total += val
    cash = float(raw.get("cash") or 0) + float(raw.get("tbill") or 0)
    total += cash
    if total <= 0:
        raise MTError("holdings.json has no positions")
    tw = s1["target_weights"]
    grp = {"QQQ": sum(p["value"] for p in pos if p["ticker"] in ("QQQ", "QQQM")),
           "QLD": sum(p["value"] for p in pos if p["ticker"] == "QLD")}
    for p in pos:
        p["weight_pct"] = round(p["value"] / total * 100, 2)
    drift = []
    for t in ("QQQ", "QLD"):
        w = grp[t] / total
        diff = w - tw[t]
        drift.append({"bucket": t, "weight_pct": round(w * 100, 2), "target_pct": round(tw[t] * 100, 2),
                      "drift_pts": round(diff * 100, 2), "trade_usd": round(-diff * total, 2),
                      "outside_1pct_band": abs(diff) > BAND})
    spent = sum(p["cost"] for p in pos if p["cost"])
    all_cost = all(p["cost"] for p in pos)
    out = {
        "state_target": s1["state"], "positions": pos, "cash_usd": round(cash, 2), "sleeve_value": round(total, 2),
        "drift": drift, "cost_basis": round(spent, 2) if all_cost else None,
        "pnl_total": round(sum(p["value"] for p in pos) - spent, 2) if all_cost else None,
        "pnl_total_pct": round((sum(p["value"] for p in pos) / spent - 1) * 100, 2) if all_cost and spent else None,
        "cost_note": "cost = total USD basis per ticker",
        "prices_as_of": s1["clock_et"] + " ET",
    }
    if s1["state"] == "OUT" and (grp["QQQ"] or grp["QLD"]):
        out["action_hint"] = "S1 is OUT: target is 100% T-bills"
    return out


# ---------------------------------------------------------------- s1 render / command
def verify_reference(s1):
    """Run the reference saber_signal.py (if present) and compare. Returns dict."""
    ref = home() / "model01/saber_live/saber_signal.py"
    if not ref.exists():
        return {"ok": None, "msg": f"reference script not found at {ref}"}
    try:
        out = subprocess.run([sys.executable, "-I", str(ref), "--no-xcheck"], capture_output=True, text=True,
                             timeout=120).stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": None, "msg": f"reference script failed: {e}"}
    g = lambda pat: (re.search(pat, out) or [None, None])[1]
    r = {"state": g(r"STATE: (IN|OUT)"), "date": g(r"check close date (\d{4}-\d\d-\d\d)"),
         "hi12": g(r"12-month high of month-end closes\s*:\s*([\d,.]+)"),
         "avg10": g(r"10-month average of month-end closes:\s*([\d,.]+)")}
    if not r["state"]:
        return {"ok": None, "msg": "could not parse reference output"}
    lv = s1["levels"]
    f = lambda x: float(x.replace(",", "")) if x else None
    ok = (r["state"] == s1["state_asif"] and r["date"] == s1["as_of"]
          and f(r["hi12"]) is not None and abs(f(r["hi12"]) - lv["hi12"]) < 0.015
          and abs(f(r["avg10"]) - lv["reentry_line"]) < 0.015)
    return {"ok": ok, "reference": r, "mine": {"state": s1["state_asif"], "date": s1["as_of"],
                                              "hi12": lv["hi12"], "avg10": lv["reentry_line"]}}


def cmd_s1(a):
    s1 = compute_s1(a.fresh)
    closes = s1.pop("_closes")
    if a.holdings:
        raw = load_holdings()
        if raw is None:
            s1["holdings"] = None
            s1["warnings"].append(f"--holdings: {HOLDINGS_FILE} not found (create it: "
                                  '{"QQQ": shares, "QLD": shares, "cost": {"QQQ": usd_total, "QLD": usd_total}})')
        else:
            s1["holdings"] = holdings_status(s1, raw)
    if a.verify:
        s1["verify"] = verify_reference(s1)
    emit(a, s1, render_s1)


def render_s1(d):
    lv, nc = d["levels"], d["next_check"]
    header(f"S1 (Saber 1)  {d['clock_et']} ET")
    for w in d["warnings"]:
        print(f"  WARNING: {w}")
    tw = d["target_weights"]
    prov = f"  | as-if {d['month_ends'][-1][0]}: {d['state_asif']}" if d["provisional"] else ""
    chg = "  (changed at that month-end)" if d["state_changed_at_last_month_end"] else ""
    print(f"STATE        {d['state']}  confirmed at month-end {d['state_date']}{chg}{prov}")
    if d["asif_differs"]:
        print(f"             !! provisional close would flip S1 to {d['state_asif']} if the month ended here")
    tag = f"provisional {d['provisional_month']}" if d["provisional"] else "month-end final"
    print(f"QQQ          {lv['close']:.2f}  ({d['as_of']} close, {tag}; live {d['qqq_live']:.2f})")
    print(f"12m high     {lv['hi12']:.2f}  drawdown {fmt_pct(lv['dd_pct'])}")
    print(f"EXIT line    {lv['exit_line']:.2f}  (month-end close <= 0.80 x high)  QQQ is {fmt_pct(lv['exit_margin_pct'])} above it; "
          f"a {fmt_pct(lv['drop_to_exit_pct'])} fall hits it")
    side = "IN-trigger" if d["state"] == "OUT" else "n/a while IN"
    print(f"RE-ENTRY     {lv['reentry_line']:.2f}  (10m avg; month-end close > avg)  QQQ is {fmt_pct(lv['reentry_margin_pct'])} vs it  [{side}]")
    cdue = " (DUE NOW: close is final)" if nc["due_now"] else ""
    half = "  [early close 13:00 ET, still check after 16:15]" if nc["early_close"] else ""
    print(f"NEXT CHECK   {nc['weekday']} {nc['date']} after 16:15 ET{cdue}  ({nc['calendar_days']}d, {nc['sessions']} sessions){half}")
    print(f"ORDER FILLS  {nc['fill_weekday']} {nc['fill_date']} at the open (only if state flips or a sleeve is >1% off target)")
    print(f"TARGET       QQQ {tw['QQQ']*100:.0f}%  QLD {tw['QLD']*100:.0f}%  T-bills {tw['TBILL']*100:.0f}%")
    h = d.get("holdings")
    if h:
        header("Live slice vs S1 target")
        table([{"t": p["ticker"], "sh": f"{p['shares']:g}", "px": fmt_num(p["price"]), "val": fmt_num(p["value"]),
                "cost": fmt_num(p["cost"]) if p["cost"] else "-", "pnl": fmt_num(p["pnl"]) if p["pnl"] is not None else "-",
                "pct": fmt_pct(p["pnl_pct"]) if p["pnl_pct"] is not None else "-", "w": f"{p['weight_pct']:.1f}%"}
               for p in h["positions"]],
              [("t", "tkr"), ("sh", "shares"), ("px", "price"), ("val", "value"), ("cost", "cost"), ("pnl", "P&L $"),
               ("pct", "P&L %"), ("w", "weight")], right=("sh", "px", "val", "cost", "pnl", "pct", "w"))
        pl = (f"  total P&L {fmt_num(h['pnl_total'])} ({fmt_pct(h['pnl_total_pct'])})" if h["pnl_total"] is not None else "")
        print(f"sleeve ${fmt_num(h['sleeve_value'])} (cash/T-bill ${fmt_num(h['cash_usd'])}){pl}")
        for x in h["drift"]:
            flag = "  <-- outside 1% band" if x["outside_1pct_band"] else ""
            print(f"  {x['bucket']}: {x['weight_pct']:.1f}% vs {x['target_pct']:.0f}% target ({x['drift_pts']:+.1f} pts, "
                  f"trade {fmt_num(x['trade_usd'])}){flag}")
        if h.get("action_hint"):
            print(f"  {h['action_hint']}")
    v = d.get("verify")
    if v:
        if v["ok"] is None:
            print(f"verify: {v['msg']}")
        else:
            r = v["reference"]
            print(f"verify vs saber_signal.py: {'MATCH' if v['ok'] else 'MISMATCH'}  "
                  f"(ref {r['state']} {r['date']} hi {r['hi12']} avg {r['avg10']}; mine {v['mine']['state']} "
                  f"{v['mine']['date']} hi {v['mine']['hi12']:.2f} avg {v['mine']['avg10']:.2f})")


# ---------------------------------------------------------------- arms
def _f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def read_ledger():
    p = home() / LEDGER_REL
    if not p.exists():
        return None, p
    with open(p, newline="") as fh:
        return list(csv.DictReader(fh)), p


def due_checks(now):
    """[(sub_offset_p, date)] acting check dates already due, for months Nov 2026..current month (ledger acts from 2026-11)."""
    today = now.date()
    out = []
    for y, m, me in month_checks((2026, 11), (today.year, today.month)):
        for p in (0, 4, 8, 12, 16):
            d = add_sessions(me, p)
            if d < today or (d == today and (now.hour, now.minute) >= CHECK_AFTER):
                out.append((p, d))
    return out


def compute_arms(want=None):
    rows, path = read_ledger()
    if rows is None:
        return {"ledger": str(path), "available": False,
                "message": f"arms ledger not found at {path} (set MOSAIC_HOME to the Mosaic folder)"}
    now = now_et()
    mtime = dt.datetime.fromtimestamp(path.stat().st_mtime)
    ids = {}
    for r in rows:
        ids.setdefault(r["arm"], []).append(r)
    due = due_checks(now)
    arms = {}
    for aid, rs in ids.items():
        m = re.match(r"^([A-I])(\d*)$", aid)
        if not m:
            continue
        arms.setdefault(m.group(1), {})[aid] = rs
    a_first = ids.get("A", [{}])[0]
    qqq_open = _f(a_first.get("qqq_open_fill"))
    res = []
    for letter in sorted(arms):
        if want and letter != want:
            continue
        subs = arms[letter]
        latest = {sid: rs[-1] for sid, rs in subs.items()}
        newest = max(r["check_date"] for r in latest.values())
        fresh = {sid: r for sid, r in latest.items() if r["check_date"] == newest}
        eq = [_f(r["equity_close"]) for r in fresh.values()]
        eq = [e for e in eq if e is not None]
        start = ARM_START.get(letter, 100000.0)
        e = sum(eq) / len(eq) if eq else None
        ref = next(iter(fresh.values()))
        qqq_end = _f(ref.get("qqq_close"))
        ret = (e / start - 1) * 100 if e else None
        qret = (qqq_end / qqq_open - 1) * 100 if qqq_open and qqq_end else None
        is_tranched = len(subs) > 1
        # behind check: every sub should have a row at/after each acting due date that belongs to its offset
        behind = []
        for sid, rs in subs.items():
            p = int(re.sub(r"\D", "", sid) or 0) if is_tranched else 0
            need = [d for (pp, d) in due if pp == p]
            if need and rs[-1]["check_date"] < max(need).isoformat():
                behind.append(f"{sid}: have {rs[-1]['check_date']}, due {max(need).isoformat()}")
        pending = [sid for sid, r in latest.items()
                   if r["action"].startswith("CHECK") and r["fill_date"] and r["fill_date"] < now.date().isoformat()]
        res.append({
            "arm": letter, "name": ARM_NAMES.get(letter, ""), "subaccounts": len(subs), "subs_at_latest": len(fresh),
            "latest_check": newest, "state": ref["b1_state_new"], "latest_action": ref["action"],
            "equity_usd": round(e, 2) if e else None, "start_usd": start,
            "since_inception_pct": round(ret, 2) if ret is not None else None,
            "qqq_since_inception_pct": round(qret, 2) if qret is not None else None,
            "excess_vs_qqq_pt": round(ret - qret, 2) if ret is not None and qret is not None else None,
            "w_qld_pct": round(_f(ref["w_qld_actual"]) * 100, 1) if _f(ref.get("w_qld_actual")) is not None else None,
            "gross": _f(ref.get("gross_exposure")),
            "behind": behind, "fills_unlogged": sorted(pending),
            "rows": [{k: r.get(k) for k in ("check_date", "fill_date", "arm", "b1_state_new", "action", "equity_close",
                                            "w_qld_actual", "gross_exposure", "shares_qld", "shares_qqq", "cash_tbill")}
                     for sid in sorted(subs, key=lambda z: (len(z), z)) for r in subs[sid]] if want else None,
        })
    if want and not res:
        raise MTError(f"no arm {want!r} in the ledger (arms are A-I)")
    newest_all = max((r["check_date"] for r in rows), default=None)
    notes = []
    if any(x["behind"] for x in res):
        notes.append("ledger BEHIND schedule: " + "; ".join(b for x in res for b in x["behind"][:2]))
    if any(x["fills_unlogged"] for x in res):
        notes.append("check rows exist but the post-fill row is not logged yet (equity is the pre-fill close mark "
                     f"of {newest_all}; fills happen at the next open)")
    if any(x["subaccounts"] > 1 and x["subs_at_latest"] < x["subaccounts"] for x in res):
        notes.append("tranched arms D/F/G/H: only sub-accounts checked on the latest date are used for equity "
                     "(others check on later sessions p=4/8/12/16)")
    other = {}
    for key, rel in (("forward_c3", "model01/forward_c3/log.md"), ("ndx_adds", "model01/forward_ndx_adds/log.csv")):
        pp = home() / rel
        if pp.exists():
            try:
                last = [ln for ln in pp.read_text().splitlines() if ln.strip()][-1]
            except OSError:
                last = ""
            other[key] = {"path": str(pp), "last_line": last[:220],
                          "modified": dt.datetime.fromtimestamp(pp.stat().st_mtime).strftime("%Y-%m-%d")}
    return {
        "available": True, "ledger": str(path), "ledger_modified": mtime.strftime("%Y-%m-%d %H:%M"),
        "ledger_age_days": (now - mtime).days, "latest_check": newest_all, "clock_et": now.strftime("%Y-%m-%d %H:%M"),
        "qqq_open_2026_11_02": qqq_open, "arms": res, "notes": notes, "other_logs": other,
        "caveat": "equity = paper marks at the check-date close (pre-fill); QQQ comparison = price return from the "
                  "2026-11-02 open fill to the same close; arms are total-return, so dividends are not in the QQQ figure",
    }


def cmd_arms(a):
    want = a.arm.upper() if a.arm else None
    if want and not re.match(r"^[A-I]$", want):
        raise MTError("ARM must be a letter A-I")
    emit(a, compute_arms(want), render_arms)


def render_arms(d):
    if not d["available"]:
        print(d["message"])
        return
    header(f"Paper arms A-I  (ledger {d['ledger']})")
    print(f"ledger modified {d['ledger_modified']} ({d['ledger_age_days']}d ago); latest check row {d['latest_check']}; "
          f"QQQ price from 11-02 open {d['qqq_open_2026_11_02']}")
    rows = [{"arm": x["arm"], "name": x["name"], "chk": x["latest_check"], "st": x["state"],
             "eq": fmt_num(x["equity_usd"], 0), "ret": fmt_pct(x["since_inception_pct"]),
             "qqq": fmt_pct(x["qqq_since_inception_pct"]), "ex": fmt_pct(x["excess_vs_qqq_pt"]),
             "gross": f"{x['w_qld_pct']:.1f}%" if x["w_qld_pct"] is not None else "-",
             "subs": f"{x['subs_at_latest']}/{x['subaccounts']}" if x["subaccounts"] > 1 else "-"}
            for x in d["arms"]]
    table(rows, [("arm", "arm"), ("name", "model"), ("chk", "as of"), ("st", "state"), ("eq", "equity"),
                 ("ret", "since 11-02"), ("qqq", "QQQ"), ("ex", "vs QQQ"), ("gross", "QLD wt"), ("subs", "subs")],
          right=("eq", "ret", "qqq", "ex", "gross"))
    for x in d["arms"]:
        if x["rows"]:
            header(f"Arm {x['arm']} ledger rows")
            table([{"d": r["check_date"], "f": r["fill_date"], "a": r["arm"], "s": r["b1_state_new"],
                    "eq": r["equity_close"], "w": r["w_qld_actual"], "g": r["gross_exposure"],
                    "act": (r["action"] or "")[:70]} for r in x["rows"]],
                  [("d", "check"), ("f", "fill"), ("a", "id"), ("s", "state"), ("eq", "equity"), ("w", "w_qld"),
                   ("g", "gross"), ("act", "action")], right=("eq", "w", "g"))
    for n in d["notes"]:
        print(f"NOTE: {n}")
    if not d["notes"]:
        print("ledger is on schedule.")
    for k, v in d["other_logs"].items():
        print(f"{k}: {v['last_line']}  [{v['modified']}]")
    print(f"({d['caveat']})")


# ---------------------------------------------------------------- mosaic (morning view)
def cmd_mosaic(a):
    out = {"clock_et": now_et().strftime("%Y-%m-%d %H:%M"), "mosaic_home": str(home()),
           "mosaic_home_exists": home().exists()}
    try:
        s1 = compute_s1(a.fresh)
        s1.pop("_closes")
        out["s1"] = s1
    except MTError as e:
        out["s1"] = None
        out["s1_error"] = str(e)
    out["holdings"] = None
    if out["s1"] and HOLDINGS_FILE.exists():
        try:
            out["holdings"] = holdings_status(out["s1"], load_holdings())
        except MTError as e:
            out["holdings_error"] = str(e)
    try:
        arms = compute_arms()
    except (MTError, OSError, KeyError, ValueError) as e:
        arms = {"available": False, "message": f"arms ledger unreadable: {e}"}
    out["arms"] = arms
    out["docs"] = [{"title": t, "path": str(home() / rel), "exists": (home() / rel).exists()} for t, rel in DOCS]
    emit(a, out, render_mosaic)


def render_mosaic(d):
    header(f"MOSAIC  {d['clock_et']} ET")
    s = d["s1"]
    if s:
        lv, nc = s["levels"], s["next_check"]
        asif = f", as-if {s['state_asif']}" if s["asif_differs"] else ""
        print(f"S1  {s['state']}{asif} | QQQ {lv['close']:.2f} ({s['as_of']}{', prov.' if s['provisional'] else ''}) "
              f"dd {fmt_pct(lv['dd_pct'])} | exit {lv['exit_line']:.2f} ({fmt_pct(lv['exit_margin_pct'])} away) | "
              f"re-entry {lv['reentry_line']:.2f} ({fmt_pct(lv['reentry_margin_pct'])}) | "
              f"next check {nc['weekday']} {nc['date']}, fill {nc['fill_weekday']} {nc['fill_date']}")
        for w in s["warnings"]:
            print(f"  WARNING: {w}")
    else:
        print(f"S1  unavailable: {d.get('s1_error')}")
    h = d.get("holdings")
    if h:
        pl = (f"P&L {fmt_num(h['pnl_total'])} ({fmt_pct(h['pnl_total_pct'])})" if h["pnl_total"] is not None
              else "P&L n/a (no cost in holdings.json)")
        dr = ", ".join(f"{x['bucket']} {x['weight_pct']:.1f}% vs {x['target_pct']:.0f}%"
                       f"{' (REBALANCE >1%)' if x['outside_1pct_band'] else ''}" for x in h["drift"])
        print(f"LIVE ${fmt_num(h['sleeve_value'])} | {pl} | {dr}")
    elif d.get("holdings_error"):
        print(f"LIVE holdings unreadable: {d['holdings_error']}")
    else:
        print(f"LIVE no holdings file ({HOLDINGS_FILE}); see `mt s1 --holdings`")
    ar = d["arms"]
    if ar.get("available"):
        by = {x["arm"]: x for x in ar["arms"]}
        def r(k):
            x = by.get(k)
            return f"{k} {fmt_pct(x['since_inception_pct'], 1)}" if x and x["since_inception_pct"] is not None else f"{k} -"
        q = next((x["qqq_since_inception_pct"] for x in ar["arms"] if x["qqq_since_inception_pct"] is not None), None)
        flag = "BEHIND" if any(x["behind"] for x in ar["arms"]) else "on schedule"
        if any(x["fills_unlogged"] for x in ar["arms"]):
            flag += ", post-fill rows pending"
        print(f"ARMS since 11-02 (as of {ar['latest_check']}; QQQ {fmt_pct(q, 1)}): "
              + " ".join(r(k) for k in "ABCDEFGHI") + f" | ledger {flag}, file {ar['ledger_age_days']}d old")
        for n in ar["notes"]:
            print(f"  note: {n}")
    else:
        print(f"ARMS {ar.get('message')}")
    print("DOCS")
    for x in d["docs"]:
        print(f"  {x['title']:<26} {x['path']}{'' if x['exists'] else '  (missing)'}")
    if not d["mosaic_home_exists"]:
        print(f"  (Mosaic folder {d['mosaic_home']} not found: set MOSAIC_HOME; S1 above is self-contained)")


# ---------------------------------------------------------------- register
def register(sub):
    p = sub.add_parser("s1", help="S1 (Saber 1) status: state, exit/re-entry lines, next month-end check, targets")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--holdings", action="store_true", help=f"also show live P&L and drift vs 80/20 from {HOLDINGS_FILE}")
    p.add_argument("--fresh", action="store_true", help="bypass the 3-minute price cache")
    p.add_argument("--verify", action="store_true", help="cross-check against saber_live/saber_signal.py in MOSAIC_HOME")
    p.set_defaults(func=cmd_s1)
    p = sub.add_parser("arms", help="paper arms A-I status / ledger summary (from MOSAIC_HOME)")
    p.add_argument("arm", nargs="?", help="one arm letter A-I for its ledger rows")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_arms)
    p = sub.add_parser("mosaic", help="one-screen morning view: S1, live slice, arms, doc pointers")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--fresh", action="store_true", help="bypass the 3-minute price cache")
    p.set_defaults(func=cmd_mosaic)
