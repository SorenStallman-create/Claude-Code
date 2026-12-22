"""Prices: quote, hist, chart, tech, search, watch. Data: Yahoo chart API (keyless)."""
import datetime as dt
import time
import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import chartkit, core, equibles, paths, term
from .core import MTError, color_enabled, emit, fmt_num, fmt_pct, get_json, header, table

YF = "https://query1.finance.yahoo.com/v8/finance/chart/{}"
SRC = "Yahoo Finance chart API (unofficial; can be delayed ~15 min for some venues)"
CONFIG = paths.config_dir()
WATCH_FILE = CONFIG / "watchlist.json"
DEFAULT_WATCH = ["SPY", "QQQ", "QLD", "^VIX", "NVDA", "AAPL", "MSFT"]


# company names and common typos -> Yahoo ticker (typed or stored in a watchlist); only exact matches are rewritten
NAME_ALIASES = {
    "VISA": "V", "MASTERCARD": "MA", "GOOGLE": "GOOGL", "ALPHABET": "GOOGL", "FACEBOOK": "META", "BERKSHIRE": "BRK-B",
    "BRKB": "BRK-B", "NETFLIX": "NFLX", "TESLA": "TSLA", "AMAZON": "AMZN", "APPLE": "AAPL", "MICROSOFT": "MSFT",
    "NVIDIA": "NVDA", "WALMART": "WMT", "DISNEY": "DIS", "INTEL": "INTC", "JPMORGAN": "JPM", "COKE": "KO",
    "COCACOLA": "KO", "MCDONALDS": "MCD", "EXXON": "XOM", "CHEVRON": "CVX", "BOEING": "BA", "PAYPAL": "PYPL",
    "SMP": "SPY", "ORACLE": "ORCL", "SALESFORCE": "CRM", "ADOBE": "ADBE", "BROADCOM": "AVGO", "AIRBNB": "ABNB",
    "PALANTIR": "PLTR", "SHOPIFY": "SHOP", "SPOTIFY": "SPOT", "STARBUCKS": "SBUX", "NIKE": "NKE", "COSTCO": "COST",
    "PEPSI": "PEP", "PEPSICO": "PEP", "PFIZER": "PFE", "JOHNSON&JOHNSON": "JNJ", "PROCTERGAMBLE": "PG", "HOMEDEPOT": "HD",
    "GOLDMANSACHS": "GS", "GOLDMAN": "GS", "MORGANSTANLEY": "MS", "BANKOFAMERICA": "BAC", "WELLSFARGO": "WFC",
    "CITI": "C", "CITIGROUP": "C", "UNITEDHEALTH": "UNH", "LILLY": "LLY", "ELILILLY": "LLY", "ABBVIE": "ABBV",
    "CISCO": "CSCO", "QUALCOMM": "QCOM", "MICRON": "MU", "COINBASE": "COIN", "ROBINHOOD": "HOOD", "SNOWFLAKE": "SNOW",
    "TSMC": "TSM", "ALIBABA": "BABA", "TOYOTA": "TM", "GENERALMOTORS": "GM", "LOCKHEED": "LMT", "CATERPILLAR": "CAT",
    "NASDAQ100": "^NDX", "RUSSELL2000": "^RUT", "BITCOIN": "BTC-USD", "ETHEREUM": "ETH-USD", "CRUDE": "CL=F",
    "SILVER": "SI=F", "SP500": "^GSPC", "S&P500": "^GSPC", "NASDAQ": "^IXIC", "DOW": "^DJI",
}


