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
