"""SEC EDGAR commands: fund (XBRL fundamentals), filings, filing, insider (Form 4), 13f."""
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser

from .core import MTError, emit, fmt_num, fmt_pct, get, get_json, header, table

DAY = 86400
_rl = threading.Lock()
_rl_last = [0.0]


def _sec_get(url, **kw):
    """Thread-safe paced SEC GET (<= ~7 req/s across threads)."""
    kw.setdefault("sec", True)
    with _rl:
        w = 0.14 - (time.time() - _rl_last[0])
        if w > 0:
            time.sleep(w)
        _rl_last[0] = time.time()
    return get(url, **kw)


# ---------------------------------------------------------------- tickers
def _tickers():
    d = get_json("https://www.sec.gov/files/company_tickers.json", sec=True, ttl=DAY)
    return list(d.values()) if isinstance(d, dict) else d


def cik_for(ticker):
    """Ticker -> int CIK (company_tickers.json cached 24h). Raises MTError if unknown."""
    t = ticker.upper().strip().replace(".", "-")
    rows = _tickers()
    for r in rows:
        if r["ticker"].upper() == t:
            return int(r["cik_str"])
    raise MTError(f"unknown ticker {ticker}")


def _name_for(cik):
    for r in _tickers():
        if int(r["cik_str"]) == int(cik):
            return r["title"]
    return ""


def _subs(cik):
    return get_json(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json", sec=True, ttl=900)


def _recent_rows(cik, extra_pages=True, need=None, pred=None):
    """Yield filing dict rows from submissions (recent, then older pages if needed)."""
    s = _subs(cik)

    def rows(block):
        n = len(block.get("accessionNumber", []))
        for i in range(n):
            yield {k: block[k][i] for k in block if isinstance(block[k], list) and i < len(block[k])}

    got = 0
    for r in rows(s["filings"]["recent"]):
        yield r
        if pred is None or pred(r):
            got += 1
    if extra_pages and (need is None or got < need):
        for f in s["filings"].get("files", []):
            blk = _sec_get(f"https://data.sec.gov/submissions/{f['name']}", ttl=3600)
            for r in rows(json.loads(blk)):
                yield r


def _doc_url(cik, acc, doc):
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{doc}"


# ---------------------------------------------------------------- fund
REV_TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense", "InterestAndDividendIncomeOperating"]
COGS_TAGS = ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"]
GP_TAGS = ["GrossProfit"]
OPINC_TAGS = ["OperatingIncomeLoss"]
NI_TAGS = ["NetIncomeLoss", "ProfitLoss", "NetIncomeLossAvailableToCommonStockholdersBasic"]
EPS_TAGS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "EarningsPerShareBasic"]
OCF_TAGS = ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]
CAPEX_TAGS = ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherPropertyPlantAndEquipment"]
ASSET_TAGS = ["Assets"]
CASH_TAGS = ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
             "CashAndDueFromBanks"]
EQ_TAGS = ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"]
DEBT_TAGS = ["LongTermDebt", "DebtLongtermAndShorttermCombinedAmount", "LongTermDebtAndCapitalLeaseObligations"]
LTD_NC = ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"]
DEBT_CUR = ["LongTermDebtCurrent", "DebtCurrent", "CommercialPaper", "ShortTermBorrowings"]


