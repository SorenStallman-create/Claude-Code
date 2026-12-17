"""Forecast-only adapters; quote-provider pseudo timestamps never enter the model.

Equibles schema and adjustment limits: https://equibles.com/docs/api/endpoints/prices
Stooq's single Close field is insufficient to establish both model price bases
for a cash-distributing security. Do not substitute it for Yahoo's adjclose.
"""
import csv
import datetime as dt
import io
import json
import math
import re
import sys

from . import core, equibles, market
from .core import MTError
from .tz import eastern

START = dt.date(1980, 1, 1)
_TOTAL_RETURN = "split-dividend-adjusted"
_INDEX_PRICE = "index-price"
_EQ_HOST = "api.equibles.com"
_EQ_PAGE = 500
_EQ_MAX_PAGES = 32  # > 60 calendar years of US sessions, without unbounded requests
_STOOQ_MAX_CHARS = 8 * 1024 * 1024
# Existing app mappings for the exact, non-distributing price index (not an ETF stand-in).
_STOOQ_INDICES = {
    "^GSPC": "^spx", "^IXIC": "^ndq", "^DJI": "^dji", "^NDX": "^ndx",
    "^VIX": "^vix", "^RUT": "^rut",
}
_US_TICKER = re.compile(r"[A-Z][A-Z0-9]{0,9}(?:-[A-Z0-9]{1,4})?")


def _error(provider, detail):
    host = _EQ_HOST if provider == "Equibles" else "stooq.com"
    return MTError(f"{provider}: {detail}", host=host)


def _as_iso_day(value, provider):
    try:
        day = dt.date.fromisoformat(value)
        if day.isoformat() == value:
            return day
    except (TypeError, ValueError):
        pass
    raise _error(provider, "invalid trading date")


def _positive(value):
    return type(value) in (int, float) and 0 < value <= sys.float_info.max


def _call_equibles(sym, endpoint, params, key):
    url = f"https://{_EQ_HOST}/v1/stocks/{sym}/{endpoint}"
    try:
        return core.get_json(url, params, ttl=0, stale_ok=False, timeout=10, retries=0,
                             headers={"Authorization": f"Bearer {key}"})
    except (json.JSONDecodeError, UnicodeError):
        raise _error("Equibles", f"invalid {endpoint} JSON") from None


def _equibles_rows(sym, endpoint, start, end, key):
    """Reject wrong listings, shifted/short pages, repeated rows and unstable totals."""
    offset, last_day, declared_total = 0, None, None
    daily = endpoint == "prices"
    date_key = "date" if daily else "effectiveDate"
    for _ in range(_EQ_MAX_PAGES):
        params = {"startDate": start.isoformat(), "endDate": end.isoformat(),
                  "limit": _EQ_PAGE, "offset": offset}
        if daily:
            params["interval"] = "daily"
        page = _call_equibles(sym, endpoint, params, key)
        if not isinstance(page, dict):
            raise _error("Equibles", f"invalid {endpoint} response")
        # Prices identify the exact listing and its currency. Some documented
        # split responses omit the ticker; the HTTPS request names it exactly.
        if ((daily or "ticker" in page) and page.get("ticker") != sym
                or page.get("exchange") not in ("", None)
                or (daily and page.get("currency") != "USD")
                or page.get("listingNotice") is not None):
            raise _error("Equibles", "did not identify the requested active US listing")
        rows, meta = page.get("data"), page.get("meta")
        if not isinstance(rows, list) or not isinstance(meta, dict):
            raise _error("Equibles", f"invalid {endpoint} page")

        count, limit, page_offset, more = (meta.get(k) for k in ("count", "limit", "offset", "hasMore"))
        if (type(count) is not int or count != len(rows) or type(limit) is not int or limit != _EQ_PAGE
                or count > limit or type(page_offset) is not int or page_offset != offset
                or type(more) is not bool or (more and count != limit) or (offset and not count)):
            raise _error("Equibles", f"incomplete {endpoint} pagination")
        total = meta.get("total")
        if (not daily or "total" in meta or declared_total is not None):
            if (type(total) is not int or total < offset + count or more != (total > offset + count)
                    or (declared_total is not None and total != declared_total)):
                raise _error("Equibles", f"incomplete {endpoint} pagination total")
            declared_total = total

        for row in rows:
            if not isinstance(row, dict):
                raise _error("Equibles", f"invalid {endpoint} row")
            day = _as_iso_day(row.get(date_key), "Equibles")
            if not start <= day <= end or (last_day is not None and day >= last_day):
                raise _error("Equibles", f"{endpoint} dates must be in range, descending and unique")
            last_day = day
            yield day, row

        if not more:
            return
        offset += count
    raise _error("Equibles", f"incomplete {endpoint} after page limit")


