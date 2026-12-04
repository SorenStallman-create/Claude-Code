"""market.py tests: offline math/logic on a synthetic Yahoo payload, live checks against immutable history."""
import datetime as dt
import math

import pytest

from mt import market


def _payload(closes, last_none=True, sess_date=dt.date(2026, 12, 3), px=739.18):
    """Daily Yahoo-style payload; the final bar (current session) has close=None like Yahoo right after the close."""
    off = -18000
    ts = []
    d = sess_date - dt.timedelta(days=len(closes) - (0 if last_none else 1))
    n = len(closes) + (1 if last_none else 0)
    days = [sess_date - dt.timedelta(days=n - 1 - i) for i in range(n)]
    ts = [int(dt.datetime(x.year, x.month, x.day, 14, 30, tzinfo=dt.timezone.utc).timestamp()) for x in days]
    c = list(closes) + ([None] if last_none else [])
    t_close = int(dt.datetime(sess_date.year, sess_date.month, sess_date.day, 21, 0, tzinfo=dt.timezone.utc).timestamp())
    return {"chart": {"result": [{
        "meta": {"symbol": "TST", "gmtoffset": off, "regularMarketPrice": px, "regularMarketTime": t_close,
                 "regularMarketDayHigh": px + 1, "regularMarketDayLow": px - 1, "regularMarketVolume": 123,
                 "fiftyTwoWeekHigh": 800.0, "fiftyTwoWeekLow": 500.0, "instrumentType": "ETF",
                 "currentTradingPeriod": {"regular": {"start": t_close - 23400, "end": t_close}}},
        "timestamp": ts,
        "indicators": {"quote": [{"open": [1.0] * len(c), "high": [1.0] * len(c), "low": [1.0] * len(c),
                                  "close": c, "volume": [1] * len(c)}]}}]}}


@pytest.fixture
def patch_yahoo(monkeypatch):
    def _set(payload):
        monkeypatch.setattr(market, "get_json", lambda *a, **k: payload)
    return _set


def test_unsettled_current_bar_is_filled_and_prev_close_is_previous_session(patch_yahoo):
    closes = [100.0 + i for i in range(40)]  # last settled close 139.0
    patch_yahoo(_payload(closes, last_none=True, px=150.0))
    q = market.quote_one("TST")
    assert q["price"] == 150.0
    assert q["prev_close"] == 139.0           # NOT the close before that (the bug this guards)
    assert q["change"] == pytest.approx(11.0)
    assert q["change_pct"] == pytest.approx(11 / 139 * 100)


def test_settled_current_bar_uses_prior_bar_as_prev(patch_yahoo):
    closes = [100.0 + i for i in range(40)]
    closes[-1] = 150.0
    patch_yahoo(_payload(closes, last_none=False, px=150.0))
    q = market.quote_one("TST")
    assert q["prev_close"] == 138.0 and q["change"] == pytest.approx(12.0)


def test_bars_never_include_none_closes(patch_yahoo):
    patch_yahoo(_payload([1.0, 2.0, None, 4.0], last_none=False))
    _, b = market.bars("TST", "1mo", "1d")
    assert all(x["c"] is not None for x in b) and len(b) == 3


def test_sma_rsi_known_values():
    assert market._sma([1, 2, 3, 4, 5], 5) == 3
    assert market._sma([1, 2], 5) is None
    assert market._rsi([float(i) for i in range(1, 40)]) == 100.0       # only gains
    flat_then = [10.0] * 20
    assert market._rsi(flat_then + [9.0] * 20) < 1.0                     # only losses after flat
    # Wilder reference computed independently with pandas ewm(alpha=1/14, adjust=False)
    px = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03, 45.61, 46.28, 46.28,
          46.00, 46.03, 46.41, 46.22, 45.64]
    assert market._rsi(px, 14) == pytest.approx(57.9, abs=0.2)           # classic Wilder worked example region


def test_ema_converges_to_constant():
    assert market._ema([5.0] * 50, 12) == pytest.approx(5.0)


def test_sparkline_extremes():
    s = market.sparkline([1, 2, 3, 4, 5, 6, 7, 8])
    assert s[0] == "▁" and s[-1] == "█" and len(s) == 8
    assert market.sparkline([3, 3, 3]) == "▄▄▄"


def test_chart_dimensions_and_labels():
    out = market.ascii_chart([float(i) for i in range(100)], width=40, height=8, labels=("a", "b")).splitlines()
    assert len(out) == 8 + 2                     # rows + axis + label line
    assert out[0].strip().startswith("99.00") and out[7].strip().startswith("0.00")


def test_market_state_flags_stale_quote_during_session():
    now = 1_800_000_000
    meta = {"regularMarketTime": now - 3600, "instrumentType": "EQUITY",
            "currentTradingPeriod": {"regular": {"start": now - 7200, "end": now + 7200}}}
    import time as _t
    orig = _t.time
    _t.time = lambda: now
    try:
        state, age, w = market.market_state(meta, [{"c": 10.0}], 10.0)
    finally:
        _t.time = orig
    assert state == "open" and age == 60.0 and any("STALE" in x for x in w)


def test_normalize_aliases():
    assert market._norm("spx") == "^GSPC" and market._norm("btc") == "BTC-USD" and market._norm("nvda") == "NVDA"


@pytest.mark.live
def test_yahoo_matches_fred_on_immutable_history():
    # S&P 500 close 2024-12-31 = 5881.63 (published index value), Nasdaq-100 = 21012.16 is not asserted (FRED rounds)
    meta, b = market.bars("^GSPC", "2y", "1d", ttl=0)
    got = {x["t"].strftime("%Y-%m-%d"): x["c"] for x in b}
    assert got["2024-12-31"] == pytest.approx(5881.63, abs=0.01)


@pytest.mark.live
def test_spy_split_adjusted_close_2024_12_31():
    meta, b = market.bars("SPY", "2y", "1d", ttl=0)
    got = {x["t"].strftime("%Y-%m-%d"): x["c"] for x in b}
    assert got["2024-12-31"] == pytest.approx(586.08, abs=0.01)         # plain price close, not dividend-adjusted
