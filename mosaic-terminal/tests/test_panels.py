"""Overview panel parsers (mt/app/panels.py): pure functions, no network."""
import pytest

from mt.app import panels
from mt.core import MTError

RSS = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Nvidia (NVDA) slides as chip stocks fall - Reuters</title><link>https://ex.com/a?x=1</link>
<pubDate>Fri, 11 Dec 2026 20:00:00 +0000</pubDate><source url="https://reuters.com">Reuters</source></item>
<item><title>Nvidia (NVDA) slides as chip stocks fall</title><link>https://other.com/b</link><pubDate>Fri, 11 Dec 2026 19:00:00 +0000</pubDate></item>
<item><title>Fed holds, Apple rises</title><link>https://www.mw.com/c</link><pubDate>Fri, 11 Dec 2026 21:00:00 -0500</pubDate></item>
<item><title>No date here</title><link>https://ex.com/d</link></item>
</channel></rss>"""


def test_parse_rss_sorts_strips_and_skips_undated():
    r = panels.parse_rss(RSS, strip_suffix=True)
    assert [x["title"] for x in r] == ["Fed holds, Apple rises", "Nvidia (NVDA) slides as chip stocks fall", "Nvidia (NVDA) slides as chip stocks fall"]
    assert r[0]["t"] == "2026-12-12T02:00:00Z" and r[0]["src"] == "mw.com" and r[0]["syms"] == ["AAPL"]
    assert r[1]["src"] == "Reuters" and r[1]["syms"] == ["NVDA"]


def test_merge_news_dedupes_and_limits():
    r = panels.parse_rss(RSS, strip_suffix=True)
    m = panels.merge_news([r, r], limit=40)
    assert len(m) == 2 and m[0]["t"] > m[1]["t"]
    assert len(panels.merge_news([r], limit=1)) == 1


def test_parse_rss_bad_xml():
    with pytest.raises(MTError):
        panels.parse_rss("<rss><oops")


def test_tag_syms_strict_short_tickers():
    assert panels.tag_syms("T-Mobile and the T line") == []
    assert panels.tag_syms("AT&T ($T) raises dividend") == ["T"]
    assert panels.tag_syms("Why NVDA and Micron rose") == ["NVDA", "MU"]


def test_window_change():
    c = list(range(100, 130))
    assert panels.window_change(c, "1d") == round((129 / 128 - 1) * 100, 2)
    assert panels.window_change(c, "5d") == round((129 / 124 - 1) * 100, 2)
    assert panels.window_change(c, "1m") == round((129 / 108 - 1) * 100, 2)
    assert panels.window_change([1.0], "1d") is None
    with pytest.raises(MTError):
        panels.window_change(c, "1y")


def test_build_sector_rows_groups_and_order():
    rows = panels.build_sector_rows({"XLK": [100, 102], "SPY": [100, 99], "ZZZ": [1, 2]}, "1d")
    assert rows == [{"sym": "XLK", "name": "Technology", "c": 2.0, "grp": "sector"}, {"sym": "SPY", "name": "S&P 500", "c": -1.0, "grp": "idx"}]


def test_build_macro_shape_and_degrade():
    rates = {"as_of": "2026-12-11", "curve": [{"tenor": "3m", "latest": 4.37}, {"tenor": "2y", "latest": 4.74},
                                              {"tenor": "10y", "latest": 4.88}, {"tenor": "30y", "latest": None}]}
    mac = {"spreads": {"2s10s": {"bp": 14.0}, "3m10y": {"bp": None}}, "markets": [{"key": "vix", "value": 23.25, "chg_pct": -11.361}],
           "fear_greed": {"value": 5, "label": "Extreme Fear"}, "rates_other": [{"key": "fed_funds", "value": 4.14}]}
    d = panels.build_macro(rates, mac)
    assert [c["t"] for c in d["curve"]] == ["3M", "2Y", "10Y"]
    assert d["spreads"] == {"2s10s": 14.0, "3m10y": 51.0}   # missing 3m10y is recomputed from the curve
    assert d["vix"] == {"p": 23.25, "c": -11.36} and d["fng"]["v"] == 5
    assert d["rates"] == {"ff": 4.14, "y10": 4.88, "y2": 4.74}
    e = panels.build_macro(None, None)
    assert e["curve"] == [] and e["fng"] is None and e["vix"] == {"p": None, "c": None} and e["spreads"]["2s10s"] is None


def test_cftc_row():
    s = {"label": "Gold", "date": "2026-12-08", "groups": [{"group": "MgdMoney", "net": 155230.0, "chg": 10, "pctile_3y": 68.0, "net_pct_oi": 31.2}]}
    r = panels.cftc_row(s, "MgdMoney")
    assert (r["market"], r["net"], r["net_pct_oi"], r["pctile"]) == ("Gold", 155230, 31.2, 68.0)
    assert panels.cftc_row(s, "LevFunds") is None and panels.cftc_row({"error": "no data"}, "MgdMoney") is None


SCR = {"finance": {"result": [{"quotes": [
    {"symbol": "AAA", "shortName": "Aaa Inc", "regularMarketPrice": 10.5, "regularMarketChangePercent": 12.3456, "regularMarketVolume": 5},
    {"symbol": "BBB", "regularMarketPrice": None, "regularMarketChangePercent": 1},
    {"symbol": "CCC", "longName": "Ccc Corp", "regularMarketPrice": 3, "regularMarketChangePercent": -2.0}]}]}}


def test_parse_screener():
    r = panels.parse_screener(SCR, 5)
    assert [x["sym"] for x in r] == ["AAA", "CCC"] and r[0]["c"] == 12.35 and r[1]["name"] == "Ccc Corp"
    assert panels.parse_screener(SCR, 1)[0]["sym"] == "AAA"
    assert panels.parse_screener({}, 5) == [] and panels.parse_screener({"finance": {"result": None}}, 5) == []


def test_movers_from_quotes():
    rows = [{"symbol": "A", "name": "A", "price": 10, "change_pct": 3.0, "volume": 5}, {"symbol": "B", "price": 5, "change_pct": -4.0, "volume": 50},
            {"symbol": "C", "price": 7, "change_pct": 0.5, "volume": 1}, {"symbol": "D", "error": "x"}]
    m = panels.movers_from_quotes(rows, 2)
    assert [x["sym"] for x in m["gainers"]] == ["A", "C"] and [x["sym"] for x in m["losers"]] == ["B"]
    assert [x["sym"] for x in m["active"]] == ["B", "A"]
