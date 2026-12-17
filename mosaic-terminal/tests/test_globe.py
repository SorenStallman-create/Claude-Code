"""Offline tests for the globe data helpers (no network)."""
from mt.app import company, peers_table as pt


def test_peers_exclude_self_and_follow_industry():
    p = pt.peers_for("Beverages—Non-Alcoholic", "KO")
    assert "KO" not in p and p[:3] == ["PEP", "KDP", "MNST"]
    assert pt.peers_for("Airlines", "LUV") == ["DAL", "UAL", "AAL", "ALK"]


def test_unknown_industry_gives_no_peers():
    assert pt.peers_for("Underwater Basket Weaving", "XYZ") == []
    assert pt.peers_for(None, "XYZ") == []


def test_every_group_and_hub_has_members_and_valid_coords():
    assert all(r["n"] >= 2 for r in pt.industries())
    for h in pt.hubs():
        assert -90 <= h["lat"] <= 90 and -180 <= h["lon"] <= 180 and h["n"] >= 2
    assert pt.members("hub", "london")[0] == "SHEL" and pt.members("hub", "nowhere") == []


def test_haversine_and_coarse_names():
    assert abs(company._km((51.5, -0.12), (48.86, 2.35)) - 343) < 15   # London-Paris
    assert "minnesota" in company.COARSE_NAMES and "atlanta" not in company.COARSE_NAMES


def test_profile_places_foreign_listing_at_exchange_city(monkeypatch):
    monkeypatch.setattr(company, "search", lambda q, n=8: [{"sym": "ZZZ.AX", "name": "Zed Ltd", "sector": "Financials", "industry": "Banks", "exch": "ASX", "type": "EQUITY"}])
    monkeypatch.setattr(company.sec, "cik_for", lambda s: (_ for _ in ()).throw(company.MTError("no sec")))
    monkeypatch.setattr(company, "_wikidata", lambda s: None)
    monkeypatch.setattr(company, "_wikidata_by_name", lambda n: None)
    monkeypatch.setattr(company, "_wikidata_search", lambda n: None)
    monkeypatch.setattr(company.market, "quote_one", lambda s: {"price": 10.0})
    monkeypatch.setattr(company, "_nasdaq_cap", lambda s: (_ for _ in ()).throw(company.MTError("no")))
    r = company.profile("ZZZ.AX")
    assert r["city"].startswith("Sydney") and r["geo"] == "approx" and r["cap"] is None and r["note"]


def test_hub_search_text_has_aliases():
    q = {h["id"]: h["q"] for h in pt.hubs()}
    assert "australia" in q["australia"] and "sydney" in q["australia"] and "united kingdom" in q["london"]


# ---- worldwide seed (tools/globe/build_globe.py -> data/globe_companies.csv) ----
import math, os, re, subprocess, sys

REGIONS = {"US", "CA", "LATAM", "EU", "UK", "ME", "AF", "IN", "CN", "JP", "KR", "TW", "SEA", "AU"}


def _rows():
    return company.world_seed()


def test_world_seed_size_and_regions():
    rows = _rows()
    assert len(rows) >= 600
    by = company.world_summary()["regions"]
    assert set(by) == REGIONS and all(n >= 30 for n in by.values())


def test_world_seed_coordinates_caps_and_dupes():
    rows = _rows()
    syms = [r["sym"] for r in rows]
    assert len(syms) == len(set(syms))
    names = [r["name"].lower() for r in rows]
    assert len(names) == len(set(names))
    for r in rows:
        assert -90 <= r["lat"] <= 90 and -180 <= r["lon"] <= 180 and not (r["lat"] == 0 and r["lon"] == 0), r["sym"]
        assert 0 < r["cap_b"] < 6000 and r["name"] and r["sector"] and r["city"], r["sym"]
        assert r["region"] in REGIONS


def test_world_seed_no_overlap_with_hand_seed():
    js = open(os.path.join(os.path.dirname(company.WORLD_CSV), "..", "static", "globe-data.js"), encoding="utf-8").read()
    seed = set(re.findall(r"^\s*\['([^']+)', '", js, re.M))
    assert len(seed) > 30 and not seed & {r["sym"] for r in _rows()}


def test_world_seed_us_flag_matches_country():
    for r in _rows():
        if r["us"]:   # US-listed shares: no exchange suffix
            assert "." not in r["sym"] or r["sym"] in {"BRK-B"} or r["sym"].count(".") == 0, r["sym"]
        if r["city"].endswith(", US"):
            assert r["region"] == "US"


