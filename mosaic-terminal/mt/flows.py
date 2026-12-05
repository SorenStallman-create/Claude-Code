"""Flows & positioning: CFTC COT, Congress PTR filings, FINRA short volume, crypto (all keyless).

Every JSON payload carries `source`, `as_of` (report date / latest filing date / file date / quote time),
`retrieved_utc` (when the oldest underlying fetch happened; cache hits report the cache time) and `warnings`.
"""
import datetime as dt
import io
import json
import re
import shutil
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree as ET

import requests

from . import paths
from .core import (CACHE_DIR, MTError, UA_BROWSER, _cache_path, emit, fmt_num, fmt_pct, get, get_bytes,
                   get_json, header, table)

from . import tz as _tz

ET_TZ = _tz.eastern()   # US/Eastern for release schedules (real DST rules even when tzdata is missing, e.g. Windows)

_RETR = []  # unix times of the underlying fetches in this run (cache hits record the cache file's mtime)


def _utc_iso(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cget(url, params=None, ttl=0, **kw):
    """core.get + record when the data was really fetched (cache mtime when served from cache)."""
    p = _cache_path(url, params)
    t0 = time.time()
    txt = get(url, params, ttl=ttl, **kw)
    ts = p.stat().st_mtime if (ttl and p.exists()) else t0
    _RETR.append(min(ts, t0) if ts <= t0 else t0)
    return txt


def _meta(source, as_of):
    ts = min(_RETR) if _RETR else time.time()
    return {"source": source, "as_of": as_of, "retrieved_utc": _utc_iso(ts),
            "cache_age_s": max(0, int(time.time() - ts))}


def _footer(d):
    age = d.get("cache_age_s") or 0
    c = f" (cached, {age}s old)" if age >= 120 else ""
    print(f"\nSource: {d['source']} | as of {d['as_of']} | retrieved {d['retrieved_utc']}{c}")
    for w in d.get("warnings") or []:
        print(f"WARNING: {w}")


# ======================================================================
# 1. CFTC Commitments of Traders
# ======================================================================
CFTC = "https://publicreporting.cftc.gov/resource/{}.json"
TFF, DIS = "gpe5-46if", "72hh-3qpy"  # TFF futures-only, Disaggregated futures-only
CFTC_SOURCE = ("CFTC Commitments of Traders, futures-only, publicreporting.cftc.gov "
               "(TFF gpe5-46if, Disaggregated 72hh-3qpy)")
GROUPS = {
    TFF: [("Dealer", "dealer_positions_long_all", "dealer_positions_short_all"),
          ("AssetMgr", "asset_mgr_positions_long", "asset_mgr_positions_short"),
          ("LevFunds", "lev_money_positions_long", "lev_money_positions_short"),
          ("Other", "other_rept_positions_long", "other_rept_positions_short")],
    DIS: [("Prod/Merc", "prod_merc_positions_long", "prod_merc_positions_short"),
          ("Swap", "swap_positions_long_all", "swap__positions_short_all"),
          ("MgdMoney", "m_money_positions_long_all", "m_money_positions_short_all"),
          ("Other", "other_rept_positions_long", "other_rept_positions_short")],
}
KEY_GROUPS = {TFF: ("AssetMgr", "LevFunds"), DIS: ("MgdMoney", "Prod/Merc")}
RANK_WEEKS = 156  # ~3y of weekly reports
# label, dataset, CFTC contract market code (codes are stable across renames; names are not)
KEY = [("S&P 500 E-mini", TFF, "13874A"), ("Nasdaq-100 E-mini", TFF, "209742"),
       ("UST 10Y", TFF, "043602"), ("UST 2Y", TFF, "042601"), ("VIX", TFF, "1170E1"),
       ("USD Index", TFF, "098662"), ("EUR", TFF, "099741"), ("JPY", TFF, "097741"),
       ("Bitcoin (CME)", TFF, "133741"), ("Gold", DIS, "088691"), ("Silver", DIS, "084691"),
       ("Copper", DIS, "085692"), ("WTI crude", DIS, "067651")]
# Exact aliases -> key contract label. These resolve by CFTC code, never by fuzzy name matching,
# so e.g. 'es' can never land on MICRO E-MINI S&P 500.
EXACT_ALIASES = {
    "S&P 500 E-mini": ("es", "spx", "sp500", "s&p", "s&p500", "s&p 500", "e-mini s&p 500", "emini"),
    "Nasdaq-100 E-mini": ("nq", "ndx", "nasdaq", "nasdaq 100", "nasdaq-100", "nasdaq mini"),
    "UST 10Y": ("10y", "10yr", "ust 10y", "zn"), "UST 2Y": ("2y", "2yr", "ust 2y", "zt"),
    "VIX": ("vix", "vx"), "USD Index": ("dxy", "usd index", "dollar"), "EUR": ("eur", "euro", "euro fx", "6e"),
    "JPY": ("jpy", "yen", "6j"), "Bitcoin (CME)": ("btc", "bitcoin"), "Gold": ("gold", "gc"),
    "Silver": ("silver", "si"), "Copper": ("copper", "hg"), "WTI crude": ("wti", "oil", "crude", "cl", "crude oil"),
}
_ALIAS_TO_KEY = {a: lab for lab, al in EXACT_ALIASES.items() for a in al}
# Text aliases for non-key markets (prefix search against the CFTC market name)
TEXT_ALIASES = {"5y": "UST 5Y NOTE", "30y": "UST BOND", "gbp": "BRITISH POUND", "eth": "ETHER CASH",
                "nat gas": "NAT GAS NYME", "natgas": "NAT GAS NYME", "gas": "NAT GAS NYME",
                "russell": "RUSSELL E-MINI", "r2k": "RUSSELL E-MINI"}


def _rn(n):
    return "TFF" if n == TFF else "Disaggregated"


# ---- release schedule -------------------------------------------------
def _nth_weekday(y, m, wd, n):
    if n > 0:
        d = dt.date(y, m, 1)
        d += dt.timedelta(days=(wd - d.weekday()) % 7 + 7 * (n - 1))
        return d
    d = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - wd) % 7)


def us_federal_holidays(y):
    fixed = [dt.date(y, 1, 1), dt.date(y, 6, 19), dt.date(y, 7, 4), dt.date(y, 11, 11), dt.date(y, 12, 25)]
    out = set()
    for d in fixed:  # observed rule: Sat -> Fri, Sun -> Mon
        out.add(d - dt.timedelta(days=1) if d.weekday() == 5 else d + dt.timedelta(days=1) if d.weekday() == 6 else d)
    out |= {_nth_weekday(y, 1, 0, 3), _nth_weekday(y, 2, 0, 3), _nth_weekday(y, 5, 0, -1), _nth_weekday(y, 9, 0, 1),
            _nth_weekday(y, 10, 0, 2), _nth_weekday(y, 11, 3, 4)}
    return out


