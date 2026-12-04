"""macro: dashboard, yield curve, FRED pulls, economic calendar, headlines. Keyless sources only.

Accuracy rules baked in here:
  * Treasury.gov daily par yield curve is the primary source for yields (one day fresher than FRED);
    FRED DGS* is the fallback and is cross-checked against Treasury (warning when they differ by > 1bp).
  * Every JSON payload carries `retrieved_utc`, per-series `source` / `as_of` / `stale`, and `warnings`.
  * STALE = the series' date is older than the last business day it should have (holiday aware).
"""
import calendar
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
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{y}/all"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/"
BLS_ICS = "https://www.bls.gov/schedule/news_release/bls.ics"
FED_CAL = "https://www.federalreserve.gov/json/calendar.json"
BARS = "▁▂▃▄▅▆▇█"
FRED_UA = {"User-Agent": "mosaic-terminal research noreply@example.com"}  # FRED stalls browser-like UAs; BLS blocks them
BLS_UA = FRED_UA
BLS_NOTE = "BLS release times can change; verify at https://www.bls.gov/schedule/"


# ---------------- time + calendars ----------------
def now_utc():
    return datetime.now(timezone.utc)


def retrieved():
    return now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth(y, m, wd, n):
    d = date(y, m, 1)
    d += timedelta((wd - d.weekday()) % 7)
    return d + timedelta(7 * (n - 1))


def _last(y, m, wd):
    d = date(y, m, calendar.monthrange(y, m)[1])
    return d - timedelta((d.weekday() - wd) % 7)


def _easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mo = (h + l - 7 * m + 114) // 31
    return date(y, mo, (h + l - 7 * m + 114) % 31 + 1)


def _observed(d):
    return d - timedelta(1) if d.weekday() == 5 else d + timedelta(1) if d.weekday() == 6 else d


def holidays(year, kind="federal"):
    """kind 'federal' = days Treasury/FRED publish no yields; 'market' = NYSE closures (Good Friday, no Columbus/Veterans)."""
    h = set()
    ny = date(year, 1, 1)
    if not (kind == "market" and ny.weekday() == 5):  # NYSE does not observe a Saturday New Year on Friday
        h.add(_observed(ny))
    h |= {_nth(year, 1, 0, 3), _nth(year, 2, 0, 3), _last(year, 5, 0), _nth(year, 9, 0, 1), _nth(year, 11, 3, 4)}
    if year >= 2022:
        h.add(_observed(date(year, 6, 19)))
    h.add(_observed(date(year, 7, 4)))
    h.add(_observed(date(year, 12, 25)))
    if kind == "federal":
        h |= {_nth(year, 10, 0, 2), _observed(date(year, 11, 11))}
    if kind == "market":
        h.add(_easter(year) - timedelta(2))
    return h


def is_bday(d, kind="federal"):
    if kind == "24x7":
        return True
    return d.weekday() < 5 and not any(d in holidays(y, kind) for y in (d.year, d.year + 1))


# profile -> (holiday calendar, cutoff, allowed lag in business days)
PROFILES = {"treasury": ("federal", "eod", 0),   # published after the close
            "fred": ("federal", "eod", 1),       # FRED republishes with ~1 business day lag
            "market": ("market", "open", 0),     # Yahoo: today counts once the market opens
            "crypto": ("24x7", "utc", 1)}


def expected_date(cal, cutoff):
    n = now_utc()
    if cutoff == "utc":
        return n.date()
    e = n.astimezone(ET_TZ)
    d = e.date()
    if e.hour + e.minute / 60 < (18.0 if cutoff == "eod" else 9.5):
        d -= timedelta(1)
    while not is_bday(d, cal):
        d -= timedelta(1)
    return d


def freshness(as_of, profile):
    cal, cutoff, allowed = PROFILES[profile]
    if not as_of:
        return {"stale": True, "bd_behind": None, "expected": None}
    exp = expected_date(cal, cutoff)
    d, n = date.fromisoformat(as_of), 0
    while d < exp:
        d += timedelta(1)
        if is_bday(d, cal):
            n += 1
    return {"stale": n > allowed, "bd_behind": n, "expected": exp.isoformat()}


def stamp(entry, as_of, source, profile):
    """Add the provenance fields every series carries."""
    entry.update({"as_of": as_of, "date": as_of, "source": source})
    entry.update({k: v for k, v in freshness(as_of, profile).items() if k != "expected"})
    return entry


def shift(d, months=0):
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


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


def fred_series(sid, since=None, ttl=1800, until=None):
    """-> list of (date_str, float), '.'/blank dropped."""
    params = {"id": sid.upper()}
    if since:
        params["cosd"] = since
    if until:
        params["coed"] = until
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