def test_known_hq_cities_are_where_expected():
    by = {r["sym"]: r for r in _rows()}
    def near(sym, la, lo, km=60):
        assert company._km((by[sym]["lat"], by[sym]["lon"]), (la, lo)) < km, sym
    near("JPM", 40.71, -74.01); near("SAP", 49.3, 8.64); near("7203.T", 35.08, 137.16); near("0700.HK", 22.54, 114.06)
    near("CBA.AX", -33.87, 151.21); near("RELIANCE.NS", 19.08, 72.88); near("2222.SR", 26.29, 50.11)


def test_build_script_is_reproducible(tmp_path):
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    before = open(company.WORLD_CSV, "rb").read()
    r = subprocess.run([sys.executable, os.path.join(root, "tools", "globe", "build_globe.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert open(company.WORLD_CSV, "rb").read() == before


def test_globe_routes_expose_seed_honestly():
    from mt.app import server
    d = server.ep_globe_companies({"region": "jp"})
    assert d["as_of"] == "seed" and d["n"] > 30 and all(c["region"] == "JP" for c in d["companies"]) and d["warnings"]
    assert server.ep_globe_groups({})["world"]["n"] >= 600


def _static(name):
    return open(os.path.join(os.path.dirname(company.__file__), "static", name), encoding="utf-8").read()


def test_seed_links_are_flagged_curated_and_unverified():
    js = _static("globe-data.js")
    assert "export const LINKS" in js and "verified: false, basis: 'curated'" in js
    assert "Equibles GetSupplyChain is not used" in js and "never inferred or guessed" in js   # the rule is written next to the data


def test_peer_links_carry_a_verified_flag_and_no_invented_supply(monkeypatch):
    monkeypatch.setattr(company, "profile", lambda s: {"sym": s, "name": s, "sector": "Tech", "industry": "X", "lat": 1.0, "lon": 1.0})
    monkeypatch.setattr(company, "peers", lambda sym, industry=None, n=5: ["AAA", "BBB"])
    d = company.company("ZZZ")
    assert d["peers"] and all(p["verified"] is False and p["basis"] == "industry-group" for p in d["peers"])
    assert d["supply"] == [] and "none are guessed" in d["supply_note"]


def test_globe_ui_contract_progressive_capped_colourblind_safe():
    js = _static("globe.js")
    assert "CAP_LINKS" in js and "gl-more" in js and "requestIdleCallback" in js and "WAVE_MS" in js
    assert "No supply links on file" in js and "Nothing is guessed" in js and "fetchLinks" in js
    assert "70,140,230" in js and "240,150,40" in js                 # blue supply, orange competitor
    import re
    assert not re.search(r"rgb\((2[0-9]{2}|1[5-9][0-9]),\s*(0|[1-9][0-9]?),\s*[0-9]{1,2}\)|#(f00|ff0000|0f0|00ff00)\b", js.lower())   # no pure red/green literals
    assert "rgba(${col.mrgb}" not in js                              # edges no longer use the purple model colour
    viz, web = _static("viz.js"), _static("web.js")
    assert "NB_CAP" in viz and "netFocus" in viz and "CW_CAP" in web and "wireFocus" in web


def test_globe_links_file_is_sourced_and_honest():
    """Every supply link in the precomputed file carries a filing, a quote and a known company on both ends; peers never claim supply."""
    import csv, json, re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / "mt" / "app"
    f = root / "data" / "globe_links.json"
    if not f.exists():
        return
    d = json.loads(f.read_text(encoding="utf-8"))
    syms = {r["sym"] for r in csv.DictReader(open(root / "data" / "globe_companies.csv", encoding="utf-8"))}
    syms |= set(re.findall(r"^\s*\['([A-Z0-9.\-]+)', '", (root / "static" / "globe-data.js").read_text(encoding="utf-8"), re.M))
    for l in d["supply"]:
        assert l["a"] in syms and l["b"] in syms and l["a"] != l["b"]
        assert l["disclosed_by"] and l["src"] and l["url"].startswith("https://www.sec.gov/Archives/") and len(l["q"]) > 30
    for l in d["peers"]:
        assert l["a"] in syms and l["b"] in syms and l["t"] == "c" and l["tier"] == "peer" and l["src"]
    assert d["stats"]["companies"] == len(syms)
