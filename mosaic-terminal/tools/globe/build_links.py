"""Build real, sourced company links for the globe: mt/app/data/globe_links.json (no guessing, every link has source + date + tier + quote).

Tiers (strongest first):
  disclosed : the focus company's own SEC filing (latest 10-K / 20-F / 40-F) names the other company in a customer / supplier / tenant sentence. Quote kept.
  derived   : the OTHER company's filing names the focus company (relation reversed). Same quote, labelled as counterparty-reported.
  peer      : same SEC SIC industry code (data.sec.gov) or same curated industry group. Weaker, never a supply claim.
Named counterparties outside the 1,607 globe companies (for example REIT tenants) are kept as text-only entries under "named".

Sources that work from here: data.sec.gov (submissions, tickers) and www.sec.gov/Archives (filing documents; polite rate, User-Agent set).
Equibles GetSupplyChain hides names on the current plan, so it is not used.

Run (from mosaic-terminal/): python tools/globe/build_links.py [--limit N] [--workers 4] [--resume]
Resumable: per-company results are cached in tools/globe/.links_cache/ (not committed)."""
import csv, html, json, os, re, sys, time, threading, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
CACHE = os.path.join(HERE, ".links_cache")
OUT = os.path.join(ROOT, "mt", "app", "data", "globe_links.json")
UA = os.environ.get("MT_SEC_UA", "Mosaic research tool (personal use) mosaic-research@example.org")
FORMS = ("10-K", "20-F", "40-F", "10-K405")

SUFFIX = re.compile(r"\b(incorporated|inc|corporation|corp|company|co|holdings?|group|limited|ltd|plc|s\.?a\.?|a\.?g\.?|n\.?v\.?|se|ab|asa|oyj|spa|llc|lp|l\.p\.|ordinary shares|class [a-c]|common stock|international|the)\b\.?", re.I)
STOP_FIRST = set("""united general american national first china bank global royal international new north south east west great pacific atlantic western eastern central standard
trust southern northern western eastern capital equity financial energy group holdings industries technologies systems services resources materials communications power electric gas oil air steel health life
home public service consolidated federal state city grand sun star blue red green black white gold silver delta target block""".split())
# short, unambiguous trade names filings use for universe companies (alias -> sym); only applied when that sym is in the universe
EXTRA = {"Google": "GOOGL", "YouTube": "GOOGL", "Facebook": "META", "Instagram": "META", "TSMC": "TSM", "Taiwan Semiconductor": "TSM", "Samsung": "SSNLF", "SK hynix": "HYNIX",
         "Hon Hai": "FOXC", "Foxconn": "FOXC", "Amazon Web Services": "AMZN", "AWS": "AMZN", "Walmart": "WMT", "Wal-Mart": "WMT", "Sam's Club": "WMT", "Home Depot": "HD",
         "Costco": "COST", "CVS": "CVS", "Verizon": "VZ", "AT&T": "T", "T-Mobile": "TMUS", "Boeing": "BA", "Lockheed Martin": "LMT", "Ford": "F", "General Motors": "GM", "Stellantis": "STLA",
         "Toyota": "TM", "Honda": "HMC", "Microsoft": "MSFT", "Oracle": "ORCL", "Dell": "DELL", "Cisco": "CSCO", "Intel": "INTC", "Nvidia": "NVDA", "NVIDIA": "NVDA", "Broadcom": "AVGO",
         "Qualcomm": "QCOM", "Micron": "MU", "GlobalFoundries": "GFS", "Tesla": "TSLA", "Apple": "AAPL", "Netflix": "NFLX", "Walgreens": "WBA", "Kroger": "KR", "Target Corporation": "TGT",
         "UnitedHealth": "UNH", "Medtronic": "MDT", "Pfizer": "PFE", "McKesson": "MCK", "Cardinal Health": "CAH", "AmerisourceBergen": "COR", "Cencora": "COR", "ASML": "ASML"}

