"""Settled daily prices. Every view reads the same series, so no two screens can disagree."""
import threading
import time

import numpy as np

from mt.errors import MTError

TTL = 1200
SOURCE = "Yahoo Finance daily closes"
_held, _lock = {}, threading.Lock()


def load(sym):
    """-> dict with numpy `dates`, `close` (split adjusted) and `adj` (splits and dividends)."""
    from mt import core, predict
    sym = sym.upper()
    with _lock:
        hit = _held.get(sym)
    if hit and time.time() - hit[0] < TTL:
        return hit[1]
    try:
        d = predict.load_series(sym, ttl=TTL)
    except MTError as e:
        if "404" in str(e) or "too little history" in str(e) or "no settled bars" in str(e):
            raise MTError(f"No usable price history for {sym}. Check the ticker.") from e
        raise
    held = core.served_stale(predict.YF.format(predict._norm(sym)), {"period1": predict.HIST_START, "period2": 2000000000, "interval": "1d"})
    d["saved"] = time.strftime("%Y-%m-%d", time.gmtime(held)) if held else None
    with _lock:
        _held[sym] = (time.time(), d)
        if len(_held) > 80:
            _held.pop(min(_held, key=lambda k: _held[k][0]))
    return d


def aligned(a, b):
    """Closes of two series on the dates they share -> (dates, a.adj, b.adj)."""
    days, i, j = np.intersect1d(a["dates"], b["dates"], assume_unique=True, return_indices=True)
    return days, a["adj"][i], b["adj"][j]


def beta(asset, market, sessions=504):
    """Slope of daily returns on the market over the last `sessions` shared days. None when there is too little to measure."""
    _, x, y = aligned(asset, market)
    if len(x) < 61:
        return None
    ra = np.diff(np.log(x[-sessions - 1:]))
    rm = np.diff(np.log(y[-sessions - 1:]))
    v = float(np.var(rm))
    return None if v <= 0 else float(np.mean((ra - ra.mean()) * (rm - rm.mean())) / v)


def recent(sym, sessions=260):
    """The last year of closes in the plain shape the charts use."""
    d = load(sym)
    dates = [str(x) for x in d["dates"][-sessions:]]
    if not dates:
        raise MTError(f"{sym}: no settled closes")
    return {"sym": sym.upper(), "dates": dates,
            "close": [round(float(x), 4) for x in d["close"][-sessions:]],
            "adj": [round(float(x), 4) for x in d["adj"][-sessions:]],
            "currency": d["meta"].get("currency"), "type": d["meta"].get("instrumentType"),
            "source": SOURCE, "as_of": dates[-1], "saved": d.get("saved"), "warnings": list(d["warnings"])}