def cot_release(report_date):
    """Estimated release (Friday 15:30 ET after the Tuesday as-of date; +1 business day if a federal holiday
    falls Monday..Friday of that week). Returns an aware datetime in ET."""
    fri = report_date + dt.timedelta(days=(4 - report_date.weekday()) % 7)
    hol = us_federal_holidays(fri.year) | us_federal_holidays(fri.year - 1) | us_federal_holidays(fri.year + 1)
    if any(report_date - dt.timedelta(days=1) <= h <= fri for h in hol):  # any federal holiday Mon..Fri of that week
        fri += dt.timedelta(days=1)
        while fri.weekday() >= 5 or fri in hol:
            fri += dt.timedelta(days=1)
    return dt.datetime.combine(fri, dt.time(15, 30), tzinfo=ET_TZ)


def cot_status(latest, now=None):
    """latest: date of the newest report in the data. -> dict with release estimate and staleness."""
    now = now or dt.datetime.now(dt.timezone.utc)
    rel = cot_release(latest)
    nxt = latest + dt.timedelta(days=7)
    nrel = cot_release(nxt)
    stale = now > nrel + dt.timedelta(hours=2)  # 2h grace after the scheduled release
    inactive = (now.date() - latest).days > 35
    out = {"report_date": latest.isoformat(), "release_est": rel.isoformat(timespec="minutes"),
           "next_report_date": nxt.isoformat(), "next_release_est": nrel.isoformat(timespec="minutes"), "stale": stale}
    if inactive:
        out["warning"] = (f"no COT report since {latest} ({(now.date() - latest).days} days): contract discontinued, "
                          "renamed or no longer reported")
    elif stale:
        out["warning"] = (f"newer COT report {nxt} should be out (scheduled {nrel:%Y-%m-%d %H:%M} ET) but the data "
                          f"ends {latest}: CFTC feed lag, a delayed release, or a stale local cache (mt caches 3h)")
    return out


# ---- data ------------------------------------------------------------
def _soda(ds, **params):
    return json.loads(_cget(CFTC.format(ds), params=params, ttl=3 * 3600))


def _rows_to_hist(rows, ds):
    """Raw Socrata rows -> list of {date, oi, market, groups{name:{long,short,net}}}, newest first, one per date.
    net = long - short (spreading positions excluded, as in CFTC's own 'net' convention)."""
    seen, out = set(), []
    for r in rows:
        d = r["report_date_as_yyyy_mm_dd"][:10]
        if d in seen:
            continue
        seen.add(d)
        rec = {"date": d, "oi": int(float(r.get("open_interest_all") or 0)),
               "market": r["market_and_exchange_names"], "groups": {}}
        for name, lo, sh in GROUPS[ds]:
            lg, st = int(float(r.get(lo) or 0)), int(float(r.get(sh) or 0))
            rec["groups"][name] = {"long": lg, "short": st, "net": lg - st}
        out.append(rec)
    out.sort(key=lambda x: x["date"], reverse=True)
    return out


def _hist(ds, code, weeks_back=170):
    since = (dt.date.today() - dt.timedelta(weeks=weeks_back)).isoformat()
    rows = _soda(ds, **{"$where": f"cftc_contract_market_code='{code}' AND report_date_as_yyyy_mm_dd>='{since}'",
                        "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": 200})
    return _rows_to_hist(rows, ds)


def _pctile(vals, cur):
    """Share (%) of `vals` that are <= cur. `vals` includes the current value, so the max reads 100."""
    if not vals:
        return None
    return round(100.0 * sum(1 for v in vals if v <= cur) / len(vals), 1)


PCTILE_DEF = (f"percent of the last N weekly net positions (N <= {RANK_WEEKS}, ~3y, current week included) that are "
              "<= the current net; 100 = most net-long in the window, ~0 = most net-short")


def _summ(label, ds, code):
    h = _hist(ds, code)
    if not h:
        return {"label": label, "code": code, "error": "no data"}
    win = h[:RANK_WEEKS]
    warns = []
    span = (dt.date.fromisoformat(win[0]["date"]) - dt.date.fromisoformat(win[-1]["date"])).days
    if len(win) < RANK_WEEKS:
        warns.append(f"{label}: only {len(win)} weeks of history, percentile uses fewer than {RANK_WEEKS}")
    elif span > (RANK_WEEKS - 1) * 7 + 21:
        warns.append(f"{label}: {RANK_WEEKS} reports span {span} days (missing weeks?), percentile window is longer than 3y")
    rows = []
    for g in KEY_GROUPS[ds]:
        nets = [x["groups"][g]["net"] for x in win]
        cur = nets[0]
        prev = h[1]["groups"][g]["net"] if len(h) > 1 else None
        rows.append({"group": g, "net": cur, "chg": None if prev is None else cur - prev,
                     "pctile_3y": _pctile(nets, cur),
                     "net_pct_oi": round(100.0 * cur / h[0]["oi"], 1) if h[0]["oi"] else None})
    return {"label": label, "market": h[0]["market"], "code": code, "report": _rn(ds),
            "date": h[0]["date"], "open_interest": h[0]["oi"], "weeks_in_rank": len(win),
            "pctile_n": len(win), "pctile_window": [win[-1]["date"], win[0]["date"]], "groups": rows,
            "warnings": warns}


def _candidates(q):
    since = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    q = q.upper().replace("'", "''")
    cands = {}
    for ds in (TFF, DIS):
        where = f"report_date_as_yyyy_mm_dd>='{since}'" + "".join(
            f" AND upper(market_and_exchange_names) like '%{t}%'" for t in q.split())
        rows = _soda(ds, **{"$select": "cftc_contract_market_code,market_and_exchange_names,max(open_interest_all) as oi,"
                                   "max(report_date_as_yyyy_mm_dd) as last",
                            "$group": "cftc_contract_market_code,market_and_exchange_names", "$where": where,
                            "$limit": 50})
        for r in rows:
            cands[(ds, r["cftc_contract_market_code"])] = (r["market_and_exchange_names"], float(r.get("oi") or 0),
                                                           (r.get("last") or "")[:10])
    return cands


def _resolve(frag):
    """-> dict(ranked=[((ds, code), (name, oi))...], how, ambiguous, warnings). First ranked item is the pick."""
    f = " ".join(frag.lower().split())
    lab = _ALIAS_TO_KEY.get(f) or next((k for k, _, _ in KEY if k.lower() == f), None)
    if lab:  # exact alias -> resolve by code
        _, ds, code = next(k for k in KEY if k[0] == lab)
        name = _hist(ds, code)[0]["market"]
        rest = []
        return {"ranked": [((ds, code), (name, 0.0, ""))], "how": "alias", "ambiguous": False, "warnings": [],
                "label": lab}
    q = TEXT_ALIASES.get(f, f).upper()
    cands = _candidates(q)
    if not cands:
        raise MTError(f"no CFTC market matching '{frag}' (active in last ~200 days)")
    base = lambda n: n.rsplit(" - ", 1)[0].strip().upper()
    tier = lambda n: 0 if base(n) == q else 1 if base(n).startswith(q) or n.upper().startswith(q) else 2
    newest = max(v[2] for v in cands.values())
    cutoff = (dt.date.fromisoformat(newest) - dt.timedelta(days=21)).isoformat()
    # markets still reporting first (not discontinued), then exact/prefix name matches, then biggest open interest
    ranked = sorted(cands.items(), key=lambda kv: (kv[1][2] < cutoff, tier(kv[1][0]), -kv[1][1]))
    top_tier = tier(ranked[0][1][0])
    n_top = sum(1 for _, v in ranked if tier(v[0]) == top_tier and v[2] >= cutoff)
    ambiguous = len(ranked) > 1 and (top_tier == 2 or n_top > 1)
    warns = []
    if ambiguous:
        warns.append(f"'{frag}' is ambiguous ({len(ranked)} matches, picked the largest by open interest: "
                     f"{ranked[0][1][0]}); use a longer fragment or an alias")
    return {"ranked": ranked, "how": "fuzzy", "ambiguous": ambiguous, "warnings": warns}