def _norm(sym):
    s = "".join(str(sym).upper().split())            # case + any whitespace
    s = NAME_ALIASES.get(s, NAME_ALIASES.get(s.replace("-", "").replace("_", "").replace(".", ""), s))
    if s.endswith("INC") or s.endswith("CORP"):       # "Apple Inc" -> APPLEINC -> APPLE
        s = NAME_ALIASES.get(s[:-3] if s.endswith("INC") else s[:-4], s)
    if "." in s and not s.endswith((".NYB", ".L", ".TO", ".HK", ".T", ".AX", ".DE", ".PA")) and s.count(".") == 1 and len(s.split(".")[1]) == 1:
        s = s.replace(".", "-")                       # class shares: BRK.B -> BRK-B
    return {"SPX": "^GSPC", "NDX": "^NDX", "VIX": "^VIX", "DJI": "^DJI", "DXY": "DX-Y.NYB",
            "RUT": "^RUT", "10Y": "^TNX", "BTC": "BTC-USD", "ETH": "ETH-USD",
            "OIL": "CL=F", "GOLD": "GC=F"}.get(s, s)


def did_you_mean(sym):
    """One-line suggestion for a symbol Yahoo does not know: Yahoo's own search for the typed text ('' if none or offline)."""
    try:
        j = get_json("https://query1.finance.yahoo.com/v1/finance/search", {"q": sym, "quotesCount": 5, "newsCount": 0}, ttl=3600, timeout=8, retries=0)
    except Exception:  # noqa: BLE001  a suggestion must never mask the real error
        import difflib
        m = difflib.get_close_matches("".join(str(sym).upper().split()), list(NAME_ALIASES), n=1, cutoff=0.8)
        return f"; did you mean {NAME_ALIASES[m[0]]} ({m[0].title()})?" if m else ""
    for q in j.get("quotes", []):
        if q.get("quoteType") in ("EQUITY", "ETF", "INDEX", "CRYPTOCURRENCY") and q.get("symbol") and q["symbol"].upper() != sym.upper():
            return f"; did you mean {q['symbol']} ({q.get('shortname') or q.get('longname') or ''})?"
    return ""


YF2 = "https://query2.finance.yahoo.com/v8/finance/chart/{}"
STOOQ = "https://stooq.com/q/d/l/"
_STOOQ_IDX = {"^GSPC": "^spx", "^IXIC": "^ndq", "^DJI": "^dji", "^NDX": "^ndx", "^VIX": "^vix", "^RUT": "^rut"}
_RANGE_DAYS = {"5d": 7, "1mo": 31, "3mo": 93, "6mo": 186, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653, "ytd": 366, "max": 40000}


def _stooq_symbol(sym):
    """Yahoo symbol -> Stooq code, or None when Stooq cannot serve it (futures, FX, foreign listings)."""
    if sym in _STOOQ_IDX:
        return _STOOQ_IDX[sym]
    if sym.isupper() and sym.replace("-", "").isalnum() and "=" not in sym and not sym.startswith("^"):
        return sym.lower() + ".us"
    return None


