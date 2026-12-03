"""Flows & positioning: CFTC COT, Congress PTR filings, FINRA short volume, crypto (all keyless)."""
import datetime as dt
import io
import json
import re
import shutil
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree as ET

import requests

from .core import (CACHE_DIR, MTError, UA_BROWSER, emit, fmt_num, fmt_pct, get, get_bytes,
                   get_json, header, table)

# ======================================================================
# 1. CFTC Commitments of Traders
# ======================================================================
CFTC = "https://publicreporting.cftc.gov/resource/{}.json"
TFF, DIS = "gpe5-46if", "72hh-3qpy"  # TFF futures-only, Disaggregated futures-only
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
# label, dataset, CFTC contract market code
KEY = [("S&P 500 E-mini", TFF, "13874A"), ("Nasdaq-100 E-mini", TFF, "209742"),
       ("UST 10Y", TFF, "043602"), ("UST 2Y", TFF, "042601"), ("VIX", TFF, "1170E1"),
       ("USD Index", TFF, "098662"), ("EUR", TFF, "099741"), ("JPY", TFF, "097741"),
       ("Bitcoin (CME)", TFF, "133741"), ("Gold", DIS, "088691"), ("Silver", DIS, "084691"),
       ("Copper", DIS, "085692"), ("WTI crude", DIS, "067651")]
ALIASES = {"es": "E-MINI S&P 500", "spx": "E-MINI S&P 500", "sp500": "E-MINI S&P 500", "s&p": "E-MINI S&P 500",
           "nq": "NASDAQ MINI", "nasdaq": "NASDAQ MINI", "10y": "UST 10Y NOTE", "2y": "UST 2Y NOTE",
           "5y": "UST 5Y NOTE", "30y": "UST BOND", "eur": "EURO FX", "euro": "EURO FX", "jpy": "JAPANESE YEN",
           "yen": "JAPANESE YEN", "btc": "BITCOIN - CHICAGO", "bitcoin": "BITCOIN - CHICAGO", "eth": "ETHER CASH",
           "wti": "WTI-PHYSICAL", "oil": "WTI-PHYSICAL", "crude": "WTI-PHYSICAL", "dxy": "USD INDEX",
           "gbp": "BRITISH POUND", "nat gas": "NAT GAS NYME", "natgas": "NAT GAS NYME", "gas": "NAT GAS NYME",
           "russell": "RUSSELL E-MINI", "r2k": "RUSSELL E-MINI"}


def _soda(ds, **params):
    return get_json(CFTC.format(ds), params=params, ttl=3 * 3600)


def _hist(ds, code, weeks_back=170):
    since = (dt.date.today() - dt.timedelta(weeks=weeks_back)).isoformat()
    rows = _soda(ds, **{"$where": f"cftc_contract_market_code='{code}' AND report_date_as_yyyy_mm_dd>='{since}'",
                        "$order": "report_date_as_yyyy_mm_dd DESC", "$limit": 200})
    out = []
    for r in rows:
        rec = {"date": r["report_date_as_yyyy_mm_dd"][:10], "oi": int(float(r.get("open_interest_all") or 0)),
               "market": r["market_and_exchange_names"], "groups": {}}
        for name, lo, sh in GROUPS[ds]:
            lg, st = int(float(r.get(lo) or 0)), int(float(r.get(sh) or 0))
            rec["groups"][name] = {"long": lg, "short": st, "net": lg - st}
        out.append(rec)
    return out  # newest first


def _pctile(vals, cur):
    if not vals:
        return None
    return round(100.0 * sum(1 for v in vals if v <= cur) / len(vals), 0)


def _summ(label, ds, code):
    h = _hist(ds, code)
    if not h:
        return {"label": label, "code": code, "error": "no data"}
    rows = []
    for g in KEY_GROUPS[ds]:
        nets = [x["groups"][g]["net"] for x in h]
        cur = nets[0]
        prev = nets[1] if len(nets) > 1 else None
        rows.append({"group": g, "net": cur, "chg": None if prev is None else cur - prev,
                     "pctile_3y": _pctile(nets[:156], cur),
                     "net_pct_oi": round(100.0 * cur / h[0]["oi"], 1) if h[0]["oi"] else None})
    return {"label": label, "market": h[0]["market"], "code": code, "report": "TFF" if ds == TFF else "Disaggregated",
            "date": h[0]["date"], "open_interest": h[0]["oi"], "weeks_in_rank": min(156, len(h)), "groups": rows}


