"""Offline daily-price ingestion: python -m mt.forecast_data FILE --symbol QQQ --as-of YYYY-MM-DD.

The cutoff is an inclusive US exchange date, never today's unconfirmed bar.
No downloads, forward-ledger writes, or assumptions about historical data vintages.
"""
import argparse
import csv
import datetime as dt
import io
import json
import math
from pathlib import Path

import numpy as np

from .core import MTError
from .tz import eastern

MAX_BYTES = 16 * 1024 * 1024


def _day(text, line):
    try:
        value = dt.date.fromisoformat(text)
        if value.isoformat() != text:
            raise ValueError
        return value
    except (TypeError, ValueError):
        raise MTError(f"{line}: expected a valid YYYY-MM-DD date") from None


def _number(text, line, *, price=False):
    try:
        n = float(text)
    except (ValueError, TypeError):
        n = math.nan
    if not math.isfinite(n) or (price and n <= 0):
        raise MTError(f"CSV line {line}: expected a finite" + (" positive price" if price else " value"))
    return n


def _rows(text):
    """Named, unique columns and exact widths. No guessing shifted fields."""
    if not isinstance(text, str) or len(text) > MAX_BYTES:
        raise MTError("expected a UTF-8 CSV of at most 16 MiB")
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True)
    try:
        headers = [field.strip().lower() for field in next(reader, [])]
        if not headers or "" in headers or len(headers) != len(set(headers)):
            raise MTError("missing or duplicate CSV headers")
        yield headers
        for row in reader:
            if not row:
                continue
            if len(row) != len(headers):
                raise MTError(f"CSV line {reader.line_num}: wrong column count")
            yield reader.line_num, dict(zip(headers, [field.strip() for field in row]))
    except csv.Error:
        raise MTError(f"CSV line {reader.line_num}: invalid CSV quoting or field length") from None


def parse_fred_csv(text, series_id):
    rows = _rows(text)
    headers = next(rows)
    if len(headers) != 2 or headers[0] not in ("date", "observation_date") or headers[1] != series_id.lower():
        raise MTError(f"FRED {series_id}: unexpected CSV headers")
    dates, values, prev = [], [], None
    for line, row in rows:
        day = _day(row[headers[0]], f"FRED line {line}")
        if prev is not None and day <= prev:
            raise MTError(f"FRED line {line}: dates must be unique and ascending")
        prev = day
        raw = row[headers[1]]
        if raw in (".", ""):  # FRED closure / missing observation, never zero
            continue
        dates.append(day)
        values.append(_number(raw, line))
    if not dates:
        raise MTError(f"FRED {series_id}: empty")
    return np.array(dates, dtype="datetime64[D]"), np.array(values)


def check_age(d, day):
    age = (day - d["dates"][-1].astype(dt.date)).days
    d["age_days"] = age
    if age > 6:
        d["warnings"].append(f"STALE: last settled bar is {age} days old")
    gaps = np.diff(d["dates"]) > np.timedelta64(6, "D")
    if gaps.any():
        d["warnings"].append(f"{int(gaps.sum())} price gaps over 6 calendar days; horizons count observed bars")


def parse_price_csv(text, symbol, *, as_of=None):
    """Return an mt.predict series. Require adjusted prices; never impute missing observations."""
    symbol = str(symbol or "").strip().upper()
    if not symbol:
        raise MTError("a symbol is required")
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(eastern()).date()
    cutoff = today - dt.timedelta(days=1) if as_of is None else _day(as_of, "as-of")
    if cutoff >= today:
        raise MTError("use a past US Eastern date: this daily CSV cannot confirm today's settlement")
    rows = _rows(text)
    fields = next(rows)
    aliases = {"adj", "adj_close", "adj close", "adjclose", "adjusted close"} & set(fields)
    if not {"date", "close"}.issubset(fields) or len(aliases) != 1:
        raise MTError("expected Date, Close and exactly one Adj Close column")
    adj_field = aliases.pop()
    dates, closes, adjusted, skipped = [], [], [], 0
    for line, row in rows:
        day = _day(row["date"], f"CSV line {line}")
        if day > cutoff:
            skipped += 1
            continue
        if dates and day <= dates[-1]:
            raise MTError(f"CSV line {line}: dates must be unique and ascending")
        for field in ("symbol", "ticker"):
            if field in row and row[field].upper() != symbol:
                raise MTError(f"CSV line {line}: symbol does not match requested series")
        dates.append(day)
        closes.append(_number(row["close"], line, price=True))
        adjusted.append(_number(row[adj_field], line, price=True))
    if not dates:
        raise MTError(f"no usable price rows through {cutoff}")
    warnings = ["CSV replay: the date cutoff does not verify original publication times or subsequent adjustments"]
    if skipped:
        warnings.append(f"excluded {skipped} {'bar' if skipped == 1 else 'bars'} after {cutoff}")
    d = {"symbol": symbol, "dates": np.array(dates, dtype="datetime64[D]"),
         "close": np.array(closes), "adj": np.array(adjusted), "warnings": warnings,
         "meta": {"as_of_cutoff": str(cutoff)}, "source": "Local daily CSV (adjusted close supplied)",
         "retrieved_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    check_age(d, cutoff)
    return d


def main():
    from . import predict
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--as-of", help="inclusive past date (YYYY-MM-DD); default yesterday US Eastern")
    parser.add_argument("--h", type=int, default=21)
    args = parser.parse_args()
    if not 1 <= args.h <= 252:
        parser.error("h must be 1..252")
    try:
        with open(args.file, "rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise MTError("daily CSV must be at most 16 MiB")
        d = parse_price_csv(raw.decode("utf-8-sig"), args.symbol, as_of=args.as_of)
        result = predict.forecast(d, h=args.h)
        print(json.dumps(predict._py(result), indent=2, allow_nan=False))
    except (MTError, OSError, UnicodeError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
