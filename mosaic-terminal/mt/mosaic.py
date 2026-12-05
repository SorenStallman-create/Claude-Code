"""Mosaic project commands: S1 ("Saber 1") signal status, paper arms A-I ledger, one-screen morning view.

  mt s1 [--holdings] [--fresh] [--verify]   S1 state, exit/re-entry lines, next month-end check, targets
  mt arms [ARM]                             paper arms A-I from the Mosaic ledger (model01/forward_c2sleeve/log.csv)
  mt mosaic [--fresh]                       one-screen morning view

Read-only. Never places orders, never touches credentials. The S1 signal is self-contained (Yahoo chart API, plain
'close', not adjclose); the Mosaic folder (env MOSAIC_HOME, per-OS default in mt/paths.py, or `mosaic_home` in config.json) is only used for the arms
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import paths
from .core import MTError, emit, fmt_num, fmt_pct, get, get_json, header, table

from . import tz as _tz

ET = _tz.eastern()   # never None: falls back to built-in US DST rules when tzdata is missing

YF = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
YF2 = "https://query2.finance.yahoo.com/v8/finance/chart/{}"   # second Yahoo host (same vendor)
NASDAQ = "https://api.nasdaq.com/api/quote/{}/historical"                   # independent second source (RUNBOOK section 2)
CONFIG = paths.config_dir()
HOLDINGS_FILE = CONFIG / "holdings.json"

OUT_DD = -0.20
EPS = 1e-9           # float guard: close/high-1 for an exact -20.00% must count as <= -20% (rule is inclusive)
QQQ_W, QLD_W = 0.80, 0.20
BAND = 0.01          # rebalance band: 1% of sleeve (RUNBOOK section 5)
CHECK_AFTER = (16, 15)
TOL = 0.015          # RUNBOOK: Yahoo and Nasdaq closes must agree within 1.5 cents
LOCAL_NASDAQ_REL = "mosaic-model/data/raw_v5/nasdaq_historical_QQQ.json"
LOCAL_DAILY_REL = "terminal/daily"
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
    return paths.mosaic_home()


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
def fetch_daily(tkr, start="1999-01-01", ttl=180, base=YF, min_bars=300):
    """{date: price close} + meta. Uses period1/period2 (range=max silently downgrades to MONTHLY bars).
    Plain 'close' (split-adjusted price), never adjclose."""
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp())
    j = get_json(base.format(tkr), {"period1": p1, "period2": 2000000000, "interval": "1d"}, ttl=ttl)
    try:
        r = j["chart"]["result"][0]
        off = r["meta"].get("gmtoffset", -18000)
        q = r["indicators"]["quote"][0]["close"]
        ts = r["timestamp"]
    except (KeyError, IndexError, TypeError):
        raise MTError(f"Yahoo returned no usable chart data for {tkr}")
    if r["meta"].get("dataGranularity") not in (None, "1d"):
        raise MTError(f"Yahoo gave {r['meta'].get('dataGranularity')} bars for {tkr}, need daily")
    out, nulls = {}, []
    for t, c in zip(ts, q):
        d = (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + off)).date()
        if c is None:
            nulls.append(d.isoformat())     # bar exists but its close is not settled yet
            continue
        out[d] = float(c)
    r["meta"]["_null_close_dates"] = nulls
    if len(out) < min_bars:
        raise MTError(f"too little history for {tkr} ({len(out)} bars)")
    return out, r["meta"]


def fetch_nasdaq(tkr, start, end, ttl=180):
    """{date: close} from Nasdaq.com historical (the RUNBOOK's second source). Raises on failure."""
    j = json.loads(get(NASDAQ.format(tkr), {"assetclass": "etf", "fromdate": start.isoformat(), "todate": end.isoformat(),
                                            "limit": "250"}, ttl=ttl))
    try:
        rows = j["data"]["tradesTable"]["rows"]
    except (KeyError, TypeError):
        raise MTError("Nasdaq.com returned no rows")
    out = {}
    for r in rows or []:
        m, d, y = r["date"].split("/")
        out[dt.date(int(y), int(m), int(d))] = float(r["close"].replace("$", "").replace(",", ""))
    if not out:
        raise MTError("Nasdaq.com returned no rows")
    return out


def load_local_closes(dates):
    """Closes for `dates` from Mosaic's own saved QQQ data (offline second source): the raw_v5 Nasdaq historical JSON
    and terminal/daily/<date>.csv (px_close, QQQ row). Missing files are fine. Returns ({date: close}, [paths used])."""
    out, used = {}, []
    pj = home() / LOCAL_NASDAQ_REL
    if pj.exists():
        try:
            for r in json.loads(pj.read_text(encoding="utf-8-sig"))["data"]["tradesTable"]["rows"]:
                m, d, y = r["date"].split("/")
                k = dt.date(int(y), int(m), int(d))
                if k in dates:
                    out[k] = float(r["close"].replace("$", "").replace(",", ""))
            used.append(str(pj))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    for d in dates:
        if d in out:
            continue
        pc = home() / LOCAL_DAILY_REL / f"{d.isoformat()}.csv"
        if pc.exists():
            try:
                with open(pc, newline="", encoding="utf-8-sig") as fh:
                    for r in csv.DictReader(fh):
                        if r.get("ticker") == "QQQ" and r.get("px_close"):
                            out[d] = float(r["px_close"])
                            used.append(str(pc))
            except (OSError, ValueError):
                pass
    return out, used


def fetch_second_sources(now, ttl=180):
    """Concurrently fetch the independent checks. Each entry: {"closes": {...}|None, "meta": ..., "error": str|None}.
    Failures are recorded, never raised (a check that cannot run is reported as PARTIAL, not as a crash)."""
    start = now.date() - dt.timedelta(days=110)

    def q2():
        c, m = fetch_daily("QQQ", start.isoformat(), ttl, base=YF2, min_bars=20)
        return {"closes": c, "meta": m}

    def nq():
        return {"closes": fetch_nasdaq("QQQ", start, now.date() + dt.timedelta(days=1), ttl)}

    res = {}
    with ThreadPoolExecutor(2) as ex:
        futs = {"yahoo_q2": ex.submit(q2), "nasdaq": ex.submit(nq)}
        for k, f in futs.items():
            try:
                res[k] = dict(f.result(timeout=60), error=None)
            except Exception as e:  # network / parse: record and continue
                res[k] = {"closes": None, "error": f"{type(e).__name__}: {e}"}
    return res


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
            state = "OUT" if (m["dd"] <= OUT_DD + EPS and c <= m["avg10"]) else "IN"
        elif state == "IN":
            state = "OUT" if m["dd"] <= OUT_DD + EPS else "IN"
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


def line_bases(s1, line="exit", live_as_of=None):
    """The ONE place S1 line distances are computed, on two labelled bases (every view reads this, none recompute):
    live  = QQQ regularMarketPrice now; close = last daily bar close (the month-end rule only ever tests a CLOSE).
    -> {line, line_px, same, bar_state, live, close}; live/close = {price, as_of, above_pct (price vs line, + above),
    fall_pct (move from price that hits the line), usd_per_share (price - line)}. `same` = live equals the close (market
    closed and bar final, or live missing) and the bar is not still forming. line is "exit" or "reentry"."""
    lv = s1["levels"]
    px = lv["exit_line" if line == "exit" else "reentry_line"]
    close = lv["close"]
    live = s1.get("qqq_live") or close

    def base(p, as_of):
        return {"price": round(p, 2), "as_of": as_of, "above_pct": round((p / px - 1) * 100, 2),
                "fall_pct": round((px / p - 1) * 100, 2), "usd_per_share": round(p - px, 2)}
    same = round(live, 2) == round(close, 2) and s1.get("bar_state") != "intraday"
    return {"line": line, "line_px": px, "same": same, "bar_state": s1.get("bar_state"),
            "live": base(live, live_as_of or s1.get("clock_et")), "close": base(close, s1.get("as_of"))}


RULE_TXT = "rule: month-end close"


def basis_lines(b, noun="exit"):
    """Plain-text rows (<= 76 wide) for line_bases(): LIVE and CLOSE, or one CLOSE = LIVE row, then the rule label."""
    def mmdd(x):
        return x[5:10] if x and len(x) >= 10 and x[4] == "-" else (x or "-")

    def seg(k):
        v = b[k]
        return (f"{v['price']:.2f}", f"{fmt_pct(v['above_pct'])} above" if noun == "exit" else f"{fmt_pct(v['above_pct'])} vs line",
                f"{'fall' if noun == 'exit' else 'rise'} {fmt_pct(v['fall_pct'])} to line", f"${abs(v['usd_per_share']):.2f}/sh")
    if b["same"]:
        c = seg("close")
        return ["CLOSE = LIVE %s (%s)  %s  %s  %s" % (c[0], mmdd(b["close"]["as_of"]), c[1], c[2], c[3]), RULE_TXT]
    lv, c = seg("live"), seg("close")
    return ["LIVE  %s  %s  %s  %s" % lv, "CLOSE %s (%s)  %s  %s  %s" % (c[0], mmdd(b["close"]["as_of"]), c[1], c[2], c[3]), RULE_TXT]


def exit_tag(s1):
    """Compact `live +10.58% / close +13.58%` (or `close=live +13.58%`) from line_bases, for one-line views."""
    b = line_bases(s1)
    if b["same"]:
        return f"close=live {fmt_pct(b['close']['above_pct'])}"
    return f"live {fmt_pct(b['live']['above_pct'])} / close {fmt_pct(b['close']['above_pct'])}"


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


def expected_final_bar(now):
    """Date of the most recent session whose close is final at `now` (ET): today after 16:15 on a session day,
    otherwise the previous session."""
    t = now.date()
    if is_session(t) and (now.hour, now.minute) >= CHECK_AFTER:
        return t
    t -= dt.timedelta(1)
    while not is_session(t):
        t -= dt.timedelta(1)
    return t


def market_status(now):
    t = now.date()
    if not is_session(t):
        return "closed (non-session day)"
    hm = (now.hour, now.minute)
    close = (13, 0) if early_close(t) else (16, 0)
    if hm < (9, 30):
        return "closed (pre-market)"
    if hm < close:
        return "OPEN (regular session)"
    return "closed (after close)" if hm >= CHECK_AFTER else "closed (settling, wait for 16:15 ET)"


def bar_state(last_bar, now):
    """final | intraday | stale for the latest bar in the series, judged on the US/Eastern clock."""
    exp = expected_final_bar(now)
    if last_bar > exp:
        return "intraday", 0
    if last_bar < exp:
        return "stale", sessions_between(last_bar, exp)
    return "final", 0


def _meta_date(meta):
    t = meta.get("regularMarketTime")
    if not t:
        return None
    return (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + meta.get("gmtoffset", -18000))).date()


