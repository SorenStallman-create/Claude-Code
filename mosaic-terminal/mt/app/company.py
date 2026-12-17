"""Company lookup for the globe and the global search box (keyless sources only).
search(q): Yahoo Finance search -> equities. profile(sym): SEC EDGAR (name, HQ city, shares) + last price -> market cap,
HQ geocoded with OpenStreetMap Nominatim (city only is sent), US-state centroid as fallback. peers(sym): Yahoo
'similar stocks'. These are NOT verified competitors or suppliers; the UI labels them as similar stocks."""
import os
from concurrent.futures import ThreadPoolExecutor

from mt import market, sec
from mt.core import MTError, get_json

STATES = {"AL": (32.8, -86.8), "AK": (64.2, -149.5), "AZ": (34.3, -111.7), "AR": (34.9, -92.4), "CA": (37.2, -119.5), "CO": (39.0, -105.5), "CT": (41.6, -72.7),
          "DE": (39.0, -75.5), "DC": (38.9, -77.0), "FL": (28.6, -82.4), "GA": (32.7, -83.4), "HI": (20.8, -156.3), "ID": (44.4, -114.6), "IL": (40.0, -89.2),
          "IN": (39.9, -86.3), "IA": (42.1, -93.5), "KS": (38.5, -98.4), "KY": (37.5, -85.3), "LA": (31.1, -92.0), "ME": (45.4, -69.2), "MD": (39.0, -76.8),
          "MA": (42.3, -71.8), "MI": (44.3, -85.4), "MN": (46.3, -94.3), "MS": (32.7, -89.7), "MO": (38.4, -92.5), "MT": (47.0, -109.6), "NE": (41.5, -99.8),
          "NV": (39.3, -116.6), "NH": (43.7, -71.6), "NJ": (40.1, -74.7), "NM": (34.4, -106.1), "NY": (42.9, -75.5), "NC": (35.5, -79.4), "ND": (47.5, -100.5),
          "OH": (40.3, -82.8), "OK": (35.6, -97.5), "OR": (43.9, -120.6), "PA": (40.9, -77.8), "RI": (41.7, -71.5), "SC": (33.9, -80.9), "SD": (44.4, -100.2),
          "TN": (35.9, -86.4), "TX": (31.5, -99.3), "UT": (39.3, -111.7), "VT": (44.0, -72.7), "VA": (37.5, -78.8), "WA": (47.4, -120.5), "WV": (38.6, -80.6),
          "WI": (44.6, -89.9), "WY": (43.0, -107.5)}


# Exchange suffix -> (city, lat, lon): last-resort position (labelled approx.) for a foreign listing whose HQ no source gave
EXCH_CITY = {"AX": ("Sydney", -33.87, 151.21), "L": ("London", 51.51, -0.13), "T": ("Tokyo", 35.68, 139.69), "HK": ("Hong Kong", 22.32, 114.17), "TO": ("Toronto", 43.65, -79.38),
             "V": ("Vancouver", 49.28, -123.12), "DE": ("Frankfurt", 50.11, 8.68), "F": ("Frankfurt", 50.11, 8.68), "PA": ("Paris", 48.86, 2.35), "SW": ("Zurich", 47.37, 8.54),
             "KS": ("Seoul", 37.57, 126.98), "KQ": ("Seoul", 37.57, 126.98), "TW": ("Taipei", 25.03, 121.57), "TWO": ("Taipei", 25.03, 121.57), "SS": ("Shanghai", 31.23, 121.47),
             "SZ": ("Shenzhen", 22.54, 114.06), "NS": ("Mumbai", 19.08, 72.88), "BO": ("Mumbai", 19.08, 72.88), "SI": ("Singapore", 1.35, 103.82), "AS": ("Amsterdam", 52.37, 4.90),
             "MI": ("Milan", 45.46, 9.19), "MC": ("Madrid", 40.42, -3.70), "ST": ("Stockholm", 59.33, 18.07), "CO": ("Copenhagen", 55.68, 12.57), "OL": ("Oslo", 59.91, 10.75),
             "HE": ("Helsinki", 60.17, 24.94), "SA": ("Sao Paulo", -23.55, -46.63), "MX": ("Mexico City", 19.43, -99.13), "NZ": ("Auckland", -36.85, 174.76),
             "JO": ("Johannesburg", -26.20, 28.05), "TA": ("Tel Aviv", 32.09, 34.78), "BR": ("Brussels", 50.85, 4.35), "LS": ("Lisbon", 38.72, -9.14), "VI": ("Vienna", 48.21, 16.37),
             "IR": ("Dublin", 53.35, -6.26), "KL": ("Kuala Lumpur", 3.14, 101.69), "JK": ("Jakarta", -6.21, 106.85), "BK": ("Bangkok", 13.76, 100.50), "SR": ("Riyadh", 24.71, 46.68)}


