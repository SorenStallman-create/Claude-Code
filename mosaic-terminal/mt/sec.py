"""SEC EDGAR commands: fund (XBRL fundamentals), filings, filing, insider (Form 4), 13f."""
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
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


# ---------------------------------------------------------------- provenance
def _now_utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _prov(data, source, as_of):
    data["source"] = source
    data["as_of"] = as_of
    data["retrieved_utc"] = _now_utc()
    return data


def _emit(args, data, render):
    """emit() + a trailing 'Source: ... | as of ...' line in text mode."""
    def r2(d):
        render(d)
        print(f"\nSource: {d.get('source')} | as of {d.get('as_of')} | retrieved {d.get('retrieved_utc')}")
    emit(args, data, r2)


def _rnd(x):
    """Round float noise (2.1000000000000005 -> 2.1); ints pass through."""
    if isinstance(x, float):
        r = round(x, 4)
        return int(r) if r == int(r) and abs(r) >= 1e6 else r
    return x


# ---------------------------------------------------------------- fund
REV_TAGS = ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues", "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet", "RevenuesNetOfInterestExpense", "InterestAndDividendIncomeOperating",
            "Revenue"]  # last = IFRS
COGS_TAGS = ["CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold", "CostOfSales"]
GP_TAGS = ["GrossProfit"]
OPINC_TAGS = ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"]
NI_TAGS = ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss",
           "NetIncomeLossAvailableToCommonStockholdersBasic"]
EPS_TAGS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "DilutedEarningsLossPerShare",
            "BasicAndDilutedEarningsLossPerShare", "EarningsPerShareBasic"]
OCF_TAGS = ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
            "CashFlowsFromUsedInOperatingActivities"]
CAPEX_TAGS = ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets",
              "PaymentsForCapitalImprovements", "PaymentsToAcquireOtherPropertyPlantAndEquipment",
              "PurchaseOfPropertyPlantAndEquipment"]
ASSET_TAGS = ["Assets"]
CASH_TAGS = ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
             "CashAndDueFromBanks", "CashAndCashEquivalents"]
EQ_TAGS = ["StockholdersEquity", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
           "EquityAttributableToOwnersOfParent", "Equity"]
DEBT_TAGS = ["LongTermDebt", "DebtLongtermAndShorttermCombinedAmount", "LongTermDebtAndCapitalLeaseObligations", "Borrowings"]
LTD_NC = ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"]
DEBT_CUR = ["LongTermDebtCurrent", "DebtCurrent", "CommercialPaper", "ShortTermBorrowings"]

FIN_FORMS = {"10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A", "6-K"}
Q_MIN, Q_MAX = 80, 125      # one fiscal quarter in days (12-16 weeks, covers 52/53-week filers)
FY_MIN, FY_MAX = 350, 380