def data_check(closes, meta, now, state, conf_me, all_me, second, local):
    """Cross-check the primary (Yahoo query1) series. Checks, each reported:
      1. bar hygiene: latest bar is final (not intraday), not stale, on the US/Eastern clock
      2. meta.regularMarketPrice vs last bar (when the bar is final and dated the same)
      3. last final session close + the latest 3 month-end closes vs Yahoo query2, Nasdaq.com (RUNBOOK second
         source) and Mosaic's saved local files (all 12 month-ends they cover); any |diff| > 1.5c is a FAIL
      4. month-end bars vs the NYSE calendar (a missing last session would shift the signal series)
    status: OK (every target date confirmed by an independent source, no issues) | PARTIAL (could not confirm all
    dates independently) | WARN (stale/intraday/calendar) | FAIL (price mismatch)."""
    last_bar = max(closes)
    bstate, behind = bar_state(last_bar, now)
    final_dates = [d for d in closes if d <= expected_final_bar(now)]
    last_final = max(final_dates) if final_dates else None
    targets = {}
    if last_final:
        targets[last_final] = "latest bar with a close"
    for d, _ in conf_me[-3:]:
        targets.setdefault(d, "month-end")
    issues, notes, srcs, verified = [], [], {}, {d: [] for d in targets}
    tol = TOL + 1e-9
    mp, md = meta.get("regularMarketPrice"), _meta_date(meta)
    if bstate == "intraday":
        issues.append(f"WARN: last bar {last_bar} is TODAY and the market is {market_status(now)}: the close is "
                      "intraday. The signal uses only closed bars; the provisional month is excluded from the confirmed state")
    elif bstate == "stale":
        nul = [d for d in meta.get("_null_close_dates", []) if d > last_bar.isoformat()]
        why = (f"; Yahoo lists the {', '.join(nul)} bar but has not published its close yet (live price "
               f"{mp} is not a final close)" if nul else "")
        issues.append(f"WARN: STALE data: latest bar with a close is {last_bar}, but the last final session is "
                      f"{expected_final_bar(now)} ({behind} session(s) missing){why}. Do not use this for a month-end decision")
    mism = []
    if bstate == "final" and mp is not None and md == last_bar:
        diff = abs(float(mp) - closes[last_bar])
        srcs["yahoo_meta"] = {"status": "ok" if diff <= tol else "MISMATCH", "n_compared": 1, "max_abs_diff": round(diff, 4)}
        if diff > tol:
            mism.append({"date": last_bar.isoformat(), "what": "meta.regularMarketPrice vs last bar",
                         "a": float(mp), "b": closes[last_bar], "diff": round(diff, 4)})
    else:
        srcs["yahoo_meta"] = {"status": "skipped", "reason": "bar not final or meta date differs"}
    for name, label in (("yahoo_q2", "Yahoo query2"), ("nasdaq", "Nasdaq.com")):
        src = (second or {}).get(name)
        if not src or src.get("closes") is None:
            srcs[name] = {"status": "unavailable", "error": (src or {}).get("error", "not fetched")}
            continue
        n, mx = 0, 0.0
        for d in targets:
            v = src["closes"].get(d)
            if v is None:
                continue
            diff = abs(v - closes[d])
            n += 1
            mx = max(mx, diff)
            if diff > tol:
                mism.append({"date": d.isoformat(), "what": f"Yahoo q1 vs {label}", "a": closes[d], "b": v,
                             "diff": round(diff, 4)})
            else:
                verified[d].append(name)
        srcs[name] = {"status": "ok" if not any(m["what"].endswith(label) for m in mism) else "MISMATCH",
                      "n_compared": n, "max_abs_diff": round(mx, 4)}
        if n == 0:
            srcs[name]["status"] = "no overlap"
    loc_dates = {d for d, _ in conf_me[-12:]} | set(targets)
    lc, used = local if local is not None else ({}, [])
    n, mx = 0, 0.0
    for d in sorted(loc_dates):
        v = lc.get(d)
        if v is None or d not in closes:
            continue
        diff = abs(v - closes[d])
        n += 1
        mx = max(mx, diff)
        if diff > tol:
            mism.append({"date": d.isoformat(), "what": "Yahoo q1 vs Mosaic local file", "a": closes[d], "b": v,
                         "diff": round(diff, 4)})
        elif d in verified:
            verified[d].append("local")
    srcs["local_files"] = ({"status": "ok" if not any("local" in m["what"] for m in mism) else "MISMATCH",
                            "n_compared": n, "max_abs_diff": round(mx, 4), "files": used[:3]}
                           if lc else {"status": "unavailable", "error": "no local QQQ files under MOSAIC_HOME"})
    # calendar check on the last 14 month-end bars
    cal = []
    for d, _ in all_me[-14:]:
        exp = last_session_of_month(d.year, d.month)
        full_month = (d.year, d.month) < (now.year, now.month)
        if full_month and d != exp:
            cal.append(f"{d.year}-{d.month:02d}: data month-end {d} vs calendar last session {exp}")
    for m in mism:
        issues.append(f"FAIL: {m['what']} on {m['date']}: {m['a']:.2f} vs {m['b']:.2f} (diff {m['diff']:.3f} > "
                      f"{TOL:.3f}). Do not trade until resolved")
    for c in cal:
        issues.append(f"WARN: month-end bar differs from the NYSE calendar ({c}); a bar may be missing")
    independent = {d: [x for x in v if x in ("nasdaq", "local")] for d, v in verified.items()}
    unverified = [d.isoformat() for d, v in independent.items() if not v]
    only_q2 = [d.isoformat() for d, v in verified.items() if v and not independent[d]]
    if mism:
        status = "FAIL"
    elif any(i.startswith("WARN") for i in issues):
        status = "WARN"
    elif unverified:
        status = "PARTIAL"
    else:
        status = "OK"
    ds = ", ".join(d.isoformat() for d in sorted(targets))
    ok_srcs = [k for k, v in srcs.items() if v.get("status") == "ok" and k != "yahoo_meta"]
    if status == "OK":
        msg = (f"DATA CHECK OK: close(s) on {ds} agree within ${TOL:.3f} with {', '.join(ok_srcs)}; "
               f"latest bar {last_bar} is {bstate}")
    elif status == "PARTIAL":
        msg = (f"DATA CHECK PARTIAL: no independent (Nasdaq.com / local file) confirmation for {', '.join(unverified)}"
               + (f" (only Yahoo query2 confirms {', '.join(only_q2)})" if only_q2 else "")
               + "; no mismatches found in what could be compared")
    else:
        msg = "DATA CHECK " + " | ".join(issues)
    return {"status": status, "message": msg, "tolerance_usd": TOL, "bar_state": bstate,
            "latest_bar": last_bar.isoformat(), "market": market_status(now),
            "dates_checked": {d.isoformat(): {"role": lab, "confirmed_by": verified[d]}
                              for d, lab in sorted(targets.items())},
            "sources": srcs, "mismatches": mism, "issues": issues}