def tryf(fn, *a, **k):
    """-> (value, error string). Partial dashboards beat none, but failures are reported as warnings."""
    try:
        return fn(*a, **k), None
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"[:160]


def pmap(fn, items):
    with ThreadPoolExecutor(4) as ex:
        return list(ex.map(lambda x: tryf(fn, x), items))


def bp(a, b):
    return None if a is None or b is None else round((a - b) * 100, 1)


def last2(pts):
    if not pts:
        return None
    last = pts[-1]
    prev = pts[-2] if len(pts) > 1 else None
    return {"date": last[0], "value": last[1], "prev": prev[1] if prev else None,
            "prev_date": prev[0] if prev else None}


def at_or_before(pts, target):
    best = None
    for d, v in pts:
        if d <= target:
            best = (d, v)
        else:
            break
    return best


# ---- Treasury.gov par yield curve ----
TSY_COLS = {"1 Mo": "1m", "3 Mo": "3m", "6 Mo": "6m", "1 Yr": "1y", "2 Yr": "2y", "3 Yr": "3y",
            "5 Yr": "5y", "7 Yr": "7y", "10 Yr": "10y", "20 Yr": "20y", "30 Yr": "30y"}
FRED_ID = {"1m": "DGS1MO", "3m": "DGS3MO", "6m": "DGS6MO", "1y": "DGS1", "2y": "DGS2", "3y": "DGS3",
           "5y": "DGS5", "7y": "DGS7", "10y": "DGS10", "20y": "DGS20", "30y": "DGS30"}
TENORS = list(FRED_ID)


