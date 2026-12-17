import datetime as dt
import json
from types import SimpleNamespace

import pytest

from mt import forecast_feeds as feeds
from mt.core import MTError


AT = dt.datetime(2026, 12, 17, 22, tzinfo=dt.timezone.utc).timestamp()
KEY = "test-only-equibles-token"


def payload(rows, *, is_prices=True, limit=None, offset=0, more=False, **meta):
    out = {"data": rows, "meta": {"count": len(rows), "offset": offset,
                                  "limit": limit or feeds._EQ_PAGE, "hasMore": more, **meta}}
    if is_prices:
        out.update(ticker="QQQ", currency="USD")
    return out


def price(day, close=50, adjusted=45, raw=100):
    return {"date": day, "close": close, "adjustedClose": adjusted, "rawClose": raw}


@pytest.fixture
def http(monkeypatch, tmp_path):
    """Drive actual provider parser and shared core.get through mocked HTTPS."""
    calls, replies = [], {}
    monkeypatch.setattr(feeds.core, "CACHE_DIR", tmp_path / "provider-cache")
    monkeypatch.setenv("EQUIBLES_API_KEY", KEY)

    def get(url, params, headers, timeout):
        calls.append((url, params, headers))
        assert timeout == 10
        if url == feeds.market.STOOQ:
            assert "Authorization" not in headers
            endpoint = "csv"
        else:
            assert url.startswith("https://api.equibles.com/v1/stocks/QQQ/")
            assert headers["Authorization"] == f"Bearer {KEY}"
            assert params["endDate"] == "2026-12-17"
            assert params["startDate"] == "1980-01-01"
            endpoint = url.rsplit("/", 1)[-1]
        r = replies[(endpoint, params.get("offset", 0))]
        rc, body = r if isinstance(r, tuple) else (200, r)
        if isinstance(body, dict):
            body = json.dumps(body, allow_nan=True)
        return SimpleNamespace(status_code=rc, content=body.encode(), headers={})

    monkeypatch.setattr(feeds.core.requests, "get", get)
    yield calls, replies
    # No shared cache writes from either provider, particularly no keyed pages.
    assert not (tmp_path / "provider-cache").exists()


def test_equibles_follows_pages_and_keeps_actual_adjustment_semantics(http, monkeypatch):
    monkeypatch.setattr(feeds, "_EQ_PAGE", 2)
    calls, replies = http
    replies["splits", 0] = payload(
        [{"effectiveDate": "2026-12-16", "numerator": 2, "denominator": 1, "priceHistoryAdjusted": True}],
        is_prices=False, total=1,
    )
    replies["prices", 0] = payload([price("2026-12-16"), price("2026-12-15", 48, 40, 96)], more=True)
    replies["prices", 2] = payload([price("2026-12-14", 46, 39, 92)], offset=2)
    received = feeds.equibles_history("QQQ", AT)
    assert received["provider"] == "Equibles"
    assert received["dates"] == ["2026-12-14", "2026-12-15", "2026-12-16"]
    assert received["close"] == [46.0, 48.0, 50.0]  # neither rawClose nor adjustedClose
    assert received["adj"] == [39.0, 40.0, 45.0]
    assert received["basis"] == "split-dividend-adjusted"
    assert "some fund distributions" in received["warnings"][0]
    assert KEY not in repr(received)
    assert [c[0].rsplit("/", 1)[-1] for c in calls] == ["splits", "prices", "prices"]
    assert calls[1][1]["interval"] == "daily"