def _resolve(frag):
    f = frag.strip()
    q = ALIASES.get(f.lower(), f).upper().replace("'", "''")
    since = (dt.date.today() - dt.timedelta(days=200)).isoformat()
    cands = {}
    for ds in (TFF, DIS):
        where = f"report_date_as_yyyy_mm_dd>='{since}'" + "".join(
            f" AND upper(market_and_exchange_names) like '%{t}%'" for t in q.split())
        rows = _soda(ds, **{"$select": "cftc_contract_market_code,market_and_exchange_names,max(open_interest_all) as oi",
                            "$group": "cftc_contract_market_code,market_and_exchange_names", "$where": where, "$limit": 50})
        for r in rows:
            cands[(ds, r["cftc_contract_market_code"])] = (r["market_and_exchange_names"], float(r.get("oi") or 0))
    if not cands:
        raise MTError(f"no CFTC market matching '{frag}' (active in last ~6 months)")
    ranked = sorted(cands.items(), key=lambda kv: (not kv[1][0].upper().startswith(q), -kv[1][1]))
    return ranked


def _cftc_one(frag, weeks):
    ranked = _resolve(frag)
    (ds, code), (name, _) = ranked[0]
    h = _hist(ds, code)
    s = _summ(name, ds, code)
    hist = []
    for i, x in enumerate(h[:weeks]):
        rec = {"date": x["date"], "open_interest": x["oi"]}
        for g, d in x["groups"].items():
            rec[g] = {"net": d["net"], "chg": (d["net"] - h[i + 1]["groups"][g]["net"]) if i + 1 < len(h) else None,
                      "long": d["long"], "short": d["short"]}
        hist.append(rec)
    return {"market": name, "code": code, "report": "TFF" if ds == TFF else "Disaggregated",
            "summary": s["groups"], "weeks_in_rank": s["weeks_in_rank"], "history": hist,
            "other_matches": [{"market": n, "code": c[1], "report": "TFF" if c[0] == TFF else "Disaggregated"}
                              for c, (n, _) in ranked[1:6]], "groups_order": [g for g, _, _ in GROUPS[ds]]}


def run_cftc(args):
    if args.market:
        data = _cftc_one(" ".join(args.market), args.weeks)
        emit(args, data, _render_cftc_one)
        return
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda k: _summ(*k), KEY))
    emit(args, {"as_of": max((r.get("date") or "" for r in res), default=""), "contracts": res}, _render_cftc_sum)


def _sgn(n):
    return "-" if n is None else f"{n:+,}"


def _render_cftc_sum(d):
    header(f"CFTC COT net positioning (futures-only, report date {d['as_of']}; pctile = rank of net vs last ~3y)")
    rows = []
    for c in d["contracts"]:
        if "groups" not in c:
            rows.append({"mkt": c["label"], "grp": "n/a"})
            continue
        for g in c["groups"]:
            rows.append({"mkt": c["label"], "grp": g["group"], "net": f"{g['net']:+,}", "chg": _sgn(g["chg"]),
                         "pct": "-" if g["pctile_3y"] is None else f"{g['pctile_3y']:.0f}",
                         "poi": fmt_pct(g["net_pct_oi"], 1), "oi": f"{c['open_interest']:,}"})
            c = {**c, "label": ""}
    table(rows, [("mkt", "Market"), ("grp", "Group"), ("net", "Net"), ("chg", "w/w"), ("pct", "Pctile3y"),
                 ("poi", "Net/OI"), ("oi", "OpenInt")], right=("net", "chg", "pct", "poi", "oi"))
    print("\nAssetMgr/LevFunds = TFF (financials); MgdMoney/Prod-Merc = Disaggregated (commodities). `mt cftc <market>` for history.")


def _render_cftc_one(d):
    header(f"{d['market']}  [{d['report']} futures-only, code {d['code']}]")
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
    print("\n3y percentile of net position (%d wks): " % d["weeks_in_rank"] +
          ", ".join(f"{s['group']} {s['pctile_3y']:.0f}" for s in d["summary"] if s["pctile_3y"] is not None))
    if d["other_matches"]:
        print("Other matches: " + "; ".join(m["market"] for m in d["other_matches"]))