def equibles_history(sym, at):
    """Get one consistent provider's full history with documented price bases.

    No page is read from or written to the shared HTTP cache. The caller
    enforces the market-session cutoff against the original epoch time.
    """
    if not _US_TICKER.fullmatch(sym):
        raise _error("Equibles", f"no exact US stock/ETF history for {sym}")
    key = equibles.api_key()
    if not key:
        raise _error("Equibles", "no API key configured")
    today = dt.datetime.fromtimestamp(at, eastern()).date()
    # Take the split metadata before downloading prices, so a split cannot
    # become marked restated after we already acquired an unadjusted page.
    splits = {}
    for date, row in _equibles_rows(sym, "splits", START, today, key):
        confirmed = row.get("priceHistoryAdjusted")
        if (type(confirmed) is not bool or not _positive(row.get("numerator"))
                or not _positive(row.get("denominator"))):
            raise _error("Equibles", "cannot verify split adjustment")
        splits[date] = confirmed

    history = []
    for day, row in _equibles_rows(sym, "prices", START, today, key):
        close, adjusted = row.get("close"), row.get("adjustedClose")
        partial = row.get("partial", False)
        if type(partial) is not bool or row.get("periodStart") is not None or partial:
            raise _error("Equibles", f"expected complete daily bars on {day}")
        # The common boundary check discards a same-day bar captured too
        # early. Never fill a missing adjusted price from Close or rawClose.
        if day == today and (close is None or adjusted is None):
            history.append((day, None, None))
            continue
        if not _positive(close) or not _positive(adjusted):
            raise _error("Equibles", f"missing or invalid close/adjustedClose on {day}")
        history.append((day, float(close), float(adjusted)))
    if not history:
        raise _error("Equibles", "no daily prices")
    history.reverse()
    for date, confirmed in splits.items():
        if not confirmed and history[0][0] < date <= today:
            raise _error("Equibles", f"split adjustment not confirmed for {date}")

    return {"symbol": sym, "dates": [d.isoformat() for d, _, _ in history],
            "close": [c for _, c, _ in history], "adj": [a for _, _, a in history],
            "provider": "Equibles", "basis": _TOTAL_RETURN, "market": "US",
            "source": "Equibles daily history (split-adjusted Close; provider-reported Adjusted Close)",
            "warnings": ["Equibles Adjusted Close may omit some fund distributions"]}


def _parse_stooq(text, today):
    """Strictly parse real Stooq OHLC[Volume] daily CSV; never invent adjclose."""
    if not isinstance(text, str) or len(text) > _STOOQ_MAX_CHARS:
        raise _error("Stooq", "invalid CSV size")
    if text.lstrip().startswith("<"):
        raise _error("Stooq", "returned a browser page, not the daily CSV")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    rows = {}
    try:
        fields = next(reader, None)
        if fields not in (["Date", "Open", "High", "Low", "Close"],
                          ["Date", "Open", "High", "Low", "Close", "Volume"]):
            raise _error("Stooq", "expected daily Date,Open,High,Low,Close CSV")
        for row in reader:
            if not row:
                continue
            if len(row) != len(fields):
                raise _error("Stooq", "incomplete daily CSV row")
            day = _as_iso_day(row[0], "Stooq")
            if day > today or day in rows:
                raise _error("Stooq", "duplicate or future daily date")
            try:
                close = float(row[4])
            except (TypeError, ValueError):
                raise _error("Stooq", f"invalid close on {day}") from None
            if not math.isfinite(close) or close <= 0:
                raise _error("Stooq", f"invalid close on {day}")
            rows[day] = close
    except csv.Error:
        raise _error("Stooq", "malformed daily CSV") from None
    days = sorted(day for day in rows if day >= START)
    if not days:
        raise _error("Stooq", "no daily prices")
    return [day.isoformat() for day in days], [rows[day] for day in days]


def stooq_price_history(sym, at):
    """Research-only single-Close data, with *no* implied adjustment basis."""
    code = _STOOQ_INDICES.get(sym)
    if not code and _US_TICKER.fullmatch(sym):
        code = sym.lower() + ".us"
    if not code:
        raise _error("Stooq", f"no exact US history for {sym}")
    today = dt.datetime.fromtimestamp(at, eastern()).date()
    text = core.get(market.STOOQ, {"s": code, "i": "d"}, ttl=0, stale_ok=False,
                    timeout=10, retries=0)
    dates, closes = _parse_stooq(text, today)
    return {"symbol": sym, "provider": "Stooq", "dates": dates, "close": closes, "market": "US",
            "basis": "unverified-close", "source": "Stooq daily Close (adjustment unverified)"}


def stooq_history(sym, at):
    """Only an exact, non-distributing price index has one model price basis."""
    if sym not in _STOOQ_INDICES:
        raise _error("Stooq", "single Close does not establish separate nominal and adjusted stock/ETF prices")
    history = stooq_price_history(sym, at)
    return {**history, "adj": history["close"].copy(), "basis": _INDEX_PRICE,
            "source": "Stooq daily price-index levels (no distributions)"}