def _cftc_one(frag, weeks):
    res = _resolve(frag)
    ranked = res["ranked"]
    (ds, code), (name, _, _) = ranked[0]
    h = _hist(ds, code)
    if not h:
        raise MTError(f"no data for {name}")
    s = _summ(name, ds, code)
    hist = []
    for i, x in enumerate(h[:weeks]):
        rec = {"date": x["date"], "open_interest": x["oi"]}
        for g, d in x["groups"].items():
            rec[g] = {"net": d["net"], "chg": (d["net"] - h[i + 1]["groups"][g]["net"]) if i + 1 < len(h) else None,
                      "long": d["long"], "short": d["short"]}
        hist.append(rec)
    latest = dt.date.fromisoformat(h[0]["date"])
    st = cot_status(latest)
    warns = list(res["warnings"]) + s["warnings"]
    if st.get("warning"):
        warns.append(st.pop("warning"))
    out = {**_meta(CFTC_SOURCE, h[0]["date"]),
           "market": name, "code": code, "report": _rn(ds), "match": {"query": frag, "how": res["how"],
                                                                      "ambiguous": res["ambiguous"]},
           "summary": s["groups"], "weeks_in_rank": s["weeks_in_rank"], "pctile_n": s["pctile_n"],
           "pctile_window": s["pctile_window"], "pctile_definition": PCTILE_DEF, "history": hist,
           "other_matches": [{"market": n, "code": c[1], "report": _rn(c[0]), "open_interest_max_6m": int(o),
                              "last_report": ls or None} for c, (n, o, ls) in ranked[1:6]],
           "groups_order": [g for g, _, _ in GROUPS[ds]], **st, "warnings": warns}
    return out


def run_cftc(args):
    del _RETR[:]
    if args.market:
        emit(args, _cftc_one(" ".join(args.market), args.weeks), _render_cftc_one)
        return
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda k: _summ(*k), KEY))
    dates = sorted({r["date"] for r in res if r.get("date")})
    latest = dt.date.fromisoformat(dates[-1])
    st = cot_status(latest)
    warns = [w for r in res for w in r.get("warnings", [])]
    if st.get("warning"):
        warns.append(st.pop("warning"))
    if len(dates) > 1:
        warns.append(f"contracts have different report dates: {', '.join(dates)}")
    emit(args, {**_meta(CFTC_SOURCE, dates[-1]), "contracts": res, **st, "pctile_definition": PCTILE_DEF,
                "net_definition": "net = long - short (spreading excluded)", "warnings": warns}, _render_cftc_sum)


def _sgn(n):
    return "-" if n is None else f"{n:+,}"


def _rel_line(d):
    return (f"report date {d['report_date']} (Tue positions), released ~{d['release_est'][:10]} 15:30 ET; "
            f"next report {d['next_report_date']} due ~{d['next_release_est'][:10]} 15:30 ET")


def _render_cftc_sum(d):
    header(f"CFTC COT net positioning, futures-only: {_rel_line(d)}")
    rows = []
    for c in d["contracts"]:
        if "groups" not in c:
            rows.append({"mkt": c["label"], "grp": "n/a"})
            continue
        lab = c["label"]
        for g in c["groups"]:
            rows.append({"mkt": lab, "grp": g["group"], "net": f"{g['net']:+,}", "chg": _sgn(g["chg"]),
                         "pct": "-" if g["pctile_3y"] is None else f"{g['pctile_3y']:.0f}",
                         "poi": fmt_pct(g["net_pct_oi"], 1), "oi": f"{c['open_interest']:,}"})
            lab = ""
    table(rows, [("mkt", "Market"), ("grp", "Group"), ("net", "Net"), ("chg", "w/w"), ("pct", "Pctile3y"),
                 ("poi", "Net/OI"), ("oi", "OpenInt")], right=("net", "chg", "pct", "poi", "oi"))
    n = max((c.get("pctile_n") or 0) for c in d["contracts"])
    print(f"\nNet = long - short (spreads excluded). Pctile3y: {PCTILE_DEF} (N={n} here).")
    print("AssetMgr/LevFunds = TFF (financials); MgdMoney/Prod-Merc = Disaggregated (commodities). `mt cftc <market>` for history.")
    _footer(d)


def _render_cftc_one(d):
    header(f"{d['market']}  [{d['report']} futures-only, code {d['code']}]")
    print(_rel_line(d))
    order = d["groups_order"]
    kg = [g for g in order if g in (KEY_GROUPS[TFF] + KEY_GROUPS[DIS])]
    cols = [("date", "Date"), ("oi", "OpenInt")]
    rows = []
    for h in d["history"]:
        r = {"date": h["date"], "oi": f"{h['open_interest']:,}"}
        for g in order:
            r[g] = f"{h[g]['net']:+,}"
            if g in kg:
                r[g + "c"] = _sgn(h[g]["chg"])
        rows.append(r)
    right = ["oi"]
    for g in order:
        cols.append((g, f"{g} net"))
        right.append(g)
        if g in kg:
            cols.append((g + "c", "w/w"))
            right.append(g + "c")
    table(rows, cols, right=right)
    w = d["pctile_window"]
    print(f"\nPercentile (N={d['pctile_n']} weeks {w[0]}..{w[1]}; share of weekly nets <= current): " +
          ", ".join(f"{s['group']} {s['pctile_3y']:.0f}" for s in d["summary"] if s["pctile_3y"] is not None))
    print("Net = long - short (spreads excluded).")
    if d["other_matches"]:
        print("Other matches: " + "; ".join(f"{m['market']} [{m['code']}]" for m in d["other_matches"]))
    _footer(d)


# ======================================================================
# 2. Congress periodic transaction reports (House clerk)
# ======================================================================
HOUSE_ZIP = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{}FD.zip"
HOUSE_PTR = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{}/{}.pdf"
CONGRESS_SOURCE = "House Clerk financial disclosure index (disclosures-clerk.house.gov) + PTR PDFs"
CONGRESS_NOTE = ("House Clerk filing index (keyless). Ticker/amount detail is parsed best-effort from each PTR PDF "
                 "(text PDFs only; scanned filings are listed for manual review). Senate not covered (efdsearch needs a "
                 "session). For authoritative ticker-level trades use the Equibles connector (GetCongressionalTrades / "
                 "GetMemberTrades) in Claude Code.")
