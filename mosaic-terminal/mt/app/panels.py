"""Overview panel data: macro strip, sector/index heat, news tape, CFTC flows, movers.

Pure parsers (unit tested, no network) are separate from the small fetchers that call existing mt modules
(macro.py, market.py, flows.py). Fetchers never crash on a dead source: they return partial data with
`warnings`, and raise MTError only when nothing at all could be built (server.py then serves the saved copy).
Keyless sources only: Treasury, FRED, Yahoo chart/screener/RSS, MarketWatch + Google News RSS, CFTC.
"""
import datetime as dt
import re
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
from xml.etree import ElementTree as ET

from mt.core import MTError, get, get_json

YF_SCREENER = "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved"
YF_RSS = "https://feeds.finance.yahoo.com/rss/2.0/headline"
MW_RSS = "https://feeds.marketwatch.com/marketwatch/topstories/"
GN_RSS = "https://news.google.com/rss/search"

SECTORS = [("XLK", "Technology"), ("XLF", "Financials"), ("XLE", "Energy"), ("XLV", "Health Care"),
           ("XLY", "Cons. Discretionary"), ("XLP", "Cons. Staples"), ("XLI", "Industrials"), ("XLB", "Materials"),
           ("XLU", "Utilities"), ("XLRE", "Real Estate"), ("XLC", "Comm. Services")]
INDEXES = [("SPY", "S&P 500"), ("QQQ", "Nasdaq 100"), ("IWM", "Russell 2000"), ("DIA", "Dow 30"),
           ("EFA", "Developed ex-US"), ("EEM", "Emerging Mkts"), ("TLT", "20y+ Treasuries"), ("GLD", "Gold"),
           ("USO", "US Oil"), ("BTC-USD", "Bitcoin")]
WINDOWS = {"1d": 1, "5d": 5, "1m": 21}

# CFTC markets for the flows panel: key label from flows.KEY -> the speculator group shown
FLOW_MARKETS = [("S&P 500 E-mini", "LevFunds"), ("Nasdaq-100 E-mini", "LevFunds"), ("UST 10Y", "LevFunds"),
                ("UST 2Y", "LevFunds"), ("USD Index", "LevFunds"), ("Gold", "MgdMoney"), ("WTI crude", "MgdMoney"),
                ("Copper", "MgdMoney")]

# ~60 liquid large caps: the movers fallback universe and the headline ticker-tag vocabulary
# (ambiguous words such as A, ALL, ON, IT, NOW, CAT-as-word are left out so tags stay clean)
LARGE_CAPS = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "BRK-B", "JPM", "LLY", "V", "XOM", "UNH",
              "MA", "COST", "HD", "PG", "JNJ", "NFLX", "BAC", "ABBV", "CRM", "ORCL", "CVX", "WMT", "KO", "MRK", "AMD",
              "PEP", "TMO", "ADBE", "LIN", "MCD", "CSCO", "ACN", "ABT", "WFC", "DIS", "GE", "IBM", "QCOM", "INTU",
              "TXN", "CAT", "AMGN", "VZ", "PFE", "GS", "MS", "UBER", "BKNG", "PLTR", "AMAT", "T", "NEE", "RTX", "HON",
              "LOW", "INTC", "MU", "BA", "SCHW", "SBUX", "COIN", "SHOP", "SNOW", "PANW", "ARM", "SMCI", "MRVL"]
_TAGS = [s for s in LARGE_CAPS if len(s) >= 3 or s in ("V", "MA", "GE", "GS", "MS", "T")]
_TAG_RE = re.compile(r"(?<![A-Za-z0-9$])\$?(" + "|".join(sorted((re.escape(s) for s in _TAGS), key=len, reverse=True)) + r")(?![A-Za-z0-9])")
_NAMES = {"nvidia": "NVDA", "apple": "AAPL", "microsoft": "MSFT", "tesla": "TSLA", "amazon": "AMZN", "meta platforms": "META",
          "alphabet": "GOOGL", "broadcom": "AVGO", "micron": "MU", "palantir": "PLTR", "netflix": "NFLX", "oracle": "ORCL",
          "intel": "INTC", "coinbase": "COIN", "jpmorgan": "JPM", "goldman": "GS", "exxon": "XOM", "walmart": "WMT",
          "boeing": "BA", "salesforce": "CRM", "qualcomm": "QCOM", "berkshire": "BRK-B"}
_NAME_RE = re.compile(r"\b(" + "|".join(_NAMES) + r")\b", re.I)
_TAG_STRICT = {"V", "MA", "GE", "T", "GS", "MS", "LOW", "ARM"}   # only tagged as $T or (T), never as a bare word


