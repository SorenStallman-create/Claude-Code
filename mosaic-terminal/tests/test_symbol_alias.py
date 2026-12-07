"""Company names resolve to tickers (VISA -> V); a 404 suggests the ticker; stored watchlists are normalized."""
import json

from mt import core, market


def test_name_aliases_and_class_shares():
    n = market._norm
    assert n("VISA") == "V" and n("visa ") == "V" and n("Google") == "GOOGL" and n("BRK.B") == "BRK-B" and n("SMP") == "SPY"
    assert n("V") == "V" and n("SPY") == "SPY" and n("DX-Y.NYB") == "DX-Y.NYB" and n("GOLD") == "GC=F" and n("^VIX") == "^VIX"


def test_watchlist_normalizes_stored_names_and_dedupes(tmp_path, monkeypatch):
    f = tmp_path / "watch.json"
    f.write_text(json.dumps(["SPY", "VISA", "V", "nvidia"]))
    monkeypatch.setattr(market, "WATCH_FILE", f)
    assert market._load_watch() == ["SPY", "V", "NVDA"]


def test_404_suggests_a_ticker(monkeypatch):
    def fake(url, params=None, **kw):
        if "search" in url:
            return {"quotes": [{"symbol": "VIST", "quoteType": "EQUITY", "shortname": "Vista Corp"}]}
        raise core._net_error(url, status=404)
    monkeypatch.setattr(market, "get_json", fake)
    try:
        market.chart_raw("ZZZZ")
    except core.MTError as e:
        assert "ZZZZ: no data" in str(e) and "did you mean VIST (Vista Corp)?" in str(e)
    else:
        raise AssertionError("expected MTError")


def test_suggestion_failure_never_masks_the_error(monkeypatch):
    def fake(url, params=None, **kw):
        raise core._net_error(url, status=404)
    monkeypatch.setattr(market, "get_json", fake)
    try:
        market.chart_raw("ZZZZ")
    except core.MTError as e:
        assert "ZZZZ: no data" in str(e) and "did you mean" not in str(e)