# ======================================================================
# 2. Congress periodic transaction reports (House clerk)
# ======================================================================
HOUSE_ZIP = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{}FD.zip"
HOUSE_PTR = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{}/{}.pdf"
CONGRESS_NOTE = ("House Clerk filing index (keyless). Ticker/amount detail is parsed best-effort from each PTR PDF "
                 "(text PDFs only; scanned filings show no trades). Senate not covered (efdsearch needs a session). "
                 "For full ticker-level congressional trades use the Equibles connector (GetCongressionalTrades / "
                 "GetMemberTrades) in Claude Code.")
_TX_RE = re.compile(r"^(?P<pre>.*?)\s+(?P<type>S \(partial\)|P|S|E)\s+(?P<tx>\d{2}/\d{2}/\d{4})\s+(?P<nd>\d{2}/\d{2}/\d{4})"
                    r"(?:\s+(?P<amt>\$[\d,]+(?:\s*-\s*(?:\$[\d,]+)?)?))?")


def _mdy(s):
    try:
        return dt.datetime.strptime(s.strip(), "%m/%d/%Y").date()
    except ValueError:
        return None


def _house_index(year):
    raw = get_bytes(HOUSE_ZIP.format(year))
    z = zipfile.ZipFile(io.BytesIO(raw))
    xml = z.read(f"{year}FD.xml")
    out = []
    for m in ET.fromstring(xml).iter("Member"):
        g = lambda t: (m.findtext(t) or "").strip()
        fd = _mdy(g("FilingDate"))
        out.append({"member": f"{g('First')} {g('Last')}".strip(), "prefix": g("Prefix"), "state_dst": g("StateDst"),
                    "filing_type": g("FilingType"), "filing_date": fd.isoformat() if fd else None,
                    "doc_id": g("DocID"), "year": g("Year")})
    return out


def _pdf_text(pdf):
    if shutil.which("pdftotext"):
        p = subprocess.run(["pdftotext", "-layout", "-", "-"], input=pdf, capture_output=True, timeout=60)
        if p.returncode == 0:
            return p.stdout.decode("utf-8", "replace")
    try:
        import pypdf  # optional
        return "\n".join((pg.extract_text() or "") for pg in pypdf.PdfReader(io.BytesIO(pdf)).pages)
    except Exception:
        return None


def _parse_ptr(text):
    lines = text.splitlines()
    blocks, cur = [], []
    for ln in lines:
        cur.append(ln)
        if re.match(r"^\s*F\s+S\s*:", ln):  # "Filing Status:" (font-garbled) ends a transaction block
            blocks.append(cur)
            cur = []
    trades = []
    for b in blocks:
        body = []
        for ln in b:
            if re.match(r"^\s*S\s+O\s*:", ln):
                break
            if re.match(r"^\s*F\s+S\s*:", ln) or re.match(r"^\s*[DC]\s+:", ln) or "Clerk of the House" in ln:
                continue
            body.append(ln)
        ai = next((i for i, ln in enumerate(body) if _TX_RE.match(ln)), None)
        if ai is None:
            continue
        m = _TX_RE.match(body[ai])
        pre = m.group("pre")
        om = re.match(r"^\s*(SP|DC|JT)\s{2,}(.*)$", pre)
        owner, asset = (om.group(1), om.group(2)) if om else ("Self", pre.strip())
        amt = (m.group("amt") or "").strip()
        parts = [asset]
        for ln in body[max(0, ai - 2):ai]:
            if (not _TX_RE.match(ln) and ln.strip() and "$" not in ln
                    and not re.search(r"Owner|Asset|Gains|Cap\.|Type|Date|Amount|^\s*ID\b", ln)):
                parts.insert(0, re.split(r"\s{3,}", ln.strip())[0])
        for ln in body[ai + 1:ai + 4]:
            left = re.split(r"\s{3,}", ln.strip())[0] if ln.strip() else ""
            if re.search(r"\$[\d,]+", ln):
                am = re.search(r"\$[\d,]+", ln)
                if not amt or amt.endswith("-"):
                    amt = (amt + " " + am.group(0)).strip()
                left = re.split(r"\s{3,}|\$", ln.strip())[0].strip()
            if left:
                parts.append(left)
        atext = " ".join(parts)
        tk = re.search(r"\(([A-Z][A-Z0-9.\-]{0,5})\)", atext)
        at = re.search(r"\[([A-Z]{2})\]", atext)
        name = re.sub(r"\s*\[[A-Z]{2}\]|\s*\([A-Z][A-Z0-9.\-]{0,5}\)", "", atext).strip()
        tx, nd = _mdy(m.group("tx")), _mdy(m.group("nd"))
        trades.append({"owner": owner, "asset": name[:60], "ticker": tk.group(1) if tk else None,
                       "asset_type": at.group(1) if at else None, "type": {"P": "buy", "S": "sell", "E": "exchange"}.get(
                           m.group("type"), "sell (partial)"),
                       "tx_date": tx.isoformat() if tx else None, "notified": nd.isoformat() if nd else None,
                       "amount": amt})
    return trades