def parse_treasury_csv(txt):
    """-> {iso_date: {tenor: float}} (blank / N/A cells skipped)."""
    out = {}
    for row in csv.DictReader(io.StringIO(txt.lstrip("﻿"))):
        try:
            d = datetime.strptime((row.get("Date") or "").strip(), "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue
        vals = {}
        for col, ten in TSY_COLS.items():
            try:
                vals[ten] = float(row[col])
            except (KeyError, TypeError, ValueError):
                pass
        if vals:
            out[d] = vals
    return out


def treasury_curve(years):
    """Official daily par yield curve for the given calendar years, merged."""
    out = {}
    for y in years:
        params = {"type": "daily_treasury_yield_curve", "field_tdr_date_value": str(y), "page": "", "_format": "csv"}
        txt = get(TREASURY.format(y=y), params, ttl=900, timeout=30)
        if not txt.lstrip("﻿").startswith("Date"):
            raise MTError(f"Treasury.gov returned unexpected content for {y}")
        out.update(parse_treasury_csv(txt))
    if not out:
        raise MTError("Treasury.gov curve empty")
    return out


def tsy_pts(curve, tenor):
    return [(d, curve[d][tenor]) for d in sorted(curve) if tenor in curve[d]]


def crosscheck(tsy, fred_by_tenor):
    """Compare Treasury vs FRED DGS on every shared date. tsy: {tenor: pts}; fred_by_tenor: {tenor: pts}."""
    rows = []
    for ten, fp in fred_by_tenor.items():
        td = dict(tsy.get(ten, []))
        for d, fv in fp:
            if d in td:
                rows.append({"tenor": ten, "date": d, "treasury": td[d], "fred": fv, "diff_bp": round((td[d] - fv) * 100, 1)})
    bad = [r for r in rows if abs(r["diff_bp"]) > 1.0 + 1e-9]
    return {"checked": len(rows), "dates": sorted({r["date"] for r in rows})[-3:],
            "max_abs_diff_bp": max((abs(r["diff_bp"]) for r in rows), default=None), "mismatches": bad}


def crosscheck_warnings(cc):
    w = []
    for r in cc["mismatches"][:4]:
        w.append(f"Treasury vs FRED differ by {abs(r['diff_bp']):.0f}bp on {r['date']} {r['tenor']}: "
                 f"treasury {r['treasury']:.2f} vs FRED {r['fred']:.2f}")
    if len(cc["mismatches"]) > 4:
        w.append(f"... and {len(cc['mismatches']) - 4} more Treasury/FRED mismatches (> 1bp)")
    return w


# ---- Yahoo / alt data ----
def yahoo_last(sym, ttl=120):
    """Last price (regularMarketPrice) with its exchange-local date and the prior session's close."""
    j = get_json(YAHOO + sym, {"range": "5d", "interval": "1d"}, ttl=ttl, timeout=20)
    r = j["chart"]["result"][0]
    meta = r.get("meta", {})
    try:
        tz = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
    except Exception:
        tz = ET_TZ
    ts = r.get("timestamp") or []
    cl = r["indicators"]["quote"][0]["close"]
    pts = [(datetime.fromtimestamp(t, tz).date().isoformat(), c) for t, c in zip(ts, cl) if c is not None]
    price, rt = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if price is not None and rt:
        last, d = price, datetime.fromtimestamp(rt, tz).date().isoformat()
    elif pts:
        d, last = pts[-1]
    else:
        raise MTError(f"no data for {sym}")
    prev = next(((pd_, pc) for pd_, pc in reversed(pts) if pd_ < d), None)
    return {"last": last, "prev": prev[1] if prev else None, "prev_date": prev[0] if prev else None,
            "date": d, "tz": str(getattr(tz, "key", tz))}


def fng():
    j = get_json("https://api.alternative.me/fng/", ttl=900, timeout=20)
    d = j["data"][0]
    return {"value": int(d["value"]), "label": d["value_classification"], "index": "crypto",
            "date": datetime.fromtimestamp(int(d["timestamp"]), timezone.utc).date().isoformat()}


# ---------------- mt macro ----------------
YIELDS = ["3m", "2y", "5y", "10y", "30y"]
FRED_OTHER = [("fed_funds", "Fed funds (DFF)", "DFF"), ("breakeven_10y", "10y breakeven", "T10YIE"),
              ("hy_oas", "HY OAS", "BAMLH0A0HYM2")]
YF = [("vix", "VIX", "^VIX"), ("dxy", "DXY", "DX-Y.NYB"), ("wti", "WTI crude", "CL=F"),
      ("gold", "Gold", "GC=F"), ("btc", "Bitcoin", "BTC-USD")]


def curve_inputs(tenors, since_days=21):
    """Fetch Treasury.gov curve and FRED DGS for `tenors` in parallel. -> (tsy_curve|None, {tenor: pts|None}, errs)"""
    since = (now_utc().astimezone(ET_TZ).date() - timedelta(days=since_days)).isoformat()
    y = now_utc().year
    with ThreadPoolExecutor(4) as ex:
        ft = ex.submit(tryf, treasury_curve, [y, y - 1] if now_utc().month == 1 else [y])
        ff = {t: ex.submit(tryf, fred_series, FRED_ID[t], since) for t in tenors}
        tsy, terr = ft.result()
        fred, errs = {}, []
        for t, f in ff.items():
            v, e = f.result()
            fred[t] = v
            if e:
                errs.append(f"FRED {FRED_ID[t]}: {e}")
    return tsy, terr, fred, errs


def macro_data():
    warns = []
    y = now_utc().year
    tsy, terr, fred_y, ferrs = curve_inputs(YIELDS)
    with ThreadPoolExecutor(4) as ex:
        fo = [ex.submit(tryf, fred_series, sid, (now_utc().date() - timedelta(days=21)).isoformat()) for _, _, sid in FRED_OTHER]
        fy = [ex.submit(tryf, yahoo_last, sym) for _, _, sym in YF]
        fg = ex.submit(tryf, fng)
        fo = [f.result() for f in fo]
        fy = [f.result() for f in fy]
        fgv, fgerr = fg.result()

    cc = None
    if tsy is not None:
        tp = {t: tsy_pts(tsy, t) for t in YIELDS}
        cc = crosscheck(tp, {t: p for t, p in fred_y.items() if p})
        warns += crosscheck_warnings(cc)
        if cc["checked"] == 0:
            warns.append("Treasury vs FRED cross-check could not run (no shared dates / FRED unavailable)")
        warns += ferrs
        pts_by = tp
        ysrc = "Treasury.gov"
    else:
        warns.append(f"Treasury.gov unavailable ({terr}); using FRED DGS* for yields")
        warns += ferrs
        pts_by = {t: (fred_y.get(t) or []) for t in YIELDS}
        ysrc = "FRED"

    yields, prev_by = [], {}
    for t in YIELDS:
        r = last2(pts_by[t])
        prev_by[t] = r["prev"] if r else None
        e = {"tenor": t, "series": FRED_ID[t], "yield": r and r["value"], "prev": r and r["prev"],
             "prev_date": r and r["prev_date"], "chg_bp": r and bp(r["value"], r["prev"])}
        yields.append(stamp(e, r and r["date"], ysrc, "treasury" if ysrc == "Treasury.gov" else "fred"))
    yv = {y_["tenor"]: y_ for y_ in yields}

    def spread(a, b):
        ya, yb = yv[a], yv[b]
        if ya["yield"] is None or yb["yield"] is None or ya["as_of"] != yb["as_of"]:
            return {"bp": None, "chg_bp": None, "as_of": None}
        cur = round((yb["yield"] - ya["yield"]) * 100, 1)
        chg = None
        if ya["prev"] is not None and yb["prev"] is not None and ya["prev_date"] == yb["prev_date"]:
            chg = round(cur - (yb["prev"] - ya["prev"]) * 100, 1) + 0.0
        return {"bp": cur, "chg_bp": chg, "as_of": ya["as_of"]}
    spreads = {"2s10s": spread("2y", "10y"), "3m10y": spread("3m", "10y")}

    other = []
    for (key, label, sid), (pts, err) in zip(FRED_OTHER, fo):
        if err:
            warns.append(f"FRED {sid}: {err}")
        r = last2(pts or [])
        e = {"key": key, "label": label, "series": sid, "value": r and r["value"], "unit": "%",
             "prev": r and r["prev"], "chg_bp": r and bp(r["value"], r["prev"])}
        other.append(stamp(e, r and r["date"], "FRED", "fred"))

    mk = []
    for (key, label, sym), (r, err) in zip(YF, fy):
        if err:
            warns.append(f"Yahoo {sym}: {err}")
        pct = (r["last"] / r["prev"] - 1) * 100 if r and r["prev"] else None
        e = {"key": key, "label": label, "symbol": sym, "value": r and r["last"], "prev": r and r["prev"],
             "chg_pct": pct}
        mk.append(stamp(e, r and r["date"], "Yahoo Finance", "crypto" if key == "btc" else "market"))
    fgd = None
    if fgv:
        fgd = stamp(dict(fgv), fgv["date"], "alternative.me", "crypto")
    elif fgerr:
        warns.append(f"alternative.me fear&greed: {fgerr}")

    allp = yields + other + mk + ([fgd] if fgd else [])
    # header dates ignore the 24x7 crypto series (UTC dates can run a day ahead of US sessions)
    dates = [x["as_of"] for x in allp if x["as_of"] and x.get("key") != "btc" and x is not fgd]
    stale = [{"series": x.get("label") or x.get("tenor") or "fear_greed", "as_of": x["as_of"], "bd_behind": x["bd_behind"]}
             for x in allp if x["stale"]]
    return {"retrieved_utc": retrieved(), "yields": yields, "yield_source": ysrc, "spreads": spreads,
            "rates_other": other, "markets": mk, "fear_greed": fgd,
            "crosscheck": cc, "asof": max(dates) if dates else None,
            "latest_data_date": max(dates) if dates else None,
            "oldest_value_date": min(dates) if dates else None,
            "mixed_dates": len(set(dates)) > 1, "stale": stale, "warnings": warns,
            "sources": sorted({x["source"] for x in allp})}


def _flag(x):
    return " STALE" if x.get("stale") else ""


def _et_stamp(utc_s):
    try:
        return datetime.strptime(utc_s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).astimezone(ET_TZ).strftime("%Y-%m-%d %H:%M %Z")
    except Exception:
        return utc_s


def _footer(d, extra=""):
    for w in d.get("warnings", []):
        print(f"! {w}")
    st = d.get("stale") or []
    stale = ", ".join(f"{s['series']} {s['as_of']}" + (f" ({s['bd_behind']}bd)" if s.get("bd_behind") else "") for s in st) or "none"
    print(f"\nSource: {extra or ', '.join(d.get('sources', []))} | stale: {stale} | retrieved {_et_stamp(d['retrieved_utc'])}")


def render_macro(d):
    mixed = "  MIXED DATES" if d["mixed_dates"] else ""
    print(f"MACRO  retrieved {_et_stamp(d['retrieved_utc'])} | latest data {d['latest_data_date']} | "
          f"oldest {d['oldest_value_date']}{mixed}")
    header(f"Treasury yields ({d['yield_source']})")
    rows = [{"t": y["tenor"], "y": "-" if y["yield"] is None else f"{y['yield']:.2f}%",
             "c": "-" if y["chg_bp"] is None else f"{y['chg_bp']:+.1f}bp", "d": (y["as_of"] or "-") + _flag(y)} for y in d["yields"]]
    table(rows, [("t", "tenor"), ("y", "yield"), ("c", "1d chg"), ("d", "date")], right=("y", "c"))
    for k, s in d["spreads"].items():
        c = "" if s["chg_bp"] is None else f"  ({s['chg_bp']:+.1f}bp 1d)"
        print(f"{k:>6}: {'-' if s['bp'] is None else format(s['bp'], '+.1f')}bp{c}")
    header("Rates / credit (FRED)")
    rows = [{"n": o["label"], "v": "-" if o["value"] is None else f"{o['value']:.2f}%",
             "c": "-" if o["chg_bp"] is None else f"{o['chg_bp']:+.1f}bp", "d": (o["as_of"] or "-") + _flag(o)} for o in d["rates_other"]]
    table(rows, [("n", "series"), ("v", "value"), ("c", "1d chg"), ("d", "date")], right=("v", "c"))
    header("Markets (Yahoo)")
    rows = [{"n": m["label"], "v": fmt_num(m["value"]), "c": fmt_pct(m["chg_pct"]), "d": (m["as_of"] or "-") + _flag(m)} for m in d["markets"]]
    table(rows, [("n", "asset"), ("v", "last"), ("c", "1d %"), ("d", "date")], right=("v", "c"))
    f = d["fear_greed"]
    if f:
        print(f"\nCrypto Fear & Greed: {f['value']} ({f['label']})  {f['as_of']}{_flag(f)}")
    cc = d.get("crosscheck")
    ccs = "" if not cc else f"; FRED cross-check {cc['checked']} pts, max diff {cc['max_abs_diff_bp']}bp"
    src = f"{d['yield_source']} (yields{ccs}), FRED (DFF, T10YIE, BAMLH0A0HYM2; ~1bd lag), Yahoo Finance (VIX, DXY, WTI, gold, BTC), alternative.me (crypto F&G)"
    _footer(d, src)


def run_macro(args):
    emit(args, macro_data(), render_macro)


# ---------------- mt rates ----------------
def rates_data():
    today = now_utc().astimezone(ET_TZ).date()
    warns = []
    tsy, terr = tryf(treasury_curve, [today.year, today.year - 1])
    latest_fred_since = (today - timedelta(days=400)).isoformat()
    source = "Treasury.gov"
    cc = None
    if tsy is not None:
        L = max(tsy)
        fr = pmap(lambda t: fred_series(FRED_ID[t], (date.fromisoformat(L) - timedelta(days=10)).isoformat()), TENORS)
        fred_by = {}
        for t, (p, e) in zip(TENORS, fr):
            if e:
                warns.append(f"FRED {FRED_ID[t]}: {e}")
            elif p:
                fred_by[t] = p
        tp = {t: tsy_pts(tsy, t) for t in TENORS}
        cc = crosscheck(tp, fred_by)
        warns += crosscheck_warnings(cc)
        if cc["checked"] == 0:
            warns.append("Treasury vs FRED cross-check could not run (no shared dates / FRED unavailable)")
        ser, latest = tp, L
    else:
        warns.append(f"Treasury.gov unavailable ({terr}); using FRED DGS*")
        source = "FRED"
        fr = pmap(lambda t: fred_series(FRED_ID[t], latest_fred_since), TENORS)
        ser = {}
        for t, (p, e) in zip(TENORS, fr):
            if e:
                warns.append(f"FRED {FRED_ID[t]}: {e}")
            ser[t] = p or []
        last_dates = [p[-1][0] for p in ser.values() if p]
        if not last_dates:
            raise MTError("no yield curve data available (Treasury.gov and FRED both failed)")
        # modal last date so one lagging series doesn't skew the comparisons
        latest = max(set(last_dates), key=lambda x: (last_dates.count(x), x))
    L = date.fromisoformat(latest)
    targets = {"1w": (L - timedelta(days=7)).isoformat(), "1m": shift(L, 1).isoformat(), "1y": shift(L, 12).isoformat()}
    rows, actual = [], {}
    for t in TENORS:
        pts = ser[t]
        r = {"tenor": t, "series": FRED_ID[t], "latest": None, "1w": None, "1m": None, "1y": None}
        cur = at_or_before(pts, latest) if pts else None
        r["latest"] = cur[1] if cur and cur[0] == latest else None  # never silently show an older value as "latest"
        for k, tg in targets.items():
            p = at_or_before(pts, tg) if pts else None
            r[k] = p and p[1]
            if p:
                actual.setdefault(k, p[0])
        for k in ("1w", "1m", "1y"):
            r[f"chg_{k}_bp"] = bp(r["latest"], r[k])
        rows.append(r)
    fr_ = freshness(latest, "treasury" if source == "Treasury.gov" else "fred")
    for r in rows:
        r.update({"source": source, "as_of": latest})
    return {"retrieved_utc": retrieved(), "date": latest, "as_of": latest, "source": source, "stale": [] if not fr_["stale"] else
            [{"series": "curve", "as_of": latest, "bd_behind": fr_["bd_behind"]}],
            "bd_behind": fr_["bd_behind"], "compare_dates": targets, "actual_dates": actual, "curve": rows,
            "shape": {"latest": spark([r["latest"] for r in rows]), "1y_ago": spark([r["1y"] for r in rows])},
            "crosscheck": cc, "warnings": warns, "sources": [source]}


def render_rates(d):
    print(f"US Treasury par curve  {d['date']}{' STALE' if d['stale'] else ''}   vs "
          f"{d['actual_dates'].get('1w')} / {d['actual_dates'].get('1m')} / {d['actual_dates'].get('1y')}")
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
    cc = d.get("crosscheck")
    _footer(d, f"{d['source']} daily par yield curve" + (f"; FRED DGS cross-check {cc['checked']} pts, max diff {cc['max_abs_diff_bp']}bp" if cc else ""))


def run_rates(args):
    emit(args, rates_data(), render_rates)


# ---------------- mt fred ----------------
def fred_data(args):
    sid = args.series.upper()
    if args.since:
        try:
            date.fromisoformat(args.since)
        except ValueError:
            raise MTError("--since must be YYYY-MM-DD")
    pts = fred_series(sid, args.since)
    if not pts:
        raise MTError(f"FRED {sid}: no observations" + (f" since {args.since}" if args.since else ""))
    last_n = args.last
    if last_n is None:  # --since alone means "everything since"; nothing given means last 20
        last_n = 0 if args.since else 20
    window = pts[-last_n:] if last_n else pts
    vals = [v for _, v in window]
    imin = min(range(len(window)), key=lambda i: window[i][1])
    imax = max(range(len(window)), key=lambda i: window[i][1])
    first, lastv = window[0][1], window[-1][1]
    return {"series": sid, "source": "FRED", "retrieved_utc": retrieved(), "as_of": window[-1][0],
            "since": args.since, "n": len(window), "total_obs": len(pts),
            "latest": {"date": window[-1][0], "value": lastv},
            "prev": {"date": window[-2][0], "value": window[-2][1]} if len(window) > 1 else None,
            "change_over_window": lastv - first,
            "change_pct_over_window": (lastv - first) / abs(first) * 100 if first else None,
            "min": {"date": window[imin][0], "value": window[imin][1]},
            "max": {"date": window[imax][0], "value": window[imax][1]},
            "mean": sum(vals) / len(vals), "sparkline": spark(vals, 80),
            "observations": [{"date": d, "value": v} for d, v in window], "warnings": [],
            "note": "blank ('.') FRED observations are dropped; stats cover the window shown (n)"}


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
    print(f"\nSource: FRED | as of {d['as_of']} (series frequency decides staleness) | retrieved {_et_stamp(d['retrieved_utc'])}")


def run_fred(args):
    emit(args, fred_data(args), render_fred)


# ---------------- mt cal ----------------
KNOWN_FOMC_2026 = ["2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28", "2026-12-09"]
HIGH = re.compile(r"^(FOMC (Meeting|Minutes|Press Conference)|Consumer Price Index|Employment Situation|"
                  r"Personal Income and Outlays|Gross Domestic Product.*|PCE.*)$", re.I)
MED = re.compile(r"^(Producer Price Index|Job Openings and Labor Turnover Survey|Employment Cost Index|"
                 r"Productivity and Costs|U\.S\. Import and Export Price Indexes|Real Earnings|Beige Book.*)$", re.I)
LEVEL = {"low": 0, "medium": 1, "high": 2}


def importance(title):
    if HIGH.match(title):
        return "high"
    if MED.match(title) or "Beige" in title:
        return "medium"
    return "low"


_TZ_ALIASES = {"US-EASTERN": ET_TZ, "US/EASTERN": ET_TZ, "AMERICA/NEW_YORK": ET_TZ, "EASTERN": ET_TZ}


def _ics_dt(key, val):
    """DTSTART -> (datetime in ET | None, date). 'Z' times convert from UTC, TZID times from that zone, floating = ET wall time."""
    m = re.match(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)?)?(Z)?$", val.strip())
    if not m:
        return None
    y, mo, d, hh, mm, ss, z = m.groups()
    if hh is None:
        return None, date(int(y), int(mo), int(d))
    naive = datetime(int(y), int(mo), int(d), int(hh), int(mm), int(ss or 0))
    if z:
        dt = naive.replace(tzinfo=timezone.utc).astimezone(ET_TZ)
    else:
        tz = ET_TZ
        t = re.search(r"TZID=([^;:]+)", key)
        if t:
            tz = _TZ_ALIASES.get(t.group(1).upper())
            if tz is None:
                try:
                    tz = ZoneInfo(t.group(1))
                except Exception:
                    tz = ET_TZ
        dt = naive.replace(tzinfo=tz).astimezone(ET_TZ)
    return dt, dt.date()