def _num(x, nd=2):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else round(v, nd)


# ---------------------------------------------------------------- macro
def tenor_label(t):
    """'3m' -> '3M', '10y' -> '10Y'."""
    return str(t).upper()


def build_curve(rows):
    """macro.rates_data()['curve'] rows -> [{t:'3M', y:4.31}] skipping tenors without a latest value."""
    return [{"t": tenor_label(r["tenor"]), "y": _num(r["latest"], 3)} for r in rows or [] if r.get("latest") is not None]


def _spread_bp(sp, key):
    v = ((sp or {}).get(key) or {}).get("bp")
    return None if v is None else _num(v, 1)


def build_macro(rates, mac, warnings=None):
    """-> the /api/macro data shape from rates_data() (curve) and macro_data() (spreads, VIX, F&G, fed funds).
    Either input may be None when its source failed; the matching fields are then empty/None."""
    rates, mac = rates or {}, mac or {}
    curve = build_curve(rates.get("curve"))
    ymap = {y["tenor"]: y.get("yield") for y in mac.get("yields") or []}
    cmap = {c["t"]: c["y"] for c in curve}
    if len(cmap) > 1 and "2Y" in cmap and "10Y" in cmap:
        sp = {"2s10s": round((cmap["10Y"] - cmap["2Y"]) * 100, 1),
              "3m10y": round((cmap["10Y"] - cmap["3M"]) * 100, 1) if "3M" in cmap else None}
    else:
        sp = {"2s10s": None, "3m10y": None}
    spreads = {k: (_spread_bp(mac.get("spreads"), k) if _spread_bp(mac.get("spreads"), k) is not None else sp[k]) for k in sp}
    mk = {m["key"]: m for m in mac.get("markets") or []}
    vix = mk.get("vix") or {}
    fg = mac.get("fear_greed")
    oth = {o["key"]: o for o in mac.get("rates_other") or []}
    return {"curve": curve, "spreads": spreads,
            "vix": {"p": _num(vix.get("value")), "c": _num(vix.get("chg_pct"))},
            "fng": {"v": fg["value"], "label": fg.get("label"), "index": fg.get("index", "crypto")} if fg and fg.get("value") is not None else None,
            "rates": {"ff": _num((oth.get("fed_funds") or {}).get("value")),
                      "y10": _num(cmap.get("10Y", ymap.get("10y"))), "y2": _num(cmap.get("2Y", ymap.get("2y")))},
            "warnings": list(warnings or []),
            "source": "US Treasury par curve (FRED fallback), FRED DFF, Yahoo ^VIX, alternative.me crypto F&G",
            "as_of": rates.get("as_of") or mac.get("asof")}


def fetch_macro():
    from mt import macro
    warns = []
    with ThreadPoolExecutor(2) as ex:
        fr, fm = ex.submit(macro.tryf, macro.rates_data), ex.submit(macro.tryf, macro.macro_data)
        rates, rerr = fr.result()
        mac, merr = fm.result()
    for name, err in (("yield curve", rerr), ("macro dashboard", merr)):
        if err:
            warns.append(f"{name} unavailable: {err}")
    if rates is None and mac is None:
        raise MTError("macro: " + "; ".join(warns))
    warns += (rates or {}).get("warnings", []) + (mac or {}).get("warnings", [])
    return build_macro(rates, mac, warns)


# ---------------------------------------------------------------- sectors
def window_change(closes, w):
    """Percent change of the last close over `w` trading days (1d = vs prior close). None when history is too short."""
    n = WINDOWS.get(w)
    if n is None:
        raise MTError(f"w must be one of {', '.join(WINDOWS)}")
    if not closes or len(closes) <= n or not closes[-1 - n]:
        return None
    return round((closes[-1] / closes[-1 - n] - 1) * 100, 2)


def build_sector_rows(closes_by_sym, w):
    """{sym: [closes]} -> rows in SECTORS then INDEXES order; symbols without data are dropped."""
    rows = []
    for grp, lst in (("sector", SECTORS), ("idx", INDEXES)):
        for sym, name in lst:
            c = window_change(closes_by_sym.get(sym), w)
            if c is not None:
                rows.append({"sym": sym, "name": name, "c": c, "grp": grp})
    return rows


def _closes(sym):
    from mt import market
    _, b = market.bars(sym, "3mo", "1d", ttl=120)
    return sym, [x["c"] for x in b], (b[-1]["t"].strftime("%Y-%m-%d") if b else None)