def search(q, n=8):
    q = (q or "").strip()
    if len(q) < 1:
        return []
    j = get_json("https://query1.finance.yahoo.com/v1/finance/search", {"q": q, "quotesCount": n * 2, "newsCount": 0}, ttl=600, timeout=8, retries=0)
    out = []
    for r in j.get("quotes", []):
        if r.get("quoteType") not in ("EQUITY", "ETF"):
            continue
        out.append({"sym": r.get("symbol"), "name": r.get("longname") or r.get("shortname") or r.get("symbol"), "exch": r.get("exchDisp") or r.get("exchange"),
                    "type": r.get("quoteType"), "sector": r.get("sector"), "industry": r.get("industry")})
        if len(out) >= n:
            break
    return out


def _geo(city, state, country_desc):
    if city:
        try:
            q = f"{city}, {country_desc or state or ''}".strip(", ")
            j = get_json("https://nominatim.openstreetmap.org/search", {"q": q, "format": "json", "limit": 1}, ttl=30 * 86400, timeout=8, retries=0,
                         headers={"User-Agent": "mosaic-terminal/0.1 research-tool"})
            if j:
                return float(j[0]["lat"]), float(j[0]["lon"]), "city"
        except Exception:  # noqa: BLE001
            pass
    if state in STATES:
        return STATES[state][0], STATES[state][1], "state"
    return None, None, None


_wd_lock = __import__("threading").Lock()
_wd_last = [0.0]


def _wd_get(url, params):
    """All Wikidata calls go through here: one at a time, >= 0.5 s apart (Wikidata answers HTTP 429 to bursts); one retry after a pause."""
    import time
    from mt.core import MTError, get
    for attempt in (0, 1):
        with _wd_lock:
            wait = _wd_last[0] + 0.5 - time.time()
            if wait > 0:
                time.sleep(wait)
            try:
                return get(url, params, ttl=7 * 86400, timeout=15, retries=0, headers={"User-Agent": "mosaic-terminal/0.1 research-tool", "Accept": "application/sparql-results+json"})
            except MTError as e:
                if attempt == 0 and "429" in str(e):
                    time.sleep(3)
                    continue
                raise
            finally:
                _wd_last[0] = time.time()


def _wikidata(sym):
    """Ticker -> {name, hq, lat, lon, cap_b, cap_date} from Wikidata (ticker qualifier P249 on stock exchange P414, HQ P159 + coordinates P625,
    market capitalisation P2226 with point-in-time P585). None if the ticker is not found."""
    import json as _j
    from mt.core import get
    q = ('SELECT ?cLabel ?hqLabel ?admLabel ?isCity ?coord ?mc ?mcd WHERE { ?c p:P414 ?s . ?s pq:P249 "%s" . ?s ps:P414 ?ex . ?ex rdfs:label ?exl . FILTER(lang(?exl) = "en" && regex(?exl, "New York Stock Exchange|Nasdaq|NYSE", "i")) OPTIONAL { ?c wdt:P159 ?hq . ?hq wdt:P625 ?coord . OPTIONAL { ?hq wdt:P131 ?adm . } BIND(EXISTS { ?hq wdt:P31/wdt:P279* wd:Q515 } AS ?isCity) } '
         'OPTIONAL { ?c p:P2226 ?m . ?m ps:P2226 ?mc . OPTIONAL { ?m pq:P585 ?mcd } } SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } } LIMIT 40'
         % sym.replace('"', ""))
    j = _j.loads(_wd_get("https://query.wikidata.org/sparql", {"query": q, "format": "json"}))
    rows = j["results"]["bindings"]
    if not rows:
        return None
    out = {"name": None, "hq": None, "lat": None, "lon": None, "cap_b": None, "cap_date": None}
    for b in rows:
        lab = b.get("cLabel", {}).get("value")
        if lab and not (lab.startswith("Q") and lab[1:].isdigit()):
            out["name"] = out["name"] or lab
        c = b.get("coord", {}).get("value", "")
        coarse = (b.get("isCity", {}).get("value") in ("false", "0") and not b.get("admLabel", {}).get("value")) or (b.get("hqLabel", {}).get("value") or "").lower() in COARSE_NAMES   # HQ entity is a country or state, not a place
        if c.startswith("Point(") and out["lat"] is None and not coarse:
            lon, lat = c[6:-1].split()
            hq = b.get("hqLabel", {}).get("value")
            if b.get("isCity", {}).get("value") in ("false", "0") and b.get("admLabel", {}).get("value"):
                hq = b["admLabel"]["value"]   # HQ is a building or campus (Willis Tower): show the city it is in
            out.update(lat=float(lat), lon=float(lon), hq=hq)
        mc, d = b.get("mc", {}).get("value"), (b.get("mcd", {}).get("value") or "")[:10]
        if mc and d and (out["cap_date"] is None or d > out["cap_date"]):
            try:
                out.update(cap_b=float(mc) / 1e9, cap_date=d)
            except ValueError:
                pass
    return out