PARSER_V = 2  # bump to invalidate cached parses
LATE_DAYS = 45  # STOCK Act: report within 30 days of notice and at most 45 days after the transaction
_AMT = r"(?:Over\s+)?\$[\d,]+(?:\.\d+)?(?:\s*-\s*(?:\$[\d,]+(?:\.\d+)?)?)?"
_TX_RE = re.compile(r"^(?P<pre>.*?)\s+(?P<type>S \((?i:partial)\)|P|S|E)\s+(?P<tx>\d{2}/\d{2}/\d{4})\s+"
                    r"(?P<nd>\d{2}/\d{2}/\d{4})(?:\s+(?P<amt>" + _AMT + "))?")
_FS_RE = re.compile(r"^\s*F\s+S\s*:\s*(?P<st>\w+)?")  # "Filing Status:" (labels are font-garbled by pdftotext)
_TRAIL_RE = re.compile(r"^\s*(S\s+O\s*:|[DC]\s*:|L\s*:|F\s+S\s*:)")
_HDR_RE = re.compile(r"\bOwner\b|\bAsset\b|Gains|Cap\.|Notification|\bTransaction\b|^\s*(Type|Date|Amount|ID)\b|"
                     r"Filing ID|Clerk of the House|^\s*\*\s*For the complete")
_AMT_OK = re.compile(r"^(Over \$[\d,]+|\$[\d,]+ - \$[\d,]+|\$[\d,]+\.\d\d)$")  # range, Over X, or exact cash amount
_TYPES = {"P": "buy", "S": "sell", "E": "exchange"}


def _mdy(s):
    try:
        return dt.datetime.strptime(s.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _house_index(year):
    """-> (members, index_updated_date_or_None). The zip is cached for 30 min."""
    cp = CACHE_DIR / "congress" / f"{year}FD.zip"
    if cp.exists() and time.time() - cp.stat().st_mtime < 1800:
        raw, ts = cp.read_bytes(), cp.stat().st_mtime
    else:
        raw, ts = get_bytes(HOUSE_ZIP.format(year)), time.time()
        cp.parent.mkdir(parents=True, exist_ok=True)
        cp.write_bytes(raw)
    _RETR.append(ts)
    z = zipfile.ZipFile(io.BytesIO(raw))
    upd = None
    try:
        upd = dt.date(*z.getinfo(f"{year}FD.xml").date_time[:3]).isoformat()
    except Exception:
        pass
    out = []
    for m in ET.fromstring(z.read(f"{year}FD.xml")).iter("Member"):
        g = lambda t: (m.findtext(t) or "").strip()
        fd = _mdy(g("FilingDate"))
        out.append({"member": f"{g('First')} {g('Last')}".strip(), "last": g("Last"), "prefix": g("Prefix"),
                    "state_dst": g("StateDst"), "filing_type": g("FilingType"),
                    "filing_date": fd.isoformat() if fd else None, "doc_id": g("DocID"), "year": g("Year")})
    return out, upd


_PY_TX = re.compile(r"^(?P<type>S \((?i:partial)\)|P|S|E)\s+(?P<dates>\d{2}/\d{2}/\d{4}\s+\d{2}/\d{2}/\d{4})(?:\s+(?P<amt>.*))?$")
_PY_INLINE = re.compile(r"^(?P<pre>.+?)\s+(?P<tail>(?:S \((?i:partial)\)|P|S|E)\s+\d{2}/\d{2}/\d{4}\s+\d{2}/\d{2}/\d{4}.*)$")
_PY_HDR = re.compile(r"^(ID\s+Owner\s+Asset.*|Type|Date|Notification|Date\s+Notification|Amount(\s+Cap\.)?|Cap\.|Gains\s*>|\$200\?)$")
_PY_OWN = re.compile(r"^(?P<id>\d{6,}\s+)?(?P<own>SP|DC|JT)\s+(?P<rest>.+)$")


def _pypdf_layout(text):
    """pypdf text -> pdftotext -layout shape (what _parse_ptr reads). pypdf prints a row's asset lines BEFORE its
    `TYPE date date amount` line and has no column layout, so rejoin them: `[id] OWNER   asset   TYPE dates amount`
    with the asset's other lines under it. Rows are still cross-checked by _parse_ptr's three independent counts."""
    out, pend = [], []
    for ln in text.replace("\x00", " ").splitlines():  # pypdf renders the font-garbled labels as NULs
        t = ln.strip()
        m = _PY_TX.match(t)
        im = _PY_INLINE.match(t) if not m else None
        if _PY_HDR.match(t):  # the table header repeats on every page; it is not part of any row
            out += ["   " + x for x in pend] + [""]
            pend = []
        elif im:  # the whole row on one line: `SP Asset [ST] S 08/04/2026 08/31/2026 $1 -`
            out += ["   " + x for x in pend]
            pend = []
            om = _PY_OWN.match(im.group("pre"))
            out.append(f"{om.group('id') or ''}{om.group('own')}   {om.group('rest')}   {im.group('tail')}" if om
                       else f"{im.group('pre')}   {im.group('tail')}")
        elif m and pend:
            first = pend[0]
            om = _PY_OWN.match(first)
            head = f"{om.group('id') or ''}{om.group('own')}   {om.group('rest')}" if om else first
            out.append(f"{head}   {m.group('type')}   {m.group('dates')}   {m.group('amt') or ''}".rstrip())
            out += ["   " + x for x in pend[1:]]
            pend = []
        elif (not t or "$" in t or _HDR_RE.search(t) or _TRAIL_RE.match(t) or _FS_RE.match(t) or m
              or t.startswith(("Name:", "Status:", "State/District:"))):
            out += ["   " + x for x in pend]
            pend = []
            out.append(ln)
        else:
            pend.append(t)
    return "\n".join(out + ["   " + x for x in pend])


_EXTRACTOR = ["none"]   # which extractor produced the last _pdf_text result: pdftotext | pypdf | none


def _pdf_text(pdf):
    """pdftotext -layout when present; else pypdf (a pure-Python dependency, the Windows path) reshaped by
    _pypdf_layout. Returns None when neither can read the PDF. `_EXTRACTOR[0]` records which one was used."""
    _EXTRACTOR[0] = "none"
    if shutil.which("pdftotext"):
        try:
            p = subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf, capture_output=True, timeout=60)
            if p.returncode == 0:
                _EXTRACTOR[0] = "pdftotext"
                return p.stdout.decode("utf-8", "replace")
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        import pypdf
        pages = [_pypdf_layout((pg.extract_text() or "").replace("\x00", " ")) for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages]
        _EXTRACTOR[0] = "pypdf"
        return "\f".join(pages)
    except Exception:
        return None


def _left(ln):
    return re.split(r"\s{3,}", ln.strip())[0] if ln.strip() else ""