def fetch_sectors(w="1d"):
    if w not in WINDOWS:
        raise MTError(f"w must be one of {', '.join(WINDOWS)}")
    syms = [s for s, _ in SECTORS + INDEXES]
    closes, dates, warns = {}, [], []

    def one(s):
        try:
            return _closes(s)
        except MTError as e:
            warns.append(f"{s}: {e}")
            return s, None, None
    with ThreadPoolExecutor(8) as ex:
        for s, c, d in ex.map(one, syms):
            if c:
                closes[s] = c
                dates.append(d)
    rows = build_sector_rows(closes, w)
    if not rows:
        raise MTError("sectors: no price data (" + "; ".join(warns[:2]) + ")")
    if len(warns) > 3:
        warns = warns[:3] + [f"... and {len(warns) - 3} more symbols unavailable"]
    return {"rows": rows, "w": w, "warnings": warns, "source": "Yahoo Finance chart API (unofficial; daily bars, current session included)",
            "as_of": max(dates) if dates else None}


# ---------------------------------------------------------------- news
def _norm_title(t):
    return re.sub(r"\W+", " ", t.lower()).strip()


def tag_syms(title):
    """Large-cap tickers mentioned in a headline ($NVDA, (NVDA), NVDA, or the company name); short ambiguous tickers need a $ or parentheses."""
    out = []
    for m in _TAG_RE.finditer(title or ""):
        s = m.group(1)
        pre = title[max(0, m.start() - 1):m.start()]
        if s in _TAG_STRICT and not (m.group(0).startswith("$") or pre == "("):
            continue
        if s not in out:
            out.append(s)
    for m in _NAME_RE.finditer(title or ""):
        s = _NAMES[m.group(1).lower()]
        if s not in out:
            out.append(s)
    return out


def _domain(url):
    return urlparse(url or "").netloc.replace("www.", "")


def parse_rss(text, default_src=None, strip_suffix=False):
    """RSS 2.0 text -> [{t: iso UTC, title, src, url, syms}] newest first. Items without a parseable date are skipped.
    strip_suffix removes Google News' ' - Publisher' tail from the title."""
    try:
        root = ET.fromstring(text.encode("utf-8") if isinstance(text, str) else text)
    except ET.ParseError as e:
        raise MTError(f"bad feed XML: {e}")
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        srcel = it.find("source")
        src = (srcel.text or "").strip() if srcel is not None and srcel.text else (default_src or _domain(link) or "news")
        if strip_suffix and " - " in title:
            head, tail = title.rsplit(" - ", 1)
            if tail.strip() == src or len(tail) < 40:
                title = head.strip()
        try:
            d = parsedate_to_datetime((it.findtext("pubDate") or "").strip())
            d = d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
        except (TypeError, ValueError):
            continue
        if not title:
            continue
        out.append({"t": d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "title": title, "src": src, "url": link,
                    "syms": tag_syms(title)})
    out.sort(key=lambda x: x["t"], reverse=True)
    return out


def merge_news(lists, limit=40):
    """Merge parsed feeds, newest first, dropping duplicates by normalised title or link (query string ignored)."""
    allr = sorted((r for lst in lists for r in lst), key=lambda x: x["t"], reverse=True)
    seen_t, seen_l, out = set(), set(), []
    for r in allr:
        nt, lk = _norm_title(r["title"]), (r["url"] or "").split("?")[0].rstrip("/")
        if nt in seen_t or (lk and lk in seen_l):
            continue
        seen_t.add(nt)
        if lk:
            seen_l.add(lk)
        out.append(r)
        if len(out) >= limit:
            break
    return out


NEWS_FEEDS = [("Yahoo Finance SPY", YF_RSS, {"s": "SPY", "region": "US", "lang": "en-US"}, None, False),
              ("Yahoo Finance S&P 500", YF_RSS, {"s": "^GSPC", "region": "US", "lang": "en-US"}, None, False),
              ("MarketWatch", MW_RSS, None, "MarketWatch", False),
              ("Google News", GN_RSS, {"q": "stock market when:1d", "hl": "en-US", "gl": "US", "ceid": "US:en"}, None, True)]


def fetch_news(limit=40):
    warns, lists = [], []

    def one(f):
        label, url, params, src, strip = f
        try:
            return parse_rss(get(url, params, ttl=240, timeout=15, retries=1), src, strip), None
        except MTError as e:
            return [], f"{label}: {e}"
    with ThreadPoolExecutor(4) as ex:
        for rows, err in ex.map(one, NEWS_FEEDS):
            lists.append(rows)
            if err:
                warns.append(err)
    items = merge_news(lists, limit)
    if not items:
        raise MTError("news: no feed reachable (" + "; ".join(warns[:2]) + ")")
    return {"items": items, "warnings": warns, "source": "Yahoo Finance, MarketWatch, Google News RSS (headlines only)",
            "as_of": items[0]["t"]}