def _nasdaq_cap(sym):
    """Market cap in $B from Nasdaq.com's public quote summary (same site mt already uses as a second price source), or None."""
    import json as _j
    from mt.core import get
    j = _j.loads(get(f"https://api.nasdaq.com/api/quote/{sym}/summary", {"assetclass": "stocks"}, ttl=6 * 3600, timeout=10, retries=0))
    v = ((j.get("data") or {}).get("summaryData") or {}).get("MarketCap", {}).get("value")
    return float(str(v).replace("$", "").replace(",", "")) / 1e9 if v else None


def _wikidata_by_name(name):
    """Fallback when the ticker is not on Wikidata: exact English label of a company (legal suffixes stripped) -> HQ coordinates."""
    import json as _j
    import re
    from mt.core import get
    base = re.sub(r"(?i)^the\s+|[,.]?\s+(inc|corp|corporation|co|company|holdings?|ltd|limited|plc|incorporated|group|sa|ag|nv|se|oyj|ab|asa|spa)\.?$", "", (name or "").strip()).strip(" ,.")
    base = re.sub(r"(?i)[,.]?\s+(inc|corp|corporation|co|company|holdings?|ltd|limited|plc|incorporated|group|sa|ag|nv|se|oyj|ab|asa|spa)\.?$", "", base).strip(" ,.")
    if len(base) < 3:
        return None
    q = ('SELECT ?hqLabel ?coord WHERE { ?c rdfs:label "%s"@en . ?c wdt:P159 ?hq . ?hq wdt:P625 ?coord . ?c wdt:P31/wdt:P279* wd:Q4830453 . '
         'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } } LIMIT 3' % base.replace('"', ""))
    j = _j.loads(_wd_get("https://query.wikidata.org/sparql", {"query": q, "format": "json"}))
    for b in j["results"]["bindings"]:
        c = b.get("coord", {}).get("value", "")
        if c.startswith("Point(") and (b.get("hqLabel", {}).get("value") or "").lower() not in COARSE_NAMES:
            lon, lat = c[6:-1].split()
            return b.get("hqLabel", {}).get("value"), float(lat), float(lon)
    return None


COARSE_NAMES = {"united states", "united states of america", "united kingdom", "australia", "canada", "china", "japan", "germany", "france", "india", "switzerland", "netherlands",
                "ireland", "israel", "brazil", "south korea", "taiwan", "mexico", "spain", "italy", "sweden", "norway", "denmark", "singapore", "south africa", "new zealand",
                "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho", "illinois", "indiana",
                "iowa", "kansas", "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada",
                "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
                "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington", "west virginia", "wisconsin", "wyoming"}


def _wikidata_search(name):
    """Fuzzy fallback: Wikidata entity search by company name (run inside the query service), first business-type hit with HQ coordinates -> (city, lat, lon)."""
    import json as _j
    nm = (name or "").replace('"', "").strip()
    if len(nm) < 3:
        return None
    q = ('SELECT ?c ?hqLabel ?admLabel ?isCity ?coord WHERE { SERVICE wikibase:mwapi { bd:serviceParam wikibase:api "EntitySearch" ; wikibase:endpoint "www.wikidata.org" ; '
         'mwapi:search "%s" ; mwapi:language "en" ; mwapi:limit "8" . ?c wikibase:apiOutputItem mwapi:item . ?num wikibase:apiOrdinal true . } '
         '?c wdt:P31/wdt:P279* wd:Q4830453 . ?c wdt:P159 ?hq . ?hq wdt:P625 ?coord . OPTIONAL { ?hq wdt:P131 ?adm . } '
         'BIND(EXISTS { ?hq wdt:P31/wdt:P279* wd:Q515 } AS ?isCity) SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } } ORDER BY ?num LIMIT 5' % nm)
    r = _j.loads(_wd_get("https://query.wikidata.org/sparql", {"query": q, "format": "json"}))
    for b in r["results"]["bindings"]:
        if b.get("coord", {}).get("value", "").startswith("Point("):
            hq = b.get("hqLabel", {}).get("value")
            if b.get("isCity", {}).get("value") in ("false", "0") and b.get("admLabel", {}).get("value"):
                hq = b["admLabel"]["value"]
            if (hq or "").lower() in COARSE_NAMES:
                continue
            lon, lat = b["coord"]["value"][6:-1].split()
            return hq, float(lat), float(lon)
    return None