def _event(dt, d, title, source):
    return {"date": d.isoformat(), "weekday": d.strftime("%a"), "time_et": dt.strftime("%H:%M") if dt else None,
            "tz": dt.strftime("%Z") if dt else None, "datetime_et": dt.isoformat() if dt else None,
            "title": title, "source": source}


def parse_ics(txt):
    txt = re.sub(r"\r?\n[ \t]", "", txt)
    out = []
    for blk in txt.split("BEGIN:VEVENT")[1:]:
        blk = blk.split("END:VEVENT")[0]
        f = {}
        for line in blk.split("\n"):
            line = line.rstrip("\r")
            if ":" in line:
                k, v = line.split(":", 1)
                f[k.split(";")[0]] = (k, v)
        if "SUMMARY" not in f or "DTSTART" not in f:
            continue
        r = _ics_dt(*f["DTSTART"])
        if not r:
            continue
        title = f["SUMMARY"][1].replace("\\,", ",").replace("\\;", ";").strip()
        out.append(_event(r[0], r[1], title, "BLS"))
    return out


def parse_fed_time(s):
    m = re.match(r"\s*(\d{1,2})(?::(\d\d))?\s*([ap])\.?m", s or "", re.I)
    if not m:
        return None
    h = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return f"{h:02d}:{int(m.group(2) or 0):02d}"