def compute_s1(fresh=False, now=None, closes=None, meta=None, second=None, local=None, check=True):
    """Everything the S1 commands print. `closes/meta/second/local` can be injected (offline tests)."""
    ttl = 0 if fresh else 180
    now = now or now_et()
    today = now.date()
    if closes is None:
        with ThreadPoolExecutor(2) as ex:
            f1 = ex.submit(fetch_daily, "QQQ", "1999-01-01", ttl)
            f2 = ex.submit(fetch_second_sources, now, ttl) if check and second is None else None
            closes, meta = f1.result()
            if f2 is not None:
                second = f2.result()
    meta = meta or {}
    me = month_ends(closes)
    last_bar = me[-1][0]
    bstate, _ = bar_state(last_bar, now)
    month_over = (last_bar.year, last_bar.month) < (today.year, today.month)
    last_final = bstate != "intraday" and (month_over or last_bar == last_session_of_month(last_bar.year, last_bar.month))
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
    dc = None
    warns = []
    if check:
        if local is None:
            tg = {d for d, _ in conf_me[-12:]} | {max(closes)}
            local = load_local_closes(tg)
        dc = data_check(closes, meta, now, state, conf_me, me, second, local)
        warns = list(dc["issues"])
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
        "bar_state": bstate,
        "levels": lv,
        "confirmed_levels": dict(_lines(cm), date=cd.isoformat()),
        "next_check": next_check(now),
        "target_weights": tw,
        "month_ends": [[d.isoformat(), round(c, 2)] for d, c in me[-12:]],
        "data_check": dc,
        "warnings": warns,
    }
    if prov is not None:
        data["provisional_month"] = prov[0].strftime("%Y-%m")
    stamp(data, now, [
        ("prices", "Yahoo Finance chart API v8 (query1), QQQ daily plain close (not adjclose); live = meta.regularMarketPrice",
         f"{last_bar.isoformat()} close ({bstate}); clock {data['clock_et']} ET",
         ["as_of", "clock_et", "qqq_last_close", "qqq_live", "bar_state"]),
        ("state", "Saber 1 rule (LOCKED_MODELS.md) replayed from 2000-02 over Yahoo QQQ month-end price closes",
         f"confirmed at month-end {cd.isoformat()}; as-if {last_bar.isoformat()}",
         ["state", "state_date", "state_changed_at_last_month_end", "state_asif", "provisional", "asif_differs",
          "provisional_month", "target_weights"]),
        ("levels", "same series: 12 month-end closes, current month included (provisional until the month's last session closes)",
         f"{last_bar.isoformat()} close", ["levels", "confirmed_levels", "month_ends"]),
        ("calendar", "computed NYSE calendar (standard holidays and early closes; ad-hoc closures not known)",
         f"{data['clock_et']} ET", ["next_check"]),
        ("data_check", "Yahoo query2, Nasdaq.com historical, Mosaic local QQQ files (see data_check.sources)",
         f"{last_bar.isoformat()} / month-ends {', '.join(d.isoformat() for d, _ in conf_me[-3:])}",
         ["data_check", "warnings"]),
    ])
    data["_closes"] = closes  # stripped before emit
    return data


