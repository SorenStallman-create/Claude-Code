"""Integration replays at a real session boundary. No market or broker account required."""
import datetime as dt
import json
import math
import os
from types import SimpleNamespace

import pytest

from mt import core, forecast_history as hist, mosaic, predict
from mt.tz import eastern


def epoch(day, hour, minute=0, second=0):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(hour, minute, second), eastern()).timestamp()


MON = "2024-09-30"
FRI = "2024-09-27"


def days(stop=MON, count=1050):
    out = []
    d = dt.date.fromisoformat(stop)
    while len(out) < count:
        if mosaic.is_session(d):
            out.append(str(d))
        d -= dt.timedelta(days=1)
    return out[::-1]


def chart(ds, sym="QQQ"):
    close = [100 + i * .032 + 3.2 * math.sin(i * .311) for i in range(len(ds))]
    return {"chart": {"result": [{"meta": {"symbol": sym, "instrumentType": "ETF", "dataGranularity": "1d",
                    "exchangeTimezoneName": "America/New_York", "currency": "USD", "exchangeName": "NGM", "regularMarketTime": epoch(ds[-1], 16),
                    "currentTradingPeriod": {"regular": {"end": epoch(ds[-1], 16)}}},
        "timestamp": [epoch(s, 9, 30) for s in ds], "indicators": {
            "quote": [{"close": close}], "adjclose": [{"adjclose": [p * .925 for p in close]}]}}]}}


@pytest.fixture
def setup(tmp_path, monkeypatch):
    now = [epoch(MON, 17)]
    replies, calls = {}, []
    monkeypatch.setattr(predict, "CACHE_DIR", tmp_path / "snapshot")
    monkeypatch.setattr(predict, "time_now", lambda: now[0])
    monkeypatch.setenv("MT_CONFIG", str(tmp_path / "config"))
    monkeypatch.delenv("EQUIBLES_API_KEY", raising=False)
    monkeypatch.delenv("MT_PRICE_SOURCE", raising=False)

    def get(url, params, headers, timeout):
        name = ("Yahoo1" if "query1" in url else "Yahoo2" if "query2" in url else
                "Stooq" if "stooq" in url else "Splits" if url.endswith("/splits") else "Equibles")
        calls.append(name)
        reply = replies.get(name)
        if callable(reply):
            reply = reply()
        code = 503 if reply is None else 200
        return SimpleNamespace(status_code=code, headers={},
                               content=(reply if isinstance(reply, str) else json.dumps(reply)).encode())
    monkeypatch.setattr(core.requests, "get", get)
    return now, replies, calls


def test_yahoo_host_and_original_clock_after_restart(setup):
    now, replies, calls = setup
    ds = days()
    now[0] = epoch(MON, 16, 9, 59)
    def late_response():
        now[0] = epoch(MON, 16, 10, 1)
        return chart(ds)
    replies["Yahoo2"] = late_response
    d = predict.load_series("QQQ")
    assert calls == ["Yahoo1", "Yahoo2"]
    assert str(d["dates"][-1]) == FRI and d["stale"] and not d["log_eligible"]
    stamp = d["retrieved_utc"]
    assert stamp == "2024-09-30T20:09:59Z"
    files = list(predict.CACHE_DIR.rglob("*.json"))
    assert len(files) == 1
    os.utime(files[0], (epoch(MON, 21),) * 2)  # late file copy is not an acquisition
    replies.clear()
    now[0] = epoch(MON, 16, 11)
    d = predict.load_series("QQQ")
    assert d["retrieved_utc"] == stamp and str(d["dates"][-1]) == FRI and d["stale"]
    with pytest.raises(core.MTError):
        predict.log_forecast(d, 1)


def test_freshly_downloaded_old_bar_and_intraday_prior_close_cannot_be_logged(setup):
    now, replies, _ = setup
    replies["Yahoo1"] = chart(days(FRI))
    d = predict.load_series("QQQ")
    assert d["stale"] and not d["log_eligible"]
    with pytest.raises(core.MTError):
        predict.log_forecast(d, 1)
    now[0] = epoch(MON, 12)
    d = predict.load_series("QQQ")
    assert not d["stale"] and not d["log_eligible"]  # Monday is underway
    with pytest.raises(core.MTError):
        predict.log_forecast(d, 1)