PCT = re.compile(r"\d+(?:\.\d+)?\s*%|percent of", re.I)
CUS_PCT_KW = re.compile(r"accounted for|represent(?:ed|s|ing)|comprised|(?:largest|major|significant|principal|top|key|primary)\s+(?:end\s+)?(?:customers?|clients?|tenants?|licensees?|wholesalers?)|sales to|revenues? from", re.I)
REVWORD = re.compile(r"revenue|sales|receivable|rent|customer|tenant|client", re.I)
TERMS = r"(?:customers?|clients?|tenants?|licensees?|distributors?|wholesalers?|retailers?|carriers?|OEMs?)"
CUS_LIST = re.compile(TERMS + r"\s*(?:\([^)]{0,60}\))?[^.;:]{0,40}?\b(?:include|included|including|such as|are|were)\b|(?:largest|major|significant|principal|key|primary|top)\s+(?:end\s+)?" + TERMS + r"(?:\s+(?:is|was|being))?\s*[,:]?", re.I)
SUP_LIST = re.compile(r"(?:suppliers?|vendors?|foundr(?:y|ies)|contract manufacturers?|sole[- ]source providers?)\s*(?:\([^)]{0,60}\))?[^.;:]{0,30}?\b(?:include|included|including|such as|are|were)\b|(?:sole|single|primary|principal|largest|key|main)[- ](?:source\s+)?(?:supplier|vendor|foundry|manufacturer)s?\b[^.]{0,40}?(?:is|are|was|were|,|:)|(?:purchase[sd]?|procure[sd]?|buys?|bought|obtain(?:ed)?|supplied)\b[^.;]{0,60}?\bfrom\b", re.I)
DENY = {"Strategy", "Block", "Unity", "Zoom", "Mosaic", "Beyond", "Fiverr", "Global", "Smart", "Open", "Cloud", "Digital", "Ally", "Okta"}
STRONG = re.compile(r"largest|principal|primary|sole|single|main|key|top|major|significant", re.I)
NOISE = re.compile(r"agreement|exhibit|joined|joining|served as|senior roles|vice president|prior to|buyback|repurchase|mineral|reserves|trademark|acquisition|goodwill|shareholding|joint venture|equity method|equity investment|owned|ownership|outstanding shares|score|laws and regulations|underwriting|fees|\bIPOs?\b|defined as|compet|rival|acquir|merger|subsidiar|shareholder|stockholder|investor|analyst|index|ranking|lawsuit|litigation|claims? against", re.I)


def get(url, tries=4, binary=False):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=60) as r:
                b = r.read()
            if b.startswith(b"<!DOCTYPE html") and b"Request Rate Threshold" in b[:2000]:
                time.sleep(8 + 6 * i); continue
            return b if binary else b.decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last = e; time.sleep(2 + 3 * i)
    raise RuntimeError("fetch failed %s: %s" % (url, last))


_gate = threading.Lock(); _last = [0.0]
def paced(url, **kw):
    with _gate:  # ~5 requests/s overall, under the SEC fair-access limit
        w = 0.2 - (time.time() - _last[0])
        if w > 0: time.sleep(w)
        _last[0] = time.time()
    return get(url, **kw)


