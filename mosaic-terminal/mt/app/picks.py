"""Picks: the weekly pick ledger (picker-2026-12-11/picks.csv: pick_date,ticker,why) scored like ledger.py.
Entry = close of pick_date, equal weight, scored at +5 and +10 trading days vs QQQ and SPY. Paper only, never advice.
Source order: $MOSAIC_HOME/picker-2026-12-11/picks.csv, the live feed (cached 6h in the data dir), the bundled copy, an embedded seed."""
import csv
import datetime as dt
import io
import math
import statistics as st
import time
from pathlib import Path

from mt import core, market, paths
from mt.core import MTError

from . import picks_seed, project

REL = "picker-2026-12-11/picks.csv"
BUNDLED = Path(__file__).parent / "data" / "picks.csv"
FEED_URL = "https://raw.githubusercontent.com/sorenstallman-create/claude-code/claude/picks-data/picks-data/picks.csv"
FEED_TIMEOUT = 6
CACHE_NAME = "picks_feed.csv"
CACHE_TTL = 6 * 3600
HEADER = ["pick_date", "ticker", "why"]
HORIZONS = (5, 10)
BENCH = ("QQQ", "SPY")
MIN_BATCHES = 12
EVIDENCE = "UNPROVEN: paper only until >=12 weekly batches with mean excess vs QQQ > 0 and t > 2"


def split_why(text):
    """'... Risk: x' -> (why, risk). risk is '' when absent."""
    t = (text or "").strip()
    i = t.find("Risk:")
    if i < 0:
        return t, ""
    return t[:i].strip(), t[i + len("Risk:"):].strip()


def parse(text):
    """CSV text -> [{pick_date, ticker, why, risk}] in file order; bad rows skipped."""
    text = (text or "").lstrip("\ufeff")   # Excel / Notepad write a BOM
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        d, s = (r.get("pick_date") or "").strip(), (r.get("ticker") or "").strip().upper()
        try:
            dt.date.fromisoformat(d)
        except ValueError:
            continue
        if not s:
            continue
        why, risk = split_why(r.get("why"))
        out.append({"pick_date": d, "ticker": s, "why": why, "risk": risk})
    return out


def _fetch_feed():
    """Raw text of the live picks feed (shared mt.core HTTP helper: browser UA, no new dependency)."""
    return core.get(FEED_URL, timeout=FEED_TIMEOUT, retries=0)


def feed_valid(text):
    """parse() must yield >=1 row and the text must carry the picks.csv header."""
    t = (text or "").lstrip("\ufeff")
    head = [h.strip() for h in t.split("\n", 1)[0].split(",")]
    return head[:3] == HEADER and bool(parse(t))


def _cache_path():
    return paths.data_dir() / CACHE_NAME


def _read_cache():
    """-> (text, age_seconds) of a valid cache file, else (None, None)."""
    try:
        p = _cache_path()
        text = p.read_text(encoding="utf-8-sig")
        return (text, time.time() - p.stat().st_mtime) if feed_valid(text) else (None, None)
    except (OSError, UnicodeError):
        return None, None


def _from_feed(warns):
    """-> (rows, origin) from the live feed / its cache, or (None, None) when unreachable."""
    text, age = _read_cache()
    if text is not None and age < CACHE_TTL:
        return parse(text), "cached"
    try:
        live = _fetch_feed()
        if not isinstance(live, str):
            live = live.decode("utf-8-sig")
        if not feed_valid(live):
            raise ValueError("feed did not validate")
    except (MTError, OSError, ValueError, UnicodeError):
        if text is not None:
            return parse(text), "cached"
        return None, None
    try:
        paths.atomic_write_text(_cache_path(), live.lstrip("\ufeff"))
    except OSError:
        pass
    return parse(live), "live"


def load():
    """-> (rows, origin, warnings). origin: project | live | cached | bundled | seed. Never raises, never empty."""
    warns = []
    try:
        p = project.safe_file(REL)
        if p is not None:
            text, trunc = project.read_capped(p)
            if trunc:
                warns.append("picks.csv truncated at size cap")
            return parse(text), "project", warns
    except OSError as e:
        warns.append(f"MOSAIC_HOME picks unreadable ({e}); trying live feed")
    rows, origin = _from_feed(warns)
    if rows:
        return rows, origin, warns
    note = "live picks feed unreachable; showing "
    try:
        rows = parse(BUNDLED.read_text(encoding="utf-8-sig"))
        if rows:
            return rows, "bundled", warns + [note + "the bundled copy"]
    except (OSError, UnicodeError):
        pass
    return parse(picks_seed.SEED_CSV), "seed", warns + [note + "the built-in seed copy"]


def group(rows):
    """-> [(pick_date, [rows])] newest first."""
    by = {}
    for r in rows:
        by.setdefault(r["pick_date"], []).append(r)
    return sorted(by.items(), reverse=True)