def _d(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def _entries(facts, tags, unit):
    """Per tag -> {(start,end): (val, filed, accn, form)} deduped (latest filed wins)."""
    out = []
    for t in tags:
        node = facts.get(t)
        if not node:
            continue
        us = node["units"]
        u = us.get(unit) or (list(us.values())[0] if us else [])
        m = {}
        for e in u:
            k = (e.get("start"), e["end"])
            if k not in m or e.get("filed", "") >= m[k][1]:
                m[k] = (e["val"], e.get("filed", ""), e.get("accn"), e.get("form"))
        if m:
            out.append((t, m))
    return out


def _flow_quarters(facts, tags, unit="USD"):
    """Return (quarters {end_str: dict(val,start,derived,tag)}, annual {end_str: val}) for the best tag set.
    Tags are tried best-first: the tag with the latest data wins; older periods are filled from other tags."""
    ents = _entries(facts, tags, unit)
    if not ents:
        return {}, {}, {}
    # order by latest period end (desc), then priority
    prio = {t: i for i, t in enumerate(tags)}
    gl = max(max(k[1] for k in m) for _, m in ents)
    ents.sort(key=lambda x: (max(k[1] for k in x[1]) != gl, prio[x[0]]))
    merged = {}
    for t, m in reversed(ents):  # low priority first, high overwrite
        for k, v in m.items():
            merged[k] = (v[0], t)
    quarters, annual = {}, {}
    groups = {}
    for (s, e), (v, t) in merged.items():
        if not s:
            continue
        days = (_d(e) - _d(s)).days
        if 80 <= days <= 100:
            quarters[e] = {"val": v, "start": s, "derived": False, "tag": t}
        if 350 <= days <= 380:
            annual[e] = {"val": v, "start": s, "tag": t}
        groups.setdefault(s, []).append((e, v, t, days))
    # derive missing quarters by differencing cumulative periods sharing a start date
    for s, lst in groups.items():
        lst.sort()
        for i, (e, v, t, days) in enumerate(lst):
            if days < 100 or e in quarters:
                continue
            # previous cumulative ending ~one quarter earlier
            for (e0, v0, t0, d0) in lst[:i]:
                gap = (_d(e) - _d(e0)).days
                if 80 <= gap <= 100:
                    quarters[e] = {"val": v - v0, "start": e0, "derived": True, "tag": t}
                    break
    # second pass: prior quarter = cumulative - direct quarter ending at the same date
    for s0, lst in groups.items():
        for (e, v, t, days) in lst:
            if days > 100 and e in quarters and not quarters[e]["derived"]:
                q0 = quarters[e]
                pe = (_d(q0["start"]) - timedelta(days=1)).isoformat()
                if days < 120 or pe in quarters:
                    continue
                if 170 <= days <= 190:  # H1 - Q2 = Q1
                    quarters[pe] = {"val": v - q0["val"], "start": s0, "derived": True, "tag": t}
    ytd = {}
    for s0, lst in groups.items():
        for (e, v, t, days) in lst:
            if 100 < days < 350:
                ytd[e] = {"val": v, "start": s0, "tag": t, "days": days}
    return quarters, annual, ytd


def _last4(q):
    """Latest 4 consecutive quarters ending dates (desc) from quarters dict, or None."""
    ends = sorted(q, reverse=True)
    if not ends:
        return None
    res = [ends[0]]
    for e in ends[1:]:
        gap = (_d(res[-1]) - _d(e)).days
        if 80 <= gap <= 100:
            res.append(e)
        if len(res) == 4:
            return res
    return res if len(res) == 4 else None


def _ttm(q, annual, ytd=None, ends=None):
    """TTM from last 4 quarters; fall back to latest annual figure. Returns (val, end, basis)."""
    e4 = _last4(q) if ends is None else ends
    if e4 and len(e4) == 4:
        # if latest annual is newer than latest quarter, use annual
        if annual and max(annual) >= e4[0]:
            a = max(annual)
            return annual[a]["val"], a, "FY"
        return sum(q[e]["val"] for e in e4), e4[0], "TTM"
    if annual:
        a = max(annual)
        if not (ytd and max(ytd) > a):
            return annual[a]["val"], a, "FY"
    if ytd:
        y = max(ytd)
        return ytd[y]["val"], y, "YTD"
    return None, None, None


def _instant(facts, tags, unit="USD"):
    best = None
    for t, m in _entries(facts, tags, unit):
        for (s, e), v in m.items():
            if best is None or e > best[1] or (e == best[1] and v[1] > best[3]):
                best = (v[0], e, t, v[1])
    return best  # (val, end, tag, filed)


def _instant_at(facts, tags, end, unit="USD", tol=10):
    for t, m in _entries(facts, tags, unit):
        for (s, e), v in m.items():
            if e == end:
                return v[0]
    return None


def _fund_data(ticker):
    cik = cik_for(ticker)
    cf = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", sec=True, ttl=3600)
    us = cf["facts"].get("us-gaap", {})
    dei = cf["facts"].get("dei", {})
    out = {"ticker": ticker.upper(), "cik": cik, "name": cf.get("entityName")}

    rq, ra, y_ra = _flow_quarters(us, REV_TAGS)
    cq, ca, y_ca = _flow_quarters(us, COGS_TAGS)
    gq, ga, y_ga = _flow_quarters(us, GP_TAGS)
    oq, oa, y_oa = _flow_quarters(us, OPINC_TAGS)
    nq, na, y_na = _flow_quarters(us, NI_TAGS)
    eq_, ea, y_ea = _flow_quarters(us, EPS_TAGS, "USD/shares")
    cfq, cfa, y_cfa = _flow_quarters(us, OCF_TAGS)
    xq, xa, y_xa = _flow_quarters(us, CAPEX_TAGS)

    def mk(val, end, basis=None):
        return {"value": val, "period_end": end, "basis": basis}

    rev, rend, rb = _ttm(rq, ra, y_ra)
    out["revenue"] = mk(rev, rend, rb)
    # gross profit
    gp, gend, gb = _ttm(gq, ga, y_ga)
    if gp is None and rev is not None:
        c, cend, cb = _ttm(cq, ca, y_ca)
        if c is not None and cend == rend:
            gp, gend, gb = rev - c, cend, cb
    out["gross_profit"] = mk(gp, gend, gb)
    oi, oend, ob = _ttm(oq, oa, y_oa)
    out["operating_income"] = mk(oi, oend, ob)
    ni, nend, nb = _ttm(nq, na, y_na)
    out["net_income"] = mk(ni, nend, nb)
    eps, epend, epb = _ttm(eq_, ea, y_ea)
    out["eps_diluted"] = mk(eps, epend, epb)
    ocf, ocend, ocb = _ttm(cfq, cfa, y_cfa)
    out["operating_cash_flow"] = mk(ocf, ocend, ocb)
    cap, capend, capb = _ttm(xq, xa, y_xa)
    out["capex"] = mk(cap, capend, capb)
    fcf = (ocf - abs(cap)) if (ocf is not None and cap is not None and ocend == capend) else None
    out["free_cash_flow"] = mk(fcf, ocend, ocb)

    # growth / margins
    def pct(a, b):
        return None if a is None or not b else a / b * 100

    out["gross_margin_pct"] = pct(gp, rev)
    out["op_margin_pct"] = pct(oi, rev)
    out["net_margin_pct"] = pct(ni, rev)
    yoy = None
    e4 = _last4(rq)
    if rb == "TTM" and e4:
        prior = [(_d(e) - timedelta(days=364)) for e in e4]
        pe = []
        for e in e4:
            tgt = _d(e) - timedelta(days=365)
            m = [x for x in rq if abs((_d(x) - tgt).days) <= 12]
            pe.append(m[0] if m else None)
        if all(pe):
            pv = sum(rq[x]["val"] for x in pe)
            yoy = pct(rev - pv, pv) if pv else None
    elif rb == "YTD":
        prev = [a for a in y_ra if abs((_d(rend) - _d(a)).days - 365) <= 12 and y_ra[a]["days"] == y_ra[rend]["days"]]
        if prev and y_ra[prev[0]]["val"]:
            pv = y_ra[prev[0]]["val"]
            yoy = pct(rev - pv, pv)
    elif rb == "FY":
        prev = [a for a in ra if abs((_d(a) - _d(rend)).days - 365) <= 12 or abs((_d(rend) - _d(a)).days - 365) <= 12]
        if prev:
            pv = ra[prev[0]]["val"]
            yoy = pct(rev - pv, pv)
    out["revenue_yoy_pct"] = yoy
    lq = None
    if rq:
        le = max(rq)
        m = [x for x in rq if abs((_d(le) - _d(x)).days - 365) <= 12]
        if m and rq[m[0]]["val"]:
            lq = (rq[le]["val"] / rq[m[0]]["val"] - 1) * 100
    out["latest_quarter_revenue_yoy_pct"] = lq

    # balance sheet
    def inst(tags, unit="USD"):
        r = _instant(us, tags, unit)
        return mk(r[0], r[1]) if r else mk(None, None)

    out["total_assets"] = inst(ASSET_TAGS)
    out["cash"] = inst(CASH_TAGS)
    out["equity"] = inst(EQ_TAGS)
    ref = out["total_assets"]["period_end"]
    cands = []
    for tags in (DEBT_TAGS,):
        r = _instant(us, tags)
        if r:
            cands.append((r[0], r[1]))
    nc = _instant(us, LTD_NC)
    if nc:
        cur = _instant(us, DEBT_CUR)
        cands.append((nc[0] + (cur[0] if cur and cur[1] == nc[1] else 0), nc[1]))
    fresh = [c for c in cands if not ref or (_d(ref) - _d(c[1])).days <= 120]
    out["debt"] = mk(*fresh[0]) if fresh else mk(None, None)
    sh = None
    for ns, tag in (("dei", "EntityCommonStockSharesOutstanding"),):
        node = dei.get(tag)
        if node:
            best = None
            for unit, lst in node["units"].items():
                for e in lst:
                    if best is None or e["end"] > best["end"] or (e["end"] == best["end"] and e.get("filed", "") > best.get("filed", "")):
                        best = e
            if best:
                sh = mk(best["val"], best["end"])
    if sh is None:
        r = _instant(us, ["WeightedAverageNumberOfDilutedSharesOutstanding"], "shares")
        sh = mk(r[0], r[1]) if r else mk(None, None)
    out["shares_outstanding"] = sh

    # quarterly table (last 8)
    ends = sorted(rq, reverse=True)[:8] if rq else sorted(nq, reverse=True)[:8]
    rows = []
    for e in ends:
        rows.append({
            "period_end": e,
            "revenue": rq.get(e, {}).get("val"),
            "net_income": nq.get(e, {}).get("val"),
            "eps_diluted": eq_.get(e, {}).get("val"),
            "derived": bool(rq.get(e, {}).get("derived") or nq.get(e, {}).get("derived") or eq_.get(e, {}).get("derived")),
        })
    out["quarters"] = rows
    return out


def run_fund(args):
    data = _fund_data(args.ticker)

    def render(d):
        header(f"{d['ticker']}  {d['name']}  (SEC XBRL, CIK {d['cik']})")

        def line(label, k, money=True, sfx=""):
            x = d[k]
            v = x["value"]
            s = "-" if v is None else (fmt_num(v) if money else f"{v:,.2f}")
            tag = f"{x['period_end']}" + (f" {x['basis']}" if x.get("basis") else "")
            print(f"  {label:<20}{s:>12}   {tag if v is not None else ''}")

        line("Revenue", "revenue")
        line("Gross profit", "gross_profit")
        line("Operating income", "operating_income")
        line("Net income", "net_income")
        line("EPS (diluted)", "eps_diluted", money=False)
        line("Operating cash flow", "operating_cash_flow")
        line("Capex", "capex")
        line("Free cash flow", "free_cash_flow")
        print()
        print(f"  Revenue YoY ({d['revenue']['basis']}): {fmt_pct(d['revenue_yoy_pct'])}"
              f"    latest-qtr YoY: {fmt_pct(d['latest_quarter_revenue_yoy_pct'])}")
        print(f"  Margins: gross {fmt_pct(d['gross_margin_pct'], 1, False)}  op {fmt_pct(d['op_margin_pct'], 1, False)}"
              f"  net {fmt_pct(d['net_margin_pct'], 1, False)}")
        print()
        line("Total assets", "total_assets")
        line("Cash & equivalents", "cash")
        line("Debt", "debt")
        line("Equity", "equity")
        line("Shares outstanding", "shares_outstanding")
        header("Last 8 quarters")
        rows = [{"period_end": r["period_end"] + ("*" if r["derived"] else ""),
                 "revenue": fmt_num(r["revenue"]), "net_income": fmt_num(r["net_income"]),
                 "eps": "-" if r["eps_diluted"] is None else f"{r['eps_diluted']:.2f}"} for r in d["quarters"]]
        table(rows, [("period_end", "period_end"), ("revenue", "revenue"), ("net_income", "net_income"), ("eps", "EPS")],
              right=("revenue", "net_income", "eps"))
        print("  * = derived (YTD minus prior YTD, e.g. Q4 = FY - 9M); EPS derived values are approximate")

    emit(args, data, render)


# ---------------------------------------------------------------- filings
def _filings(ticker_or_cik, form=None, n=15):
    cik = int(ticker_or_cik) if str(ticker_or_cik).isdigit() else cik_for(ticker_or_cik)
    forms = None
    if form:
        forms = {f.strip().upper() for f in form.split(",")}

    def ok(r):
        return forms is None or r["form"].upper() in forms or r["form"].upper().rstrip("/A") in forms

    out = []
    for r in _recent_rows(cik, need=n, pred=ok):
        if not ok(r):
            continue
        doc = r.get("primaryDocument") or ""
        out.append({
            "date": r["filingDate"], "form": r["form"], "items": r.get("items") or "",
            "description": r.get("primaryDocDescription") or "", "accession": r["accessionNumber"],
            "report_date": r.get("reportDate") or "",
            "url": _doc_url(cik, r["accessionNumber"], doc) if doc else "",
        })
        if len(out) >= n:
            break
    return cik, out


_ITEMS = {"1.01": "Material agreement", "1.02": "Agreement terminated", "2.01": "Acquisition/disposition", "2.02": "Results of operations",
          "2.03": "Direct financial obligation", "2.05": "Exit costs", "2.06": "Impairment", "3.01": "Delisting notice",
          "3.02": "Unregistered sales", "3.03": "Rights modification", "4.01": "Auditor change", "4.02": "Non-reliance",
          "5.01": "Control change", "5.02": "Officer/director change", "5.03": "Bylaws amendment", "5.07": "Shareholder vote",
          "7.01": "Reg FD", "8.01": "Other events", "9.01": "Exhibits"}


def run_filings(args):
    cik, rows = _filings(args.ticker, args.form, args.n)
    data = {"ticker": args.ticker.upper(), "cik": cik, "filings": rows}

    def render(d):
        header(f"{d['ticker']} filings (CIK {d['cik']})")
        for r in d["filings"]:
            its = ""
            if r["items"]:
                its = " [" + "; ".join(f"{i}" + (f" {_ITEMS[i]}" if i in _ITEMS and i != "9.01" else "")
                                       for i in r["items"].split(",") if i != "9.01") + "]"
            ds = "" if r["description"] == r["form"] else r["description"]
            print(f"{r['date']}  {r['form']:<8}{its} {ds}".rstrip())
            print(f"    {r['url']}")

    emit(args, data, render)


# ---------------------------------------------------------------- filing text
class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "title"}
    SKIP = {"script", "style", "ix:header", "head"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(h):
    if not re.search(r"<(html|body|div|p|table|font)\b", h[:5000], re.I):
        return h
    p = _Text()
    p.feed(h)
    t = "".join(p.out).replace("\xa0", " ")
    lines = []
    for ln in t.split("\n"):
        ln = re.sub(r"[ \t]+", " ", ln)
        ln = re.sub(r"(\|\s*)+\|", "|", ln).strip(" |").strip()
        if ln:
            lines.append(ln)
    return "\n".join(lines)


def _resolve_filing_url(x):
    x = x.strip()
    if x.startswith("http"):
        return x
    m = re.fullmatch(r"(\d{10})-?(\d{2})-?(\d{6})", x)
    if not m:
        raise MTError("give a filing URL or accession number like 0000320193-24-000123")
    acc = f"{m[1]}-{m[2]}-{m[3]}"
    nodash = acc.replace("-", "")
    # the accession prefix is the filer-agent or filer id; try it as CIK, else scan submissions of that id
    cik = int(m[1])
    try:
        s = _subs(cik)
        for r in _recent_rows(cik):
            if r["accessionNumber"] == acc:
                return _doc_url(cik, acc, r["primaryDocument"])
    except MTError:
        pass
    try:
        idx = json.loads(_sec_get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/index.json", ttl=DAY))
        docs = [i["name"] for i in idx["directory"]["item"] if re.search(r"\.(htm|html|xml|txt)$", i["name"]) and "index" not in i["name"]]
        if docs:
            return _doc_url(cik, acc, docs[0])
    except (MTError, ValueError):
        pass
    raise MTError("could not resolve accession (agent-filed?); pass the full document URL")


def run_filing(args):
    url = _resolve_filing_url(args.target)
    raw = _sec_get(url, ttl=30 * DAY, timeout=60)
    text = html_to_text(raw)
    data = {"url": url, "total_chars": len(text)}
    if args.grep:
        rx = re.compile(args.grep, re.I)
        lines = text.split("\n")
        hits = []
        used = set()
        for i, ln in enumerate(lines):
            if rx.search(ln):
                lo, hi = max(0, i - args.context), min(len(lines), i + args.context + 1)
                hits.append({"line": i + 1, "text": "\n".join(l[:600] for l in lines[lo:hi])})
                if len(hits) >= args.max_matches:
                    break
        data["matches"] = hits
        data["pattern"] = args.grep
    else:
        data["text"] = text[: args.chars]
        data["truncated"] = len(text) > args.chars

    def render(d):
        print(f"# {d['url']}  ({d['total_chars']:,} chars)")
        if "matches" in d:
            print(f"# {len(d['matches'])} matches for /{d['pattern']}/")
            for m in d["matches"]:
                print(f"--- line {m['line']}")
                print(m["text"])
        else:
            print(d["text"])
            if d["truncated"]:
                print(f"\n... truncated at {args.chars} of {d['total_chars']:,} chars (use --chars N or --grep REGEX)")

    emit(args, data, render)


# ---------------------------------------------------------------- insider
def _tx_text(el, path):
    x = el.find(path) if el is not None else None
    return x.text.strip() if x is not None and x.text else None


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def parse_form4(xml):
    root = ET.fromstring(xml.lstrip())
    owners = []
    for ro in root.findall("reportingOwner"):
        nm = _tx_text(ro, "reportingOwnerId/rptOwnerName")
        rel = ro.find("reportingOwnerRelationship")
        role = []
        if rel is not None:
            t = _tx_text(rel, "officerTitle")
            if _tx_text(rel, "isOfficer") in ("1", "true"):
                role.append(t or "Officer")
            if _tx_text(rel, "isDirector") in ("1", "true"):
                role.append("Director")
            if _tx_text(rel, "isTenPercentOwner") in ("1", "true"):
                role.append("10% Owner")
            if _tx_text(rel, "isOther") in ("1", "true") and not role:
                role.append(_tx_text(rel, "otherText") or "Other")
        owners.append((nm, ", ".join(role)))
    nm = "; ".join(o[0] or "" for o in owners)
    role = owners[0][1] if owners else ""
    txs = []
    for kind, tag in (("N", "nonDerivativeTable/nonDerivativeTransaction"), ("D", "derivativeTable/derivativeTransaction")):
        for t in root.findall(tag):
            sh = _num(_tx_text(t, "transactionAmounts/transactionShares/value"))
            if sh is None and kind == "D":
                sh = _num(_tx_text(t, "transactionAmounts/underlyingSecurity/underlyingSecurityShares/value"))
            px = _num(_tx_text(t, "transactionAmounts/transactionPricePerShare/value"))
            txs.append({
                "kind": kind, "security": _tx_text(t, "securityTitle/value"),
                "tx_date": _tx_text(t, "transactionDate/value"),
                "code": _tx_text(t, "transactionCoding/transactionCode"),
                "ad": _tx_text(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
                "shares": sh, "price": px,
                "owned_after": _num(_tx_text(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
                "direct": _tx_text(t, "ownershipNature/directOrIndirectOwnership/value"),
            })
    return nm, role, txs


def _insider_data(ticker, n, days, max_filings, deriv):
    cik = cik_for(ticker)
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    fl = []
    for r in _recent_rows(cik, need=max_filings, pred=lambda r: r["form"] in ("4", "4/A") and r["filingDate"] >= cutoff):
        if r["form"] in ("4", "4/A") and r["filingDate"] >= cutoff:
            fl.append(r)
            if len(fl) >= max_filings:
                break
        elif r["filingDate"] < cutoff and len(fl) and False:
            break
    ndoc = lambda d: d.split("/")[-1]

    def fetch(r):
        try:
            doc = ndoc(r["primaryDocument"])
            xml = _sec_get(_doc_url(cik, r["accessionNumber"], doc), ttl=365 * DAY)
            nm, role, txs = parse_form4(xml)
            return r, nm, role, txs
        except (MTError, ET.ParseError):
            return r, None, None, []

    rows = []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for r, nm, role, txs in ex.map(fetch, fl):
            for t in txs:
                if t["kind"] == "D" and not deriv:
                    continue
                px, sh = t["price"], t["shares"]
                rows.append({
                    "filed": r["filingDate"], "tx_date": t["tx_date"], "insider": nm, "role": role,
                    "code": t["code"], "acq_disp": t["ad"], "security": t["security"] + (" (deriv)" if t["kind"] == "D" else ""),
                    "shares": sh, "price": px, "value": (sh * px) if sh is not None and px else None,
                    "owned_after": t["owned_after"], "accession": r["accessionNumber"],
                    "form": r["form"],
                })
    rows.sort(key=lambda x: (x["tx_date"] or "", x["filed"]), reverse=True)
    rows = [r for r in rows if (r["tx_date"] or r["filed"]) >= cutoff]
    buys = sum(r["value"] or 0 for r in rows if r["code"] == "P")
    sells = sum(r["value"] or 0 for r in rows if r["code"] == "S")
    summary = {"window_days": days, "filings_scanned": len(fl), "open_mkt_buy_value": buys, "open_mkt_sell_value": sells,
               "net_value": buys - sells,
               "buy_count": sum(1 for r in rows if r["code"] == "P"), "sell_count": sum(1 for r in rows if r["code"] == "S"),
               "buyers": sorted({r["insider"] for r in rows if r["code"] == "P"}),
               "sellers": sorted({r["insider"] for r in rows if r["code"] == "S"})}
    return {"ticker": ticker.upper(), "cik": cik, "summary": summary, "transactions": rows[:n],
            "total_transactions": len(rows)}


def run_insider(args):
    data = _insider_data(args.ticker, args.n, args.days, args.max_filings, args.deriv)

    def render(d):
        header(f"{d['ticker']} insider transactions (Form 4, last {d['summary']['window_days']}d)")
        rows = []
        for r in d["transactions"]:
            rows.append({"date": r["tx_date"], "insider": (r["insider"] or "")[:24], "role": (r["role"] or "")[:30],
                         "code": f"{r['code']}{'/' + r['acq_disp'] if r['acq_disp'] else ''}",
                         "shares": f"{r['shares']:,.0f}" if r["shares"] is not None else "-",
                         "price": "-" if r["price"] is None else f"{r['price']:.2f}",
                         "value": f"{r['value']:,.0f}" if r["value"] else "-",
                         "after": f"{r['owned_after']:,.0f}" if r["owned_after"] is not None else "-"})
        table(rows, ["date", "insider", "role", "code", "shares", "price", "value", ("after", "owned_after")],
              right=("shares", "price", "value", "after"))
        s = d["summary"]
        print(f"\nshowing {len(d['transactions'])} of {d['total_transactions']} txns from {s['filings_scanned']} Form 4s")
        print(f"Open-market (P/S) over {s['window_days']}d: BUY ${fmt_num(s['open_mkt_buy_value'], 1)} ({s['buy_count']})  "
              f"SELL ${fmt_num(s['open_mkt_sell_value'], 1)} ({s['sell_count']})  NET ${fmt_num(s['net_value'], 1)}")
        print("Codes: P buy, S sell, A grant, M option exercise, F tax withholding, G gift, D disposed to issuer")

    emit(args, data, render)


# ---------------------------------------------------------------- 13F
KNOWN_FILERS = {
    "berkshire": 1067983, "berkshire hathaway": 1067983, "buffett": 1067983,
    "bridgewater": 1350694, "renaissance": 1037389, "renaissance technologies": 1037389,
    "citadel": 1423053, "soros": 1029160, "soros fund": 1029160, "pershing square": 1336528, "ackman": 1336528,
    "scion": 1649339, "burry": 1649339, "appaloosa": 1656456, "tiger global": 1167483, "third point": 1040273,
    "greenlight": 1079114, "icahn": 921669, "elliott": 1791786, "two sigma": 1179392, "point72": 1603466,
    "millennium": 1273087, "de shaw": 1009207, "d. e. shaw": 1009207, "baupost": 1061768, "klarman": 1061768,
    "duquesne": 1536411, "druckenmiller": 1536411, "coatue": 1135730, "lone pine": 1061165, "viking": 1103804,
    "pabrai": 1173334, "dalio": 1350694, "vanguard": 102909, "blackrock": 2012383, "trian": 1345471,
    "tci": 1647251, "valueact": 1105498, "jana": 1159159, "starboard": 1517137, "berkshire hathaway inc": 1067983,
}


def _resolve_filer(f):
    f = f.strip()
    if f.isdigit():
        return int(f), _subs(int(f)).get("name")
    key = f.lower()
    if key in KNOWN_FILERS:
        c = KNOWN_FILERS[key]
        return c, _subs(c).get("name")
    for k, c in KNOWN_FILERS.items():
        if key in k or k in key:
            return c, _subs(c).get("name")
    txt = _sec_get("https://www.sec.gov/cgi-bin/browse-edgar", params={"action": "getcompany", "company": f, "type": "13F-HR",
                                                                     "output": "atom", "count": "10"}, ttl=DAY)
    ms = re.findall(r"<cik>(\d+)</cik>\s*(?:<[^>]+>[^<]*</[^>]+>\s*)*?<name>([^<]+)</name>", txt)
    if not ms:
        ms = list(zip(re.findall(r"<cik>(\d+)</cik>", txt), re.findall(r"<name>([^<]+)</name>", txt)[1:]))
    if ms:
        c, nm = ms[0]
        return int(c), unescape(nm)
    raise MTError(f"could not resolve filer '{f}' (try the CIK)")


def _parse_infotable(xml):
    xml = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", xml)
    xml = re.sub(r'\s\w+:\w+="[^"]*"', "", xml)
    xml = re.sub(r"<(/?)\w+:(\w+)", r"<\1\2", xml)
    root = ET.fromstring(xml.lstrip())
    out = {}
    for it in root.iter("infoTable"):
        cusip = (_tx_text(it, "cusip") or "").upper()
        pc = _tx_text(it, "putCall") or ""
        key = (cusip, pc)
        val = _num(_tx_text(it, "value")) or 0
        sh = _num(_tx_text(it, "shrsOrPrnAmt/sshPrnamt")) or 0
        e = out.setdefault(key, {"cusip": cusip, "put_call": pc, "issuer": _tx_text(it, "nameOfIssuer"),
                                 "class": _tx_text(it, "titleOfClass"), "value": 0.0, "shares": 0.0,
                                 "sh_type": _tx_text(it, "shrsOrPrnAmt/sshPrnamtType")})
        e["value"] += val
        e["shares"] += sh
    return out


def _load_13f(cik, row):
    acc = row["accessionNumber"]
    nodash = acc.replace("-", "")
    idx = json.loads(_sec_get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/index.json", ttl=365 * DAY))
    xmls = [i for i in idx["directory"]["item"] if i["name"].lower().endswith(".xml") and i["name"] != "primary_doc.xml"]
    if not xmls:
        raise MTError(f"no infotable xml in {acc}")
    xmls.sort(key=lambda i: -(int(i["size"]) if str(i.get("size", "")).isdigit() else 0))
    pos = _parse_infotable(_sec_get(_doc_url(cik, acc, xmls[0]["name"]), ttl=365 * DAY, timeout=90))
    if row["filingDate"] < "2023-01-03":  # values reported in $ thousands before 2023
        for p in pos.values():
            p["value"] *= 1000
    return pos


def _13f_data(filer, top):
    cik, name = _resolve_filer(filer)
    allr = [r for r in _recent_rows(cik, need=3, pred=lambda r: r["form"] == "13F-HR") if r["form"].startswith("13F")]
    rows = [r for r in allr if r["form"] == "13F-HR"][:2]
    note = None
    if allr and allr[0]["form"] != "13F-HR":
        note = f"newer {allr[0]['form']} filed {allr[0]['filingDate']} (period {allr[0].get('reportDate')}) has no holdings table; showing last 13F-HR"
    if not rows:
        raise MTError(f"no 13F-HR filings found for CIK {cik}")
    cur = _load_13f(cik, rows[0])
    prior = _load_13f(cik, rows[1]) if len(rows) > 1 else {}
    total = sum(p["value"] for p in cur.values()) or 1
    ptotal = sum(p["value"] for p in prior.values())
    plist = []
    for k, p in cur.items():
        q = prior.get(k)
        if q is None:
            chg, pc = "new", None
        elif p["shares"] > q["shares"] * 1.001:
            chg, pc = "added", (p["shares"] / q["shares"] - 1) * 100 if q["shares"] else None
        elif p["shares"] < q["shares"] * 0.999:
            chg, pc = "trimmed", (p["shares"] / q["shares"] - 1) * 100
        else:
            chg, pc = "unchanged", 0.0
        plist.append({**p, "pct_portfolio": p["value"] / total * 100, "change": chg, "shares_change_pct": pc,
                      "prior_shares": q["shares"] if q else None, "prior_value": q["value"] if q else None})
    plist.sort(key=lambda x: -x["value"])
    sold = [{**q, "pct_portfolio": None, "change": "sold out", "value_prior": q["value"]}
            for k, q in prior.items() if k not in cur]
    sold.sort(key=lambda x: -x["value"])
    return {"filer": name, "cik": cik, "period": rows[0].get("reportDate"), "filed": rows[0]["filingDate"],
            "accession": rows[0]["accessionNumber"],
            "prior_period": rows[1].get("reportDate") if len(rows) > 1 else None,
            "total_value": total, "prior_total_value": ptotal or None, "num_positions": len(cur),
            "note": note, "positions": plist[:top], "sold_out": sold[:top]}


def run_13f(args):
    data = _13f_data(args.filer, args.top)

    def render(d):
        header(f"{d['filer']} (CIK {d['cik']})  13F-HR period {d['period']}  filed {d['filed']}")
        pv = d["prior_total_value"]
        if d.get("note"):
            print("NOTE: " + d["note"])
        print(f"Total reported value ${fmt_num(d['total_value'])} ({d['num_positions']} lines)"
              + (f"; prior qtr ({d['prior_period']}) ${fmt_num(pv)}" if pv else ""))
        rows = []
        for p in d["positions"]:
            ch = p["change"]
            if ch in ("added", "trimmed") and p["shares_change_pct"] is not None:
                ch = f"{ch} {p['shares_change_pct']:+.0f}%"
            rows.append({"issuer": (p["issuer"] or "")[:28] + (f" {p['put_call'].upper()}" if p["put_call"] else ""),
                         "cusip": p["cusip"], "value": fmt_num(p["value"]), "pct": f"{p['pct_portfolio']:.1f}%",
                         "shares": fmt_num(p["shares"], 0), "change": ch})
        table(rows, ["issuer", "cusip", "value", "pct", "shares", "change"], right=("value", "pct", "shares"))
        if d["sold_out"]:
            print("\nSold out vs prior quarter:")
            table([{"issuer": (s["issuer"] or "")[:28], "cusip": s["cusip"], "prior_value": fmt_num(s["value"]),
                    "prior_shares": fmt_num(s["shares"], 0)} for s in d["sold_out"][:10]],
                  ["issuer", "cusip", "prior_value", "prior_shares"], right=("prior_value", "prior_shares"))

    emit(args, data, render)


# ---------------------------------------------------------------- register
def register(sub):
    p = sub.add_parser("fund", help="SEC XBRL fundamentals: TTM P&L, balance sheet, cash flow, last 8 quarters")
    p.add_argument("ticker")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_fund)

    p = sub.add_parser("filings", help="Recent SEC filings for a ticker")
    p.add_argument("ticker")
    p.add_argument("--form", help="e.g. 8-K, 10-K, 10-Q, 4 (comma separated ok)")
    p.add_argument("-n", type=int, default=15)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_filings)

    p = sub.add_parser("filing", help="Fetch a filing document as text (URL or accession)")
    p.add_argument("target", help="document URL or accession number")
    p.add_argument("--chars", type=int, default=4000)
    p.add_argument("--grep", help="regex; print matching lines with context instead of the head")
    p.add_argument("--context", type=int, default=1)
    p.add_argument("--max-matches", type=int, default=40)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_filing)

    p = sub.add_parser("insider", help="Form 4 insider transactions + net open-market buy/sell")
    p.add_argument("ticker")
    p.add_argument("-n", type=int, default=30, help="max transactions shown")
    p.add_argument("--days", type=int, default=180)
    p.add_argument("--max-filings", type=int, default=80, help="cap on Form 4s fetched")
    p.add_argument("--deriv", action="store_true", help="include derivative-table transactions (options/RSUs)")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_insider)

    p = sub.add_parser("13f", help="Latest 13F-HR holdings for a filer (CIK or name) with QoQ changes")
    p.add_argument("filer", help="CIK or name fragment, e.g. berkshire, scion, 1067983")
    p.add_argument("--top", type=int, default=25)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=run_13f)