META_KEYS = ("retrieved_utc", "sources")


def stamp(data, now, groups):
    """Add retrieved_utc and a `sources` map: group -> {source, as_of, fields}. Every output key belongs to a group."""
    data["retrieved_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    src = data.setdefault("sources", {})
    for name, source, as_of, fields in groups:
        src[name] = {"source": source, "as_of": as_of, "fields": [f for f in fields if f in data]}
    return data


def unstamped_keys(data):
    covered = {f for g in data.get("sources", {}).values() for f in g["fields"]}
    return sorted(k for k in data if k not in covered and k not in META_KEYS and not k.startswith("_"))


def source_line(d, what, as_of):
    """Closing line for text output: 'Source: <what> | as of <as_of> | retrieved <utc>'. Full per-group detail is in --json."""
    return f"Source: {what} | as of {as_of} | retrieved {d['retrieved_utc']}"


# ---------------------------------------------------------------- holdings (optional, local, never committed)
def load_holdings():
    if not HOLDINGS_FILE.exists():
        return None
    try:
        raw = json.loads(HOLDINGS_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as e:
        raise MTError(f"cannot read {HOLDINGS_FILE}: {e}")
    return raw


def holdings_status(s1, raw, price_fn=None):
    """Live P&L and drift vs the S1 target weights. raw = {"QQQ": sh, "QLD": sh, "cost": {"QQQ": usd, ...}, "cash": usd}.
    cost values are TOTAL USD cost basis per ticker (shares x avg price). QQQM counts as QQQ-equivalent."""
    cost = raw.get("cost") or {}
    price_fn = price_fn or last_price
    pos, total = [], 0.0
    for k, v in raw.items():
        if k in ("cost", "cash", "tbill", "note") or isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        tkr = k.upper()
        px = s1["qqq_live"] if tkr == "QQQ" else price_fn(tkr)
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
    grp["TBILL"] = cash
    for t in ("QQQ", "QLD", "TBILL"):
        w = grp[t] / total
        diff = w - tw[t]
        drift.append({"bucket": t, "weight_pct": round(w * 100, 2), "target_pct": round(tw[t] * 100, 2),
                      "drift_pts": round(diff * 100, 2), "trade_usd": round(-diff * total, 2),
                      "outside_1pct_band": abs(diff) - BAND > EPS})
    spent = sum(p["cost"] for p in pos if p["cost"])
    all_cost = all(p["cost"] for p in pos)
    out = {
        "state_target": s1["state"], "positions": pos, "cash_usd": round(cash, 2), "sleeve_value": round(total, 2),
        "drift": drift, "cost_basis": round(spent, 2) if all_cost else None,
        "pnl_total": round(sum(p["value"] for p in pos) - spent, 2) if all_cost else None,
        "pnl_total_pct": round((sum(p["value"] for p in pos) / spent - 1) * 100, 2) if all_cost and spent else None,
        "cost_note": "cost = total USD basis per ticker; drift = actual weight minus target; trade_usd > 0 means buy",
        "prices_as_of": s1["clock_et"] + " ET",
    }
    if s1["state"] == "OUT" and (grp["QQQ"] or grp["QLD"]):
        out["action_hint"] = "S1 is OUT: target is 100% T-bills"
    return out


# ---------------------------------------------------------------- s1 render / command
def inpackage_reference(s1, closes=None):
    """Reference S1 computed in-package when saber_signal.py is not installed (any machine without the Mosaic folder).
    Independent of compute_s1: different Yahoo host (query2), its own month-end grouping and state machine written from
    the LOCKED rule (OUT at -20% from the 12-month month-end high; back IN above the 10-month average)."""
    try:
        if closes is None:
            closes, _ = fetch_daily("QQQ", "1999-01-01", 180, base=YF2)
    except Exception as e:  # network / parse
        return {"ok": None, "msg": f"in-package reference could not fetch Yahoo query2: {str(e)[:100]}"}
    last = {}
    for d in sorted(closes):
        last[(d.year, d.month)] = d          # last session present per month
    ends = [(last[k], closes[last[k]]) for k in sorted(last)]
    vals, state = [], None
    for _d, c in ends:
        vals.append(c)
        if len(vals) < 12:
            continue
        hi, avg = max(vals[-12:]), sum(vals[-10:]) / 10.0
        dd = c / hi - 1.0
        if state is None:
            state = "OUT" if (dd <= OUT_DD + EPS and c <= avg) else "IN"
        elif state == "IN":
            state = "OUT" if dd <= OUT_DD + EPS else "IN"
        else:
            state = "IN" if c > avg else "OUT"
    if state is None:
        return {"ok": None, "msg": "in-package reference: fewer than 12 month-end closes"}
    lv = s1["levels"]
    r = {"state": state, "date": ends[-1][0].isoformat(), "hi12": f"{hi:.2f}", "avg10": f"{avg:.2f}"}
    ok = (state == s1["state_asif"] and r["date"] == s1["as_of"]
          and abs(hi - lv["hi12"]) < TOL and abs(avg - lv["reentry_line"]) < TOL)
    return {"ok": ok, "kind": "in-package (Yahoo query2, independent month-end replay)", "reference": r,
            "mine": {"state": s1["state_asif"], "date": s1["as_of"], "hi12": lv["hi12"], "avg10": lv["reentry_line"]}}


def verify_reference(s1):
    """Run the reference saber_signal.py (if present) and compare. Returns dict."""
    ref = home() / "model01/saber_live/saber_signal.py"
    if not ref.exists():
        return inpackage_reference(s1)
    try:
        out = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ref), "--no-xcheck"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=120).stdout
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