def _ptr_trades(f):
    cp = CACHE_DIR / "congress" / f"{f['year']}_{f['doc_id']}.json"
    if cp.exists():
        return json.loads(cp.read_text())
    try:
        pdf = get_bytes(HOUSE_PTR.format(f["year"], f["doc_id"]))
    except Exception as e:
        return {"error": str(e), "trades": []}
    text = _pdf_text(pdf)
    if text is None:
        return {"error": "no pdf text extractor (install poppler pdftotext or pypdf)", "trades": []}
    res = {"trades": _parse_ptr(text)}
    if not res["trades"]:
        res["error"] = "no parseable trades (scanned/odd layout)"
    cp.parent.mkdir(parents=True, exist_ok=True)
    cp.write_text(json.dumps(res))
    return res


def run_congress(args):
    today = dt.date.today()
    start = today - dt.timedelta(days=args.days)
    filings = []
    for y in sorted({start.year, today.year}):
        try:
            filings += _house_index(y)
        except MTError as e:
            if y == today.year:
                raise
    toks = [t.lower() for t in (args.name or "").split()]
    sel = [f for f in filings if f["filing_type"] == "P" and f["filing_date"] and f["filing_date"] >= start.isoformat()
           and all(t in (f["member"] + " " + f["state_dst"]).lower() for t in toks)]
    sel.sort(key=lambda f: f["filing_date"], reverse=True)
    for f in sel:
        f["url"] = HOUSE_PTR.format(f["year"], f["doc_id"])
    parse = sel[:args.max_filings] if not args.filings_only else []
    trades, errs = [], 0
    if parse:
        with ThreadPoolExecutor(8) as ex:
            for f, r in zip(parse, ex.map(_ptr_trades, parse)):
                if r.get("error"):
                    errs += 1
                f["parsed"] = not r.get("error")
                for t in r["trades"]:
                    trades.append({"member": f["member"], "state_dst": f["state_dst"], "filing_date": f["filing_date"],
                                   "doc_id": f["doc_id"], **t})
    if not args.all:
        trades = [t for t in trades if t["ticker"]]
    trades.sort(key=lambda t: (t["tx_date"] or "", t["filing_date"]), reverse=True)
    data = {"source": "house.gov financial disclosure index + PTR PDFs", "note": CONGRESS_NOTE,
            "window": {"from": start.isoformat(), "to": today.isoformat()}, "ptr_filings_total": len(sel),
            "filings_parsed": len(parse), "parse_failures": errs, "trades_total": len(trades),
            "trades": trades[:args.n], "filings": sel[:args.n] if args.filings_only else [
                {k: f[k] for k in ("member", "state_dst", "filing_date", "doc_id", "url")} for f in sel[:args.n]]}
    emit(args, data, lambda d: _render_congress(d, args))


def _render_congress(d, args):
    header(f"House PTR filings {d['window']['from']} .. {d['window']['to']}: {d['ptr_filings_total']} filings"
           + (f", parsed {d['filings_parsed']}, {d['parse_failures']} unparsable" if d["filings_parsed"] else ""))
    if d["trades"]:
        rows = [{"tx": t["tx_date"], "filed": t["filing_date"], "member": f"{t['member']} ({t['state_dst']})"[:30],
                 "own": t["owner"], "ty": t["type"], "tk": t["ticker"] or t["asset_type"] or "-",
                 "asset": t["asset"][:34], "amt": t["amount"]} for t in d["trades"]]
        table(rows, [("tx", "TxDate"), ("filed", "Filed"), ("member", "Member"), ("own", "Own"), ("ty", "Type"),
                     ("tk", "Ticker"), ("asset", "Asset"), ("amt", "Amount")])
    else:
        rows = [{"filed": f["filing_date"], "member": f"{f['member']} ({f['state_dst']})", "doc": f["doc_id"],
                 "url": f["url"]} for f in d["filings"]]
        if rows:
            table(rows, [("filed", "Filed"), ("member", "Member"), ("doc", "DocID"), ("url", "PDF")])
    print("\n" + d["note"])


