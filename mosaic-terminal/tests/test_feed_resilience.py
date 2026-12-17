"""Offline tests for the resilient HTTP layer: backoff, host fallback, stale-if-error, Stooq fallback, aliases."""
import pytest
import requests

from mt import core, market


class _R:
    def __init__(self, status, body="", headers=None):
        self.status_code, self.content, self.headers = status, body.encode(), headers or {}


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(core.time, "sleep", lambda s: None)
    core.STALE.clear()


def _script(monkeypatch, fn):
    calls = []

    def fake(url, params=None, headers=None, timeout=None):
        calls.append(url)
        return fn(url, len(calls))
    monkeypatch.setattr(core.requests, "get", fake)
    return calls


def test_429_retried_then_succeeds(monkeypatch):
    calls = _script(monkeypatch, lambda u, n: _R(429, headers={"Retry-After": "1"}) if n < 3 else _R(200, "ok"))
    assert core.get("https://a.example/x") == "ok" and len(calls) == 3


def test_403_not_retried(monkeypatch):
    calls = _script(monkeypatch, lambda u, n: _R(403))
    with pytest.raises(core.MTError):
        core.get("https://a.example/x")
    assert len(calls) == 1


def test_timeout_is_one_line_error(monkeypatch):
    def boom(u, n):
        raise requests.Timeout("timed out")
    _script(monkeypatch, boom)
    with pytest.raises(core.MTError) as ei:
        core.get("https://query1.finance.yahoo.com/x", retries=1)
    assert ei.value.reason == "timeout" and "\n" not in str(ei.value) and ei.value.hint


def test_host_fallback(monkeypatch):
    calls = _script(monkeypatch, lambda u, n: _R(200, "two") if "b.example" in u else _R(503))
    assert core.get("https://a.example/x", retries=0, fallbacks=("https://b.example/x",)) == "two"
    assert calls[-1].startswith("https://b.example")


def test_stale_if_error_serves_cache_and_marks(monkeypatch):
    _script(monkeypatch, lambda u, n: _R(200, "fresh"))
    assert core.get("https://a.example/x", ttl=1) == "fresh"
    p = core._cache_path("https://a.example/x", None)
    import os
    os.utime(p, (1, 1))
    _script(monkeypatch, lambda u, n: _R(503))
    assert core.get("https://a.example/x", ttl=1, retries=0) == "fresh"
    assert core.served_stale("https://a.example/x") == 1
    with pytest.raises(core.MTError):
        core.get("https://a.example/never-cached", ttl=1, retries=0)


YCHART = '{"chart":{"result":[{"meta":{"symbol":"V","regularMarketPrice":2.0,"gmtoffset":0},"timestamp":[86400,172800],' \
         '"indicators":{"quote":[{"open":[1,2],"high":[1,2],"low":[1,2],"close":[1,2],"volume":[1,1]}]}}]}}'


def test_yahoo_falls_to_query2(monkeypatch):
    calls = _script(monkeypatch, lambda u, n: _R(200, YCHART) if "query2" in u else _R(503))
    r = market.chart_raw("VISA", ttl=0)
    assert r["meta"]["symbol"] == "V" and "/V" in calls[0] and "query2" in calls[-1]


def test_all_yahoo_down_uses_stooq(monkeypatch):
    csv = "Date,Open,High,Low,Close,Volume\n2099-01-01,1,2,0.5,1.5,100\n"
    csv = csv.replace("2099", str(__import__("datetime").date.today().year))
    _script(monkeypatch, lambda u, n: _R(200, csv) if "stooq" in u else _R(503))
    r = market.chart_raw("AAPL", ttl=0)
    assert "Stooq" in r["meta"]["mt_source"] and r["indicators"]["quote"][0]["close"] == [1.5]


def test_all_down_clear_error(monkeypatch):
    _script(monkeypatch, lambda u, n: _R(503))
    with pytest.raises(core.MTError) as ei:
        market.chart_raw("EURUSD=X", ttl=0)
    assert str(ei.value).startswith("EURUSD=X: no data (Yahoo Finance:") and "\n" not in str(ei.value)


def test_normalization_and_local_did_you_mean():
    n = market._norm
    assert n(" brk . b ") == "BRK-B" and n("Coca-Cola") == "KO" and n("Apple Inc") == "AAPL" and n("goldman sachs") == "GS"


def test_equibles_fallback_before_stooq(monkeypatch):
    monkeypatch.setenv("EQUIBLES_API_KEY", "eq_test")
    body = '{"data":[{"date":"2026-12-16","open":1,"high":2,"low":1,"close":1.8,"adjustedClose":1.8,"volume":5},{"date":"2026-12-15","open":1,"high":2,"low":1,"close":1.7,"adjustedClose":1.7,"volume":5}],"meta":{"hasMore":false}}'
    _script(monkeypatch, lambda u, n: _R(200, body) if "equibles" in u else _R(503))
    r = market.chart_raw("QQQ", "1mo", ttl=0)
    assert "Equibles" in r["meta"]["mt_source"] and r["indicators"]["quote"][0]["close"] == [1.7, 1.8]