def holdings_group(s1):
    try:
        mt = dt.datetime.fromtimestamp(HOLDINGS_FILE.stat().st_mtime).strftime("%Y-%m-%d")
    except OSError:
        mt = "?"
    return ("holdings", f"{HOLDINGS_FILE} (user file, modified {mt}) x Yahoo last price (QQQ: chart meta)",
            f"prices {s1['clock_et']} ET", ["holdings"])


def cmd_s1(a):
    s1 = compute_s1(a.fresh)
    s1.pop("_closes")
    groups = []
    if a.holdings:
        raw = load_holdings()
        if raw is None:
            s1["holdings"] = None
            s1["warnings"].append(f"--holdings: {HOLDINGS_FILE} not found (create it: "
                                  '{"QQQ": shares, "QLD": shares, "cost": {"QQQ": usd_total, "QLD": usd_total}})')
        else:
            s1["holdings"] = holdings_status(s1, raw)
            groups.append(holdings_group(s1))
    if a.verify:
        s1["verify"] = verify_reference(s1)
        groups.append(("verify", "model01/saber_live/saber_signal.py run with -I --no-xcheck (reference implementation)",
                       f"{s1['as_of']} close", ["verify"]))
    if groups:
        stamp(s1, None, groups)
    emit(a, s1, render_s1)


def render_s1(d):
    lv, nc = d["levels"], d["next_check"]
    header(f"S1 (Saber 1)  {d['clock_et']} ET")
    dc = d.get("data_check")
    if dc:
        if dc["status"] in ("FAIL", "WARN"):
            for i in dc["issues"]:
                print(f"!! DATA CHECK {i}")
        else:
            print(dc["message"])
    for w in d["warnings"]:
        if not dc or w not in dc["issues"]:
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
    print(f"EXIT line    {lv['exit_line']:.2f}  (month-end close <= 0.80 x high)")
    for ln in basis_lines(line_bases(d), "exit"):
        print(f"  {ln}")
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
            if x["bucket"] == "TBILL" and not x["target_pct"] and not x["outside_1pct_band"]:
                continue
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
            print(f"verify vs {'in-package reference' if v.get('kind') else 'saber_signal.py'}: {'MATCH' if v['ok'] else 'MISMATCH'}  "
                  f"(ref {r['state']} {r['date']} hi {r['hi12']} avg {r['avg10']}; mine {v['mine']['state']} "
                  f"{v['mine']['date']} hi {v['mine']['hi12']:.2f} avg {v['mine']['avg10']:.2f})")
    extra = ("; user holdings file" if d.get("holdings") else "") + ("; saber_signal.py" if v else "")
    print(source_line(d, "Yahoo Finance chart API (QQQ plain close), checked vs Nasdaq.com / Yahoo query2 / Mosaic local files; "
                         "Saber 1 rule, LOCKED_MODELS.md" + extra,
                      f"{d['as_of']} close ({d['bar_state']} bar), state confirmed {d['state_date']}, clock {d['clock_et']} ET"))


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
    with open(p, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh)), p