def add_bdays(date, n):
    d = dt.date.fromisoformat(date)
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d.isoformat()


def horizon_ret(closes, d, h):
    """closes {date: close}. -> return from close on d to the close h trading days later, or None (not matured / no data)."""
    ds = sorted(x for x, c in closes.items() if c is not None)
    if d not in closes or closes[d] is None or d not in ds:
        return None
    i = ds.index(d)
    if i + h >= len(ds):
        return None
    return closes[ds[i + h]] / closes[d] - 1


def score_batch(date, tickers, prices):
    """prices {sym: {date: close}} incl. QQQ, SPY. -> {h: {status, ...}} with percent numbers; 'pending' + maturity date when unmatured."""
    out = {}
    for h in HORIZONS:
        rets = [horizon_ret(prices.get(s) or {}, date, h) for s in tickers]
        bench = {b: horizon_ret(prices.get(b) or {}, date, h) for b in BENCH}
        ok = [r for r in rets if r is not None]
        if not ok or len(ok) < len(tickers) or any(v is None for v in bench.values()):
            out[h] = {"status": "pending", "matures": add_bdays(date, h)}
            continue
        a = st.mean(ok)
        out[h] = {"status": "matured", "n": len(ok), "picks_pct": round(a * 100, 2), "qqq_pct": round(bench["QQQ"] * 100, 2),
                  "spy_pct": round(bench["SPY"] * 100, 2), "excess_qqq_pts": round((a - bench["QQQ"]) * 100, 2),
                  "excess_spy_pts": round((a - bench["SPY"]) * 100, 2)}
    return out


def evidence(batch_scores):
    """batch_scores: [{h: result}] -> {h: {matured, mean_excess_qqq_pts, t}} plus the fixed caveat."""
    s = {}
    for h in HORIZONS:
        ex = [b[h]["excess_qqq_pts"] for b in batch_scores if b.get(h, {}).get("status") == "matured"]
        t = None
        if len(ex) >= 2:
            sd = st.stdev(ex)
            t = round(st.mean(ex) / (sd / math.sqrt(len(ex))), 2) if sd > 0 else None
        s[h] = {"matured": len(ex), "mean_excess_qqq_pts": round(st.mean(ex), 2) if ex else None, "t": t}
    return {"horizons": {str(h): v for h, v in s.items()}, "min_batches": MIN_BATCHES, "line": EVIDENCE}


def since_entry(closes, date, last_close):
    c = (closes or {}).get(date)
    return None if not c or last_close is None else round((last_close / c - 1) * 100, 2)


def _closes(sym, warns):
    try:
        _, b = market.bars(sym, "1y", "1d", ttl=600)
    except MTError as e:
        warns.append(f"{sym}: no price data ({e})")
        return {}
    return {x["t"].strftime("%Y-%m-%d"): x["c"] for x in b}


def build(prices=None):
    """Whole payload. prices (tests): {sym: {date: close}}; else fetched via mt.market (fail soft, warnings)."""
    rows, origin, warns = load()
    batches = group(rows)
    syms = sorted({r["ticker"] for r in rows} | set(BENCH))
    if prices is None:
        prices = {s: _closes(s, warns) for s in syms}
    last = {s: (c[max(c)] if c else None) for s, c in prices.items()}
    asof = max((max(c) for c in prices.values() if c), default=None)
    out_b, scores = [], []
    for date, rs in batches:
        sc = score_batch(date, [r["ticker"] for r in rs], prices)
        scores.append(sc)
        qq, sp = since_entry(prices.get("QQQ"), date, last.get("QQQ")), since_entry(prices.get("SPY"), date, last.get("SPY"))
        picks = []
        for r in rs:
            ret = since_entry(prices.get(r["ticker"]), date, last.get(r["ticker"]))
            picks.append({**r, "price": None if last.get(r["ticker"]) is None else round(last[r["ticker"]], 2), "ret_pct": ret,
                          "vs_qqq_pts": None if ret is None or qq is None else round(ret - qq, 2),
                          "status": "NO DATA" if ret is None else ("AHEAD" if ret > qq else "BEHIND" if ret < qq else "LEVEL") if qq is not None else "NO DATA"})
        rets = [p["ret_pct"] for p in picks if p["ret_pct"] is not None]
        out_b.append({"pick_date": date, "latest": date == batches[0][0], "picks": picks, "qqq_pct": qq, "spy_pct": sp,
                      "avg_pct": round(st.mean(rets), 2) if rets else None,
                      "score": {str(h): v for h, v in sc.items()}})
    return {"batches": out_b, "evidence": evidence(scores), "caveat": EVIDENCE, "origin": origin, "as_of": asof, "warnings": warns,
            "source": "Yahoo Finance daily closes (entry = close of pick date; not dividend-adjusted)", "rule": __doc__.splitlines()[1]}