def parse_fed_calendar(txt):
    out = []
    for e in json.loads(txt)["events"]:
        ty, title = e.get("type"), (e.get("title") or "").strip()
        if ty != "FOMC" and ty != "Beige" and "Beige" not in title:
            continue
        hhmm = parse_fed_time(e.get("time"))
        for dd in str(e.get("days", "")).split(","):
            dd = dd.strip()
            if not dd.isdigit() or not re.match(r"\d{4}-\d\d$", e.get("month", "")):
                continue
            d = date(int(e["month"][:4]), int(e["month"][5:7]), int(dd))
            dt = datetime(d.year, d.month, d.day, int(hhmm[:2]), int(hhmm[3:]), tzinfo=ET_TZ) if hhmm else None
            out.append(_event(dt, d, title, "Fed"))
    return out


def validate_cal(all_items, window, end):
    w = []
    fomc = sorted({e["date"] for e in all_items if e["title"] == "FOMC Meeting" and e["date"].startswith("2026")})
    if fomc and fomc != KNOWN_FOMC_2026:
        w.append(f"Fed calendar FOMC 2026 dates differ from the published schedule: extra {sorted(set(fomc) - set(KNOWN_FOMC_2026))}, "
                 f"missing {sorted(set(KNOWN_FOMC_2026) - set(fomc))}")
    for e in all_items:
        if e["title"] == "FOMC Meeting" and e["date"].startswith("2026") and e["time_et"] != "14:00":
            w.append(f"FOMC decision {e['date']} not at 14:00 ET ({e['time_et']}); verify")
    meet = {e["date"] for e in all_items if e["title"] == "FOMC Meeting"}
    for e in all_items:
        if e["title"] == "FOMC Minutes" and e["date"].startswith("2026"):
            if (date.fromisoformat(e["date"]) - timedelta(21)).isoformat() not in meet:
                w.append(f"FOMC Minutes {e['date']} is not 3 weeks after a meeting decision; verify")
    for e in window:
        d = date.fromisoformat(e["date"])
        if d.weekday() >= 5 or d in holidays(d.year, "federal"):
            w.append(f"{e['title']} on {e['date']} falls on a weekend/federal holiday; verify")
        if e["title"] == "Employment Situation" and d.weekday() not in (3, 4):
            w.append(f"Employment Situation on {e['weekday']} {e['date']} is not a Thu/Fri; verify at bls.gov/schedule")
    bls_last = max((e["date"] for e in all_items if e["source"] == "BLS"), default=None)
    if bls_last and end.isoformat() > bls_last:
        w.append(f"BLS schedule published only through {bls_last}; later dates are missing, not empty")
    return w