def _confidence(t):
    notes = []
    if not t["tx_date"] or not t["notified"]:
        notes.append("date missing")
    if not _AMT_OK.match(t["amount"] or ""):
        notes.append("amount incomplete")
    if notes:
        return "low", notes
    if not t["asset_type"]:
        notes.append("no [asset type] tag")
    if not t["ticker"]:
        notes.append("no ticker (bond/fund/other)")
    if t.get("_wrapped"):
        notes.append("asset name wrapped over lines")
    return ("high" if not notes or notes == ["asset name wrapped over lines"] else "medium"), notes


def _parse_ptr(text):
    """pdftotext -layout text of a House PTR -> dict(trades, rows_expected, rows_fs, rows_anchor, rows_parsed,
    pages, filing_id, pdf_name, warnings). Anchor = the line carrying type + transaction date + notification date;
    each transaction ends with its own 'Filing Status' line, so three independent counts are compared."""
    lines = text.splitlines()
    anchors = [i for i, ln in enumerate(lines) if _TX_RE.match(ln)]
    fs = [i for i, ln in enumerate(lines) if _FS_RE.match(ln)]
    datepairs = len(re.findall(r"\d{2}/\d{2}/\d{4}\s+\d{2}/\d{2}/\d{4}", text))
    trades = []
    for a in anchors:
        m = _TX_RE.match(lines[a])
        nxt = next((j for j in fs if j > a), None)
        status = None
        if nxt is not None and nxt - a <= 8:
            after = lines[a + 1:nxt]
            status = (_FS_RE.match(lines[nxt]).group("st") or "").lower() or None
        else:
            after = lines[a + 1:a + 4]
        before, k = [], a - 1
        while (k >= 0 and len(before) < 2 and lines[k].strip() and not _TRAIL_RE.match(lines[k])
               and not _HDR_RE.search(lines[k]) and "$" not in lines[k] and not _TX_RE.match(lines[k])):
            before.insert(0, _left(lines[k]))
            k -= 1
        pre = re.sub(r"^\s*\d{6,}\s+", "", m.group("pre"))  # amended rows carry a numeric transaction ID
        om = re.match(r"^\s*(SP|DC|JT)\s{2,}(.*)$", pre)
        owner, asset = (om.group(1), om.group(2).strip()) if om else ("Self", pre.strip())
        amt = (m.group("amt") or "").strip()
        parts = before + [asset]
        for ln in after:
            if not ln.strip():
                continue
            left = _left(ln)
            am = re.search(_AMT, ln)
            if am and (not amt or amt.endswith("-")):  # wrap-around amount: '$15,001 -' / '$50,000'
                amt = (amt + " " + am.group(0)).strip()
            if "$" in ln:
                left = ln.strip().split("$")[0].strip()
                left = re.split(r"\s{3,}", left)[0].strip()
            if left and not _TRAIL_RE.match(ln):
                parts.append(left)
        amt = re.sub(r"\s+", " ", amt)
        atext = re.sub(r"\s+", " ", " ".join(p for p in parts if p))
        tk = re.search(r"\(([A-Z][A-Z0-9.\-/]{0,6})\)\s*\[[A-Z]{2}[\]}]", atext) or \
            re.search(r"\(([A-Z][A-Z0-9.\-]{0,5})\)", atext)
        at = re.search(r"\[([A-Z]{2})[\]}]", atext)
        name = re.sub(r"\s*\[[A-Z]{2}[\]}]|\s*\([A-Z][A-Z0-9.\-/]{0,6}\)", "", atext).strip()
        tx, nd = _mdy(m.group("tx")), _mdy(m.group("nd"))
        ty = m.group("type")
        t = {"owner": owner, "asset": name[:60], "ticker": tk.group(1) if tk else None,
             "asset_type": at.group(1) if at else None, "type": _TYPES.get(ty, "sell (partial)"),
             "tx_date": tx.isoformat() if tx else None, "notified": nd.isoformat() if nd else None,
             "amount": amt, "filing_status": status, "_wrapped": bool(before)}
        t["parse_confidence"], t["parse_notes"] = _confidence(t)
        del t["_wrapped"]
        trades.append(t)
    expected = max(len(fs), len(anchors), datepairs)
    warns = []
    if not (len(fs) == len(anchors) == datepairs == len(trades)):
        warns.append(f"row count mismatch: filing-status lines {len(fs)}, transaction lines {len(anchors)}, "
                     f"date pairs {datepairs}, parsed {len(trades)}")
    fid = re.search(r"Filing ID #(\d+)", text)
    nm = re.search(r"^\s*Name:\s+(.+)$", text, re.M)
    return {"trades": trades, "rows_expected": expected, "rows_fs": len(fs), "rows_anchor": len(anchors),
            "rows_datepairs": datepairs, "rows_parsed": len(trades), "pages": text.count("\f") + (1 if text.strip() else 0),
            "filing_id": fid.group(1) if fid else None, "pdf_name": nm.group(1).strip() if nm else None,
            "text_chars": len(text.strip()), "warnings": warns}


def _norm(s):
    return re.sub(r"[^a-z]", "", s.lower())


def _fetch_pdf(url, tries=5):
    """The Clerk site answers bursts with transient 403/429/5xx; back off and retry (failures are never cached)."""
    last = None
    for i in range(tries):
        try:
            r = requests.get(url, headers={"User-Agent": UA_BROWSER}, timeout=60)
            if r.status_code == 200:
                return r.content
            last = f"HTTP {r.status_code}"
            if r.status_code == 404:
                break
        except requests.RequestException as e:
            last = type(e).__name__
        time.sleep(1.5 * (i + 1))
    raise MTError(f"{last} for {url}")


def _ptr_trades(f):
    """Parse (cached) one filing -> parse result dict + cache time. Never raises."""
    cp = CACHE_DIR / "congress" / f"v{PARSER_V}_{f['year']}_{f['doc_id']}.json"
    if cp.exists():
        res = json.loads(cp.read_text(encoding="utf-8-sig"))
        res["_ts"] = cp.stat().st_mtime
        return res
    try:
        pdf = _fetch_pdf(HOUSE_PTR.format(f["year"], f["doc_id"]))
    except Exception as e:
        return {"error": f"download failed: {e}", "trades": [], "warnings": [], "_ts": time.time()}
    text = _pdf_text(pdf)
    if text is None:
        return {"error": "no pdf text extractor (pip install pypdf, or install poppler pdftotext)", "trades": [], "warnings": [],
                "_ts": time.time()}
    res = _parse_ptr(text)
    if _EXTRACTOR[0] == "pypdf":   # no column layout: say so instead of implying pdftotext-grade parsing
        res["warnings"].append("text via pypdf (pdftotext not installed): rows are rebuilt without column layout; "
                               "the row-count cross-check above is the accuracy test, verify against the PDF")
    if res["text_chars"] < 200:
        res["error"] = "scanned image PDF (no text layer): open the PDF manually"
    elif not res["trades"]:
        res["error"] = "text PDF but no transaction rows recognised: open the PDF manually"
    if res["filing_id"] and res["filing_id"] != str(f["doc_id"]):
        res["warnings"].append(f"PDF Filing ID {res['filing_id']} != index DocID {f['doc_id']}")
    if res["pdf_name"] and _norm(f["last"]) and _norm(f["last"]) not in _norm(res["pdf_name"]):
        res["warnings"].append(f"PDF name '{res['pdf_name']}' does not contain index last name '{f['last']}'")
    cp.parent.mkdir(parents=True, exist_ok=True)
    paths.atomic_write_text(cp, json.dumps(res))
    res["_ts"] = time.time()
    return res