def due_checks(now):
    """[(sub_offset_p, date)] acting check dates that should already be in the ledger, for months Nov 2026..current
    month (the ledger acts from 2026-11; October sub-account points do not trade). A date counts as due only once the
    calendar day has passed (rows are written after the close, in the evening), so the check day itself is not stale."""
    today = now.date()
    out = []
    for y, m, me in month_checks((2026, 11), (today.year, today.month)):
        for p in (0, 4, 8, 12, 16):
            d = add_sessions(me, p)
            if d < today:
                out.append((p, d))
    return out


def _sub_offset(sid, tranched):
    return int(re.sub(r"\D", "", sid) or 0) if tranched else 0


def compute_arms(want=None, now=None, path=None):
    now = now or now_et()
    if path is None:
        rows, path = read_ledger()
    else:
        with open(path, newline="", encoding="utf-8-sig") as fh:
            rows = list(csv.DictReader(fh))
    if rows is None:
        d = {"ledger": str(path), "available": False,
             "message": f"arms ledger not found at {path} (set MOSAIC_HOME to the Mosaic folder)"}
        stamp(d, now, [("arms", f"Mosaic arms ledger {path} (missing)", "n/a", ["ledger", "available", "message"])])
        return d
    mtime = dt.datetime.fromtimestamp(Path(path).stat().st_mtime)
    ids = {}
    for r in rows:
        ids.setdefault(r["arm"], []).append(r)
    due = due_checks(now)
    arms = {}
    for aid, rs in ids.items():
        m = re.match(r"^([A-I])(\d*)$", aid)
        if m:
            arms.setdefault(m.group(1), {})[aid] = rs
    a_first = ids.get("A", [{}])[0]
    qqq_open = _f(a_first.get("qqq_open_fill"))
    start_date = min((r["fill_date"] for r in rows if r.get("fill_date")), default=None)
    a_cost = _f(a_first.get("cost_paid"))
    entry_cost = (a_cost / ARM_START.get("A", 100000.0)) if a_cost is not None else 0.001
    no_div = all(not (r.get("div_received") or "").strip() and not (r.get("tax_paid_cum") or "").strip() for r in rows)
    res = []
    for letter in sorted(arms):
        if want and letter != want:
            continue
        subs = arms[letter]
        tranched = len(subs) > 1
        latest = {sid: rs[-1] for sid, rs in subs.items()}
        newest = max(r["check_date"] for r in latest.values())
        fresh = {sid: r for sid, r in latest.items() if r["check_date"] == newest}
        eq = [e for e in (_f(r["equity_close"]) for r in fresh.values()) if e is not None]
        start = ARM_START.get(letter, 100000.0)
        e = sum(eq) / len(eq) if eq else None
        ref = next(iter(fresh.values()))
        qqq_end = _f(ref.get("qqq_close"))
        ret = (e / start - 1) * 100 if e else None
        q_price = (qqq_end / qqq_open - 1) * 100 if qqq_open and qqq_end else None
        q_same = ((1 - entry_cost) * qqq_end / qqq_open - 1) * 100 if qqq_open and qqq_end else None
        behind, expected = [], None
        for sid, rs in subs.items():
            need = [d for (pp, d) in due if pp == _sub_offset(sid, tranched)]
            if need:
                exp = max(need)
                expected = max(expected, exp) if expected else exp
                if rs[-1]["check_date"] < exp.isoformat():
                    gap = sessions_between(dt.date.fromisoformat(rs[-1]["check_date"]), exp)
                    behind.append(f"{sid}: last row {rs[-1]['check_date']}, expected {exp.isoformat()} ({gap} session(s) behind)")
        pending = sorted(sid for sid, r in latest.items()
                         if r["action"].startswith("CHECK") and r["fill_date"] and r["fill_date"] < now.date().isoformat())
        pre_fill = ref["action"].startswith("CHECK")
        basis = ("pre-fill" if pre_fill else "post-fill") + " close mark" + (", price-only" if no_div else "")
        res.append({
            "arm": letter, "name": ARM_NAMES.get(letter, ""), "subaccounts": len(subs), "subs_at_latest": len(fresh),
            "latest_check": newest, "mark_date": newest, "state": ref["b1_state_new"], "latest_action": ref["action"],
            "number_basis": basis, "pre_fill": pre_fill,
            "expected_check": expected.isoformat() if expected else None, "stale": bool(behind),
            "equity_usd": round(e, 2) if e else None, "start_usd": start, "start_date": start_date,
            "since_inception_pct": round(ret, 2) if ret is not None else None,
            "qqq_since_inception_pct": round(q_same, 2) if q_same is not None else None,
            "qqq_price_only_pct": round(q_price, 2) if q_price is not None else None,
            "excess_vs_qqq_pt": round(ret - q_same, 2) + 0.0 if ret is not None and q_same is not None else None,
            "w_qld_pct": round(_f(ref["w_qld_actual"]) * 100, 1) if _f(ref.get("w_qld_actual")) is not None else None,
            "gross": _f(ref.get("gross_exposure")),
            "behind": behind, "fills_unlogged": pending,
            "rows": [{k: r.get(k) for k in ("check_date", "fill_date", "arm", "b1_state_new", "action", "equity_close",
                                            "w_qld_actual", "gross_exposure", "shares_qld", "shares_qqq", "cash_tbill")}
                     for sid in sorted(subs, key=lambda z: (len(z), z)) for r in subs[sid]] if want else None,
        })
    if want and not res:
        raise MTError(f"no arm {want!r} in the ledger (arms are A-I)")
    newest_all = max((r["check_date"] for r in rows), default=None)
    notes = []
    stale = [x for x in res if x["stale"]]
    if stale:
        notes.append("LEDGER STALE: " + "; ".join(b for x in stale for b in x["behind"][:2])
                     + ". Numbers below are the last logged marks, not today's")
    if any(x["fills_unlogged"] for x in res):
        notes.append("check rows exist but the post-fill row is not logged yet (equity is the pre-fill close mark "
                     f"of {newest_all}; the orders fill at the next open)")
    if any(x["subaccounts"] > 1 and x["subs_at_latest"] < x["subaccounts"] for x in res):
        notes.append("tranched arms D/F/G/H: only sub-accounts checked on the latest date are used for equity "
                     "(others check on later sessions p=4/8/12/16)")
    other = {}
    for key, rel in (("forward_c3", "model01/forward_c3/log.md"), ("ndx_adds", "model01/forward_ndx_adds/log.csv")):
        pp = home() / rel
        if pp.exists():
            try:
                last = [ln for ln in pp.read_text(encoding="utf-8-sig").splitlines() if ln.strip()][-1]
            except OSError:
                last = ""
            other[key] = {"path": str(pp), "last_line": last[:220],
                          "modified": dt.datetime.fromtimestamp(pp.stat().st_mtime).strftime("%Y-%m-%d")}
    exp_all = max((x["expected_check"] for x in res if x["expected_check"]), default=None)
    out = {
        "available": True, "ledger": str(path), "ledger_modified": mtime.strftime("%Y-%m-%d %H:%M"),
        "ledger_age_days": (now - mtime).days, "latest_check": newest_all, "expected_latest_check": exp_all,
        "ledger_status": "STALE" if stale else "on schedule",
        "clock_et": now.strftime("%Y-%m-%d %H:%M"),
        "start_date": start_date, "qqq_open_2026_11_02": qqq_open,
        "basis": {
            "start_date": start_date,
            "start_event": "initial paper buy at the start_date open fill (10 bp cost), logged in the first ledger rows",
            "start_capital_usd": {"A-H": 100000.0, "I": 10000.0},
            "arm_return": "since_inception_pct = equity_close at the arm's mark_date close / start capital - 1 "
                          "(equity as logged; tranched arms: mean of sub-accounts checked on the latest date)",
            "qqq_same_basis": (f"qqq_since_inception_pct = (1 - {entry_cost * 1e4:.1f} bp entry cost) x QQQ close on the arm's "
                               f"mark_date / QQQ open fill on {start_date} ({qqq_open}) - 1; identical construction to arm A"),
            "qqq_price_only": "qqq_price_only_pct = same prices, no entry cost",
            "excess_vs_qqq_pt": "since_inception_pct - qqq_since_inception_pct (percentage points)",
            "distributions_taxes": "none logged yet: figures are price-only (no dividends, no tax)" if no_div
                                   else "ledger contains distributions or tax rows",
        },
        "arms": res, "notes": notes, "other_logs": other,
    }
    stamp(out, now, [
        ("arms", f"Mosaic arms ledger {path} (written by Model Testing 3); modified {mtime.strftime('%Y-%m-%d %H:%M')}",
         f"latest check row {newest_all}; expected {exp_all}",
         ["available", "ledger", "ledger_modified", "ledger_age_days", "latest_check", "expected_latest_check",
          "ledger_status", "arms", "notes", "start_date"]),
        ("benchmark", "QQQ opening fill and check-date closes as recorded in the ledger rows (not live prices)",
         f"start {start_date} open; marks at each arm's mark_date", ["qqq_open_2026_11_02", "basis"]),
        ("schedule", "computed NYSE calendar: checks p=0 and p=4/8/12/16 sessions after each month-end",
         f"{now.strftime('%Y-%m-%d %H:%M')} ET", ["clock_et"]),
        ("other_logs", "last line of model01/forward_c3/log.md and forward_ndx_adds/log.csv", "file modified dates in the entries",
         ["other_logs"]),
    ])
    return out


