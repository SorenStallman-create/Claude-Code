"""macro: dashboard, yield curve, FRED pulls, economic calendar, headlines. Keyless sources only."""
import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

from .core import MTError, emit, fmt_num, fmt_pct, get, get_json, header, table

try:
    from zoneinfo import ZoneInfo
    ET_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    ET_TZ = timezone(timedelta(hours=-5))

FRED = "https://fred.stlouisfed.org/graph/fredgraph.csv"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
BARS = "▁▂▃▄▅▆▇█"
FRED_UA = {"User-Agent": "mosaic-terminal research noreply@example.com"}  # FRED stalls browser-like UAs; BLS blocks them
BLS_UA = FRED_UA


# ---------------- data helpers ----------------
def spark(vals, width=None):
    vals = [v for v in vals if v is not None]
    if not vals:
        return ""
    if width and len(vals) > width:  # downsample by bucket mean
        n = len(vals)
        vals = [sum(vals[i * n // width:(i + 1) * n // width]) / max(1, (i + 1) * n // width - i * n // width)
                for i in range(width)]
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return BARS[3] * len(vals)
    return "".join(BARS[int((v - lo) / (hi - lo) * (len(BARS) - 1))] for v in vals)


def fred_series(sid, since=None, ttl=1800):
    """-> list of (date_str, float), '.'/blank dropped."""
    params = {"id": sid.upper()}
    if since:
        params["cosd"] = since
    try:
        txt = get(FRED, params, ttl=ttl, timeout=15, retries=2, headers=FRED_UA)
    except MTError as e:
        if "HTTP 404" in str(e) or "HTTP 400" in str(e):
            raise MTError(f"FRED: unknown series {sid}")
        raise
    if txt.lstrip().startswith("<"):
        raise MTError(f"FRED: unknown series {sid}")
    out = []
    rd = csv.reader(io.StringIO(txt))
    next(rd, None)
    for row in rd:
        if len(row) < 2:
            continue
        v = row[1].strip()
        if v in ("", "."):
            continue
        try:
            out.append((row[0], float(v)))
        except ValueError:
            pass
    return out


def _safe(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception as e:  # partial dashboards beat none
        return None


def yahoo_last(sym, ttl=300):
    j = get_json(YAHOO + sym, {"range": "5d", "interval": "1d"}, ttl=ttl, timeout=20)
    r = j["chart"]["result"][0]
    ts = r.get("timestamp") or []
    cl = r["indicators"]["quote"][0]["close"]
    pts = [(t, c) for t, c in zip(ts, cl) if c is not None]
    if not pts:
        raise MTError(f"no data for {sym}")
    last = pts[-1][1]
    prev = pts[-2][1] if len(pts) > 1 else r["meta"].get("chartPreviousClose")
    d = datetime.fromtimestamp(pts[-1][0], ET_TZ).date().isoformat()
    return {"last": last, "prev": prev, "date": d}


def fng():
    j = get_json("https://api.alternative.me/fng/", ttl=900, timeout=20)
    d = j["data"][0]
    return {"value": int(d["value"]), "label": d["value_classification"],
            "date": datetime.fromtimestamp(int(d["timestamp"]), timezone.utc).date().isoformat()}


def last2(pts):
    if not pts:
        return None
    last = pts[-1]
    prev = pts[-2] if len(pts) > 1 else None
    return {"date": last[0], "value": last[1], "prev": prev[1] if prev else None,
            "prev_date": prev[0] if prev else None}


def pmap(fn, items):
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(lambda x: _safe(fn, x), items))


def bp(a, b):
    return None if a is None or b is None else round((a - b) * 100, 1)


# ---------------- mt macro ----------------
YIELDS = [("3m", "DGS3MO"), ("2y", "DGS2"), ("5y", "DGS5"), ("10y", "DGS10"), ("30y", "DGS30")]
FRED_OTHER = [("fed_funds", "Fed funds (DFF)", "DFF"), ("breakeven_10y", "10y breakeven", "T10YIE"),
              ("hy_oas", "HY OAS", "BAMLH0A0HYM2")]
YF = [("vix", "VIX", "^VIX"), ("dxy", "DXY", "DX-Y.NYB"), ("wti", "WTI crude", "CL=F"),
      ("gold", "Gold", "GC=F"), ("btc", "Bitcoin", "BTC-USD")]


def macro_data():
    since = (date.today() - timedelta(days=21)).isoformat()
    fred_ids = [s for _, s in YIELDS] + [s for _, _, s in FRED_OTHER]
    with ThreadPoolExecutor(4) as ex:
        ff = [ex.submit(_safe, lambda s=s: last2(fred_series(s, since))) for s in fred_ids]
        fy = [ex.submit(_safe, yahoo_last, y) for _, _, y in YF]
        fg = ex.submit(_safe, fng)
        fr = {s: f.result() for s, f in zip(fred_ids, ff)}
        yr = [f.result() for f in fy]
        fgv = fg.result()
    yields = []
    for name, sid in YIELDS:
        r = fr.get(sid)
        yields.append({"tenor": name, "series": sid, "yield": r and r["value"],
                       "chg_bp": r and bp(r["value"], r["prev"]), "date": r and r["date"]})
    yv = {y["tenor"]: y for y in yields}

    def spread(a, b):
        ya, yb = yv[a], yv[b]
        if ya["yield"] is None or yb["yield"] is None:
            return {"bp": None, "chg_bp": None}
        cur = (yb["yield"] - ya["yield"]) * 100
        chg = None
        if ya["chg_bp"] is not None and yb["chg_bp"] is not None:
            chg = yb["chg_bp"] - ya["chg_bp"]
        return {"bp": round(cur, 1), "chg_bp": None if chg is None else round(chg, 1)}
    spreads = {"2s10s": spread("2y", "10y"), "3m10y": spread("3m", "10y")}
    other = []
    for key, label, sid in FRED_OTHER:
        r = fr.get(sid)
        other.append({"key": key, "label": label, "value": r and r["value"], "unit": "%",
                      "chg_bp": r and bp(r["value"], r["prev"]), "date": r and r["date"]})
    mk = []
    for (key, label, sym), r in zip(YF, yr):
        pct = None
        if r and r["prev"]:
            pct = (r["last"] / r["prev"] - 1) * 100
        mk.append({"key": key, "label": label, "symbol": sym, "value": r and r["last"],
                   "chg_pct": pct, "date": r and r["date"]})
    dates = [x["date"] for x in yields + other + mk if x["date"]]
    return {"yields": yields, "spreads": spreads, "rates_other": other, "markets": mk,
            "fear_greed": fgv, "asof": max(dates) if dates else None,
            "oldest_value_date": min(dates) if dates else None}


def render_macro(d):
    print(f"MACRO  latest values as of {d['asof']}  (oldest series date {d['oldest_value_date']})")
    header("Treasury yields")
    rows = [{"t": y["tenor"], "y": "-" if y["yield"] is None else f"{y['yield']:.2f}%",
             "c": "-" if y["chg_bp"] is None else f"{y['chg_bp']:+.1f}bp", "d": y["date"]} for y in d["yields"]]
    table(rows, [("t", "tenor"), ("y", "yield"), ("c", "1d chg"), ("d", "date")], right=("y", "c"))
    for k, s in d["spreads"].items():
        c = "" if s["chg_bp"] is None else f"  ({s['chg_bp']:+.1f}bp 1d)"
        print(f"{k:>6}: {'-' if s['bp'] is None else format(s['bp'], '+.1f')}bp{c}")
    header("Rates / credit")
    rows = [{"n": o["label"], "v": "-" if o["value"] is None else f"{o['value']:.2f}%",
             "c": "-" if o["chg_bp"] is None else f"{o['chg_bp']:+.1f}bp", "d": o["date"]} for o in d["rates_other"]]
    table(rows, [("n", "series"), ("v", "value"), ("c", "1d chg"), ("d", "date")], right=("v", "c"))
    header("Markets")
    rows = [{"n": m["label"], "v": fmt_num(m["value"]), "c": fmt_pct(m["chg_pct"]), "d": m["date"]} for m in d["markets"]]
    table(rows, [("n", "asset"), ("v", "last"), ("c", "1d %"), ("d", "date")], right=("v", "c"))
    f = d["fear_greed"]
    if f:
        print(f"\nCrypto Fear & Greed: {f['value']} ({f['label']})  {f['date']}")


def run_macro(args):
    emit(args, macro_data(), render_macro)


# ---------------- mt rates ----------------
CURVE = [("1m", "DGS1MO"), ("3m", "DGS3MO"), ("6m", "DGS6MO"), ("1y", "DGS1"), ("2y", "DGS2"), ("3y", "DGS3"),
         ("5y", "DGS5"), ("7y", "DGS7"), ("10y", "DGS10"), ("20y", "DGS20"), ("30y", "DGS30")]


def at_or_before(pts, target):
    best = None
    for d, v in pts:
        if d <= target:
            best = (d, v)
        else:
            break
    return best


def rates_data():
    since = (date.today() - timedelta(days=400)).isoformat()
    ser = pmap(lambda s: fred_series(s[1], since), CURVE)
    last_dates = [s[-1][0] for s in ser if s]
    if not last_dates:
        raise MTError("no FRED curve data available")
    # common latest date = most common last date, so one lagging series doesn't skew comparisons
    latest = max(set(last_dates), key=lambda d: (last_dates.count(d), d))
    L = date.fromisoformat(latest)
    targets = {"1w": (L - timedelta(days=7)).isoformat(), "1m": (L - timedelta(days=30)).isoformat(),
               "1y": (L - timedelta(days=365)).isoformat()}
    rows = []
    for (ten, sid), pts in zip(CURVE, ser):
        r = {"tenor": ten, "series": sid, "latest": None, "1w": None, "1m": None, "1y": None}
        if pts:
            cur = at_or_before(pts, latest)
            r["latest"] = cur and cur[1]
            for k, t in targets.items():
                p = at_or_before(pts, t)
                r[k] = p and p[1]
        rows.append(r)
    for r in rows:
        for k in ("1w", "1m", "1y"):
            r[f"chg_{k}_bp"] = bp(r["latest"], r[k])
    return {"date": latest, "compare_dates": targets, "curve": rows,
            "shape": {"latest": spark([r["latest"] for r in rows]), "1y_ago": spark([r["1y"] for r in rows])}}


def render_rates(d):
    print(f"US Treasury curve  {d['date']}   vs {d['compare_dates']['1w']} / {d['compare_dates']['1m']} / {d['compare_dates']['1y']}")
    vals = [r["latest"] for r in d["curve"] if r["latest"] is not None]
    hi = max(vals) if vals else 1
    lo = min(0, min(vals)) if vals else 0
    rows = []
    for r in d["curve"]:
        f = lambda x: "-" if x is None else f"{x:.2f}"
        c = lambda x: "-" if x is None else f"{x:+.0f}"
        n = 0 if r["latest"] is None else int(round((r["latest"] - lo) / (hi - lo or 1) * 30))
        rows.append({"t": r["tenor"], "l": f(r["latest"]), "w": f(r["1w"]), "m": f(r["1m"]), "y": f(r["1y"]),
                     "cw": c(r["chg_1w_bp"]), "cm": c(r["chg_1m_bp"]), "cy": c(r["chg_1y_bp"]), "bar": "█" * n})
    table(rows, [("t", "tenor"), ("l", "latest"), ("w", "1w ago"), ("m", "1m ago"), ("y", "1y ago"),
                 ("cw", "d1w bp"), ("cm", "d1m bp"), ("cy", "d1y bp"), ("bar", "curve")],
          right=("l", "w", "m", "y", "cw", "cm", "cy"))
    print(f"\nshape now {d['shape']['latest']}   1y ago {d['shape']['1y_ago']}")
    c = {r["tenor"]: r["latest"] for r in d["curve"]}
    if c.get("2y") is not None and c.get("10y") is not None:
        print(f"2s10s {100 * (c['10y'] - c['2y']):+.0f}bp   ", end="")
    if c.get("3m") is not None and c.get("10y") is not None:
        print(f"3m10y {100 * (c['10y'] - c['3m']):+.0f}bp", end="")
    print()


def run_rates(args):
    emit(args, rates_data(), render_rates)


# ---------------- mt fred ----------------
def fred_data(args):
    sid = args.series.upper()
    pts = fred_series(sid, args.since)
    if not pts:
        raise MTError(f"FRED {sid}: no observations" + (f" since {args.since}" if args.since else ""))
    window = pts[-args.last:] if args.last else pts
    vals = [v for _, v in window]
    imin = min(range(len(window)), key=lambda i: window[i][1])
    imax = max(range(len(window)), key=lambda i: window[i][1])
    first, lastv = window[0][1], window[-1][1]
    return {"series": sid, "since": args.since, "n": len(window), "total_obs": len(pts),
            "latest": {"date": window[-1][0], "value": lastv},
            "prev": {"date": window[-2][0], "value": window[-2][1]} if len(window) > 1 else None,
            "change_over_window": lastv - first,
            "change_pct_over_window": (lastv / first - 1) * 100 if first else None,
            "min": {"date": window[imin][0], "value": window[imin][1]},
            "max": {"date": window[imax][0], "value": window[imax][1]},
            "mean": sum(vals) / len(vals), "sparkline": spark(vals, 80),
            "observations": [{"date": d, "value": v} for d, v in window]}


def render_fred(d):
    g = lambda x: f"{x:,.4g}" if abs(x) < 1 else f"{x:,.3f}".rstrip("0").rstrip(".")
    pct = d["change_pct_over_window"]
    print(f"{d['series']}  {d['n']} obs ({d['total_obs']} total)  {d['sparkline']}")
    prev = d["prev"]
    print(f"latest {g(d['latest']['value'])} ({d['latest']['date']})"
          + (f"  prev {g(prev['value'])}" if prev else "")
          + f"  chg {d['change_over_window']:+.4g}" + (f" ({pct:+.2f}%)" if pct is not None else "")
          + f"  min {g(d['min']['value'])} ({d['min']['date']})  max {g(d['max']['value'])} ({d['max']['date']})"
          + f"  mean {g(d['mean'])}")
    print()
    table([{"d": o["date"], "v": g(o["value"])} for o in d["observations"][-20:]], [("d", "date"), ("v", "value")], right=("v",))
    if d["n"] > 20:
        print(f"(showing last 20 of {d['n']}; use --json for all)")


def run_fred(args):
    emit(args, fred_data(args), render_fred)


# ---------------- mt cal ----------------
HIGH = re.compile(r"^FOMC (Meeting|Minutes|Press)|Consumer Price Index|Employment Situation|Gross Domestic|Personal Income|PCE", re.I)
MED = re.compile(r"Producer Price|Job Openings|Employment Cost|Import|Real Earnings|Productivity|Beige|Retail|Unemployment Insurance|Business Employment", re.I)
LEVEL = {"low": 0, "medium": 1, "high": 2}


def importance(title):
    if HIGH.search(title):
        return "high"
    if MED.search(title):
        return "medium"
    return "low"


def parse_ics(txt):
    txt = re.sub(r"\r?\n[ \t]", "", txt)
    out = []
    for blk in txt.split("BEGIN:VEVENT")[1:]:
        f = {}
        for line in blk.split("\n"):
            line = line.rstrip("\r")
            if ":" in line:
                k, v = line.split(":", 1)
                f[k.split(";")[0]] = (k, v)
        if "SUMMARY" not in f or "DTSTART" not in f:
            continue
        k, v = f["DTSTART"]
        m = re.match(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d))?", v)
        if not m:
            continue
        y, mo, d, hh, mm = m.groups()
        t = f"{hh}:{mm}" if hh else None
        title = f["SUMMARY"][1].replace("\\,", ",").replace("\\;", ";").strip()
        out.append({"date": f"{y}-{mo}-{d}", "time_et": t, "title": title, "source": "BLS"})
    return out


def parse_fed_time(s):
    m = re.match(r"\s*(\d{1,2})(?::(\d\d))?\s*([ap])\.?m", s or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return f"{h:02d}:{int(m.group(2) or 0):02d}"


def cal_data(args):
    today = datetime.now(ET_TZ).date()
    end = today + timedelta(days=args.days)
    items, warns = [], []
    try:
        items += [e for e in parse_ics(get("https://www.bls.gov/schedule/news_release/bls.ics", ttl=21600, headers=BLS_UA))]
    except MTError as e:
        warns.append(f"BLS calendar unavailable: {e}")
    try:
        ev = json.loads(get("https://www.federalreserve.gov/json/calendar.json", ttl=21600))["events"]
        for e in ev:
            ty, title = e.get("type"), e.get("title") or ""
            if ty != "FOMC" and not (ty == "Beige") and "Beige" not in title:
                continue
            for dd in str(e.get("days", "")).split(","):
                dd = dd.strip()
                if not dd.isdigit() or not e.get("month"):
                    continue
                items.append({"date": f"{e['month']}-{int(dd):02d}", "time_et": parse_fed_time(e.get("time")),
                              "title": title if title.startswith(("FOMC", "Beige")) else title, "source": "Fed"})
    except (MTError, ValueError, KeyError) as e:
        warns.append(f"Fed calendar unavailable: {e}")
    need = LEVEL.get(args.importance, 0) if args.importance != "all" else 0
    out, seen = [], set()
    for it in items:
        try:
            dd = date.fromisoformat(it["date"])
        except ValueError:
            continue
        if not (today <= dd <= end):
            continue
        it["importance"] = importance(it["title"])
        if LEVEL[it["importance"]] < need:
            continue
        key = (it["date"], it["time_et"], it["title"])
        if key in seen:
            continue
        seen.add(key)
        it["weekday"] = dd.strftime("%a")
        out.append(it)
    out.sort(key=lambda x: (x["date"], x["time_et"] or "99:99", x["title"]))
    return {"from": today.isoformat(), "to": end.isoformat(), "tz": "America/New_York",
            "importance_filter": args.importance, "events": out, "warnings": warns}


def render_cal(d):
    print(f"Economic calendar {d['from']} -> {d['to']} (US Eastern)")
    for w in d["warnings"]:
        print(f"! {w}")
    rows = [{"d": e["date"], "w": e["weekday"], "t": e["time_et"] or "-", "i": {"high": "***", "medium": "**", "low": "*"}[e["importance"]],
             "s": e["source"], "n": e["title"]} for e in d["events"]]
    if not rows:
        print("(no events)")
        return
    table(rows, [("d", "date"), ("w", "day"), ("t", "ET"), ("i", "imp"), ("s", "src"), ("n", "event")])


def run_cal(args):
    emit(args, cal_data(args), render_cal)


# ---------------- mt news ----------------
def news_data(args):
    if args.fed:
        url = "https://www.federalreserve.gov/feeds/press_monetary.xml" if args.monetary else "https://www.federalreserve.gov/feeds/press_all.xml"
        label = "Fed monetary policy" if args.monetary else "Fed press releases"
        params = None
    else:
        sym = (args.ticker or "^GSPC").upper()
        url, params, label = "https://feeds.finance.yahoo.com/rss/2.0/headline", {"s": sym, "region": "US", "lang": "en-US"}, sym
    try:
        root = ET.fromstring(get(url, params, ttl=300, timeout=20).encode("utf-8"))
    except ET.ParseError as e:
        raise MTError(f"bad feed XML: {e}")
    rx = re.compile(args.grep, re.I) if args.grep else None
    items = []
    for it in root.iter("item"):
        tx = lambda tag: (it.findtext(tag) or "").strip()
        title, link, desc = tx("title"), tx("link"), re.sub(r"<[^>]+>", "", tx("description"))
        if rx and not (rx.search(title) or rx.search(desc)):
            continue
        try:
            dt = parsedate_to_datetime(tx("pubDate")).astimezone(ET_TZ)
            when, iso = dt.strftime("%m-%d %H:%M"), dt.isoformat()
        except Exception:
            when = iso = None
        src = tx("category") if args.fed else (urlparse(link).netloc.replace("www.", "") or "yahoo")
        items.append({"time": iso, "when_et": when, "source": src, "title": title, "link": link})
    items.sort(key=lambda x: x["time"] or "", reverse=True)
    items = items[:args.n]
    return {"feed": label, "tz": "America/New_York", "count": len(items), "items": items}


def render_news(d):
    print(f"Headlines: {d['feed']} (ET)")
    for i in d["items"]:
        print(f"{i['when_et'] or '-':11} {i['source'][:22]:22} {i['title']}")
        print(f"{'':11} {i['link']}")
    if not d["items"]:
        print("(no matching headlines)")


def run_news(args):
    emit(args, news_data(args), render_news)


# ---------------- registration ----------------
def register(sub):
    p = sub.add_parser("macro", help="one-screen macro dashboard: yields, spreads, FFR, VIX, DXY, oil, gold, BTC, breakevens, HY, F&G")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_macro)

    p = sub.add_parser("rates", help="US Treasury yield curve vs 1w/1m/1y ago")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_rates)

    p = sub.add_parser("fred", help="pull any FRED series with sparkline + stats")
    p.add_argument("series", help="FRED series id, e.g. DGS10, UNRATE, CPIAUCSL")
    p.add_argument("--since", help="start date YYYY-MM-DD")
    p.add_argument("--last", type=int, default=20, help="use only the last N observations (default 20; 0 = all)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_fred)

    p = sub.add_parser("cal", help="economic calendar (BLS releases + FOMC), US Eastern")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--importance", choices=["all", "low", "medium", "high"], default="all", help="minimum importance")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_cal)

    p = sub.add_parser("news", help="headlines: Yahoo RSS per ticker (default market ^GSPC) or Fed press releases")
    p.add_argument("ticker", nargs="?", help="ticker (default ^GSPC)")
    p.add_argument("-n", type=int, default=15)
    p.add_argument("--fed", action="store_true", help="Fed press releases feed")
    p.add_argument("--monetary", action="store_true", help="with --fed: monetary policy releases only")
    p.add_argument("--grep", help="regex filter on title/description")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_news)