def _delay(filed, tx):
    try:
        return (dt.date.fromisoformat(filed) - dt.date.fromisoformat(tx)).days
    except (TypeError, ValueError):
        return None


def _lateness(filed, tx, notified, status):
    """-> (delay_days, late, reason). STOCK Act: file within 30 days of notification and at most 45 days after the
    trade. Amended filings carry the amendment date, so lateness cannot be judged (late = None)."""
    dly = _delay(filed, tx)
    if status == "amended":
        return dly, None, "amended filing: original filing date unknown, lateness not assessed"
    if dly is None:
        return dly, None, None
    dn = _delay(filed, notified)
    if dly > LATE_DAYS:
        return dly, True, f"filed {dly}d after trade (limit {LATE_DAYS}d)"
    if dn is not None and dn > 30:
        return dly, True, f"filed {dn}d after notification (limit 30d)"
    return dly, False, None


def run_congress(args):
    del _RETR[:]
    today = dt.date.today()
    start = today - dt.timedelta(days=args.days)
    filings, warns, upd = [], [], None
    for y in sorted({start.year, today.year}):
        try:
            rows, u = _house_index(y)
            filings += rows
            upd = u if y == today.year else upd
        except MTError as e:
            if y == today.year:
                raise
            warns.append(f"prior-year index {y} unavailable ({e}); filings from that year are missing")
    toks = [t.lower() for t in (args.name or "").split()]
    sel = [f for f in filings if f["filing_type"] == "P" and f["filing_date"] and f["filing_date"] >= start.isoformat()
           and all(t in (f["member"] + " " + f["state_dst"]).lower() for t in toks)]
    sel.sort(key=lambda f: f["filing_date"], reverse=True)
    for f in sel:
        f["url"] = HOUSE_PTR.format(f["year"], f["doc_id"])
    parse = sel[:args.max_filings] if not args.filings_only else []
    if len(sel) > len(parse) and parse:
        warns.append(f"only the newest {len(parse)} of {len(sel)} PTR filings were parsed (raise --max-filings)")
    trades, unparsed, nbad = [], [], 0
    if parse:
        with ThreadPoolExecutor(4) as ex:
            results = list(ex.map(_ptr_trades, parse))
        for f, r in zip(parse, results):
            _RETR.append(r["_ts"])
            f["parsed"] = not r.get("error")
            for w in r.get("warnings", []):
                warns.append(f"{f['member']} {f['doc_id']}: {w}")
            if r.get("error"):
                nbad += 1
                unparsed.append({"member": f["member"], "state_dst": f["state_dst"], "filing_date": f["filing_date"],
                                 "doc_id": f["doc_id"], "url": f["url"], "reason": r["error"]})
            for t in r["trades"]:
                dly, late, reason = _lateness(f["filing_date"], t["tx_date"], t["notified"], t.get("filing_status"))
                trades.append({"member": f["member"], "state_dst": f["state_dst"], "filing_date": f["filing_date"],
                               "doc_id": f["doc_id"], "url": f["url"], "delay_days": dly, "late": late,
                               "late_reason": reason, "amended": t.get("filing_status") == "amended", **t})
    ntrades_all = len(trades)
    if not args.all:
        trades = [t for t in trades if t["ticker"]]
    trades.sort(key=lambda t: (t["tx_date"] or "", t["filing_date"]), reverse=True)
    low = sum(1 for t in trades if t["parse_confidence"] == "low")
    if low:
        warns.append(f"{low} trades have low parse confidence (amount/date incomplete): check the PDF")
    if any(t["amended"] for t in trades):
        warns.append("amended filings present: they may restate trades already reported in an earlier filing "
                     "(possible double count); late flag not assessed for them")
    sel_dates = [f["filing_date"] for f in sel]
    tdates = [t["tx_date"] for t in trades if t["tx_date"]]
    shown = trades[:args.n]
    data = {**_meta(CONGRESS_SOURCE, max(sel_dates) if sel_dates else (upd or today.isoformat())),
            "index_updated": upd, "latest_trade_date": max(tdates) if tdates else None, "note": CONGRESS_NOTE,
            "window": {"from": start.isoformat(), "to": today.isoformat()}, "ptr_filings_total": len(sel),
            "filings_parsed": len(parse), "parse_failures": nbad, "trades_parsed_total": ntrades_all,
            "trades_total": len(trades), "trades_shown": len(shown), "trades": shown,
            "unparsed_filings": unparsed,
            "filings": sel[:args.n] if args.filings_only else [
                {k: f[k] for k in ("member", "state_dst", "filing_date", "doc_id", "url")} for f in sel[:args.n]],
            "warnings": warns}
    emit(args, data, _render_congress)


def _render_congress(d):
    header(f"House PTR filings {d['window']['from']} .. {d['window']['to']}: {d['ptr_filings_total']} filings"
           + (f", parsed {d['filings_parsed']}, {d['parse_failures']} need manual review" if d["filings_parsed"] else ""))
    if d["trades"]:
        rows = [{"tx": t["tx_date"], "filed": t["filing_date"],
                 "dly": "-" if t["delay_days"] is None else f"{t['delay_days']}d" + ("!" if t["late"] else ""),
                 "member": f"{t['member']} ({t['state_dst']})"[:28], "own": t["owner"],
                 "ty": t["type"] + (" [A]" if t["amended"] else ""), "tk": t["ticker"] or t["asset_type"] or "-",
                 "asset": t["asset"][:30], "amt": t["amount"], "cf": t["parse_confidence"][0].upper()}
                for t in d["trades"]]
        table(rows, [("tx", "TxDate"), ("filed", "Filed"), ("dly", "Delay"), ("member", "Member"), ("own", "Own"),
                     ("ty", "Type"), ("tk", "Ticker"), ("asset", "Asset"), ("amt", "Amount"), ("cf", "Cf")])
        print(f"(showing {d['trades_shown']} of {d['trades_total']} trades; Delay = filing date - trade date, '!' = late "
              f"(>{LATE_DAYS}d or >30d after notification); [A] = amended filing; Cf = parse confidence H/M/L)")
    elif d["filings"] and not d["filings_parsed"]:
        rows = [{"filed": f["filing_date"], "member": f"{f['member']} ({f['state_dst']})", "doc": f["doc_id"],
                 "url": f["url"]} for f in d["filings"]]
        table(rows, [("filed", "Filed"), ("member", "Member"), ("doc", "DocID"), ("url", "PDF")])
    if d["unparsed_filings"]:
        print("\nNeeds manual review (open the PDF):")
        table([{"filed": u["filing_date"], "member": f"{u['member']} ({u['state_dst']})", "why": u["reason"][:34],
                "url": u["url"]} for u in d["unparsed_filings"]],
              [("filed", "Filed"), ("member", "Member"), ("why", "Reason"), ("url", "PDF")])
    print("\n" + d["note"])
    _footer(d)