def cmd_arms(a):
    want = a.arm.upper() if a.arm else None
    if want and not re.match(r"^[A-I]$", want):
        raise MTError("ARM must be a letter A-I")
    emit(a, compute_arms(want), render_arms)


def render_arms(d):
    if not d["available"]:
        print(d["message"])
        print(source_line(d, d["ledger"] + " (missing)", "n/a"))
        return
    header(f"Paper arms A-I  (ledger {d['ledger']})")
    print(f"ledger modified {d['ledger_modified']} ({d['ledger_age_days']}d ago); latest check row {d['latest_check']}; "
          f"expected by now {d['expected_latest_check']}; status {d['ledger_status']}")
    rows = [{"arm": x["arm"], "name": x["name"], "chk": x["latest_check"] + (" STALE" if x["stale"] else ""),
             "st": x["state"], "eq": fmt_num(x["equity_usd"], 0), "ret": fmt_pct(x["since_inception_pct"]),
             "qqq": fmt_pct(x["qqq_since_inception_pct"]), "ex": fmt_pct(x["excess_vs_qqq_pt"]),
             "gross": f"{x['w_qld_pct']:.1f}%" if x["w_qld_pct"] is not None else "-",
             "subs": f"{x['subs_at_latest']}/{x['subaccounts']}" if x["subaccounts"] > 1 else "-",
             "basis": x["number_basis"]}
            for x in d["arms"]]
    table(rows, [("arm", "arm"), ("name", "model"), ("chk", "mark date"), ("st", "state"), ("eq", "equity"),
                 ("ret", f"since {d['start_date']}"), ("qqq", "QQQ same basis"), ("ex", "vs QQQ"), ("gross", "QLD wt"),
                 ("subs", "subs"), ("basis", "number basis")],
          right=("eq", "ret", "qqq", "ex", "gross"))
    for x in d["arms"]:
        if x["rows"]:
            header(f"Arm {x['arm']} ledger rows")
            table([{"d": r["check_date"], "f": r["fill_date"], "a": r["arm"], "s": r["b1_state_new"],
                    "eq": r["equity_close"], "w": r["w_qld_actual"], "g": r["gross_exposure"],
                    "act": (r["action"] or "")[:70]} for r in x["rows"]],
                  [("d", "check"), ("f", "fill"), ("a", "id"), ("s", "state"), ("eq", "equity"), ("w", "w_qld"),
                   ("g", "gross"), ("act", "action")], right=("eq", "w", "g"))
    b = d["basis"]
    print("Basis:")
    print(f"  start {b['start_date']}: {b['start_event']}; capital $100,000 per arm A-H, $10,000 arm I")
    print(f"  arm %: {b['arm_return']}")
    print(f"  QQQ same basis: {b['qqq_same_basis']}")
    print(f"  QQQ price-only (no entry cost): " + ", ".join(sorted({f"{x['qqq_price_only_pct']:+.2f}% to {x['mark_date']}" for x in d['arms'] if x['qqq_price_only_pct'] is not None})))
    print(f"  {b['distributions_taxes']}")
    for n in d["notes"]:
        print(f"{'!! ' if n.startswith('LEDGER STALE') else 'NOTE: '}{n}")
    if not d["notes"]:
        print("ledger is on schedule.")
    for k, v in d["other_logs"].items():
        print(f"{k}: {v['last_line']}  [{v['modified']}]")
    print(source_line(d, f"{d['ledger']} (Mosaic arms ledger, modified {d['ledger_modified']}); QQQ marks as logged in it",
                      f"mark {d['latest_check']} close (expected {d['expected_latest_check']}), clock {d['clock_et']} ET"))