def cal_data(args):
    today = now_utc().astimezone(ET_TZ).date()
    end = today + timedelta(days=args.days)
    items, warns = [], []
    try:
        items += parse_ics(get(BLS_ICS, ttl=21600, headers=BLS_UA))
    except MTError as e:
        warns.append(f"BLS calendar unavailable: {e}")
    try:
        items += parse_fed_calendar(get(FED_CAL, ttl=21600))
    except (MTError, ValueError, KeyError) as e:
        warns.append(f"Fed calendar unavailable: {e}")
    need = 0 if args.importance == "all" else LEVEL[args.importance]
    out, seen = [], set()
    for it in items:
        if not (today.isoformat() <= it["date"] <= end.isoformat()):
            continue
        it["importance"] = importance(it["title"])
        if LEVEL[it["importance"]] < need:
            continue
        key = (it["date"], it["time_et"], it["title"])
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    out.sort(key=lambda x: (x["date"], x["time_et"] or "99:99", x["title"]))
    warns += validate_cal(items, out, end)
    return {"retrieved_utc": retrieved(), "from": today.isoformat(), "to": end.isoformat(), "tz": "America/New_York",
            "importance_filter": args.importance, "events": out, "warnings": warns, "note": BLS_NOTE,
            "sources": {"BLS": BLS_ICS, "Fed": FED_CAL}}