# ======================================================================
# 3. FINRA daily short sale volume
# ======================================================================
FINRA = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{}.txt"
FINRA_SOURCE = "FINRA Reg SHO daily short sale volume, CNMS consolidated file (cdn.finra.org/equity/regsho/daily)"
FINRA_FEED = ("CNMS = consolidated FINRA file (Nasdaq/NYSE TRFs + ORF, 'Market' column e.g. B,Q,N): off-exchange "
              "trade reports only, so TotalVolume is NOT full consolidated-tape volume")


def _parse_finra(txt):
    out = {}
    for ln in txt.splitlines()[1:]:
        p = ln.split("|")
        if len(p) >= 5:
            try:
                out[p[1]] = (float(p[2]), float(p[3]), float(p[4]))
            except ValueError:
                pass
    return out


def _finra_day(d):
    """-> {sym: (short, exempt, total)} or None if no file for that date."""
    try:
        txt = _cget(FINRA.format(d.strftime("%Y%m%d")), ttl=12 * 3600, retries=0)
    except MTError:
        return None
    return _parse_finra(txt)


def _weekdays_between(a, b):
    """Number of weekdays in (a, b]."""
    n, d = 0, a
    while d < b:
        d += dt.timedelta(days=1)
        n += d.weekday() < 5
    return n