def test_outage_chooses_current_equibles_not_older_yahoo(setup, monkeypatch):
    now, replies, calls = setup
    ds = days(count=700)
    replies["Yahoo1"] = chart(ds[:-1])
    monkeypatch.setenv("EQUIBLES_API_KEY", "fixture-not-a-key")
    monkeypatch.setattr(hist.forecast_feeds, "_EQ_PAGE", 1000)
    meta = {"hasMore": False, "count": 0, "offset": 0, "limit": 1000}
    replies["Splits"] = {"data": [], "meta": {**meta, "total": 0}}
    rows = [{"date": s, "close": 50+i*.2+math.sin(i), "adjustedClose": 40+i*.2+math.sin(i)} for i,s in enumerate(ds)]
    replies["Equibles"] = {"data": rows[::-1], "ticker":"QQQ", "currency":"USD", "meta":{**meta,"count":len(ds)}}
    now[0] = epoch(MON, 20)
    d = predict.load_series("QQQ")
    assert d["provider"] == "Equibles" and d["log_eligible"] and not d["stale"]
    assert d["close"][0] == 50 and d["adj"][0] == 40
    assert calls == ["Yahoo1", "Splits", "Equibles"]
    o = predict.forecast(d, 1, method={**predict.METHOD, "vol":"blend"})
    assert o["as_of"] == MON and "Equibles" in o["source"]
    # Cached pages are never replayed at a new capture time.
    now[0] = epoch("2024-10-01", 17)
    replies.clear()
    d = predict.load_series("QQQ")
    assert d["provider"] == "Equibles" and d["stale"] and str(d["dates"][-1]) == MON


def test_stooq_exact_index_and_never_stock_adj(setup):
    now, replies, _ = setup
    now[0] = epoch("2024-10-01", 7)
    ds = days(count=750)
    replies["Stooq"] = "Date,Open,High,Low,Close,Volume\n" + "\n".join(
        f"{s},100,101,99,100,10" for s in ds)
    d = predict.load_series("^GSPC")
    assert d["provider"] == "Stooq" and d["basis"] == "index-price"
    assert d["log_eligible"] and (d["adj"] == d["close"]).all()
    with pytest.raises(core.MTError, match="single Close"):
        predict.load_series("QQQ")


def test_corrupt_cache_and_bad_yahoo_are_not_new_history(setup):
    _, replies, _ = setup
    ds = days(count=40)
    j = chart(ds)
    r = j["chart"]["result"][0]
    r["indicators"]["adjclose"][0]["adjclose"][0] = None
    replies["Yahoo1"] = j
    replies["Yahoo2"] = chart(ds, "SPY")
    path = hist._snapshot_path(predict.CACHE_DIR, "QQQ", "Yahoo")
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": 1, "data": {}, "at": 1}))
    with pytest.raises(core.MTError):
        predict.load_series("QQQ")
    assert json.loads(path.read_text())["data"] == {}


def test_expected_sessions_early_close_holiday_and_weekend():
    assert str(hist._window(epoch("2024-11-29", 13, 9))[0]) == "2024-11-27"
    assert str(hist._window(epoch("2024-11-29", 13, 10))[0]) == "2024-11-29"
    assert str(hist._window(epoch("2024-12-01", 17))[0]) == "2024-11-29"


def test_delayed_same_day_yahoo_quote_is_not_a_settled_close(setup):
    _, replies, _ = setup
    j = chart(days())
    j["chart"]["result"][0]["meta"]["regularMarketTime"] = epoch(MON, 15, 59)
    replies["Yahoo1"] = j
    d = predict.load_series("QQQ")
    assert str(d["dates"][-1]) == FRI and d["stale"] and not d["log_eligible"]


def test_undefined_volatility_skill_never_looks_verified():
    tr = {"vol": {"skill_ci_pct": [None, None], "skill_pct": None}, "direction": {"edge": False},
          "quantiles": {"coverage_90": {"actual_pct": 90}, "coverage_50": {"actual_pct": 50}}}
    result = predict.shown_policy(tr)
    assert result["vol"] == "dim" and "unavailable" in result["reasons"]["vol"]