def stooq_chart(sym, rng="1y", interval="1d"):
    """Last-resort daily bars from Stooq's keyless CSV, shaped like a Yahoo chart result. Raises MTError when unusable."""
    code = _stooq_symbol(sym)
    if interval != "1d" or not code:
        raise MTError(f"Stooq: cannot serve {sym} at {interval}", host="stooq.com")
    txt = core.get(STOOQ, {"s": code, "i": "d"}, ttl=3600, timeout=15, retries=1)
    rows = [r.split(",") for r in txt.strip().splitlines()[1:] if r.count(",") >= 4]
    cutoff = (dt.date.today() - dt.timedelta(days=_RANGE_DAYS.get(rng, 366))).isoformat()
    ts, o, h, l, c, v = [], [], [], [], [], []
    for r in rows:
        if r[0] < cutoff:
            continue
        try:
            t = int(dt.datetime.strptime(r[0], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp()) + 20 * 3600
            vals = [float(x) for x in r[1:5]]
            vol = float(r[5]) if len(r) > 5 and r[5] else None
        except ValueError:
            continue
        ts.append(t); o.append(vals[0]); h.append(vals[1]); l.append(vals[2]); c.append(vals[3]); v.append(vol)
    if not ts:
        raise MTError(f"Stooq: no rows for {sym}", host="stooq.com")
    meta = {"symbol": sym, "regularMarketPrice": c[-1], "regularMarketTime": ts[-1], "gmtoffset": 0, "currency": "USD",
            "mt_source": "Stooq (fallback; daily close)"}
    return {"meta": meta, "timestamp": ts, "indicators": {"quote": [{"open": o, "high": h, "low": l, "close": c, "volume": v}]}}


def chart_raw(sym, rng="1y", interval="1d", ttl=60, prepost=False):
    """Yahoo chart v8 (query1 -> query2 host -> Stooq daily CSV). Stale cache is served when every source is down;
    the result's meta then carries mt_stale_as_of (UTC text) and/or mt_source."""
    p = {"range": rng, "interval": interval}
    if prepost:
        p["includePrePost"] = "true"
    ysym = _norm(sym)
    url = YF.format(ysym)
    if os.environ.get("MT_PRICE_SOURCE", "").lower() == "equibles":   # opt in: Equibles first (e.g. Yahoo blocked)
        try:
            return equibles.equibles_chart(ysym, rng, interval)
        except MTError:
            pass
    try:
        j = get_json(url, p, ttl=ttl, fallbacks=(YF2.format(ysym),))
        stale = core.served_stale(url, p)
    except MTError as e:
        if getattr(e, "status", None) != 404:
            for alt in (equibles.equibles_chart, stooq_chart):   # keyed Equibles (if a key is set) before keyless Stooq
                try:
                    return alt(ysym, rng, interval)
                except MTError:
                    pass
        hint = f" [{e.hint}]" if getattr(e, "hint", None) else ""
        raise MTError(f"{sym}: no data (Yahoo Finance: {e}){hint}{did_you_mean(sym) if getattr(e, 'status', None) == 404 else ''}",
                      host=e.host, status=e.status, reason=e.reason, hint=e.hint)
    res = (j.get("chart") or {}).get("result")
    if not res:
        raise MTError(f"{sym}: unknown symbol{did_you_mean(sym)}")
    if stale:
        res[0]["meta"]["mt_stale_as_of"] = dt.datetime.fromtimestamp(stale, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return res[0]


def bars(sym, rng="1y", interval="1d", ttl=60):
    """-> (meta, list of dict(t, o, h, l, c, v)) with None closes dropped."""
    r = chart_raw(sym, rng, interval, ttl)
    q = r["indicators"]["quote"][0]
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    off = r["meta"].get("gmtoffset", 0)
    out = []
    stamps = r.get("timestamp") or []
    mt_, px_ = r["meta"].get("regularMarketTime"), r["meta"].get("regularMarketPrice")
    sess = dt.datetime.fromtimestamp(mt_ + off, dt.timezone.utc).date() if mt_ else None
    for i, ts in enumerate(stamps):
        c = q["close"][i]
        # Yahoo's daily series carries the current session's bar with close=None until it settles
        # (seen right after the close). Fill it from the live price so last bar == current session.
        if (c is None and interval in ("1d", "5d") and i == len(stamps) - 1 and px_ is not None and sess
                and dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).date() == sess):
            c = px_
            q["high"][i] = q["high"][i] or r["meta"].get("regularMarketDayHigh")
            q["low"][i] = q["low"][i] or r["meta"].get("regularMarketDayLow")
            q["volume"][i] = q["volume"][i] or r["meta"].get("regularMarketVolume")
        if c is None:
            continue
        out.append({"t": dt.datetime.fromtimestamp(ts + off, dt.timezone.utc).replace(tzinfo=None),
                    "o": q["open"][i], "h": q["high"][i], "l": q["low"][i], "c": c,
                    "v": q["volume"][i], "adj": adj[i] if adj else None})
    return r["meta"], out



def market_state(meta, b, px):
    """-> (state, age_min, warnings). state: open|closed|pre|post|24h. Flags stale quotes and price/bar mismatch."""
    now = time.time()
    t = meta.get("regularMarketTime")
    age = round((now - t) / 60, 1) if t else None
    tp = (meta.get("currentTradingPeriod") or {})
    reg = tp.get("regular") or {}
    state = "24h" if meta.get("instrumentType") in ("CRYPTOCURRENCY",) else "closed"
    if reg.get("start") and reg.get("end") and state != "24h":
        if reg["start"] <= now <= reg["end"]:
            state = "open"
        elif (tp.get("pre") or {}).get("start", 0) <= now < reg["start"]:
            state = "pre"
        elif reg["end"] < now <= (tp.get("post") or {}).get("end", 0):
            state = "post"
    w = []
    if state in ("open", "24h") and age is not None and age > 20:
        w.append(f"STALE: last trade {age:.0f} min old while market is {state}")
    if state == "closed" and b and px is not None and abs(b[-1]["c"] - px) > 0.011 * max(1, px / 1000):
        w.append(f"price {px} differs from last bar close {b[-1]['c']:.4f}")
    if b and age is not None and state == "closed" and age > 24 * 60 * 4:
        w.append(f"last trade {age / 1440:.1f} days old (halted or delisted?)")
    return state, age, w

# ---------------- quote ----------------
def quote_one(sym):
    try:
        meta, b = bars(sym, "1y", "1d", ttl=30)
    except MTError as e:
        return {"symbol": sym.upper(), "error": str(e)}
    px = meta.get("regularMarketPrice")
    if px is None and b:
        px = b[-1]["c"]
    # the last bar is the current session (Yahoo includes the live bar), so prev close = bar before it
    prev = b[-2]["c"] if len(b) >= 2 else (meta.get("previousClose") or meta.get("chartPreviousClose"))
    chg = (px - prev) if (px is not None and prev) else None
    hi, lo = meta.get("fiftyTwoWeekHigh"), meta.get("fiftyTwoWeekLow")
    closes = [x["c"] for x in b]
    def ret(n):
        return (px / closes[-1 - n] - 1) * 100 if px and len(closes) > n else None
    ytd = None
    y0 = dt.datetime(dt.date.today().year, 1, 1)
    prior = [x["c"] for x in b if x["t"] < y0]
    if prior and px:
        ytd = (px / prior[-1] - 1) * 100
    state, age_min, warns = market_state(meta, b, px)
    return {"symbol": meta.get("symbol", sym.upper()), "name": meta.get("shortName") or meta.get("longName"),
            "source": meta.get("mt_source") or SRC, "stale": bool(meta.get("mt_stale_as_of")),
            "stale_as_of": meta.get("mt_stale_as_of"), "retrieved_utc": _now(), "market_state": state, "age_min": age_min, "warnings": warns,
            "price": px, "change": chg, "change_pct": (chg / prev * 100) if chg is not None and prev else None,
            "prev_close": prev, "day_low": meta.get("regularMarketDayLow"), "day_high": meta.get("regularMarketDayHigh"),
            "volume": meta.get("regularMarketVolume"), "wk52_low": lo, "wk52_high": hi,
            "pct_from_52w_high": (px / hi - 1) * 100 if px and hi else None,
            "ret_1w_pct": ret(5), "ret_1m_pct": ret(21), "ret_3m_pct": ret(63), "ret_ytd_pct": ytd,
            "currency": meta.get("currency"), "exchange": meta.get("fullExchangeName"),
            "as_of": dt.datetime.fromtimestamp(meta["regularMarketTime"], dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            if meta.get("regularMarketTime") else None}


def quotes(syms):
    with ThreadPoolExecutor(8) as ex:
        return list(ex.map(quote_one, syms))


def render_quotes(rows):
    ok = [r for r in rows if "error" not in r]
    view = []
    for r in ok:
        view.append({"sym": r["symbol"], "last": f"{r['price']:,.2f}", "chg": f"{r['change']:+,.2f}" if r["change"] is not None else "-",
                     "chg%": fmt_pct(r["change_pct"]), "1m%": fmt_pct(r["ret_1m_pct"], 1), "ytd%": fmt_pct(r["ret_ytd_pct"], 1),
                     "vs52wH": fmt_pct(r["pct_from_52w_high"], 1), "vol": fmt_num(r["volume"], 1),
                     "name": (r["name"] or "")[:26]})
    if view:
        table(view, ["sym", "last", "chg", "chg%", "1m%", "ytd%", "vs52wH", "vol", "name"],
              right={"last", "chg", "chg%", "1m%", "ytd%", "vs52wH", "vol"})
    for r in rows:
        if "error" in r:
            print(f"{r['symbol']}: {r['error']}")
    for r in ok:
        for w in r["warnings"]:
            print(f"WARNING {r['symbol']}: {w}")
    for r in ok:
        if r.get("stale"):
            print(f"STALE {r['symbol']}: Yahoo unreachable, showing cached data from {r['stale_as_of']}")
        elif "Stooq" in str(r.get("source")):
            print(f"NOTE {r['symbol']}: Yahoo unreachable, daily close from Stooq")
    if ok:
        states = sorted({r["market_state"] for r in ok})
        print(f"Source: Yahoo Finance | as of {ok[0]['as_of']} | market: {','.join(states)} | change = vs prior session close")


def cmd_quote(a):
    emit(a, quotes(a.symbols), render_quotes)


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


# ---------------- hist ----------------
def cmd_hist(a):
    meta, b = bars(a.symbol, a.range, a.interval, ttl=120)
    rows = [{"date": x["t"].strftime("%Y-%m-%d" if a.interval.endswith(("d", "wk", "mo")) else "%Y-%m-%d %H:%M"),
             "open": x["o"], "high": x["h"], "low": x["l"], "close": x["c"], "volume": x["v"]} for x in b]
    rows = rows[-a.n:]
    def render(rs):
        table([{k: (f"{v:,.2f}" if isinstance(v, float) else v) for k, v in r.items()} for r in rs],
              ["date", "open", "high", "low", "close", "volume"], right={"open", "high", "low", "close", "volume"})
    emit(a, {"symbol": meta.get("symbol"), "source": SRC, "as_of": rows[-1]["date"] if rows else None,
             "price_basis": "split-adjusted close, NOT dividend-adjusted", "retrieved_utc": _now(), "bars": rows},
         lambda d: (render(d["bars"]), print(f"Source: Yahoo Finance | as of {d['as_of']} | close is split-adjusted, not dividend-adjusted")))


# ---------------- chart ----------------
SPARK = "▁▂▃▄▅▆▇█"


def sparkline(vals, width=None):
    vals = [v for v in vals if v is not None]
    if not vals:
        return ""
    if width and len(vals) > width:
        step = len(vals) / width
        vals = [vals[min(len(vals) - 1, int(i * step))] for i in range(width)]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return SPARK[3] * len(vals)
    return "".join(SPARK[min(7, int((v - lo) / (hi - lo) * 8))] for v in vals)


def ascii_chart(series, width=72, height=16, vols=None, labels=None):
    """Braille line chart (2x4 dots per cell). series: list of floats."""
    n = len(series)
    W, H = width * 2, height * 4
    xs = [series[min(n - 1, round(i * (n - 1) / (W - 1)))] for i in range(W)] if n > 1 else series * W
    lo, hi = min(series), max(series)
    span = (hi - lo) or 1.0
    ys = [round((v - lo) / span * (H - 1)) for v in xs]
    dots = set()
    for x in range(W):
        y0, y1 = (ys[x - 1] if x else ys[x]), ys[x]
        for y in range(min(y0, y1), max(y0, y1) + 1):
            dots.add((x, y))
    bit = {(0, 0): 0x40, (0, 1): 0x04, (0, 2): 0x02, (0, 3): 0x01, (1, 0): 0x80, (1, 1): 0x20, (1, 2): 0x10, (1, 3): 0x08}
    out = []
    for r in range(height - 1, -1, -1):
        row = []
        for c in range(width):
            m = 0
            for dx in (0, 1):
                for dy in range(4):
                    if (c * 2 + dx, r * 4 + dy) in dots:
                        m |= bit[(dx, 3 - dy)]
            row.append(chr(0x2800 + m))
        lab = f"{lo + span * r / (height - 1):>10,.2f} " if r in (0, height - 1, (height - 1) // 2) else " " * 11
        out.append(lab + "\u2502" + "".join(row))
    out.append(" " * 11 + "\u2514" + "\u2500" * width)
    if labels:
        l, rgt = labels
        out.append(" " * 12 + l + " " * max(1, width - len(l) - len(rgt)) + rgt)
    if vols:
        vv = [vols[min(len(vols) - 1, int(i * len(vols) / width))] or 0 for i in range(width)]
        out.append(" " * 12 + sparkline(vv) + "  volume")
    return "\n".join(out)


# longer fetch used only to warm up SMA windows (daily bars) before the displayed range starts
_WARM = {"1d": "5d", "5d": "1mo", "1mo": "1y", "3mo": "2y", "6mo": "2y", "1y": "5y"}


def _default_interval(rng, interval):
    return interval or ("5m" if rng == "1d" else "1d")


def cmd_chart(a):
    interval = _default_interval(a.range, a.interval)
    meta, b = bars(a.symbol, a.range, interval, ttl=120)
    if len(b) < 2:
        raise MTError("not enough data")
    closes = [x["c"] for x in b]
    ch = (closes[-1] / closes[0] - 1) * 100
    first, last = b[0]["t"], b[-1]["t"]
    fmt = "%Y-%m-%d" if interval.endswith(("d", "wk", "mo")) else "%m-%d %H:%M"
    data = {"symbol": meta.get("symbol"), "range": a.range, "interval": interval, "start": first.strftime(fmt),
            "end": last.strftime(fmt), "first": closes[0], "last": closes[-1], "change_pct": ch,
            "high": max(closes), "low": min(closes), "closes": closes, "source": SRC, "as_of": last.strftime(fmt),
            "retrieved_utc": _now(), "price_basis": "split-adjusted close, not dividend-adjusted"}

    def render(d):
        sma = chartkit.parse_sma(a.sma)
        at = chartkit.resolve_cursor(b, a.at, interval) if a.at is not None else None
        hist = None
        if sma and _WARM.get(a.range):
            try:
                hist = bars(a.symbol, _WARM[a.range], interval, ttl=300)[1]
            except MTError:
                hist = None                        # no warm-up: averages start inside the displayed range
        vs = None
        if a.vs:
            try:
                vs = bars(a.vs, a.range, interval, ttl=120)[1]
            except MTError as e:
                raise MTError(f"--vs {a.vs}: {e}")
        c = chartkit.render(b, width=a.width, height=a.height, style=a.style, volume=a.volume, sma=sma, sma_history=hist,
                            vs=vs, vs_label=_norm(a.vs) if a.vs else "VS", rng=a.range, interval=interval, cursor=at,
                            tier=term.detect_tier(), color=color_enabled())
        print(f"{d['symbol']}  {d['range']}/{d['interval']}  last {d['last']:,.2f}  {fmt_pct(d['change_pct'])}  "
              f"hi {d['high']:,.2f}  lo {d['low']:,.2f}")
        print(c.legend)
        print("\n".join(c.lines))
        if c.readout:
            print(c.readout)
        print(f"Source: Yahoo Finance | as of {d['end']} | close is split-adjusted, not dividend-adjusted"
              + (f" | {_norm(a.vs)} and {d['symbol']} rebased to 100 at first common bar" if a.vs else ""))
    emit(a, data, render)


# ---------------- tech ----------------
def _sma(c, n):
    return sum(c[-n:]) / n if len(c) >= n else None


def _rsi(c, n=14):
    if len(c) <= n:
        return None
    g = l = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        g += max(d, 0)
        l += max(-d, 0)
    g, l = g / n, l / n
    for i in range(n + 1, len(c)):
        d = c[i] - c[i - 1]
        g = (g * (n - 1) + max(d, 0)) / n
        l = (l * (n - 1) + max(-d, 0)) / n
    return 100.0 if l == 0 else 100 - 100 / (1 + g / l)


def tech_one(sym):
    meta, b = bars(sym, "2y", "1d", ttl=300)
    c = [x["c"] for x in b]
    if len(c) < 30:
        raise MTError(f"{sym}: not enough history")
    px = c[-1]
    rets = [math.log(c[i] / c[i - 1]) for i in range(1, len(c))]
    def vol(n):
        r = rets[-n:]
        m = sum(r) / len(r)
        return math.sqrt(sum((x - m) ** 2 for x in r) / (len(r) - 1)) * math.sqrt(252) * 100
    hi252 = max(c[-252:])
    peak = c[0]
    mdd = 0.0
    for x in c:
        peak = max(peak, x)
        mdd = min(mdd, x / peak - 1)
    ema = lambda n: _ema(c, n)
    macd = ema(12) - ema(26)
    trs = [max(b[i]["h"] - b[i]["l"], abs(b[i]["h"] - b[i - 1]["c"]), abs(b[i]["l"] - b[i - 1]["c"]))
           for i in range(1, len(b)) if None not in (b[i]["h"], b[i]["l"])]
    atr = sum(trs[-14:]) / 14 if len(trs) >= 14 else None
    s20, s50, s200 = _sma(c, 20), _sma(c, 50), _sma(c, 200)
    return {"symbol": meta.get("symbol", sym.upper()), "source": SRC, "retrieved_utc": _now(), "as_of": b[-1]["t"].strftime("%Y-%m-%d"),
            "bars_used": len(c), "price": px, "sma20": s20, "sma50": s50, "sma200": s200,
            "vs_sma50_pct": (px / s50 - 1) * 100 if s50 else None, "vs_sma200_pct": (px / s200 - 1) * 100 if s200 else None,
            "trend": ("up" if s50 and s200 and px > s50 > s200 else "down" if s50 and s200 and px < s50 < s200 else "mixed"),
            "rsi14": _rsi(c), "rsi2": _rsi(c, 2), "macd": macd, "atr14": atr, "atr_pct": atr / px * 100 if atr else None,
            "vol_21d_ann_pct": vol(21), "vol_63d_ann_pct": vol(63),
            "dd_from_252d_high_pct": (px / hi252 - 1) * 100, "max_dd_2y_pct": mdd * 100,
            "ret_1m_pct": (px / c[-22] - 1) * 100, "ret_3m_pct": (px / c[-64] - 1) * 100, "ret_6m_pct": (px / c[-127] - 1) * 100 if len(c) > 127 else None,
            "ret_12m_pct": (px / c[-253] - 1) * 100 if len(c) > 252 else None}


def _ema(c, n):
    k = 2 / (n + 1)
    e = c[0]
    for x in c[1:]:
        e = x * k + e * (1 - k)
    return e


def cmd_tech(a):
    rows = [tech_one(s) for s in a.symbols]
    def render(rs):
        keys = [("symbol", "sym"), ("price", "last"), ("trend", "trend"), ("vs_sma50_pct", "vs50d%"), ("vs_sma200_pct", "vs200d%"),
                ("rsi14", "rsi14"), ("rsi2", "rsi2"), ("atr_pct", "atr%"), ("vol_21d_ann_pct", "vol21d%"),
                ("dd_from_252d_high_pct", "dd252%"), ("ret_1m_pct", "1m%"), ("ret_3m_pct", "3m%"), ("ret_12m_pct", "12m%")]
        view = [{h: (f"{r[k]:,.1f}" if isinstance(r[k], float) else r[k]) for k, h in keys} for r in rs]
        table(view, [h for _, h in keys], right={h for _, h in keys if h not in ("sym", "trend")})
        print(f"Source: Yahoo Finance daily bars | as of {rs[0]['as_of']} | RSI is Wilder; vol = stdev of log returns x sqrt(252); ATR14 simple mean of true range")
    emit(a, rows, render)


# ---------------- search ----------------
def cmd_search(a):
    j = get_json("https://query1.finance.yahoo.com/v1/finance/search", {"q": a.query, "quotesCount": a.n, "newsCount": 0}, ttl=600)
    rows = [{"symbol": q.get("symbol"), "name": q.get("shortname") or q.get("longname"), "type": q.get("quoteType"),
             "exchange": q.get("exchDisp")} for q in j.get("quotes", [])]
    emit(a, rows, lambda rs: table(rs, ["symbol", "name", "type", "exchange"]))


# ---------------- watch ----------------
def _load_watch():
    try:
        raw = json.loads(WATCH_FILE.read_text(encoding="utf-8-sig"))
    except Exception:
        return list(DEFAULT_WATCH)
    out = []
    for x in raw if isinstance(raw, list) else []:
        n = _norm(str(x))                               # a stored name or typo (VISA) resolves to its ticker (V), no duplicates
        if n and n not in out:
            out.append(n)
    return out or list(DEFAULT_WATCH)


def cmd_watch(a):
    wl = _load_watch()
    if a.add:
        wl += [_norm(s) for s in a.add if _norm(s) not in wl]
    if a.rm:
        wl = [s for s in wl if s not in [_norm(x) for x in a.rm]]
    if a.add or a.rm:
        paths.atomic_write_text(WATCH_FILE, json.dumps(wl))
    emit(a, quotes(wl), render_quotes)


def register(sub):
    def mk(name, fn, help, aliases=()):
        p = sub.add_parser(name, help=help, aliases=list(aliases))
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(func=fn)
        return p
    p = mk("quote", cmd_quote, "live-ish quotes: price, change, 1m/ytd, distance from 52w high", ["q"])
    p.add_argument("symbols", nargs="+", help="tickers; aliases SPX NDX VIX DXY BTC OIL GOLD 10Y")
    p = mk("hist", cmd_hist, "OHLCV bars")
    p.add_argument("symbol"); p.add_argument("--range", default="3mo"); p.add_argument("--interval", default="1d")
    p.add_argument("-n", type=int, default=30, help="rows to show")
    p = mk("chart", cmd_chart, "terminal chart (ranges 1d 5d 1mo 3mo 6mo 1y 5y max; intervals 1m 5m 1h 1d 1wk 1mo)", ["ch"])
    p.add_argument("symbol"); p.add_argument("--range", default="6mo")
    p.add_argument("--interval", default=None, help="default 1d (5m for --range 1d)")
    p.add_argument("--width", type=int, default=None, help="columns (default: terminal width, min 40)")
    p.add_argument("--height", type=int, default=None, help="rows incl. axis (default: from terminal height, min 10)")
    p.add_argument("--volume", action="store_true", help="volume sub-pane under the price pane")
    p.add_argument("--style", choices=chartkit.STYLES, default="area", help="line | area | candle (OHLC)")
    p.add_argument("--sma", default=None, help="overlay simple moving averages, e.g. 20,50,200")
    p.add_argument("--vs", default=None, help="comparison symbol; both series rebased to 100")
    p.add_argument("--at", default=None, help="crosshair: bar index (negative from end) or date YYYY-MM-DD[ HH:MM]; prints O H L C, vol, %% vs first bar")
    p = mk("tech", cmd_tech, "technicals: SMA trend, RSI, ATR, vol, drawdowns, momentum")
    p.add_argument("symbols", nargs="+")
    p = mk("search", cmd_search, "find a ticker by company name")
    p.add_argument("query"); p.add_argument("-n", type=int, default=8)
    p = mk("watch", cmd_watch, "watchlist quotes (stored in the mt config folder)", ["w"])
    p.add_argument("--add", nargs="+"); p.add_argument("--rm", nargs="+")