# ======================================================================
# 3. FINRA daily short sale volume
# ======================================================================
FINRA = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{}.txt"


def _finra_day(d):
    """-> {sym: (short, exempt, total)} or None if no file for that date."""
    ds = d.strftime("%Y%m%d")
    try:
        txt = get(FINRA.format(ds), ttl=12 * 3600, retries=0)
    except MTError:
        return None
    out = {}
    for ln in txt.splitlines()[1:]:
        p = ln.split("|")
        if len(p) >= 5:
            try:
                out[p[1]] = (float(p[2]), float(p[3]), float(p[4]))
            except ValueError:
                pass
    return out


def run_short(args):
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
    if args.tickers:
        res = []
        for tk in [t.upper() for t in args.tickers]:
            hist = [{"date": dd.isoformat(), "short_volume": int(x[tk][0]), "exempt": int(x[tk][1]),
                     "total_volume": int(x[tk][2]), "short_ratio_pct": ratio(x[tk])} for dd, x in days if tk in x]
            res.append({"ticker": tk, "latest": hist[0] if hist else None, "history": hist})
        data = {"source": "FINRA CNMS daily short sale volume (consolidated)", "date": latest_d.isoformat(), "tickers": res}
        emit(args, data, _render_short_t)
        return
    tot_s = sum(v[0] for v in latest.values())
    tot_v = sum(v[2] for v in latest.values())
    top = sorted(latest.items(), key=lambda kv: -kv[1][2])[:args.n]
    data = {"source": "FINRA CNMS daily short sale volume (consolidated)", "date": latest_d.isoformat(),
            "market_short_ratio_pct": round(100 * tot_s / tot_v, 2) if tot_v else None, "symbols": len(latest),
            "top_by_volume": [{"ticker": k, "short_volume": int(v[0]), "total_volume": int(v[2]), "short_ratio_pct": ratio(v)}
                              for k, v in top]}
    emit(args, data, _render_short_m)


def _render_short_t(d):
    header(f"FINRA short sale volume, latest {d['date']} (ShortVolume / TotalVolume)")
    for t in d["tickers"]:
        if not t["latest"]:
            print(f"{t['ticker']}: not in file")
            continue
        rows = [{"date": h["date"], "sv": f"{h['short_volume']:,}", "tv": f"{h['total_volume']:,}",
                 "r": f"{h['short_ratio_pct']:.1f}%"} for h in t["history"]]
        print(f"\n{t['ticker']}")
        table(rows, [("date", "Date"), ("sv", "ShortVol"), ("tv", "TotalVol"), ("r", "Short%")], right=("sv", "tv", "r"))


def _render_short_m(d):
    header(f"FINRA short sale volume {d['date']}: market short ratio {d['market_short_ratio_pct']}% over {d['symbols']:,} symbols")
    rows = [{"t": x["ticker"], "sv": f"{x['short_volume']:,}", "tv": f"{x['total_volume']:,}",
             "r": f"{x['short_ratio_pct']:.1f}%"} for x in d["top_by_volume"]]
    table(rows, [("t", "Ticker"), ("sv", "ShortVol"), ("tv", "TotalVol"), ("r", "Short%")], right=("sv", "tv", "r"))
    print("\nShort volume ratio is NOT short interest (market makers' hedging inflates it; normal range ~40-55%).")