@pytest.mark.parametrize("corruption,expected", [
    ("wrong ticker", "requested active US listing"),
    ("wrong currency", "requested active US listing"),
    ("other listing", "requested active US listing"),
    ("null adjustment", "invalid close/adjustedClose"),
    ("infinite close", "invalid close/adjustedClose"),
    ("boolean close", "invalid close/adjustedClose"),
    ("weekly", "expected complete daily"),
    ("duplicate", "descending and unique"),
    ("future", "in range"),
    ("broken JSON", "invalid prices JSON"),
    ("offset disagreement", "incomplete prices pagination"),
    ("truncated page", "incomplete prices pagination"),
    ("short continuation", "incomplete prices pagination"),
    ("inconsistent total", "incomplete splits pagination total"),
    ("unconfirmed split", "split adjustment not confirmed"),
    ("bad split status", "cannot verify split adjustment"),
    ("splits outage", "HTTP 503"),
])
def test_equibles_rejects_unusable_provider_responses(http, monkeypatch, corruption, expected):
    monkeypatch.setattr(feeds, "_EQ_PAGE", 2)
    _, replies = http
    rows = [price("2026-12-16"), price("2026-12-15")]
    prices = payload(rows)
    splits = payload([], is_prices=False, total=0)
    if corruption == "wrong ticker":
        prices["ticker"] = "SPY"
    elif corruption == "wrong currency":
        prices["currency"] = "CAD"
    elif corruption == "other listing":
        prices["exchange"] = "XETR"
    elif corruption == "null adjustment":
        rows[0]["adjustedClose"] = None
    elif corruption == "infinite close":
        rows[0]["close"] = float("inf")
    elif corruption == "boolean close":
        rows[0]["close"] = True
    elif corruption == "weekly":
        rows[0]["periodStart"] = "2026-12-14"
    elif corruption == "duplicate":
        prices = payload(rows, more=True)
        replies["prices", 2] = payload([price("2026-12-15")], offset=2)
    elif corruption == "future":
        rows[0]["date"] = "2026-12-18"
    elif corruption == "broken JSON":
        prices = "{"
    elif corruption == "offset disagreement":
        prices["meta"]["offset"] = 1
    elif corruption == "truncated page":
        prices["data"].pop()
    elif corruption == "short continuation":
        prices = payload(rows[:1], more=True)
    elif corruption == "inconsistent total":
        splits["meta"]["total"] = 1
    elif corruption in ("unconfirmed split", "bad split status"):
        entry = {"effectiveDate": "2026-12-16", "numerator": 2, "denominator": 1,
                 "priceHistoryAdjusted": False if corruption == "unconfirmed split" else "yes"}
        splits = payload([entry], is_prices=False, total=1)
    elif corruption == "splits outage":
        splits = (503, "{}")
    replies["splits", 0], replies["prices", 0] = splits, prices
    with pytest.raises(MTError, match=expected) as exc:
        feeds.equibles_history("QQQ", AT)
    assert KEY not in str(exc.value)


def test_equibles_retains_same_day_null_only_for_callers_settlement_gate(http):
    _, replies = http
    replies["splits", 0] = payload([], is_prices=False, total=0)
    replies["prices", 0] = payload([price("2026-12-17", 51, None), price("2026-12-16")])
    result = feeds.equibles_history("QQQ", AT)
    assert result["dates"][-1] == "2026-12-17"
    assert result["close"][-1] is result["adj"][-1] is None


def test_equibles_missing_key_does_not_contact_provider(http, monkeypatch):
    calls, _ = http
    monkeypatch.delenv("EQUIBLES_API_KEY")
    monkeypatch.setattr(feeds.equibles.paths, "read_config", lambda: {})
    with pytest.raises(MTError, match="no API key"):
        feeds.equibles_history("QQQ", AT)
    assert calls == []


STOOQ_CSV = """Date,Open,High,Low,Close,Volume
2026-12-15,88.25,90.19,86.83,89.13,100000
2026-12-16,89.13,92.50,88.57,91.05,108407
"""


def test_stooq_stock_csv_remains_research_only(http):
    calls, replies = http
    replies["csv", 0] = STOOQ_CSV
    result = feeds.stooq_price_history("QQQ", AT)
    assert result["dates"] == ["2026-12-15", "2026-12-16"]
    assert result["close"] == [89.13, 91.05]
    assert result["basis"] == "unverified-close" and "adj" not in result
    assert calls[0][1] == {"s": "qqq.us", "i": "d"}
    with pytest.raises(MTError, match="does not establish separate nominal and adjusted"):
        feeds.stooq_history("QQQ", AT)
    assert len(calls) == 1


def test_stooq_exact_price_index_does_not_need_dividend_adjustment(http):
    calls, replies = http
    replies["csv", 0] = STOOQ_CSV
    result = feeds.stooq_history("^GSPC", AT)
    assert result["adj"] == result["close"]
    assert result["basis"] == "index-price"
    assert calls[0][1] == {"s": "^spx", "i": "d"}


@pytest.mark.parametrize("csv_data", [
    "No data",
    "<html>Cloud challenge</html>",
    STOOQ_CSV.replace("91.05", "nan"),
    STOOQ_CSV.replace("91.05", "0"),
    STOOQ_CSV.replace("2026-12-16", "2026-12-15"),
    STOOQ_CSV.replace("2026-12-16", "2026-12-20"),
    STOOQ_CSV.replace(",108407", ""),
    STOOQ_CSV.replace("Close", "Unknown"),
])
def test_stooq_malformed_response_does_not_become_forecast(http, csv_data):
    _, replies = http
    replies["csv", 0] = csv_data
    with pytest.raises(MTError):
        feeds.stooq_history("^GSPC", AT)