# ---------------------------------------------------------------- mosaic (morning view)
def cmd_mosaic(a):
    now = now_et()
    out = {"clock_et": now.strftime("%Y-%m-%d %H:%M"), "mosaic_home": str(home()),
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
        stamp(arms, now, [("arms", "Mosaic arms ledger (unreadable)", "n/a", ["available", "message"])])
    out["arms"] = arms
    out["docs"] = [{"title": t, "path": str(home() / rel), "exists": (home() / rel).exists()} for t, rel in DOCS]
    stamp(out, now, [
        ("s1", "nested: see s1.sources (Yahoo QQQ closes, cross-checked)", (out["s1"] or {}).get("as_of", "n/a"),
         ["s1", "s1_error"]),
        ("holdings", f"{HOLDINGS_FILE} (user file) x Yahoo last price", f"prices {out['clock_et']} ET",
         ["holdings", "holdings_error"]),
        ("arms", "nested: see arms.sources (Mosaic arms ledger)", arms.get("latest_check") or "n/a", ["arms"]),
        ("docs", f"paths under MOSAIC_HOME={home()}", out["clock_et"] + " ET",
         ["docs", "mosaic_home", "mosaic_home_exists", "clock_et"]),
    ])
    emit(a, out, render_mosaic)


def render_mosaic(d):
    header(f"MOSAIC  {d['clock_et']} ET")
    s = d["s1"]
    if s:
        lv, nc, dc = s["levels"], s["next_check"], s.get("data_check")
        asif = f", as-if {s['state_asif']}" if s["asif_differs"] else ""
        print(f"S1  {s['state']}{asif} | QQQ {lv['close']:.2f} ({s['as_of']}{', prov.' if s['provisional'] else ''}, {s['bar_state']}) "
              f"dd {fmt_pct(lv['dd_pct'])} | exit {lv['exit_line']:.2f} ({exit_tag(s)} above) | "
              f"re-entry {lv['reentry_line']:.2f} ({fmt_pct(lv['reentry_margin_pct'])}) | "
              f"next check {nc['weekday']} {nc['date']}, fill {nc['fill_weekday']} {nc['fill_date']}")
        if dc:
            if dc["status"] in ("FAIL", "WARN"):
                for i in dc["issues"]:
                    print(f"  !! DATA CHECK {i}")
            else:
                print(f"  {dc['message'].split(';')[0]}")
    else:
        print(f"S1  unavailable: {d.get('s1_error')}")
    h = d.get("holdings")
    if h:
        pl = (f"P&L {fmt_num(h['pnl_total'])} ({fmt_pct(h['pnl_total_pct'])})" if h["pnl_total"] is not None
              else "P&L n/a (no cost in holdings.json)")
        dr = ", ".join(f"{x['bucket']} {x['weight_pct']:.1f}% vs {x['target_pct']:.0f}%"
                       f"{' (REBALANCE >1%)' if x['outside_1pct_band'] else ''}" for x in h["drift"]
                       if x["bucket"] != "TBILL" or x["target_pct"] or x["outside_1pct_band"])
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
        flag = ar["ledger_status"].upper() if ar["ledger_status"] == "STALE" else "on schedule"
        if any(x["fills_unlogged"] for x in ar["arms"]):
            flag += ", post-fill rows pending"
        basis = ar["arms"][0]["number_basis"] if ar["arms"] else ""
        print(f"ARMS since {ar['start_date']} ({basis}, mark {ar['latest_check']}; QQQ same basis {fmt_pct(q, 1)}): "
              + " ".join(r(k) for k in "ABCDEFGHI") + f" | ledger {flag}, file {ar['ledger_age_days']}d old")
        for n in ar["notes"]:
            print(f"  {'!! ' if n.startswith('LEDGER STALE') else 'note: '}{n}")
    else:
        print(f"ARMS {ar.get('message')}")
    print("DOCS")
    for x in d["docs"]:
        print(f"  {x['title']:<26} {x['path']}{'' if x['exists'] else '  (missing)'}")
    if not d["mosaic_home_exists"]:
        print(f"  (Mosaic folder {d['mosaic_home']} not found: set MOSAIC_HOME; S1 above is self-contained)")
    parts = []
    if s:
        parts.append("S1: Yahoo QQQ closes x Nasdaq.com/Yahoo q2/local cross-check, as of " + s["as_of"])
    if ar.get("available"):
        parts.append(f"arms: {ar['ledger']}, as of {ar['latest_check']}")
    print("Source: " + " | ".join(parts) + f" | retrieved {d['retrieved_utc']}")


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