def universe():
    rows = []
    with open(os.path.join(ROOT, "mt", "app", "data", "globe_companies.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({"sym": r["sym"], "name": r["name"], "sector": r["sector"], "region": r["region"], "us": r["us"] == "1", "cap": float(r["cap_b"] or 0)})
    js = open(os.path.join(ROOT, "mt", "app", "static", "globe-data.js"), encoding="utf-8").read()
    for m in re.finditer(r"^\s*\['([A-Z0-9.\-]+)', '((?:[^'\\]|\\.)*)', '([^']*)', '[^']*', [-\d.]+, [-\d.]+, (\d+), '(?:[^'\\]|\\.)*', (\d)\],", js, re.M):
        rows.append({"sym": m[1], "name": m[2].replace("\\'", "'"), "sector": m[3], "region": "", "us": m[5] == "1", "cap": float(m[4])})
    seen, out = set(), []
    for r in rows:
        if r["sym"] not in seen: seen.add(r["sym"]); out.append(r)
    return out


def aliases(uni):
    """alias -> sym, only unambiguous ones. Exact-case matching is used at search time."""
    cand = {}
    def add(a, s):
        a = a.strip(" .,")
        if len(a) >= 4 and (" " in a or len(a) >= 5): cand.setdefault(a, set()).add(s)
    for u in uni:
        full = re.sub(r"\s+", " ", SUFFIX.sub(" ", u["name"])).strip(" .,&")
        add(full, u["sym"])
        if " " not in full and (len(full) < 5 or full.lower() in STOP_FIRST): cand.pop(full, None)  # short or generic one-word names are not trusted
    syms = {u["sym"] for u in uni}
    for a, s in EXTRA.items():
        if s in syms: cand.setdefault(a, set()).add(s)
    return {a: next(iter(s)) for a, s in cand.items() if len(s) == 1}


def to_text(raw):
    raw = re.sub(r"(?is)<ix:header>.*?</ix:header>|<script.*?</script>|<style.*?</style>", " ", raw)
    raw = re.sub(r"(?i)</(p|div|tr|li|h\d|table)>|<br\s*/?>", "\n", raw)
    raw = re.sub(r"(?i)</t[dh]>", " | ", raw)
    t = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    t = t.replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", t)


def sentences(text):
    for para in text.split("\n"):
        para = para.strip()
        if len(para) < 40: continue
        for s in re.split(r"(?<=[.;])\s+(?=[A-Z(])", para):
            if 40 <= len(s) <= 700: yield s.strip()


LIST_AFTER = re.compile(r"(?:tenants|customers|clients|licensees|distributors|retailers|suppliers|vendors|manufacturers)\s+(?:include|included|such as|including)[:,]?\s+([^.;]{8,300})", re.I)
def named_list(sent):
    """Capitalised names in an explicit 'customers include A, B and C' list (text-only; kept short and conservative)."""
    m = LIST_AFTER.search(sent)
    if not m: return []
    items = re.split(r",\s*(?:and\s+)?|\s+and\s+|\s*\|\s*", m[1])
    out = []
    for it in items:
        it = re.sub(r"\(.*?\)", "", it).strip(" .,:;")
        toks = it.split()
        if 1 <= len(toks) <= 4 and all(t[0].isupper() or t in ("of", "&", "de", "the") for t in toks) and not re.search(r"[\d()]|\bour\b|\bthe\b$", it, re.I) and len(it) <= 36 and it.lower() not in ("other", "others"):
            out.append(it)
    return out[:8] if len(out) >= 2 else []


def process(u, al, alre, tick2cik, lowre):
    sym = u["sym"]; cf = os.path.join(CACHE, re.sub(r"[^A-Za-z0-9_.-]", "_", sym) + ".json")
    if os.path.exists(cf):
        return json.load(open(cf))
    res = {"sym": sym, "status": "no-sec", "found": [], "named": [], "sic": None, "filing": None}
    cik = tick2cik.get(sym.upper().replace("-", "."), tick2cik.get(sym.upper()))
    if cik:
        try:
            sub = json.loads(paced("https://data.sec.gov/submissions/CIK%010d.json" % cik))
            res["sic"] = [sub.get("sic"), sub.get("sicDescription")]
            r = sub["filings"]["recent"]; pick = None
            for i, f in enumerate(r["form"]):
                if f in FORMS: pick = i; break
            if pick is None:
                res["status"] = "no-annual-report"
            else:
                acc, doc, date = r["accessionNumber"][pick], r["primaryDocument"][pick], r["filingDate"][pick]
                url = "https://www.sec.gov/Archives/edgar/data/%d/%s/%s" % (cik, acc.replace("-", ""), doc)
                res["filing"] = {"form": r["form"][pick], "date": date, "url": url}
                text = to_text(paced(url))
                res["status"] = "ok"
                found = {}
                low = text.lower()
                from collections import Counter
                lowcnt = Counter(m.group(1) for m in lowre.finditer(text))
                lowcommon = {a for a in al if " " not in a and lowcnt.get(a.lower(), 0) >= 1 and a.lower() != a}
                for s in sentences(text):
                    if NOISE.search(s): continue
                    hits_c, hits_s, strong = [], [], set()
                    ams = [(m.start(), m.end(), al[m.group(1)]) for m in alre.finditer(s) if al.get(m.group(1)) and al[m.group(1)] != sym and m.group(1) not in lowcommon
                           and m.group(1) not in DENY and (len(m.group(1)) >= 5 or m.group(1) in EXTRA)]
                    if not ams: continue
                    pct = PCT.search(s) and CUS_PCT_KW.search(s) and REVWORD.search(s)
                    for m in CUS_LIST.finditer(s):
                        for a in ams:
                            if 0 <= a[0] - m.end() <= 260:
                                hits_c.append(a[2])
                                if STRONG.search(m.group(0)) and a[0] - m.end() <= 120: strong.add(a[2])
                    if pct:
                        for m in PCT.finditer(s):
                            for a in ams:
                                if abs(a[0] - m.start()) <= 220:
                                    hits_c.append(a[2])
                                    if abs(a[0] - m.start()) <= 110: strong.add(a[2])
                    for m in SUP_LIST.finditer(s):
                        gap = 260 if m.group(0).lower().rstrip().endswith(("include", "included", "including", "such as", "are", "were")) else 70
                        for a in ams:
                            if 0 <= a[0] - m.end() <= gap:
                                hits_s.append(a[2])
                                if re.match(r"(?:purchase|procure|buy|bought|obtain|supplied|sole|single|primary|principal|largest|key|main)", m.group(0), re.I) and a[0] - m.end() <= 70: strong.add(a[2])
                    cus, sup = bool(hits_c), bool(hits_s)
                    if cus == sup: continue
                    for h in dict.fromkeys(hits_c if cus else hits_s):
                        key = ("cus" if cus else "sup", h)
                        if key not in found: found[key] = (s[:320], "high" if h in strong else "list")
                    if cus and not sup:
                        for nm in named_list(s):
                            if al.get(nm) == sym: continue
                            res["named"].append({"name": nm, "rel": "cus", "q": s[:320]})
                    elif sup and not cus:
                        for nm in named_list(s):
                            res["named"].append({"name": nm, "rel": "sup", "q": s[:320]})
                res["found"] = [{"rel": k[0], "other": k[1], "q": q[0], "conf": q[1]} for k, q in found.items()]
                seen, nm = set(), []
                for x in res["named"]:
                    if x["name"] in seen or x["name"] in al: continue
                    seen.add(x["name"]); nm.append(x)
                res["named"] = nm[:12]
        except Exception as e:  # noqa: BLE001
            res["status"] = "error: " + str(e)[:120]
    if res["status"] != "error" and not res["status"].startswith("error"):
        os.makedirs(CACHE, exist_ok=True); json.dump(res, open(cf, "w"))
    return res


def peer_links(uni, results):
    """Peer tier: same SIC (SEC) or same curated industry group. Within each class link each company to its 6 nearest by market cap."""
    cap = {u["sym"]: u["cap"] for u in uni}; sector = {u["sym"]: u["sector"] for u in uni}
    classes = {}
    for r in results:
        if r.get("sic") and r["sic"][0]:
            classes.setdefault(("SIC " + str(r["sic"][0]), r["sic"][1]), []).append(r["sym"])
    try:
        sys.path.insert(0, ROOT)
        from mt.app import peers_table
        for name, syms in peers_table.G.items():
            ms = [s for s in syms.split() if s in cap]
            if len(ms) >= 2: classes.setdefault(("group", name), []).extend(ms)
    except Exception as e:  # noqa: BLE001
        print("curated groups unavailable:", e)
    pairs = {}
    for (kind, name), syms in classes.items():
        syms = sorted(set(syms), key=lambda s: -cap.get(s, 0))
        if len(syms) < 2 or len(syms) > 80 and kind.startswith("SIC") and False: continue
        for i, a in enumerate(syms):
            near = sorted(syms[:i] + syms[i + 1:], key=lambda b: abs(cap.get(b, 0) - cap.get(a, 0)))[:6]
            for b in near:
                k = tuple(sorted((a, b)))
                src = ("SEC SIC %s (%s)" % (kind[4:], name)) if kind.startswith("SIC") else "curated industry group: " + name
                pairs.setdefault(k, src)
    # weakest class: same sector and same region (for companies with no SIC or curated group), nearest 3 by market cap
    has = {x for k in pairs for x in k}
    reg = {u["sym"]: u["region"] or "US" for u in uni}
    bucket = {}
    for u in uni:
        if u["sym"] not in has: bucket.setdefault((u["sector"], reg[u["sym"]]), []).append(u["sym"])
    for (sec, rg), syms in bucket.items():
        for a in syms:
            for b in sorted((x for x in syms if x != a), key=lambda x: abs(cap[x] - cap[a]))[:3]:
                pairs.setdefault(tuple(sorted((a, b))), "same sector (%s) and region (%s), weakest tier" % (sec, rg))
    return [{"a": a, "b": b, "t": "c", "tier": "peer", "src": s} for (a, b), s in pairs.items()]


def main():
    args = sys.argv[1:]; limit = int(args[args.index("--limit") + 1]) if "--limit" in args else None
    workers = int(args[args.index("--workers") + 1]) if "--workers" in args else 4
    uni = universe(); al = aliases(uni)
    alre = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(a) for a in sorted(al, key=len, reverse=True)) + r")(?![A-Za-z0-9])")
    lowre = re.compile(r"(?<![A-Za-z])(" + "|".join(re.escape(a.lower()) for a in al if " " not in a and a.lower() != a) + r")(?![A-Za-z])")
    tk = json.loads(paced("https://www.sec.gov/files/company_tickers.json"))
    tick2cik = {v["ticker"].upper(): v["cik_str"] for v in tk.values()}
    todo = [u for u in uni if u["us"] or u["sym"].upper().replace("-", ".") in tick2cik or u["sym"].upper() in tick2cik]
    if limit: todo = todo[:limit]
    print("universe %d, with possible SEC filer %d, aliases %d" % (len(uni), len(todo), len(al)), flush=True)
    done = []; t0 = time.time()
    def work(u):
        r = process(u, al, alre, tick2cik, lowre); done.append(1)
        if len(done) % 25 == 0: print("  %d/%d  %.0fs" % (len(done), len(todo), time.time() - t0), flush=True)
        return r
    with ThreadPoolExecutor(workers) as ex: results = list(ex.map(work, todo))
    byname = {u["sym"]: u for u in uni}
    links, named = [], {}
    for r in results:
        f = r.get("filing") or {}
        for x in r["found"]:
            a, b = (x["other"], r["sym"]) if x["rel"] == "sup" else (r["sym"], x["other"])  # a supplies b
            tier = "disclosed"
            links.append({"a": a, "b": b, "t": "s", "tier": tier, "by": r["sym"], "src": "%s filed %s" % (f.get("form"), f.get("date")), "url": f.get("url"), "q": x["q"], "conf": x["conf"]})
        if r["named"]:
            named[r["sym"]] = [{"name": n["name"], "rel": n["rel"], "q": n["q"]} for n in r["named"]]
    # one record per (a,b): keep a disclosed record from each side; reverse view is derived at read time (tier 'derived' for the side that did not file it)
    merged = {}
    for l in links: merged.setdefault((l["a"], l["b"]), []).append(l)
    sup_links = []
    for (a, b), ls in merged.items():
        sup_links.append({"a": a, "b": b, "t": "s", "disclosed_by": sorted({x["by"] for x in ls}), "src": ls[0]["src"], "url": ls[0]["url"], "q": ls[0]["q"], "conf": "high" if any(x["conf"] == "high" for x in ls) else "list"})
    peers = peer_links(uni, results)
    cover = {}
    for u in uni:
        s = u["sym"]; cover[s] = {"supply": 0, "peer": 0, "named": len(named.get(s, []))}
    for l in sup_links:
        for s in (l["a"], l["b"]):
            if s in cover: cover[s]["supply"] += 1
    for l in peers:
        for s in (l["a"], l["b"]):
            if s in cover: cover[s]["peer"] += 1
    st = {"companies": len(uni), "sec_filers_tried": len(todo), "report_read": sum(1 for r in results if r["status"] == "ok"),
          "supply_links": len(sup_links), "with_supply_link": sum(1 for c in cover.values() if c["supply"]), "with_named_counterparties": sum(1 for c in cover.values() if c["named"]),
          "with_peer": sum(1 for c in cover.values() if c["peer"]), "with_any": sum(1 for c in cover.values() if c["supply"] or c["peer"] or c["named"]),
          "no_annual_report": sum(1 for r in results if r["status"] != "ok")}
    out = {"built": time.strftime("%Y-%m-%d"), "note": "Every supply link is a sentence from the named filing (quote kept). Peer links are weaker: same industry class, no supply claim.",
           "tiers": {"disclosed": "the focus company's own filing names the other company", "derived": "the other company's filing names the focus company", "peer": "same SEC SIC code or curated industry group"},
           "stats": st, "filings": {r["sym"]: {"s": r["status"][:18], "f": (r.get("filing") or {}).get("form"), "d": (r.get("filing") or {}).get("date"), "u": (r.get("filing") or {}).get("url"), "sic": (r.get("sic") or [None, None])[1]} for r in results}, "supply": sup_links, "named": named, "peers": peers}
    json.dump(out, open(OUT, "w"), separators=(",", ":"))
    print(json.dumps(st, indent=1)); print("wrote", OUT, os.path.getsize(OUT) // 1024, "KB")


if __name__ == "__main__":
    main()
