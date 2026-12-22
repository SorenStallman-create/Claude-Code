"""Look through an ETF or mutual fund to the companies inside it, using the fund's own SEC N-PORT filing."""
import html
import re
import threading

from mt.core import get, get_json
from mt.errors import MTError

DAY = 86400
BROWSE = "https://www.sec.gov/cgi-bin/browse-edgar"
SOURCE = "SEC Form N-PORT"
# Words that carry no identity. "NVIDIA Corp", "NVIDIA CORP" and "NVIDIA Corp." are one company.
_LEGAL = {"INC", "INCORPORATED", "CORP", "CORPORATION", "CO", "COMPANY", "LTD", "LIMITED", "PLC", "THE", "SA", "NV", "AG", "SE", "LP", "LLC", "COM"}
_NOISE = _LEGAL | {"COMPANIES", "COS", "TRUST", "REIT", "CLASS", "CL", "A", "B", "C", "NEW", "ADR", "SPONSORED", "HOLDINGS", "HOLDING", "HLDGS",
                   "GROUP", "GRP", "INTL", "INTERNATIONAL"}
UNIT_TRUSTS = {"SPY", "DIA", "MDY"}      # funds that file under their own SEC id, not in SEC's fund list
_maps = {}
_lock = threading.Lock()


def _words(name):
    s = html.unescape(name or "").upper().replace("&", " AND ").replace("\\", "/")
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\s*/\s*(THE|[A-Z]{2,3})\s*/?\s*$", " ", s)       # "Coca-Cola Co/The", "VERTEX ... INC / MA"
    s = re.sub(r"\.COM\b", " COM", s)
    s = re.sub(r"[.'’,]", "", s)
    return re.findall(r"[A-Z0-9]+", s)


def keys(name):
    """Comparable forms of a company name, strictest first. The last ignores word order and spacing ("SCHWAB CHARLES", "D R HORTON")."""
    words = _words(name)
    out = []
    for noise in (_LEGAL, _NOISE):
        core = "".join(w for w in words if w not in noise) or "".join(words)
        if core and core not in out:
            out.append(core)
    if out and len(out[-1]) >= 7:
        out.append("~" + "".join(sorted(out[-1])))
    return out


def key(name):
    k = keys(name)
    return k[min(1, len(k) - 1)] if k else ""


def _companies():
    """SEC's ticker list as {cik: (ticker, title)}, {ticker: cik} and {name key: cik}. An ambiguous name key resolves to nothing."""
    with _lock:
        if "co" in _maps:
            return _maps["co"]
    rows = get_json("https://www.sec.gov/files/company_tickers.json", sec=True, ttl=DAY)
    rows = list(rows.values()) if isinstance(rows, dict) else rows
    by_cik, by_ticker, names = {}, {}, {}
    for r in rows:
        cik, t = int(r["cik_str"]), r["ticker"].upper()
        by_ticker[t] = cik
        by_cik.setdefault(cik, (t, r["title"]))   # the list is ordered by size: the first ticker is the main one
        for i, k in enumerate(keys(r["title"])):
            names.setdefault((i if not k.startswith("~") else 2, k), []).append(cik)
    names = {k: v[0] for k, v in names.items() if len(set(v)) == 1}
    with _lock:
        _maps["co"] = by_cik, by_ticker, names
    return _maps["co"]


def match(name, names):
    """Company name -> SEC id, only when exactly one company fits at the strictest form that fits any."""
    for i, k in enumerate(keys(name)):
        hit = names.get((i if not k.startswith("~") else 2, k))
        if hit:
            return hit
    return None


def _series():
    with _lock:
        if "mf" in _maps:
            return _maps["mf"]
    d = get_json("https://www.sec.gov/files/company_tickers_mf.json", sec=True, ttl=DAY)
    m = {str(r[3]).upper(): (int(r[0]), r[1]) for r in d["data"] if r[3]}
    with _lock:
        _maps["mf"] = m
    return m


def company_of(sym):
    """Ticker -> SEC id. Two share classes of one company give the same id. None when SEC has no such ticker."""
    return _companies()[1].get(sym.upper().replace(".", "-"))