def _km(a, b):
    import math
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    d = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(d))


def profile(sym):
    import datetime as dt
    sym = sym.upper().strip()
    name = sector = industry = where = None
    lat = lon = prec = None
    why = []
    try:
        hit = next((r for r in search(sym, 6) if r["sym"] == sym), None)
        if hit:
            name, sector, industry = hit["name"], hit.get("sector"), hit.get("industry")
    except Exception as e:  # noqa: BLE001
        why.append(f"Yahoo search: {type(e).__name__}")
    wd = None
    cik = None
    hq_src = None
    try:
        cik = sec.cik_for(sym)
        subs = sec._subs(cik)
        a = (subs.get("addresses") or {}).get("business") or {}
        st, desc = a.get("stateOrCountry"), a.get("stateOrCountryDescription")
        city = (a.get("city") or "").title()
        la, lo, pr = _geo(city, st, None if st in STATES else (desc or "").title())
        if la is not None:
            where = ", ".join(x for x in (city, st if st in STATES else (desc or "").title()) if x)
            lat, lon, prec, hq_src = la, lo, pr, "SEC filing address"
        name = name or subs.get("name")
        sector = sector or subs.get("sicDescription")
    except Exception as e:  # noqa: BLE001
        why.append(f"SEC: {str(e)[:60]}")
    try:
        wd = _wikidata(sym)
        if wd:
            name = name or wd["name"]
            if lat is not None and hq_src == "SEC filing address" and wd["lat"] is not None and _km((lat, lon), (wd["lat"], wd["lon"])) > 400:
                why.append(f"HQ sources disagree: SEC {where} vs Wikidata {wd['hq']}; using SEC")
            if lat is None and wd["lat"] is not None:
                where, lat, lon, prec, hq_src = wd["hq"], wd["lat"], wd["lon"], "city", "Wikidata (check: can be wrong)"
    except Exception as e:  # noqa: BLE001
        why.append(f"Wikidata: {type(e).__name__}")
    if lat is None and name:
        try:
            w = _wikidata_by_name(name) or _wikidata_search(name)
            if w:
                where, lat, lon, prec, hq_src = w[0], w[1], w[2], "city", "Wikidata by name (check: can be wrong)"
        except Exception as e:  # noqa: BLE001
            why.append(f"Wikidata name: {type(e).__name__}")
    if lat is None and "." in sym and sym.rsplit(".", 1)[1].upper() in EXCH_CITY:   # last resort: the listing's exchange city, labelled approx.
        c, lat, lon = EXCH_CITY[sym.rsplit(".", 1)[1].upper()]
        where, prec, hq_src = c + " (approx.)", "approx", "approx.: exchange city, HQ not found"
    price = shares = cap = None
    cap_src = None
    try:
        price = market.quote_one(sym).get("price")
    except Exception as e:  # noqa: BLE001
        why.append(f"price: {type(e).__name__}")
    try:
        if cik and price:
            shares = ((sec._fund_data(sym) or {}).get("shares_outstanding") or {}).get("value")
    except Exception as e:  # noqa: BLE001
        why.append(f"SEC shares: {str(e)[:60]}")
    if price and shares:
        cap, cap_src = round(price * shares / 1e9, 1), "SEC shares x last price"
    if cap is None:
        try:
            v = _nasdaq_cap(sym)
            if v and v > 0:
                cap, cap_src = round(v, 3), "Nasdaq.com"
        except Exception as e:  # noqa: BLE001
            why.append(f"Nasdaq: {str(e)[:50]}")
    if cap is None and wd and wd["cap_b"]:
        try:
            age = (dt.date.today() - dt.date.fromisoformat(wd["cap_date"])).days
        except ValueError:
            age = 9999
        if age <= 800:
            cap, cap_src = round(wd["cap_b"], 1), "Wikidata, " + wd["cap_date"]
    if not name:
        raise MTError(f"unknown symbol {sym}")
    note = None if cap else "market cap unavailable (" + ("; ".join(why) or "no source had it") + "): drawn at a default size"
    return {"sym": sym, "name": name, "sector": sector or "", "industry": industry or "", "city": where or "", "lat": lat, "lon": lon, "geo": prec, "hq_src": hq_src, "cap": cap,
            "cap_src": cap_src, "price": price, "us": True, "note": note, "diag": why}


