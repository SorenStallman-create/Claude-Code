"""Equibles daily bars (https://api.equibles.com/v1/stocks/{ticker}/prices), shaped like a Yahoo chart result.
The API key is read from env EQUIBLES_API_KEY or `equibles_key` in the user's local config.json. It is never
written to the repo, the cache or any output. Free keys serve daily closes about 4 hours after the close."""
import datetime as dt
import os

from . import core, paths
from .core import MTError

API = "https://api.equibles.com/v1/stocks/{}/prices"
_RANGE_DAYS = {"1d": 5, "5d": 7, "1mo": 31, "3mo": 93, "6mo": 186, "1y": 366, "2y": 731, "5y": 1827, "10y": 3653, "ytd": 366, "max": 40000}
PAGE = 500
MAX_PAGES = 20


def api_key():
    return (os.environ.get("EQUIBLES_API_KEY") or str(paths.read_config().get("equibles_key") or "")).strip() or None


def equibles_chart(sym, rng="1y", interval="1d"):
    """Daily bars for `sym` over `rng`. Raises MTError when no key, wrong interval, or no data."""
    key = api_key()
    if not key:
        raise MTError("Equibles: no API key (set EQUIBLES_API_KEY or equibles_key in config.json)", host="api.equibles.com")
    if interval != "1d" or sym.startswith("^") or "=" in sym:
        raise MTError(f"Equibles: cannot serve {sym} at {interval}", host="api.equibles.com")
    start = (dt.date.today() - dt.timedelta(days=_RANGE_DAYS.get(rng, 366))).isoformat()
    rows, off = [], 0
    for _ in range(MAX_PAGES):
        j = core.get_json(API.format(sym), {"startDate": start, "limit": PAGE, "offset": off}, ttl=600, timeout=20, retries=1,
                          headers={"Authorization": f"Bearer {key}"})
        rows += j.get("data") or []
        if not (j.get("meta") or {}).get("hasMore"):
            break
        off += PAGE
    rows = sorted((r for r in rows if r.get("close") is not None and r.get("date")), key=lambda r: r["date"])
    if not rows:
        raise MTError(f"Equibles: no rows for {sym}", host="api.equibles.com")
    ts = [int(dt.datetime.strptime(r["date"], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp()) + 20 * 3600 for r in rows]
    col = lambda k: [r.get(k) for r in rows]
    meta = {"symbol": sym, "regularMarketPrice": rows[-1]["close"], "regularMarketTime": ts[-1], "gmtoffset": 0, "currency": "USD",
            "mt_source": "Equibles (daily close, ~4h after the session)"}
    return {"meta": meta, "timestamp": ts,
            "indicators": {"quote": [{"open": col("open"), "high": col("high"), "low": col("low"), "close": col("close"), "volume": col("volume")}],
                           "adjclose": [{"adjclose": col("adjustedClose")}]}}