def parse(xml):
    """One N-PORT document -> (facts, holdings)."""
    def tag(name, text):
        m = re.search(rf"<{name}>(.*?)</{name}>", text, re.S)
        return html.unescape(m[1].strip()) if m else None
    rows = []
    for block in re.findall(r"<invstOrSec>.*?</invstOrSec>", xml, re.S):
        try:
            pct = float(tag("pctVal", block))
        except (TypeError, ValueError):
            continue
        isin = re.search(r'<isin value="([^"]+)"', block)
        tick = re.search(r'<ticker value="([^"]+)"', block)
        rows.append({"name": tag("name", block) or tag("title", block) or "Unnamed", "pct": pct, "cat": tag("assetCat", block) or "?",
                     "isin": isin[1] if isin else None, "ticker": tick[1].upper() if tick else None, "side": tag("payoffProfile", block)})
    return {"series": tag("seriesName", xml), "as_of": tag("repPdDate", xml), "net": tag("netAssets", xml)}, rows


def summarise(rows, resolve):
    """Merge share classes, attach tickers, and decide whether looking through this fund is honest."""
    stock, other = {}, 0.0
    derivatives = bonds = 0.0
    for r in rows:
        if r["cat"] in ("EC", "EP") and r["pct"] > 0 and r["side"] != "Short":
            cik, sym, name = resolve(r)
            k = f"cik:{cik}" if cik else "name:" + key(r["name"])
            h = stock.setdefault(k, {"k": k, "sym": sym, "name": name or r["name"], "pct": 0.0})
            h["pct"] += r["pct"]
        else:
            other += r["pct"]
            derivatives += abs(r["pct"]) if r["cat"].startswith("D") and r["cat"] != "DBT" else 0
            bonds += r["pct"] if r["cat"] == "DBT" else 0
    held = sorted(stock.values(), key=lambda h: -h["pct"])
    total = sum(h["pct"] for h in held)
    why = None
    if total < 80:
        why = "It holds mostly bonds." if bonds > 40 else "It gets its exposure from contracts, not shares."
    for h in held:
        h["pct"] = round(h["pct"], 4)
    return {"holdings": held, "stock_pct": round(total, 2), "other_pct": round(100 - total, 2), "matched_pct": round(sum(h["pct"] for h in held if h["sym"]), 2),
            "opaque": why}


def look_through(sym):
    sym = sym.upper()
    hit = _series().get(sym)
    if hit:
        ident = hit[1]
    else:
        cik = company_of(sym)     # older trusts such as SPY and DIA file under their own SEC id
        if not cik:
            raise MTError(f"{sym} isn't a fund that files holdings with the SEC.")
        ident = str(cik)
    feed = get(BROWSE, {"action": "getcompany", "CIK": ident, "type": "NPORT-P", "count": "10", "output": "atom"}, sec=True, ttl=DAY)
    links = re.findall(r"<filing-href>(.*?)</filing-href>", feed)
    filed = re.findall(r"<filing-date>(.*?)</filing-date>", feed)
    if not links:
        raise MTError(f"{sym} has no holdings filing at the SEC.")
    base = links[0].rsplit("/", 1)[0]
    facts, rows = parse(get(base + "/primary_doc.xml", sec=True, ttl=120 * DAY, timeout=60))
    if not rows:
        raise MTError(f"{sym}: the holdings filing was empty.")
    by_cik, by_ticker, names = _companies()

    def resolve(r):
        cik = by_ticker.get((r["ticker"] or "").replace(".", "-")) or match(r["name"], names)
        return (cik, by_cik[cik][0], None) if cik else (None, None, None)

    out = summarise(rows, resolve)
    name = facts["series"] if facts["series"] and facts["series"] != "N/A" else by_cik.get(company_of(sym) or 0, (None, sym))[1]
    return {"sym": sym, "fund": name, **out, "n": len(out["holdings"]), "filed": filed[0] if filed else None, "url": links[0],
            "as_of": facts["as_of"], "source": SOURCE}


def is_fund(sym):
    return sym.upper() in UNIT_TRUSTS or sym.upper() in _series()


def identity(sym):
    """What a ticker is, for the look-through: {'k', 'sym', 'kind'}."""
    if is_fund(sym):
        return {"k": "fund:" + sym.upper(), "sym": sym.upper(), "kind": "fund"}
    cik = company_of(sym)
    if cik:
        return {"k": f"cik:{cik}", "sym": _companies()[0][cik][0], "kind": "company"}
    return {"k": "sym:" + sym.upper(), "sym": sym.upper(), "kind": "other"}


def _reset():
    with _lock:
        _maps.clear()


__all__ = ["look_through", "identity", "company_of", "key", "parse", "summarise", "is_fund"]