def peers(sym, industry=None, n=5):
    """Real industry peers from the curated group table (see peers_table.py). No generic 'similar stocks' fallback: none is better than wrong."""
    from .peers_table import peers_for
    return peers_for(industry, sym, n)


def company(sym, with_peers=True):
    sym = sym.upper().strip()
    if not sym or len(sym) > 12:
        raise MTError("bad symbol")
    main = profile(sym)
    out = {"company": main, "peers": [], "warnings": [], "source": "SEC EDGAR (shares), Yahoo Finance (price, similar stocks), Wikidata (HQ, cap fallback), OpenStreetMap (HQ coordinates)", "as_of": None}
    if main["lat"] is None:
        out["warnings"].append("HQ location not found: shown in the list but not on the globe")
    if with_peers:
        ps = peers(sym, main.get("industry"))

        def one(p):
            try:
                return profile(p)
            except Exception:  # noqa: BLE001
                return None
        with ThreadPoolExecutor(4) as ex:
            got = [r for r in ex.map(one, ps) if r]
        # drop a peer whose own sector is known and differs from this company's (an airline's peer list must not contain a cruise line)
        keep = [r for r in got if not (r.get("sector") and main.get("sector") and r["sector"] != main["sector"])]
        if len(keep) < len(got):
            out["warnings"].append("dropped peers from a different sector: " + ", ".join(r["sym"] for r in got if r not in keep))
        # every link is flagged: a peer is an industry-group neighbour (verified=False, basis 'industry-group'), never a confirmed rival,
        # and no supplier/customer link is ever produced here (Equibles GetSupplyChain hides names on the paid tier; nothing is guessed)
        out["peers"] = [{**r, "verified": False, "basis": "industry-group"} for r in keep]
        out["supply"] = []
        out["supply_note"] = "No supplier or customer links are known for %s outside the hand-curated seed set; none are guessed." % sym
        if not out["peers"]:
            out["warnings"].append("no industry peer group on file for this company, so no competitors are drawn")
        else:
            out["warnings"].append("peers are companies in the same industry (curated groups), not verified rivals; suppliers and customers are only known for the seed set")
    return out


def batch(kind, key, limit=10):
    """Profiles for an industry group or a hub, looked up in parallel. -> {companies:[profile], skipped:[sym], hub:{lat,lon}|None}."""
    from .peers_table import HUBS, members
    syms = members(kind, key, limit)
    if not syms:
        raise MTError("unknown " + str(kind))

    def one(sym):
        try:
            return profile(sym)
        except Exception:  # noqa: BLE001
            return None
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(one, syms))
    out = {"companies": [g for g in got if g], "skipped": [s for s, g in zip(syms, got) if not g], "hub": None, "warnings": [],
           "source": "curated " + ("hub" if kind == "hub" else "industry") + " list; each company's HQ and market cap from its own lookup", "as_of": None}
    if kind == "hub" and key in HUBS:
        out["hub"] = {"name": HUBS[key][0], "lat": HUBS[key][1], "lon": HUBS[key][2]}
    if out["skipped"]:
        out["warnings"].append("could not look up: " + ", ".join(out["skipped"]))
    return out


# ---- worldwide seed (tools/globe/build_globe.py -> data/globe_companies.csv): approximate caps, city-level HQ, NOT live ----
WORLD_CSV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "globe_companies.csv")


def world_seed():
    """Rows of the worldwide seed: sym, name, sector, city, lat, lon, cap_b ($B, approximate), region, us. as_of is always 'seed'."""
    import csv
    with open(WORLD_CSV, encoding="utf-8", newline="") as f:
        return [{**r, "lat": float(r["lat"]), "lon": float(r["lon"]), "cap_b": float(r["cap_b"]), "us": r["us"] == "1"} for r in csv.DictReader(f)]


def world_summary():
    rows, by = world_seed(), {}
    for r in rows:
        by[r["region"]] = by.get(r["region"], 0) + 1
    return {"n": len(rows), "regions": by}