def expected_finra_date(now=None):
    """Latest trading date whose file should be published (files appear ~evening ET; 19:00 ET used)."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(ET_TZ)
    d = now.date()
    if now.hour < 19 or d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def run_short(args):
    del _RETR[:]
    end = dt.date.fromisoformat(args.date) if args.date else dt.date.today()
    days, d, tries = [], end, 0
    want = 1 if not args.tickers else args.hist
    while len(days) < want and tries < 20:
        if d.weekday() < 5:
            day = _finra_day(d)
            if day is not None:
                days.append((d, day))
            elif args.date and not days:
                raise MTError(f"no FINRA short-volume file for {d} (holiday/weekend/not yet published)")
        d -= dt.timedelta(days=1)
        tries += 1
    if not days:
        raise MTError("FINRA daily short-volume files unreachable or none found in the last 4 weeks "
                      "(cdn.finra.org/equity/regsho/daily). Try Equibles GetShortVolume instead.")
    ratio = lambda t: round(100 * t[0] / t[2], 2) if t[2] else None
    latest_d, latest = days[0]
    warns = []
    if not args.date:
        exp = expected_finra_date()
        lag = _weekdays_between(latest_d, exp)
        if lag > 0:
            warns.append(f"stale: latest FINRA file is {latest_d}, expected {exp} ({lag} trading day(s) behind; "
                         "market holiday or delayed publication)")
    base = {**_meta(FINRA_SOURCE, latest_d.isoformat()), "file_date": latest_d.isoformat(),
            "file": FINRA.format(latest_d.strftime("%Y%m%d")), "feed": FINRA_FEED}
    if args.tickers:
        res = []
        for tk in [t.upper() for t in args.tickers]:
            hist = [{"date": dd.isoformat(), "short_volume": int(round(x[tk][0])), "exempt": int(round(x[tk][1])),
                     "total_volume": int(round(x[tk][2])), "short_ratio_pct": ratio(x[tk])} for dd, x in days if tk in x]
            if not hist:
                warns.append(f"{tk} not in the FINRA file(s) for {latest_d} (check the symbol; class shares use e.g. BRK.B)")
            res.append({"ticker": tk, "latest": hist[0] if hist else None, "history": hist})
        emit(args, {**base, "date": latest_d.isoformat(), "tickers": res, "warnings": warns}, _render_short_t)
        return
    tot_s = sum(v[0] for v in latest.values())
    tot_v = sum(v[2] for v in latest.values())
    top = sorted(latest.items(), key=lambda kv: -kv[1][2])[:args.n]
    emit(args, {**base, "date": latest_d.isoformat(),
                "market_short_ratio_pct": round(100 * tot_s / tot_v, 2) if tot_v else None, "symbols": len(latest),
                "top_by_volume": [{"ticker": k, "short_volume": int(round(v[0])), "total_volume": int(round(v[2])),
                                   "short_ratio_pct": ratio(v)} for k, v in top], "warnings": warns},
         _render_short_m)


def _render_short_t(d):
    header(f"FINRA short sale volume, latest file {d['date']} (ShortVolume / TotalVolume)")
    for t in d["tickers"]:
        if not t["latest"]:
            print(f"\n{t['ticker']}: not in file")
            continue
        rows = [{"date": h["date"], "sv": f"{h['short_volume']:,}", "tv": f"{h['total_volume']:,}",
                 "r": f"{h['short_ratio_pct']:.1f}%"} for h in t["history"]]
        print(f"\n{t['ticker']}")
        table(rows, [("date", "Date"), ("sv", "ShortVol"), ("tv", "TotalVol"), ("r", "Short%")], right=("sv", "tv", "r"))
    print("\n" + d["feed"] + ". Short volume ratio is not short interest.")
    _footer(d)


def _render_short_m(d):
    header(f"FINRA short sale volume {d['date']}: market short ratio {d['market_short_ratio_pct']}% over {d['symbols']:,} symbols")
    rows = [{"t": x["ticker"], "sv": f"{x['short_volume']:,}", "tv": f"{x['total_volume']:,}",
             "r": f"{x['short_ratio_pct']:.1f}%"} for x in d["top_by_volume"]]
    table(rows, [("t", "Ticker"), ("sv", "ShortVol"), ("tv", "TotalVol"), ("r", "Short%")], right=("sv", "tv", "r"))
    print("\n" + d["feed"] + ".")
    print("Short volume ratio is NOT short interest (market makers' hedging inflates it; normal range ~40-55%).")
    _footer(d)


# ======================================================================
# 4. Crypto (CoinGecko, keyless) with a Yahoo cross-check
# ======================================================================
CG_URL = "https://api.coingecko.com/api/v3/coins/markets"
YF_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{}-USD"
CRYPTO_SOURCE = "CoinGecko /coins/markets (USD), price cross-checked against Yahoo Finance <SYM>-USD"
PRICE_TOL_PCT = 1.0


def _yahoo_price(sym):
    try:
        j = get_json(YF_URL.format(sym.upper()), params={"interval": "1d", "range": "1d"}, ttl=0, retries=0, timeout=10)
        m = j["chart"]["result"][0]["meta"]
        return {"price": float(m["regularMarketPrice"]), "time": _utc_iso(m["regularMarketTime"])}
    except Exception:
        return None


def _gecko_rows(prm):
    """-> (rows, retrieved_ts, stale_cache). 429s are retried; if still limited, fall back to an old cache entry."""
    p = _cache_path(CG_URL, prm)
    last = None
    for attempt in range(4):
        try:
            rows = get_json(CG_URL, ttl=60, params=prm)
            return rows, (p.stat().st_mtime if p.exists() else time.time()), False
        except MTError as e:
            last = e
            if "429" not in str(e):
                raise
            if attempt < 3:
                time.sleep(5 * (attempt + 1))
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8-sig")), p.stat().st_mtime, True
    raise MTError(f"{last} (CoinGecko free-tier rate limit; retry in a minute)")


def run_crypto(args):
    del _RETR[:]
    syms = [s.lower() for s in (args.symbols or ["btc", "eth", "sol"])]
    prm = {"vs_currency": "usd", "symbols": ",".join(syms), "price_change_percentage": "24h,7d",
           "order": "market_cap_desc", "per_page": 250}
    rows, ts, stale_cache = _gecko_rows(prm)
    _RETR.append(ts)
    best = {}
    for r in rows:  # several coins can share a symbol; keep the biggest by market cap
        s = r["symbol"].lower()
        if s not in best or (r.get("market_cap") or 0) > (best[s].get("market_cap") or 0):
            best[s] = r
    warns, out = [], []
    if stale_cache:
        warns.append(f"CoinGecko rate-limited: showing cached data from {_utc_iso(ts)}")
    with ThreadPoolExecutor(4) as ex:
        yahoo = dict(zip(syms, ex.map(_yahoo_price, syms)))
    for s in syms:
        r = best.get(s)
        if not r:
            out.append({"symbol": s.upper(), "error": "not found"})
            continue
        y = yahoo.get(s)
        chk = None
        if y and r["current_price"]:
            diff = round(100.0 * (r["current_price"] - y["price"]) / y["price"], 2)
            chk = {"yahoo_price": y["price"], "yahoo_time": y["time"], "diff_pct": diff, "ok": abs(diff) <= PRICE_TOL_PCT}
            if not chk["ok"]:
                warns.append(f"{s.upper()}: CoinGecko {r['current_price']:,.4g} vs Yahoo {y['price']:,.4g} differ "
                             f"{diff:+.2f}% (> {PRICE_TOL_PCT:.0f}%): treat the price as unreliable until rechecked")
        else:
            warns.append(f"{s.upper()}: Yahoo cross-check unavailable")
        out.append({"symbol": s.upper(), "name": r["name"], "price": r["current_price"],
                    "chg_24h_pct": r.get("price_change_percentage_24h"),
                    "chg_7d_pct": r.get("price_change_percentage_7d_in_currency"), "market_cap": r.get("market_cap"),
                    "rank": r.get("market_cap_rank"), "volume_24h": r.get("total_volume"), "ath": r.get("ath"),
                    "ath_chg_pct": r.get("ath_change_percentage"), "last_updated": r.get("last_updated"),
                    "price_check": chk})
    lu = [c["last_updated"] for c in out if c.get("last_updated")]
    as_of = _utc_iso(ts)
    try:
        qt = max(dt.datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp() for x in lu)
        as_of, age = _utc_iso(qt), time.time() - qt
        if age > 900:
            warns.append(f"CoinGecko quote time {as_of} is {int(age // 60)} min old")
    except ValueError:
        pass
    emit(args, {**_meta(CRYPTO_SOURCE, as_of), "vs": "usd", "stale_cache": stale_cache, "coins": out,
                "warnings": warns}, _render_crypto)


def _render_crypto(d):
    header("Crypto (CoinGecko, USD)")
    rows = []
    for c in d["coins"]:
        if c.get("error"):
            rows.append({"s": c["symbol"], "n": c["error"]})
            continue
        p = c["price"]
        pc = c.get("price_check")
        rows.append({"s": c["symbol"], "n": c["name"], "p": f"{p:,.2f}" if p >= 1 else f"{p:.6g}",
                     "d": fmt_pct(c["chg_24h_pct"]), "w": fmt_pct(c["chg_7d_pct"]), "mc": fmt_num(c["market_cap"]),
                     "v": fmt_num(c["volume_24h"]), "rk": c["rank"], "ath": fmt_pct(c["ath_chg_pct"], 1),
                     "y": "n/a" if not pc else f"{pc['diff_pct']:+.2f}%" + ("" if pc["ok"] else " !")})
    table(rows, [("s", "Sym"), ("n", "Name"), ("p", "Price"), ("d", "24h"), ("w", "7d"), ("mc", "MktCap"),
                 ("v", "Vol24h"), ("rk", "Rank"), ("ath", "vsATH"), ("y", "vsYahoo")],
          right=("p", "d", "w", "mc", "v", "rk", "ath", "y"))
    print("\nvsYahoo = CoinGecko price relative to Yahoo <SYM>-USD (warns if beyond 1%).")
    _footer(d)


# ======================================================================
def register(sub):
    p = sub.add_parser("cftc", help="CFTC Commitments of Traders positioning (key contracts or one market's history)",
                       description="CFTC COT (futures-only). No arg: net positioning for key contracts (TFF: asset mgr / "
                                   "leveraged funds; Disaggregated: managed money / producers) with w/w change and 3y "
                                   "percentile. Shows report date and estimated release; warns when a newer report is due.")
    p.add_argument("market", nargs="*", metavar="MARKET_FRAGMENT", help="e.g. gold, 'nasdaq', 10y, vix, 'euro fx', wti")
    p.add_argument("--weeks", type=int, default=8)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_cftc)

    p = sub.add_parser("congress", help="Congress (House) periodic transaction reports",
                       description="House Clerk PTR filings, with best-effort ticker/amount parsing from the PTR PDFs "
                                   "(row counts are cross-checked; scanned PDFs are listed for manual review). Senate is "
                                   "not covered. For authoritative ticker-level congressional trades use the Equibles "
                                   "connector (GetCongressionalTrades / GetMemberTrades) in Claude Code.")
    p.add_argument("--name", help="member name fragment (e.g. 'pelosi', 'allen ga12')")
    p.add_argument("--days", type=int, default=45, help="filing-date window (default 45)")
    p.add_argument("-n", type=int, default=40, help="max rows shown")
    p.add_argument("--max-filings", type=int, default=60, help="max PDFs to download/parse, newest first (default 60)")
    p.add_argument("--filings-only", action="store_true", help="skip PDF parsing; list filings + links only")
    p.add_argument("--all", action="store_true", help="include non-ticker assets (treasuries, funds, etc.)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_congress)

    p = sub.add_parser("short", help="FINRA daily short sale volume ratio",
                       description="FINRA consolidated (CNMS, off-exchange TRF/ORF) daily short sale volume "
                                   "(ShortVolume/TotalVolume). Not short interest.")
    p.add_argument("tickers", nargs="*", metavar="TICKER")
    p.add_argument("--date", help="YYYY-MM-DD (default: latest available trading day)")
    p.add_argument("--hist", type=int, default=5, help="trading days of history when tickers given (default 5)")
    p.add_argument("-n", type=int, default=25, help="rows for the no-ticker top-volume list")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_short)

    p = sub.add_parser("crypto", help="Crypto prices via CoinGecko (keyless), cross-checked vs Yahoo")
    p.add_argument("symbols", nargs="*", metavar="SYMBOL", help="default: BTC ETH SOL")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_crypto)
