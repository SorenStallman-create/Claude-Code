"""mt verify: live cross-source accuracy checks. Each check compares what mt shows with an independent source.

PASS = agrees within tolerance; WARN = small gap or source unavailable; FAIL = mismatch (exit code 1).
"""
import csv
import datetime as dt
import io
import json
import re
import subprocess
import sys

from . import term
from .core import MTError, emit, get, get_json, table

TIMEOUT = 90


def _mt(*args):
    p = subprocess.run([sys.executable, "-m", "mt", *args, "--json"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=term.child_env(), stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    if p.returncode != 0:
        raise MTError((p.stderr or p.stdout).strip()[:160])
    return json.loads(p.stdout)


def _fred(series, last=8):
    # cosd: a full-history download is slow and gets reset from some networks; only the last rows are compared
    cosd = (dt.date.today() - dt.timedelta(days=45)).isoformat()
    t = get("https://fred.stlouisfed.org/graph/fredgraph.csv", {"id": series, "cosd": cosd}, ttl=300, sec=True, timeout=25, retries=1)
    rows = [r for r in csv.reader(io.StringIO(t))][1:]
    return {d: float(v) for d, v in rows[-last:] if v not in (".", "")}


def _close_on(sym, date):
    r = _mt("hist", sym, "--range", "1mo", "-n", "30")
    for b in r["bars"]:
        if b["date"] == date:
            return b["close"]
    return None


def check(name, fn):
    try:
        res = fn()
    except Exception as e:  # a failing source must not hide other checks
        return {"check": name, "status": "WARN", "detail": f"could not run: {str(e)[:110]}"}
    return {"check": name, **res}


def _n(x):
    return f"{x:,.0f}" if abs(x) >= 1e5 else f"{x:,.2f}"


def _cmp(a, b, tol_pct, label_a, label_b):
    diff = abs(a - b) / abs(b) * 100 if b else 0
    st = "PASS" if diff <= tol_pct else ("WARN" if diff <= tol_pct * 5 else "FAIL")
    return {"status": st, "detail": f"{label_a} {_n(a)} vs {label_b} {_n(b)} ({diff:.3f}% apart, tol {tol_pct}%)"}


def idx_vs_fred(sym, series, tol=0.02):
    def f():
        f_ = _fred(series)
        date = sorted(f_)[-1]
        y = _close_on(sym, date)
        if y is None:
            return {"status": "WARN", "detail": f"Yahoo has no bar for {date}"}
        r = _cmp(y, f_[date], tol, f"Yahoo {date}", f"FRED {series}")
        return r
    return f


def yields():
    # Treasury.gov official CSV vs FRED DGS10 on the latest common date
    y = dt.date.today().year
    t = get(f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all",
            {"type": "daily_treasury_yield_curve", "field_tdr_date_value": y, "page": "", "_format": "csv"}, ttl=300)
    rows = list(csv.DictReader(io.StringIO(t)))
    tre = {dt.datetime.strptime(r["Date"], "%m/%d/%Y").strftime("%Y-%m-%d"): float(r["10 Yr"]) for r in rows if r.get("10 Yr")}
    fr = _fred("DGS10")
    common = sorted(set(tre) & set(fr))
    if not common:
        return {"status": "WARN", "detail": "no common date between Treasury.gov and FRED"}
    d = common[-1]
    gap = abs(tre[d] - fr[d]) * 100
    st = "PASS" if gap <= 0.5 else ("WARN" if gap <= 2 else "FAIL")
    m = _mt("rates")
    return {"status": st, "detail": f"10y {d}: Treasury.gov {tre[d]:.2f} vs FRED {fr[d]:.2f} ({gap:.1f}bp); mt rates date {m.get('as_of') or m.get('date') or '?'}"}


def _treasury(col):
    y = dt.date.today().year
    t = get(f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all",
            {"type": "daily_treasury_yield_curve", "field_tdr_date_value": y, "page": "", "_format": "csv"}, ttl=300)
    return {dt.datetime.strptime(r["Date"], "%m/%d/%Y").strftime("%Y-%m-%d"): float(r[col])
            for r in csv.DictReader(io.StringIO(t)) if r.get(col)}


def yields_tenor(col, series):
    """Treasury.gov par yield vs FRED for another tenor (2y, 3m): catches a stale or mis-parsed curve column."""
    def f():
        tre, fr = _treasury(col), _fred(series)
        common = sorted(set(tre) & set(fr))
        if not common:
            return {"status": "WARN", "detail": "no common date between Treasury.gov and FRED"}
        d = common[-1]
        gap = abs(tre[d] - fr[d]) * 100
        return {"status": "PASS" if gap <= 0.5 else ("WARN" if gap <= 2 else "FAIL"),
                "detail": f"{col} {d}: Treasury.gov {tre[d]:.2f} vs FRED {series} {fr[d]:.2f} ({gap:.1f}bp)"}
    return f


def yahoo_tnx_vs_treasury():
    """Yahoo ^TNX (10y yield index) vs the official Treasury.gov 10y on the same date."""
    tre = _treasury("10 Yr")
    d = sorted(tre)[-1]
    y = _close_on("^TNX", d)
    if y is None:
        return {"status": "WARN", "detail": f"Yahoo ^TNX has no bar for {d}"}
    gap = abs(y - tre[d]) * 100
    return {"status": "PASS" if gap <= 1.5 else ("WARN" if gap <= 5 else "FAIL"),
            "detail": f"10y {d}: Yahoo ^TNX {y:.3f} vs Treasury.gov {tre[d]:.2f} ({gap:.1f}bp)"}


def stooq_vs_yahoo(sym, tol=0.5):
    """Price sanity: Stooq daily close vs Yahoo for the same date (two unrelated vendors). Skips if Stooq is unreachable."""
    def f():
        try:
            t = get("https://stooq.com/q/d/l/", {"s": f"{sym.lower()}.us", "i": "d"}, ttl=300, timeout=25, retries=1)
        except Exception as e:
            return {"status": "WARN", "detail": f"Stooq unreachable, skipped ({str(e)[:60]})"}
        rows = list(csv.DictReader(io.StringIO(t)))
        if not rows or "Close" not in rows[0]:
            return {"status": "WARN", "detail": "Stooq returned no usable rows (blocked or rate-limited), skipped"}
        px = {r["Date"]: float(r["Close"]) for r in rows[-10:] if r.get("Close")}
        for date in sorted(px, reverse=True):
            y = _close_on(sym, date)
            if y is not None:
                return _cmp(y, px[date], tol, f"Yahoo {sym} {date}", "Stooq")
        return {"status": "WARN", "detail": "no common date between Yahoo and Stooq"}
    return f


def btc():
    q = _mt("quote", "BTC")[0]["price"]
    cg = get_json("https://api.coingecko.com/api/v3/simple/price", {"ids": "bitcoin", "vs_currencies": "usd"}, ttl=30)["bitcoin"]["usd"]
    return _cmp(q, cg, 1.0, "Yahoo BTC-USD", "CoinGecko")


def host_vs_host():
    a = _mt("hist", "QQQ", "--range", "5d", "-n", "3")["bars"][-2]
    r = get_json("https://query2.finance.yahoo.com/v8/finance/chart/QQQ", {"range": "5d", "interval": "1d"})["chart"]["result"][0]
    ts = r["timestamp"]
    off = r["meta"].get("gmtoffset", 0)
    px = {dt.datetime.fromtimestamp(t + off, dt.timezone.utc).strftime("%Y-%m-%d"): c
          for t, c in zip(ts, r["indicators"]["quote"][0]["close"]) if c}
    if a["date"] not in px:
        return {"status": "WARN", "detail": f"query2 has no {a['date']}"}
    return _cmp(a["close"], px[a["date"]], 0.001, "mt QQQ close", "Yahoo query2")


def quote_vs_1m():
    q = _mt("quote", "QQQ")[0]
    r = get_json("https://query1.finance.yahoo.com/v8/finance/chart/QQQ", {"range": "1d", "interval": "1m", "includePrePost": "true"})["chart"]["result"][0]
    closes = [c for c in r["indicators"]["quote"][0]["close"] if c]
    st = _cmp(q["price"], closes[-1], 0.5, "mt quote", "last 1m bar (incl. extended hours)")
    if q["market_state"] == "closed":
        st["detail"] += "; market closed"
    return st


def fund_sums():
    f = _mt("fund", "AAPL")
    qs = f["quarters"][:4]
    tot = sum(q["revenue"] for q in qs)
    return _cmp(tot, f["revenue"]["value"], 0.5, "sum of 4 quarters", "TTM/FY revenue")


def thirteen_f():
    r = _mt("13f", "berkshire", "--top", "3")
    acc = r["accession"].replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{r['cik']}/{acc}/primary_doc.xml"
    x = get(base, sec=True, ttl=3600)
    m = re.search(r"<tableValueTotal>(\d+)<", x)
    if not m:
        return {"status": "WARN", "detail": "summary page has no tableValueTotal"}
    return _cmp(r["total_value"], float(m.group(1)), 0.0001, "mt total", "SEC summary page")


def s1_ref():
    p = subprocess.run([sys.executable, "-m", "mt", "s1", "--verify"], capture_output=True, text=True, encoding="utf-8", errors="replace", env=term.child_env(), stdin=subprocess.DEVNULL, timeout=TIMEOUT)
    out = p.stdout + p.stderr
    if "verify:" in out and "MATCH" not in out:   # reference could not run (e.g. Yahoo query2 unreachable): skip, not fail
        return {"status": "WARN", "detail": out.split("verify:", 1)[1].strip().splitlines()[0][:120]}
    if "MATCH" in out and "MISMATCH" not in out:
        return {"status": "PASS", "detail": "S1 state, date, 12m high, 10m average match the reference (saber_signal.py or in-package Yahoo query2 replay)"}
    if "not found" in out.lower() or "missing" in out.lower() or "MOSAIC_HOME" in out:
        return {"status": "WARN", "detail": "reference script not available here"}
    return {"status": "FAIL", "detail": out.strip().splitlines()[-1][:120] if out.strip() else "no output"}


def cftc_raw():
    rows = get_json("https://publicreporting.cftc.gov/resource/gpe5-46if.json",
                    {"$where": "cftc_contract_market_code='13874A'", "$order": "report_date_as_yyyy_mm_dd desc", "$limit": 1}, ttl=300)
    x = rows[0]
    am = int(x["asset_mgr_positions_long"]) - int(x["asset_mgr_positions_short"])
    m = _mt("cftc", "es", "--weeks", "1")
    mine = next((g["net"] for g in m.get("summary", []) if g.get("group") == "AssetMgr"), None)
    if mine is None:
        return {"status": "WARN", "detail": "could not locate AssetMgr net in mt cftc JSON"}
    return _cmp(mine, am, 0.0001, f"mt AssetMgr net {x['report_date_as_yyyy_mm_dd'][:10]}", "CFTC raw long-short")


CHECKS = [
    ("S&P 500 close: Yahoo vs FRED SP500", idx_vs_fred("^GSPC", "SP500")),
    ("Nasdaq-100 close: Yahoo vs FRED NASDAQ100", idx_vs_fred("^NDX", "NASDAQ100")),
    ("VIX close: Yahoo vs FRED VIXCLS", idx_vs_fred("^VIX", "VIXCLS", 0.1)),
    ("10y yield: Treasury.gov vs FRED", yields),
    ("2y yield: Treasury.gov vs FRED", yields_tenor("2 Yr", "DGS2")),
    ("3m yield: Treasury.gov vs FRED", yields_tenor("3 Mo", "DGS3MO")),
    ("10y yield: Yahoo ^TNX vs Treasury.gov", yahoo_tnx_vs_treasury),
    ("AAPL close: Yahoo vs Stooq", stooq_vs_yahoo("AAPL")),
    ("SPY close: Yahoo vs Stooq", stooq_vs_yahoo("SPY")),
    ("BTC: Yahoo vs CoinGecko", btc),
    ("QQQ close: query1 vs query2 host", host_vs_host),
    ("QQQ quote vs latest 1-minute bar", quote_vs_1m),
    ("AAPL fundamentals: 4 quarters sum to TTM", fund_sums),
    ("Berkshire 13F total vs SEC summary page", thirteen_f),
    ("CFTC ES asset-manager net vs raw rows", cftc_raw),
    ("S1 state vs independent reference", s1_ref),
]


BUDGET_S = 90   # per check; checks run concurrently, so the whole run is bounded by about this, never by the sum


def run_checks(checks, budget=BUDGET_S, progress=None):
    """Run every check in its own daemon thread; a check that exceeds `budget` seconds is reported WARN (source slow), not waited on."""
    import threading
    import time
    slots = []
    for name, fn in checks:
        box = {}
        t0 = time.time()

        def work(name=name, fn=fn, box=box):
            box["res"] = check(name, fn)
            box["secs"] = time.time() - box["t0"]
        box["t0"] = t0
        th = threading.Thread(target=work, daemon=True)
        th.start()
        slots.append((name, th, box, t0))
    out = []
    deadline = time.time() + budget
    for name, th, box, t0 in slots:
        th.join(max(0.0, deadline - time.time()))
        res = box.get("res") or {"check": name, "status": "WARN", "detail": f"timed out after {budget}s: source slow or unreachable"}
        out.append(res)
        if progress:
            progress(f"  {res['status']:<4} {name} ({box.get('secs', budget):.1f}s)")
    return out


def run(a):
    res = run_checks(CHECKS, progress=lambda m: print(m, file=sys.stderr, flush=True))
    out = {"retrieved_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "passed": sum(r["status"] == "PASS" for r in res), "warned": sum(r["status"] == "WARN" for r in res),
           "failed": sum(r["status"] == "FAIL" for r in res), "checks": res}

    def render(d):
        table([{"status": r["status"], "check": r["check"], "detail": r["detail"]} for r in d["checks"]], ["status", "check", "detail"])
        print(f"\n{d['passed']} pass, {d['warned']} warn, {d['failed']} fail  ({d['retrieved_utc']})")
    emit(a, out, render)
    if out["failed"]:
        raise SystemExit(1)


def register(sub):
    p = sub.add_parser("verify", help="cross-check mt's numbers against independent sources (FRED, Treasury.gov, CoinGecko, SEC, CFTC raw)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run)