def render_cal(d):
    print(f"Economic calendar {d['from']} -> {d['to']} (US Eastern; times follow EST/EDT)")
    rows = [{"d": e["date"], "w": e["weekday"], "t": e["time_et"] or "-", "z": e["tz"] or "",
             "i": {"high": "***", "medium": "**", "low": "*"}[e["importance"]],
             "s": e["source"], "n": e["title"]} for e in d["events"]]
    if rows:
        table(rows, [("d", "date"), ("w", "day"), ("t", "time"), ("z", "tz"), ("i", "imp"), ("s", "src"), ("n", "event")])
    else:
        print("(no events)")
    for w in d["warnings"]:
        print(f"! {w}")
    print(f"\nSource: BLS release-schedule ICS, Fed calendar.json | {d['note']} | retrieved {_et_stamp(d['retrieved_utc'])}")


def run_cal(args):
    emit(args, cal_data(args), render_cal)


# ---------------- mt news ----------------
def _norm_title(t):
    return re.sub(r"\W+", " ", t.lower()).strip()


def news_data(args):
    if args.fed:
        url = "https://www.federalreserve.gov/feeds/press_monetary.xml" if args.monetary else "https://www.federalreserve.gov/feeds/press_all.xml"
        label = "Fed monetary policy" if args.monetary else "Fed press releases"
        params, source = None, "federalreserve.gov RSS"
    else:
        sym = (args.ticker or "^GSPC").upper()
        url, params, label = "https://feeds.finance.yahoo.com/rss/2.0/headline", {"s": sym, "region": "US", "lang": "en-US"}, sym
        source = "Yahoo Finance RSS"
    try:
        root = ET.fromstring(get(url, params, ttl=300, timeout=20).encode("utf-8"))
    except ET.ParseError as e:
        raise MTError(f"bad feed XML: {e}")
    rx = re.compile(args.grep, re.I) if args.grep else None
    now = now_utc()
    cand, dropped_old, dropped_dup, dropped_nodate = [], 0, 0, 0
    for it in root.iter("item"):
        tx = lambda tag: (it.findtext(tag) or "").strip()
        title, link, desc = tx("title"), tx("link"), re.sub(r"<[^>]+>", "", tx("description"))
        if rx and not (rx.search(title) or rx.search(desc)):
            continue
        try:
            dt = parsedate_to_datetime(tx("pubDate"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except Exception:
            dt = None
        if dt is None:
            if not args.all:
                dropped_nodate += 1
                continue
        elif not args.all and now - dt > timedelta(days=7):
            dropped_old += 1
            continue
        src = tx("category") if args.fed else (urlparse(link).netloc.replace("www.", "") or "yahoo")
        cand.append((dt, {"source": src, "title": title, "link": link}))
    cand.sort(key=lambda x: x[0] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)  # strictly newest first
    items, seen_l, seen_t = [], set(), set()
    for dt, it in cand:
        lk = it["link"].split("?")[0].rstrip("/")
        nt = _norm_title(it["title"])
        if (lk and lk in seen_l) or nt in seen_t:
            dropped_dup += 1
            continue
        seen_l.add(lk)
        seen_t.add(nt)
        e = dt.astimezone(ET_TZ) if dt else None
        items.append({"time": e.isoformat() if e else None, "time_utc": dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if dt else None,
                      "when_et": e.strftime("%m-%d %H:%M %Z") if e else None,
                      "age_hours": round((now - dt).total_seconds() / 3600, 1) if dt else None, **it})
        if len(items) >= args.n:
            break
    return {"feed": label, "source": source, "retrieved_utc": retrieved(), "tz": "America/New_York",
            "count": len(items), "dropped": {"older_than_7d": dropped_old, "duplicates": dropped_dup, "no_date": dropped_nodate},
            "items": items, "warnings": []}


def render_news(d):
    print(f"Headlines: {d['feed']} (times US Eastern)")
    for i in d["items"]:
        print(f"{i['when_et'] or '-':15} {i['source'][:22]:22} {i['title']}")
        print(f"{'':15} {i['link']}")
    if not d["items"]:
        print("(no matching headlines)")
    dr = d["dropped"]
    print(f"\nSource: {d['source']} | dropped: {dr['older_than_7d']} older than 7d (use --all), {dr['duplicates']} duplicates"
          f" | retrieved {_et_stamp(d['retrieved_utc'])}")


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
    p.add_argument("--since", help="start date YYYY-MM-DD (alone: stats over everything since)")
    p.add_argument("--last", type=int, default=None, help="use only the last N observations (default 20 without --since; 0 = all)")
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
    p.add_argument("--all", action="store_true", help="include items older than 7 days / undated")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_news)