# ======================================================================
# 4. Crypto (CoinGecko, keyless)
# ======================================================================
def run_crypto(args):
    syms = [s.lower() for s in (args.symbols or ["btc", "eth", "sol"])]
    import time
    prm = {"vs_currency": "usd", "symbols": ",".join(syms), "price_change_percentage": "24h,7d",
           "order": "market_cap_desc", "per_page": 250}
    for attempt in range(4):  # free tier rate-limits (429); back off and retry
        try:
            rows = get_json("https://api.coingecko.com/api/v3/coins/markets", ttl=60, params=prm)
            break
        except MTError as e:
            if "429" not in str(e) or attempt == 3:
                raise MTError(f"{e} (CoinGecko free-tier rate limit; retry in a minute)" if "429" in str(e) else str(e))
            time.sleep(5 * (attempt + 1))
    best = {}
    for r in rows:  # several coins can share a symbol; keep the biggest by market cap
        s = r["symbol"].lower()
        if s not in best or (r.get("market_cap") or 0) > (best[s].get("market_cap") or 0):
            best[s] = r
    out = []
    for s in syms:
        r = best.get(s)
        if not r:
            out.append({"symbol": s.upper(), "error": "not found"})
            continue
        out.append({"symbol": s.upper(), "name": r["name"], "price": r["current_price"], "chg_24h_pct": r.get("price_change_percentage_24h"),
                    "chg_7d_pct": r.get("price_change_percentage_7d_in_currency"), "market_cap": r.get("market_cap"),
                    "rank": r.get("market_cap_rank"), "volume_24h": r.get("total_volume"),
                    "ath": r.get("ath"), "ath_chg_pct": r.get("ath_change_percentage")})
    emit(args, {"source": "coingecko", "vs": "usd", "coins": out}, _render_crypto)


def _render_crypto(d):
    header("Crypto (CoinGecko, USD)")
    rows = []
    for c in d["coins"]:
        if c.get("error"):
            rows.append({"s": c["symbol"], "n": c["error"]})
            continue
        p = c["price"]
        rows.append({"s": c["symbol"], "n": c["name"], "p": f"{p:,.2f}" if p >= 1 else f"{p:.6g}",
                     "d": fmt_pct(c["chg_24h_pct"]), "w": fmt_pct(c["chg_7d_pct"]), "mc": fmt_num(c["market_cap"]),
                     "v": fmt_num(c["volume_24h"]), "rk": c["rank"], "ath": fmt_pct(c["ath_chg_pct"], 1)})
    table(rows, [("s", "Sym"), ("n", "Name"), ("p", "Price"), ("d", "24h"), ("w", "7d"), ("mc", "MktCap"),
                 ("v", "Vol24h"), ("rk", "Rank"), ("ath", "vsATH")], right=("p", "d", "w", "mc", "v", "rk", "ath"))


# ======================================================================
def register(sub):
    p = sub.add_parser("cftc", help="CFTC Commitments of Traders positioning (key contracts or one market's history)",
                       description="CFTC COT (futures-only). No arg: net positioning for key contracts (TFF: asset mgr / "
                                   "leveraged funds; Disaggregated: managed money / producers) with w/w change and 3y percentile.")
    p.add_argument("market", nargs="*", metavar="MARKET_FRAGMENT", help="e.g. gold, 'nasdaq', 10y, vix, 'euro fx', wti")
    p.add_argument("--weeks", type=int, default=8)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_cftc)

    p = sub.add_parser("congress", help="Congress (House) periodic transaction reports",
                       description="House Clerk PTR filings, with best-effort ticker/amount parsing from the PTR PDFs. "
                                   "Senate is not covered. For authoritative ticker-level congressional trades use the "
                                   "Equibles connector (GetCongressionalTrades / GetMemberTrades) in Claude Code.")
    p.add_argument("--name", help="member name fragment (e.g. 'pelosi', 'allen ga12')")
    p.add_argument("--days", type=int, default=45, help="filing-date window (default 45)")
    p.add_argument("-n", type=int, default=40, help="max rows shown")
    p.add_argument("--max-filings", type=int, default=60, help="max PDFs to download/parse, newest first (default 60)")
    p.add_argument("--filings-only", action="store_true", help="skip PDF parsing; list filings + links only")
    p.add_argument("--all", action="store_true", help="include non-ticker assets (treasuries, funds, etc.)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_congress)

    p = sub.add_parser("short", help="FINRA daily short sale volume ratio",
                       description="FINRA consolidated daily short sale volume (ShortVolume/TotalVolume). Not short interest.")
    p.add_argument("tickers", nargs="*", metavar="TICKER")
    p.add_argument("--date", help="YYYY-MM-DD (default: latest available trading day)")
    p.add_argument("--hist", type=int, default=5, help="trading days of history when tickers given (default 5)")
    p.add_argument("-n", type=int, default=25, help="rows for the no-ticker top-volume list")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_short)

    p = sub.add_parser("crypto", help="Crypto prices via CoinGecko (keyless)")
    p.add_argument("symbols", nargs="*", metavar="SYMBOL", help="default: BTC ETH SOL")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_crypto)
