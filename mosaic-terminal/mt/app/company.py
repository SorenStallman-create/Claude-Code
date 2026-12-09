"""Company lookup for the globe and the global search box (keyless sources only).
search(q): Yahoo Finance search -> equities. profile(sym): SEC EDGAR (name, HQ city, shares) + last price -> market cap,
HQ geocoded with OpenStreetMap Nominatim (city only is sent), US-state centroid as fallback. peers(sym): Yahoo
'similar stocks'. These are NOT verified competitors or suppliers; the UI labels them as similar stocks."""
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


def _wikidata_hq(sym):
    """Ticker -> (name, hq city label, lat, lon) from Wikidata (stock-exchange ticker qualifier P249, headquarters P159, coordinates P625)."""
    import json as _j
    q = ('SELECT ?cLabel ?hqLabel ?coord WHERE { ?c p:P414 ?s . ?s pq:P249 "%s" . OPTIONAL { ?c wdt:P159 ?hq . ?hq wdt:P625 ?coord . } '
         'SERVICE wikibase:label { bd:serviceParam wikibase:language "en". } } LIMIT 3' % sym.replace('"', ""))
    from mt.core import get
    j = _j.loads(get("https://query.wikidata.org/sparql", {"query": q, "format": "json"}, ttl=30 * 86400, timeout=12, retries=0,
                     headers={"User-Agent": "mosaic-terminal/0.1 research-tool", "Accept": "application/sparql-results+json"}))
    for b in j["results"]["bindings"]:
        c = b.get("coord", {}).get("value", "")
        if c.startswith("Point("):
            lon, lat = c[6:-1].split()
            return b.get("cLabel", {}).get("value"), b.get("hqLabel", {}).get("value"), float(lat), float(lon)
    return None


def profile(sym):
    sym = sym.upper().strip()
    name = sector = where = None
    lat = lon = prec = None
    try:
        hit = next((r for r in search(sym, 6) if r["sym"] == sym), None)
        if hit:
            name, sector = hit["name"], hit.get("industry") or hit.get("sector")
    except Exception:  # noqa: BLE001
        pass
    try:
        w = _wikidata_hq(sym)
        if w:
            name = name or w[0]
            where, lat, lon, prec = w[1], w[2], w[3], "city"
    except Exception:  # noqa: BLE001
        pass
    cik = None
    try:
        cik = sec.cik_for(sym)
        if lat is None:
            subs = sec._subs(cik)
            a = (subs.get("addresses") or {}).get("business") or {}
            st, desc = a.get("stateOrCountry"), a.get("stateOrCountryDescription")
            city = (a.get("city") or "").title()
            lat, lon, prec = _geo(city, st, None if st in STATES else (desc or "").title())
            where = ", ".join(x for x in (city, st if st in STATES else (desc or "").title()) if x)
            name = name or subs.get("name")
            sector = sector or subs.get("sicDescription")
    except Exception:  # noqa: BLE001
        pass
    price = shares = cap = None
    try:
        price = market.quote_one(sym).get("price")
        if cik:
            shares = ((sec._fund_data(sym) or {}).get("shares_outstanding") or {}).get("value")
    except Exception:  # noqa: BLE001
        pass
    if price and shares:
        cap = round(price * shares / 1e9, 1)
    if not name:
        raise MTError(f"unknown symbol {sym}")
    return {"sym": sym, "name": name, "sector": sector or "", "city": where or "", "lat": lat, "lon": lon, "geo": prec, "cap": cap, "price": price, "us": True,
            "note": None if cap else "market cap unavailable: drawn at a default size"}


def peers(sym, n=5):
    try:
        j = get_json(f"https://query2.finance.yahoo.com/v6/finance/recommendationsbysymbol/{sym.upper()}", ttl=6 * 3600, timeout=8, retries=0)
        return [r["symbol"] for r in (j["finance"]["result"][0]["recommendedSymbols"])][:n]
    except Exception:  # noqa: BLE001
        return []


def company(sym, with_peers=True):
    sym = sym.upper().strip()
    if not sym or len(sym) > 12:
        raise MTError("bad symbol")
    main = profile(sym)
    out = {"company": main, "peers": [], "warnings": [], "source": "SEC EDGAR (shares), Yahoo Finance (price, similar stocks), Wikidata (HQ), OpenStreetMap (HQ coordinates)", "as_of": None}
    if main["lat"] is None:
        out["warnings"].append("HQ location not found: shown in the list but not on the globe")
    if with_peers:
        ps = peers(sym)

        def one(p):
            try:
                return profile(p)
            except Exception:  # noqa: BLE001
                return None
        with ThreadPoolExecutor(4) as ex:
            out["peers"] = [r for r in ex.map(one, ps) if r]
        if not out["peers"]:
            out["warnings"].append("no similar stocks found for this symbol")
        else:
            out["warnings"].append("peers are Yahoo's 'similar stocks', not verified competitors; suppliers and customers are only known for the seed set")
    return out