def _d(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def _days(s, e):
    return (_d(e) - _d(s)).days


def _entries(facts, tags, unit):
    """Per tag -> {(start,end): (val, filed, accn, form, fp, n_distinct_vals)}; latest filed wins on duplicates."""
    out = []
    for t in tags:
        node = facts.get(t)
        if not node:
            continue
        u = node["units"].get(unit)
        if not u:
            continue
        m, vals = {}, {}
        for e in u:
            if e.get("fp") is None and e.get("form") not in FIN_FORMS:
                continue  # DEF 14A / S-1 etc. restate facts without a fiscal-period tag
            k = (e.get("start"), e["end"])
            vals.setdefault(k, set()).add(e["val"])
            if k not in m or e.get("filed", "") >= m[k][1]:
                m[k] = (e["val"], e.get("filed", ""), e.get("accn"), e.get("form"), e.get("fp"))
        for k in m:
            m[k] = m[k] + (len(vals[k]),)
        if m:
            out.append((t, m))
    return out


def _latest_val(m):
    """Value at the latest period end (shortest duration at that end)."""
    k = max(m, key=lambda k: (k[1], -(_days(k[0], k[1]) if k[0] else 0)))
    return m[k][0]


def _flow_quarters(facts, tags, unit="USD", total=False):
    """-> (quarters, annual, ytd, meta). quarters {end: {val,start,derived,tag,restated}}, annual {end: {val,start,tag,fp}},
    ytd {end: {val,start,days}} (cumulative 5-11 months). The tag with the freshest data wins; older periods are
    filled from other tags. total=True: among equally-fresh tags prefer the largest (total revenue vs a sub-line)."""
    meta = {"tag": None, "alts": [], "tags_used": set(), "restated": []}
    ents = _entries(facts, tags, unit)
    if not ents:
        return {}, {}, {}, meta
    prio = {t: i for i, t in enumerate(tags)}
    gl = max(max(k[1] for k in m) for _, m in ents)
    fresh = [x for x in ents if max(k[1] for k in x[1]) == gl]
    if total and len(fresh) > 1:
        names = {t for t, _ in fresh}
        if "RevenueFromContractWithCustomerExcludingAssessedTax" in names:
            fresh = [x for x in fresh if x[0] != "RevenueFromContractWithCustomerIncludingAssessedTax"]
        fresh.sort(key=lambda x: (-abs(_latest_val(x[1])), prio[x[0]]))
        top = abs(_latest_val(fresh[0][1]))
        meta["alts"] = [(t, _latest_val(m)) for t, m in fresh[1:]
                        if top and abs(abs(_latest_val(m)) - top) / top > 0.005]
    else:
        fresh.sort(key=lambda x: prio[x[0]])
    rest = sorted([x for x in ents if x not in fresh], key=lambda x: prio[x[0]])
    ents = fresh + rest
    meta["tag"] = ents[0][0]
    merged = {}
    for t, m in reversed(ents):  # lowest priority first so the best tag overwrites
        for k, v in m.items():
            merged[k] = (v[0], t, v[4], v[5])
    quarters, annual, groups = {}, {}, {}
    for (s, e), (v, t, fp, nv) in merged.items():
        if not s:
            continue
        days = _days(s, e)
        if Q_MIN <= days <= Q_MAX:
            quarters[e] = {"val": v, "start": s, "derived": False, "tag": t, "restated": nv > 1}
        if FY_MIN <= days <= FY_MAX:
            annual[e] = {"val": v, "start": s, "tag": t, "fp": fp, "restated": nv > 1}
        groups.setdefault(s, []).append((e, v, t, days, nv))
    # derive missing quarters: cumulative minus the previous cumulative that shares its start date
    for s, lst in groups.items():
        lst.sort()
        for i, (e, v, t, days, nv) in enumerate(lst):
            if days <= Q_MAX or e in quarters:
                continue
            for (e0, v0, t0, d0, n0) in lst[:i]:
                if Q_MIN <= _days(e0, e) <= Q_MAX:
                    quarters[e] = {"val": v - v0, "start": e0, "derived": True, "tag": t, "restated": nv > 1 or n0 > 1}
                    break
    # H1 minus direct Q2 gives Q1 (filers that never tag Q1 alone)
    for s, lst in groups.items():
        for (e, v, t, days, nv) in lst:
            if 140 <= days <= 200 and e in quarters and not quarters[e]["derived"]:
                q0 = quarters[e]
                pe = (_d(q0["start"]) - timedelta(days=1)).isoformat()
                if pe not in quarters:
                    quarters[pe] = {"val": v - q0["val"], "start": s, "derived": True, "tag": t, "restated": nv > 1}
    ytd = {}
    for s, lst in groups.items():
        for (e, v, t, days, nv) in lst:
            if Q_MAX < days < FY_MIN:
                ytd[e] = {"val": v, "start": s, "tag": t, "days": days}
    meta["tags_used"] = {quarters[e]["tag"] for e in sorted(quarters)[-8:]}
    return quarters, annual, ytd, meta


def _last4(q):
    """Latest 4 consecutive quarter end dates (desc) or None."""
    ends = sorted(q, reverse=True)
    if not ends:
        return None
    res = [ends[0]]
    for e in ends[1:]:
        if Q_MIN <= _days(e, res[-1]) <= Q_MAX:
            res.append(e)
        if len(res) == 4:
            return res
    return None


def _ttm(q, annual, ytd=None):
    """TTM = sum of last 4 quarters; FY if the newest data is a fiscal year; YTD if 4 quarters are unavailable.
    Returns (value, period_end, basis) with basis TTM | FY | 12M (12-month figure reported in a 10-Q) | YTD."""
    e4 = _last4(q)
    fy = [a for a in annual if annual[a].get("fp") == "FY"]
    afy = max(fy) if fy else None
    a12 = max(annual) if annual else None

    def alabel(a):
        return "FY" if annual[a].get("fp") == "FY" else "12M"
    if e4:
        if afy and afy >= e4[0]:
            return annual[afy]["val"], afy, "FY"
        return sum(q[e]["val"] for e in e4), e4[0], "TTM"
    if a12 and not (ytd and max(ytd) > a12):
        return annual[a12]["val"], a12, alabel(a12)
    if ytd:
        y = max(ytd)
        return ytd[y]["val"], y, "YTD"
    return None, None, None


def _alt_ttm(q, annual, ytd, end):
    """Independent TTM: latest FY + current YTD - prior-year YTD (different path than summing quarters)."""
    for a in sorted(annual, reverse=True):
        if a >= end or annual[a].get("fp") != "FY":
            continue
        s = (_d(a) + timedelta(days=1)).isoformat()
        cur = None
        if end in ytd and abs(_days(s, ytd[end]["start"])) <= 1:
            cur, dd = ytd[end]["val"], ytd[end]["days"]
            prior = [y for e, y in ytd.items() if abs(_days(e, end) - 364) <= 12 and abs(y["days"] - dd) <= 8]
        elif end in q and not q[end]["derived"] and abs(_days(s, q[end]["start"])) <= 1:
            cur = q[end]["val"]
            prior = [y for e, y in q.items() if abs(_days(e, end) - 364) <= 12]
        else:
            return None
        if cur is None or not prior:
            return None
        return annual[a]["val"] + cur - prior[0]["val"]
    return None


def _fy_sum_check(q, annual):
    """Sum of the four quarters ending at the latest FY end vs the FY figure. -> (sum, fy, end) or None."""
    for a in sorted(annual, reverse=True):
        if annual[a].get("fp") != "FY":
            continue
        ends, cur = [], a
        while cur in q and len(ends) < 4:
            ends.append(cur)
            prev = [e for e in q if Q_MIN <= _days(e, cur) <= Q_MAX]
            if not prev:
                break
            cur = max(prev)
        if len(ends) == 4:
            return sum(q[e]["val"] for e in ends), annual[a]["val"], a
        return None
    return None


def _instant(facts, tags, unit="USD"):
    best = None
    for t, m in _entries(facts, tags, unit):
        for (s, e), v in m.items():
            if best is None or e > best[1] or (e == best[1] and v[1] > best[3]):
                best = (v[0], e, t, v[1])
    return best  # (val, end, tag, filed)


def _currency(facts):
    best = None
    for t in REV_TAGS + NI_TAGS + ASSET_TAGS + OCF_TAGS:
        node = facts.get(t)
        if not node:
            continue
        for u, lst in node["units"].items():
            if "/" in u or u.lower() in ("shares", "pure") or not lst:
                continue
            key = (max(e["end"] for e in lst), len(lst), u == "USD")
            if best is None or key > best[0]:
                best = (key, u)
    return best[1] if best else "USD"


def _fund_from_facts(cf, ticker, cik, today=None):
    today = today or date.today()
    facts = {}
    for tax in ("ifrs-full", "us-gaap"):
        facts.update(cf["facts"].get(tax, {}))
    dei = cf["facts"].get("dei", {})
    cur = _currency(facts)
    out = {"ticker": ticker.upper(), "cik": cik, "name": cf.get("entityName"), "currency": cur}
    warns = []

    def mk(val, end, basis=None):
        return {"value": _rnd(val), "period_end": end, "basis": basis}

    rq, ra, ry, rm = _flow_quarters(facts, REV_TAGS, cur, total=True)
    cq, ca, cy, _ = _flow_quarters(facts, COGS_TAGS, cur)
    gq, ga, gy, _ = _flow_quarters(facts, GP_TAGS, cur)
    oq, oa, oy, _ = _flow_quarters(facts, OPINC_TAGS, cur)
    nq, na, ny, nm = _flow_quarters(facts, NI_TAGS, cur)
    eq_, ea, ey, _ = _flow_quarters(facts, EPS_TAGS, cur + "/shares")
    fq, fa, fy_, _ = _flow_quarters(facts, OCF_TAGS, cur)
    xq, xa, xy, _ = _flow_quarters(facts, CAPEX_TAGS, cur)

    rev, rend, rb = _ttm(rq, ra, ry)
    parts = {"revenue": (rev, rend, rb)}
    parts["gross_profit"] = _ttm(gq, ga, gy)
    gp = parts["gross_profit"]
    if rev is not None and (gp[0] is None or gp[1] != rend):
        c = _ttm(cq, ca, cy)
        if c[0] is not None and c[1] == rend:
            parts["gross_profit"] = (rev - c[0], rend, c[2])
    parts["operating_income"] = _ttm(oq, oa, oy)
    parts["net_income"] = _ttm(nq, na, ny)
    parts["eps_diluted"] = _ttm(eq_, ea, ey)
    parts["operating_cash_flow"] = _ttm(fq, fa, fy_)
    parts["capex"] = _ttm(xq, xa, xy)
    ends_ = [p[1] for p in parts.values() if p[1]]
    ref = rend or (max(ends_) if ends_ else None)
    pretty = {"gross_profit": "gross profit", "operating_income": "operating income", "net_income": "net income",
              "eps_diluted": "diluted EPS", "operating_cash_flow": "operating cash flow", "capex": "capex"}
    for k, (v, e, b) in list(parts.items()):
        if k == "revenue" or v is None or not ref:
            continue
        if _days(e, ref) > 60:
            warns.append(f"{pretty[k]} last reported for period {e}, stale vs revenue period {ref}; omitted")
            parts[k] = (None, None, None)
    for k, (v, e, b) in parts.items():
        out[k] = mk(v, e, b)
    ocf, cap = parts["operating_cash_flow"], parts["capex"]
    fcf = (ocf[0] - abs(cap[0])) if (ocf[0] is not None and cap[0] is not None and ocf[1] == cap[1]) else None
    out["free_cash_flow"] = mk(fcf, ocf[1], ocf[2])

    def pct(a, b):
        return None if a is None or not b else round(a / b * 100, 2)
    gp, oi, ni = out["gross_profit"]["value"], out["operating_income"]["value"], out["net_income"]["value"]
    out["gross_margin_pct"] = pct(gp, rev)
    out["op_margin_pct"] = pct(oi, rev)
    out["net_margin_pct"] = pct(ni, rev)

    yoy = None
    e4 = _last4(rq)
    if rb == "TTM" and e4:
        pe = []
        for e in e4:
            m = [x for x in rq if abs(_days(x, e) - 364) <= 12]
            pe.append(m[0] if m else None)
        if all(pe):
            pv = sum(rq[x]["val"] for x in pe)
            yoy = pct(rev - pv, pv) if pv else None
    elif rb == "YTD":
        prev = [a for a in ry if abs(_days(a, rend) - 364) <= 12 and ry[a]["days"] == ry[rend]["days"]]
        if prev and ry[prev[0]]["val"]:
            yoy = pct(rev - ry[prev[0]]["val"], ry[prev[0]]["val"])
    elif rb in ("FY", "12M"):
        prev = [a for a in ra if abs(_days(a, rend) - 364) <= 12]
        if prev and ra[prev[0]]["val"]:
            yoy = pct(rev - ra[prev[0]]["val"], ra[prev[0]]["val"])
    out["revenue_yoy_pct"] = yoy
    lq = None
    if rq:
        le = max(rq)
        m = [x for x in rq if abs(_days(x, le) - 364) <= 12]
        if m and rq[m[0]]["val"]:
            lq = round((rq[le]["val"] / rq[m[0]]["val"] - 1) * 100, 2)
    out["latest_quarter_revenue_yoy_pct"] = lq

    def inst(tags, unit=None):
        r = _instant(facts, tags, unit or cur)
        return mk(r[0], r[1]) if r else mk(None, None)
    out["total_assets"] = inst(ASSET_TAGS)
    out["cash"] = inst(CASH_TAGS)
    out["equity"] = inst(EQ_TAGS)
    aref = out["total_assets"]["period_end"]
    cands = []
    r = _instant(facts, DEBT_TAGS, cur)
    if r:
        cands.append((r[0], r[1]))
    nc = _instant(facts, LTD_NC, cur)
    if nc:
        c2 = _instant(facts, DEBT_CUR, cur)
        cands.append((nc[0] + (c2[0] if c2 and c2[1] == nc[1] else 0), nc[1]))
    fr = [c for c in cands if not aref or _days(c[1], aref) <= 120]
    out["debt"] = mk(*fr[0]) if fr else mk(None, None)
    sh = None
    node = dei.get("EntityCommonStockSharesOutstanding")
    if node:
        best = None
        for lst in node["units"].values():
            for e in lst:
                if best is None or (e["end"], e.get("filed", "")) > (best["end"], best.get("filed", "")):
                    best = e
        if best:
            sh = mk(best["val"], best["end"])
    if sh is None:
        r = _instant(facts, ["WeightedAverageNumberOfDilutedSharesOutstanding"], "shares")
        sh = mk(r[0], r[1]) if r else mk(None, None)
    out["shares_outstanding"] = sh

    ends = sorted(rq, reverse=True)[:8] if rq else sorted(nq, reverse=True)[:8]
    out["quarters"] = [{
        "period_end": e,
        "revenue": _rnd(rq.get(e, {}).get("val")),
        "net_income": _rnd(nq.get(e, {}).get("val")),
        "eps_diluted": _rnd(eq_.get(e, {}).get("val")),
        "derived": bool(rq.get(e, {}).get("derived") or nq.get(e, {}).get("derived") or eq_.get(e, {}).get("derived")),
    } for e in ends]

    # ---- consistency checks and warnings
    pe_all = [x for x in (rend, out["net_income"]["period_end"], aref) if x]
    as_of = max(pe_all) if pe_all else None
    if as_of and (today - _d(as_of)).days > 150:
        warns.append(f"stale: latest XBRL period is {as_of} ({(today - _d(as_of)).days} days old); "
                     "no newer 10-K/10-Q facts for this filer (foreign filers file 6-K/20-F, often without XBRL quarters)")
    if cur != "USD":
        warns.append(f"figures are in {cur}, not USD")
    if not rq and not ra and not ry:
        warns.append("no revenue facts found under us-gaap/ifrs-full tags")
    for k in ("revenue", "net_income", "operating_cash_flow"):
        b = out[k]["basis"]
        if b == "YTD":
            warns.append(f"{k}: fewer than 4 consecutive quarters in XBRL; shown as year-to-date, not TTM")
        elif b == "12M":
            warns.append(f"{k}: 12-month figure as reported in a 10-Q (not a fiscal-year 10-K value)")
    if len(rm["tags_used"]) > 1:
        warns.append("revenue series spans multiple XBRL tags (" + ", ".join(sorted(rm["tags_used"])) + "); older quarters may be defined differently")
    if rm["alts"]:
        warns.append(f"revenue: used {rm['tag']}; other tags with newer-equal data differ >0.5%: "
                     + ", ".join(f"{t}={fmt_num(v)}" for t, v in rm["alts"]))
    if out["eps_diluted"]["basis"] == "TTM" or any(r["derived"] and r["eps_diluted"] is not None for r in out["quarters"]):
        warns.append("EPS: TTM = sum of 4 quarterly EPS and derived quarters (cumulative minus prior) are approximate when share counts change; * rows are derived")
    if not out["quarters"] or not rq:
        warns.append("no quarterly facts in XBRL (annual-only filer); quarter table empty")
    chk = []
    for label, (q_, a_, y_), key in (("revenue", (rq, ra, ry), "revenue"), ("net income", (nq, na, ny), "net_income")):
        v, e, b = parts[key]
        if v is None:
            continue
        if b == "TTM":
            alt = _alt_ttm(q_, a_, y_, e)
            if alt is not None:
                diff = abs(alt - v) / abs(v) if v else 0
                chk.append({"metric": label, "check": "TTM vs FY+YTD-priorYTD", "ttm": _rnd(v), "alt": _rnd(alt), "diff_pct": round(diff * 100, 3)})
                if diff > 0.005:
                    warns.append(f"{label}: TTM {fmt_num(v)} differs from FY+YTD-priorYTD {fmt_num(alt)} by {diff * 100:.2f}% (restatement or missing quarter?)")
        fs = _fy_sum_check(q_, a_)
        if fs:
            s_, f_, a_end = fs
            diff = abs(s_ - f_) / abs(f_) if f_ else 0
            chk.append({"metric": label, "check": f"4 quarters vs FY ending {a_end}", "sum": _rnd(s_), "fy": _rnd(f_), "diff_pct": round(diff * 100, 3)})
            if diff > 0.005:
                warns.append(f"{label}: sum of 4 quarters {fmt_num(s_)} != FY {a_end} {fmt_num(f_)} ({diff * 100:.2f}%)")
    out["checks"] = chk
    rest = []
    for label, qq, aa in (("revenue", rq, ra), ("net income", nq, na)):
        for e in sorted(qq, reverse=True)[:8]:
            if qq[e].get("restated"):
                rest.append(f"{label} {e}")
        if aa:
            a = max(aa)
            if aa[a].get("restated"):
                rest.append(f"{label} FY {a}")
    if rest:
        warns.append("restated or duplicated facts (differing values across filings; latest filing used): " + ", ".join(rest[:6]))
    out["warnings"] = warns
    return _prov(out, "SEC EDGAR XBRL companyfacts (data.sec.gov/api/xbrl/companyfacts)", as_of)


def _fund_data(ticker):
    cik = cik_for(ticker)
    cf = get_json(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", sec=True, ttl=3600)
    return _fund_from_facts(cf, ticker, cik)


def run_fund(args):
    data = _fund_data(args.ticker)

    def render(d):
        cur = f"  [{d['currency']}]" if d["currency"] != "USD" else ""
        header(f"{d['ticker']}  {d['name']}  (SEC XBRL, CIK {d['cik']}){cur}")

        def line(label, k, money=True):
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
        print("  * = derived (cumulative minus prior cumulative, e.g. Q4 = FY - 9M)")
        if d["checks"]:
            ok = all(c["diff_pct"] <= 0.5 for c in d["checks"])
            print("  Checks: " + "; ".join(f"{c['metric']} {c['check']} diff {c['diff_pct']:.2f}%" for c in d["checks"])
                  + ("  [OK]" if ok else "  [MISMATCH]"))
        if d["warnings"]:
            print("\nWarnings:")
            for w in d["warnings"]:
                print(f"  ! {w}")

    _emit(args, data, render)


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
    data = _prov({"ticker": args.ticker.upper(), "cik": cik, "filings": rows},
                 "SEC EDGAR submissions (data.sec.gov/submissions)", rows[0]["date"] if rows else None)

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

    _emit(args, data, render)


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


def _filing_date(url):
    """Best-effort filing date for an Archives URL via the filer's submissions JSON."""
    m = re.search(r"/data/(\d+)/(\d{18})/", url)
    if not m:
        return None
    acc = f"{m[2][:10]}-{m[2][10:12]}-{m[2][12:]}"
    try:
        for r in _recent_rows(int(m[1])):
            if r["accessionNumber"] == acc:
                return r["filingDate"]
    except (MTError, ValueError):
        pass
    return None


def run_filing(args):
    url = _resolve_filing_url(args.target)
    raw = _sec_get(url, ttl=30 * DAY, timeout=60)
    text = html_to_text(raw)
    data = {"url": url, "total_chars": len(text)}
    _prov(data, "SEC EDGAR filing document (www.sec.gov/Archives), HTML stripped to text", _filing_date(url))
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

    _emit(args, data, render)


# ---------------------------------------------------------------- insider
def _tx_text(el, path):
    x = el.find(path) if el is not None else None
    return x.text.strip() if x is not None and x.text else None


def _num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


_RX_10B51 = re.compile(r"10b5-?1", re.I)


def parse_form4(xml):
    """-> (insider names, role, transactions). Each tx has plan_10b5_1 (True if the filing's 10b5-1 checkbox is set
    or a footnote attached to that transaction mentions a 10b5-1 plan)."""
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
    notes = {f.get("id"): (f.text or "") for f in root.findall("footnotes/footnote")}
    aff = (_tx_text(root, "aff10b5One") or "").lower() in ("1", "true")
    txs = []
    for kind, tag in (("N", "nonDerivativeTable/nonDerivativeTransaction"), ("D", "derivativeTable/derivativeTransaction")):
        for t in root.findall(tag):
            sh = _num(_tx_text(t, "transactionAmounts/transactionShares/value"))
            if sh is None and kind == "D":
                sh = _num(_tx_text(t, "transactionAmounts/underlyingSecurity/underlyingSecurityShares/value"))
            px = _num(_tx_text(t, "transactionAmounts/transactionPricePerShare/value"))
            fids = [f.get("id") for f in t.iter("footnoteId")]
            plan = aff or any(_RX_10B51.search(notes.get(i, "")) for i in fids)
            txs.append({
                "kind": kind, "security": _tx_text(t, "securityTitle/value"),
                "tx_date": _tx_text(t, "transactionDate/value"),
                "code": _tx_text(t, "transactionCoding/transactionCode"),
                "ad": _tx_text(t, "transactionAmounts/transactionAcquiredDisposedCode/value"),
                "shares": sh, "price": px,
                "owned_after": _num(_tx_text(t, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
                "direct": _tx_text(t, "ownershipNature/directOrIndirectOwnership/value"),
                "plan_10b5_1": plan,
            })
    return nm, role, txs


def _dedupe_amendments(rows):
    """A 4/A restates a Form 4: when identical transactions appear under several accessions keep only the latest filing."""
    groups = {}
    for r in rows:
        k = (r["insider"], r["tx_date"], r["code"], r["shares"], r["price"], r["security"], r["owned_after"])
        groups.setdefault(k, []).append(r)
    out, dropped = [], 0
    for k, g in groups.items():
        accs = {r["accession"] for r in g}
        if len(accs) > 1:
            newest = max(g, key=lambda r: (r["filed"], r["accession"]))["accession"]
            kept = [r for r in g if r["accession"] == newest]
            dropped += len(g) - len(kept)
            out.extend(kept)
        else:
            out.extend(g)
    return out, dropped


def _insider_from_filings(cik, ticker, fl, dropped_filings, days, n, deriv, cutoff, fetch_xml=None):
    ndoc = lambda d: d.split("/")[-1]
    fetch_xml = fetch_xml or (lambda r: _sec_get(_doc_url(cik, r["accessionNumber"], ndoc(r["primaryDocument"])), ttl=365 * DAY))

    def fetch(r):
        try:
            nm, role, txs = parse_form4(fetch_xml(r))
            return r, nm, role, txs, None
        except (MTError, ET.ParseError) as e:
            return r, None, None, [], str(e)

    rows, failed = [], []
    with ThreadPoolExecutor(max_workers=4) as ex:
        for r, nm, role, txs, err in ex.map(fetch, fl):
            if err:
                failed.append(r["accessionNumber"])
            for t in txs:
                if t["kind"] == "D" and not deriv:
                    continue
                px, sh = t["price"], t["shares"]
                rows.append({
                    "filed": r["filingDate"], "tx_date": t["tx_date"], "insider": nm, "role": role,
                    "code": t["code"], "acq_disp": t["ad"], "security": (t["security"] or "") + (" (deriv)" if t["kind"] == "D" else ""),
                    "shares": sh, "price": px, "value": _rnd(sh * px) if sh is not None and px else None,
                    "owned_after": t["owned_after"], "accession": r["accessionNumber"], "form": r["form"],
                    "plan_10b5_1": t["plan_10b5_1"],
                })
    rows, superseded = _dedupe_amendments(rows)
    rows.sort(key=lambda x: (x["tx_date"] or "", x["filed"]), reverse=True)
    rows = [r for r in rows if (r["tx_date"] or r["filed"]) >= cutoff]
    P = [r for r in rows if r["code"] == "P"]
    S = [r for r in rows if r["code"] == "S"]
    buys = sum(r["value"] or 0 for r in P)
    sells = sum(r["value"] or 0 for r in S)
    oldest = min((r["filingDate"] for r in fl), default=None)
    summary = {"window_days": days, "filings_scanned": len(fl), "filings_dropped_by_cap": dropped_filings,
               "oldest_filing_fetched": oldest,
               "open_mkt_buy_value": _rnd(buys), "open_mkt_sell_value": _rnd(sells), "net_value": _rnd(buys - sells),
               "open_mkt_sell_value_10b5_1": _rnd(sum(r["value"] or 0 for r in S if r["plan_10b5_1"])),
               "buy_count": len(P), "sell_count": len(S), "sell_count_10b5_1": sum(1 for r in S if r["plan_10b5_1"]),
               "buyers": sorted({r["insider"] for r in P}), "sellers": sorted({r["insider"] for r in S})}
    warns = []
    if dropped_filings:
        warns.append(f"--max-filings cap cut the window short: {dropped_filings} older Form 4 filings inside the {days}d window were "
                     f"not fetched (data covers filings from {oldest} onward); raise --max-filings for the full window")
    if failed:
        warns.append(f"{len(failed)} Form 4 filings could not be fetched/parsed: " + ", ".join(failed[:5]))
    if superseded:
        warns.append(f"{superseded} transaction rows superseded by amended filings (4/A) were dropped")
    if S and summary["sell_count_10b5_1"]:
        warns.append(f"{summary['sell_count_10b5_1']} of {len(S)} open-market sales are flagged as under a 10b5-1 plan "
                     f"(${fmt_num(summary['open_mkt_sell_value_10b5_1'], 1)})")
    txd = [r["tx_date"] for r in rows if r["tx_date"]]
    as_of = max(txd) if txd else oldest
    out = {"ticker": ticker.upper(), "cik": cik, "summary": summary, "transactions": rows[:n],
           "total_transactions": len(rows), "warnings": warns}
    return _prov(out, "SEC EDGAR Form 4 ownership XML (data.sec.gov submissions + www.sec.gov/Archives)", as_of)


def _insider_data(ticker, n, days, max_filings, deriv):
    cik = cik_for(ticker)
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    fl, dropped = [], 0
    for r in _recent_rows(cik, need=10 ** 9):
        if r["filingDate"] < cutoff:
            break  # submissions are newest-first
        if r["form"] in ("4", "4/A"):
            if len(fl) < max_filings:
                fl.append(r)
            else:
                dropped += 1
    return _insider_from_filings(cik, ticker, fl, dropped, days, n, deriv, cutoff)


def _signal_tags(ticker):
    """Verdict lines of the locked insider protocol I1 (mt/insiderdata.py); [] when its results are not present. Never fails the command."""
    try:
        from . import insiderdata
        return insiderdata.signal_tags(ticker)
    except Exception:  # noqa: BLE001  an optional annotation must never break `mt insider`
        return []


def _signal_tag_line(ticker):
    try:
        from . import insiderdata
        return insiderdata.signal_tag(ticker)
    except Exception:  # noqa: BLE001
        return ""


def run_insider(args):
    data = _insider_data(args.ticker, args.n, args.days, args.max_filings, args.deriv)
    data["signal_tags"] = _signal_tags(args.ticker)

    def render(d):
        header(f"{d['ticker']} insider transactions (Form 4, last {d['summary']['window_days']}d)")
        rows = []
        for r in d["transactions"]:
            rows.append({"date": r["tx_date"], "insider": (r["insider"] or "")[:24], "role": (r["role"] or "")[:30],
                         "code": f"{r['code']}{'/' + r['acq_disp'] if r['acq_disp'] else ''}",
                         "shares": f"{r['shares']:,.0f}" if r["shares"] is not None else "-",
                         "price": "-" if r["price"] is None else f"{r['price']:.2f}",
                         "value": f"{r['value']:,.0f}" if r["value"] else "-",
                         "after": f"{r['owned_after']:,.0f}" if r["owned_after"] is not None else "-",
                         "plan": "10b5-1" if r["plan_10b5_1"] else ""})
        table(rows, ["date", "insider", "role", "code", "shares", "price", "value", ("after", "owned_after"), "plan"],
              right=("shares", "price", "value", "after"))
        s = d["summary"]
        print(f"\nshowing {len(d['transactions'])} of {d['total_transactions']} txns from {s['filings_scanned']} Form 4s")
        print(f"Open-market (P/S) over {s['window_days']}d: BUY ${fmt_num(s['open_mkt_buy_value'], 1)} ({s['buy_count']})  "
              f"SELL ${fmt_num(s['open_mkt_sell_value'], 1)} ({s['sell_count']})  NET ${fmt_num(s['net_value'], 1)}")
        print("Codes: P buy, S sell, A grant, M option exercise, F tax withholding, G gift, D disposed to issuer")
        tag = _signal_tag_line(d["ticker"]) if d.get("signal_tags") else ""
        if tag:
            print(tag)
        for w in d["warnings"]:
            print(f"  ! {w}")

    _emit(args, data, render)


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
    "tci": 1647251, "valueact": 1418814, "jana": 1159159, "starboard": 1517137, "berkshire hathaway inc": 1067983,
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


def _strip_ns(xml):
    xml = re.sub(r'\sxmlns(:\w+)?="[^"]+"', "", xml)
    xml = re.sub(r'\s\w+:\w+="[^"]*"', "", xml)
    return re.sub(r"<(/?)\w+:(\w+)", r"<\1\2", xml)


def _parse_infotable(xml):
    """-> (positions {(cusip, putcall): {...}}, n_infotable_lines). Lines are aggregated per CUSIP (+put/call)."""
    root = ET.fromstring(_strip_ns(xml).lstrip())
    out, nlines = {}, 0
    for it in root.iter("infoTable"):
        nlines += 1
        cusip = (_tx_text(it, "cusip") or "").upper()
        pc = _tx_text(it, "putCall") or ""
        key = (cusip, pc)
        val = _num(_tx_text(it, "value")) or 0
        sh = _num(_tx_text(it, "shrsOrPrnAmt/sshPrnamt")) or 0
        e = out.setdefault(key, {"cusip": cusip, "put_call": pc, "issuer": _tx_text(it, "nameOfIssuer"),
                                 "class": _tx_text(it, "titleOfClass"), "value": 0.0, "shares": 0.0,
                                 "sh_type": _tx_text(it, "shrsOrPrnAmt/sshPrnamtType"), "lines": 0})
        e["value"] += val
        e["shares"] += sh
        e["lines"] += 1
    return out, nlines


def _parse_primary(xml):
    """13F primary_doc.xml -> summary page totals and amendment info."""
    root = ET.fromstring(_strip_ns(xml).lstrip())
    return {
        "table_entry_total": (lambda v: int(v) if v and v.isdigit() else None)(_tx_text(root, ".//summaryPage/tableEntryTotal")),
        "table_value_total": _num(_tx_text(root, ".//summaryPage/tableValueTotal")),
        "is_amendment": (_tx_text(root, ".//coverPage/isAmendment") or "").lower() in ("true", "1"),
        "amendment_type": _tx_text(root, ".//coverPage/amendmentInfo/amendmentType"),
        "amendment_no": _tx_text(root, ".//coverPage/amendmentInfo/amendmentNo"),
        "period": _tx_text(root, ".//headerData/filerInfo/periodOfReport"),
    }


def _value_factor(row):
    return 1000 if row["filingDate"] < "2023-01-03" else 1  # values were $ thousands before 2023


def _load_13f(cik, row):
    """-> dict(positions, lines, summary) for one 13F filing (values in dollars)."""
    acc = row["accessionNumber"]
    nodash = acc.replace("-", "")
    idx = json.loads(_sec_get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/index.json", ttl=365 * DAY))
    xmls = [i for i in idx["directory"]["item"] if i["name"].lower().endswith(".xml") and i["name"] != "primary_doc.xml"]
    summary = None
    try:
        summary = _parse_primary(_sec_get(_doc_url(cik, acc, "primary_doc.xml"), ttl=365 * DAY))
    except (MTError, ET.ParseError):
        pass
    if not xmls:
        return {"positions": {}, "lines": 0, "summary": summary, "row": row}
    xmls.sort(key=lambda i: -(int(i["size"]) if str(i.get("size", "")).isdigit() else 0))
    pos, nlines = _parse_infotable(_sec_get(_doc_url(cik, acc, xmls[0]["name"]), ttl=365 * DAY, timeout=90))
    f = _value_factor(row)
    for p in pos.values():
        p["value"] *= f
    if summary and summary.get("table_value_total") is not None:
        summary["table_value_total"] *= f
    return {"positions": pos, "lines": nlines, "summary": summary, "row": row}


def _check_summary(loaded):
    """Compare infotable sums with the primary_doc summary page. -> dict(ok flags, text)."""
    s = loaded["summary"]
    total = sum(p["value"] for p in loaded["positions"].values())
    if not s or s.get("table_value_total") is None:
        return {"checked": False, "value_match": None, "entries_match": None,
                "note": "primary_doc.xml summary page not available; totals unverified"}
    vm = abs(total - s["table_value_total"]) < 1  # exact in dollars (allow rounding of 1)
    em = s["table_entry_total"] is None or s["table_entry_total"] == loaded["lines"]
    return {"checked": True, "table_value_total": s["table_value_total"], "table_entry_total": s["table_entry_total"],
            "computed_value_total": total, "computed_entries": loaded["lines"], "value_match": vm, "entries_match": em}


def _pick_filings(rows):
    """rows: 13F-HR / 13F-HR/A submission rows newest first. -> list of (period, original_row, [amendments newer first])."""
    by = {}
    for r in rows:
        by.setdefault(r.get("reportDate") or "", []).append(r)
    out = []
    for period in sorted(by, reverse=True):
        grp = sorted(by[period], key=lambda r: (r["filingDate"], r["accessionNumber"]))
        orig = [r for r in grp if r["form"] == "13F-HR"]
        amends = [r for r in grp if r["form"] == "13F-HR/A"]
        out.append((period, orig[0] if orig else None, list(reversed(amends))))
    return out


def _resolve_period(cik, period, orig, amends, note_prefix):
    """Choose the filing that holds the period's holdings. A RESTATEMENT amendment supersedes the original;
    a NEW HOLDINGS amendment only adds lines (noted, not merged)."""
    notes = []
    use = orig
    for a in amends:
        try:
            info = _parse_primary(_sec_get(_doc_url(cik, a["accessionNumber"], "primary_doc.xml"), ttl=365 * DAY))
        except (MTError, ET.ParseError):
            info = {}
        typ = (info.get("amendment_type") or "").upper()
        if "RESTATEMENT" in typ and (orig is None or a["filingDate"] >= orig["filingDate"]) and use is orig:
            use = a
            notes.append(f"{note_prefix}13F-HR/A filed {a['filingDate']} (RESTATEMENT) supersedes the original; using the amendment")
        elif "NEW HOLDINGS" in typ:
            notes.append(f"{note_prefix}13F-HR/A filed {a['filingDate']} (NEW HOLDINGS) adds positions not in the original; they are NOT merged here")
        else:
            notes.append(f"{note_prefix}13F-HR/A filed {a['filingDate']} (type {typ or 'unknown'}); not applied")
    if use is None and amends:
        use = amends[0]
    return use, notes


def _compare(cur, prior):
    total = sum(p["value"] for p in cur.values()) or 1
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
        plist.append({**p, "value": _rnd(p["value"]), "shares": _rnd(p["shares"]), "pct_portfolio": round(p["value"] / total * 100, 2),
                      "change": chg, "shares_change_pct": None if pc is None else round(pc, 2),
                      "prior_shares": q["shares"] if q else None, "prior_value": q["value"] if q else None})
    plist.sort(key=lambda x: -x["value"])
    sold = [{**q, "pct_portfolio": None, "change": "sold out"} for k, q in prior.items() if k not in cur]
    sold.sort(key=lambda x: -x["value"])
    return plist, sold, total


def _13f_data(filer, top, today=None):
    today = today or date.today()
    cik, name = _resolve_filer(filer)
    allr = [r for r in _recent_rows(cik, need=10 ** 9) if r["form"].startswith("13F")]
    # stop-early is not available from the generator; the list is small enough
    notes = []
    hr = [r for r in allr if r["form"] in ("13F-HR", "13F-HR/A")]
    if allr and allr[0]["form"] not in ("13F-HR", "13F-HR/A"):
        notes.append(f"newer {allr[0]['form']} filed {allr[0]['filingDate']} (period {allr[0].get('reportDate')}) has no holdings table; showing last 13F-HR")
    periods = _pick_filings(hr)[:2]
    if not periods:
        raise MTError(f"no 13F-HR filings found for CIK {cik}")
    p0, o0, a0 = periods[0]
    use0, n0 = _resolve_period(cik, p0, o0, a0, "")
    notes += n0
    cur = _load_13f(cik, use0)
    prior = None
    if len(periods) > 1:
        p1, o1, a1 = periods[1]
        use1, n1 = _resolve_period(cik, p1, o1, a1, "prior qtr: ")
        notes += n1
        prior = _load_13f(cik, use1)
    plist, sold, total = _compare(cur["positions"], prior["positions"] if prior else {})
    chk = _check_summary(cur)
    warns = list(notes)
    if chk["checked"]:
        if not chk["value_match"]:
            warns.append(f"MISMATCH: computed total ${chk['computed_value_total']:,.0f} != SEC summary page tableValueTotal ${chk['table_value_total']:,.0f}")
        if not chk["entries_match"]:
            warns.append(f"MISMATCH: {chk['computed_entries']} infotable lines != SEC summary page tableEntryTotal {chk['table_entry_total']}")
    else:
        warns.append(chk["note"])
    pchk = _check_summary(prior) if prior else None
    if pchk and pchk["checked"] and not (pchk["value_match"] and pchk["entries_match"]):
        warns.append("MISMATCH: prior quarter totals do not match its SEC summary page; QoQ changes may be unreliable")
    if cur["row"]["form"] == "13F-HR/A" and o0 is None:
        warns.append("only a 13F-HR/A is available for the latest period (original not in recent submissions)")
    period_end = p0 or None
    pend_age = (today - _d(period_end)).days if period_end else None
    filed = use0["filingDate"]
    filed_age = (today - _d(filed)).days
    if pend_age is not None and pend_age > 135:
        warns.append(f"stale: latest 13F-HR covers {period_end} ({pend_age} days ago, filed {filed_age} days ago); "
                     "a newer quarter should have been filed (45 days after quarter-end) unless the filer stopped or filed a 13F-NT")
    prior_total = sum(p["value"] for p in prior["positions"].values()) if prior else None
    out = {"filer": name, "cik": cik, "period": period_end, "filed": filed, "filed_days_ago": filed_age,
           "period_days_ago": pend_age, "form": use0["form"], "accession": use0["accessionNumber"],
           "prior_period": periods[1][0] if prior else None,
           "total_value": _rnd(total), "prior_total_value": _rnd(prior_total) if prior_total else None,
           "num_positions": len(cur["positions"]), "num_infotable_lines": cur["lines"],
           "summary_check": chk, "prior_summary_check": pchk,
           "note": "; ".join(notes) if notes else None, "warnings": warns,
           "positions": plist[:top], "sold_out": sold[:top]}
    return _prov(out, "SEC EDGAR Form 13F-HR information table (www.sec.gov/Archives)", period_end)


def run_13f(args):
    data = _13f_data(args.filer, args.top)

    def render(d):
        header(f"{d['filer']} (CIK {d['cik']})  {d['form']} period {d['period']}  filed {d['filed']} ({d['filed_days_ago']}d ago)")
        pv = d["prior_total_value"]
        print(f"Total reported value ${fmt_num(d['total_value'])}: {d['num_positions']} issuers/classes aggregated from "
              f"{d['num_infotable_lines']} infotable lines"
              + (f"; prior qtr ({d['prior_period']}) ${fmt_num(pv)}" if pv else ""))
        c = d["summary_check"]
        if c["checked"]:
            if c["value_match"] and c["entries_match"]:
                print(f"Total matches SEC summary page (tableValueTotal ${c['table_value_total']:,.0f}, tableEntryTotal {c['table_entry_total']})")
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
        for w in d["warnings"]:
            print(f"  ! {w}")

    _emit(args, data, render)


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