# ---------------------------------------------------------------- flows
def cftc_row(summ, group):
    """flows._summ() result -> {market, net, net_pct_oi, pctile} for one trader group, None when missing."""
    g = next((x for x in (summ or {}).get("groups") or [] if x.get("group") == group), None)
    if not g or g.get("net") is None:
        return None
    return {"market": summ["label"], "net": int(g["net"]), "net_pct_oi": g.get("net_pct_oi"), "pctile": g.get("pctile_3y"),
            "chg": g.get("chg"), "group": group, "date": summ.get("date")}


def fetch_flows():
    from mt import flows
    keys = {lab: (ds, code) for lab, ds, code in flows.KEY}
    warns = []

    def one(m):
        lab, group = m
        try:
            return cftc_row(flows._summ(lab, *keys[lab]), group)
        except (MTError, KeyError, ValueError, IndexError, TypeError) as e:
            warns.append(f"CFTC {lab}: {e}")
            return None
    with ThreadPoolExecutor(6) as ex:
        rows = [r for r in ex.map(one, FLOW_MARKETS) if r]
    if not rows:
        raise MTError("flows: CFTC unreachable (" + "; ".join(warns[:2]) + ")")
    return {"cftc": rows, "warnings": warns, "pctile_definition": flows.PCTILE_DEF,
            "note": "net = long - short, futures-only; equity/rates/USD show leveraged funds, gold/oil/copper show managed money",
            "source": flows.CFTC_SOURCE, "as_of": max(r["date"] for r in rows if r.get("date"))}


# ---------------------------------------------------------------- movers
SCREENERS = {"gainers": "day_gainers", "losers": "day_losers", "active": "most_actives"}


def parse_screener(j, n=5):
    """Yahoo predefined-screener JSON -> [{sym,name,p,c,v}] (c = percent change). Rows without price or change are skipped."""
    try:
        quotes = j["finance"]["result"][0]["quotes"]
    except (KeyError, IndexError, TypeError):
        return []
    out = []
    for q in quotes:
        p, c = _num(q.get("regularMarketPrice")), _num(q.get("regularMarketChangePercent"))
        if not q.get("symbol") or p is None or c is None:
            continue
        out.append({"sym": q["symbol"], "name": q.get("shortName") or q.get("longName") or q["symbol"], "p": p, "c": c,
                    "v": q.get("regularMarketVolume")})
        if len(out) >= n:
            break
    return out


def movers_from_quotes(rows, n=5):
    """mt.market.quotes() rows -> {gainers, losers, active}; errored rows and rows without a change are ignored."""
    ok = [r for r in rows if "error" not in r and r.get("price") is not None and r.get("change_pct") is not None]
    mk = lambda r: {"sym": r["symbol"], "name": r.get("name") or r["symbol"], "p": _num(r["price"]), "c": _num(r["change_pct"]),
                    "v": r.get("volume")}
    by_c = sorted(ok, key=lambda r: r["change_pct"], reverse=True)
    return {"gainers": [mk(r) for r in by_c[:n] if r["change_pct"] > 0],
            "losers": [mk(r) for r in by_c[::-1][:n] if r["change_pct"] < 0],
            "active": [mk(r) for r in sorted(ok, key=lambda r: r.get("volume") or 0, reverse=True)[:n]]}


def _screen(kind, n):
    j = get_json(YF_SCREENER, {"scrIds": SCREENERS[kind], "count": n, "region": "US", "lang": "en-US"}, ttl=90, timeout=15, retries=1)
    return parse_screener(j, n)


def fetch_movers(n=5):
    warns, out = [], {}
    for kind in SCREENERS:
        try:
            out[kind] = _screen(kind, n)
        except (MTError, ValueError) as e:
            warns.append(f"Yahoo screener {SCREENERS[kind]}: {e}")
    source = "Yahoo Finance predefined screeners (day_gainers, day_losers, most_actives)"
    if len(out) < len(SCREENERS) or not all(out.values()):
        from mt import market
        rows = market.quotes(LARGE_CAPS)
        fb = movers_from_quotes(rows, n)
        for kind in SCREENERS:
            if not out.get(kind):
                out[kind] = fb[kind]
        warns.append(f"computed from {len(LARGE_CAPS)} large caps where the screener was unavailable")
        source += f"; fallback: Yahoo quotes of {len(LARGE_CAPS)} large caps"
        if not any(out.values()):
            raise MTError("movers: Yahoo screener and quotes unreachable")
    return {**out, "warnings": warns, "source": source, "as_of": dt.date.today().isoformat()}
