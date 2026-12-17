"""Validated daily-history snapshots, separate from the quote cache.

A snapshot contains already settled rows and the request *start* time. Replaying
it cannot promote a bar that was provisional when requested (PR #29).
"""
import datetime as dt
import hashlib
import json
import math
import os
import time
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np

from . import core, forecast_feeds, market, mosaic, paths
from .core import MTError
from .tz import eastern

START = 315532800  # 1980-01-01; range=max can silently select monthly bars
PROVIDERS = ("Yahoo", "Equibles", "Stooq")
VERSION = 1
UTC = dt.timezone.utc
INDEX_BASIS = "index-price"
ADJ_BASIS = "split-dividend-adjusted"


def _number(x):
    return type(x) in (int, float) and math.isfinite(x) and x > 0


def parse_yahoo(j, at, *, close_only=False):
    try:
        r = j["chart"]["result"][0]
        m = r["meta"]
        ts = r["timestamp"]
        q = r["indicators"]["quote"][0]["close"]
        adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose")
        kind = m.get("instrumentType")
        basis = INDEX_BASIS if kind == "INDEX" else ADJ_BASIS
        if m.get("dataGranularity") != "1d" and not (close_only and m.get("dataGranularity") is None):
            raise MTError("Yahoo: daily resolution not confirmed")
        if close_only:
            basis, adj = "close-only", q  # non-forecast callers explicitly request only nominal daily closes
        elif basis == INDEX_BASIS:
            adj = q  # a price index has no reinvested distributions
        elif adj is None:
            raise MTError("Yahoo: missing adjusted closes; cannot substitute close")
        if not all(isinstance(x, list) for x in (ts, q, adj)) or not len(ts) == len(q) == len(adj):
            raise MTError("Yahoo: mismatched timestamps/prices")
        name = m.get("exchangeTimezoneName")
        zone = ZoneInfo(name) if name else dt.timezone(dt.timedelta(seconds=m["gmtoffset"]))
        end = ((m.get("currentTradingPeriod") or {}).get("regular") or {}).get("end")
        today = dt.datetime.fromtimestamp(at, zone).date()
        settled_today = (kind != "CRYPTOCURRENCY" and _number(end)
                         and dt.datetime.fromtimestamp(end, zone).date() == today and at >= end + 600)
        us = (name in ("America/New_York", "US/Eastern") and kind in ("INDEX", "EQUITY", "ETF")
              and (m.get("exchangeName") in {"NMS", "NGM", "NCM", "NYQ", "ASE", "PCX", "BTS", "BZX", "NYS", "NAS", "SNP", "DJI"}
                   or m["symbol"] in market._STOOQ_IDX))
        if us:
            # Both the exchange clock and observed quote time must confirm a current-session
            # daily bar. A new HTTP response can still contain a delayed intraday quote.
            quote_time = m.get("regularMarketTime")
            settled_today = (settled_today and mosaic.is_session(today) and at >= _cutoff(today, 600)
                             and _number(quote_time) and end <= quote_time <= at)
        warnings, rows, seen = [], [], set()
        for t, close, a in zip(ts, q, adj):
            if not _number(t):
                raise MTError("Yahoo: invalid timestamp")
            day = dt.datetime.fromtimestamp(t, zone).date()
            if t > at or (day == today and not settled_today):
                if not warnings:
                    warnings.append(f"dropped future or unsettled bars at request start ({today})")
                continue
            if day in seen:
                raise MTError("Yahoo: duplicate session")
            seen.add(day)
            if a is None and close is None:
                continue
            if not _number(a) or not _number(close):
                raise MTError("Yahoo: invalid or missing adjusted/nominal price")
            rows.append((str(day), close, a))
        rows.sort()
        if len(rows) < 30:
            raise MTError("Yahoo: too little settled history")
        days, closes, adj = zip(*rows)

        return dict(symbol=m["symbol"], market="US" if us else "other", provider="Yahoo", basis=basis,
                    dates=list(days), close=list(closes), adj=list(adj), warnings=warnings,
                    source="Yahoo Finance: " + ("nominal daily close" if close_only else
                            "price index" if basis == INDEX_BASIS else "close and dividend-adjusted close"),
                    meta={k: m.get(k) for k in ("symbol", "instrumentType", "currency", "exchangeName")})
    except (AttributeError, TypeError, KeyError, IndexError, ValueError, OverflowError, OSError, ZoneInfoNotFoundError) as exc:
        raise MTError("Yahoo: invalid daily chart metadata or bars") from exc


def _yahoo(sym, at):
    params = {"period1": START, "period2": int(at) + 1, "interval": "1d"}
    for host in (market.YF, market.YF2):
        try:
            d = parse_yahoo(core.get_json(host.format(quote(sym, safe="")), params, ttl=0, stale_ok=False,
                                          timeout=6, retries=0), at)
            if str(d["symbol"]).upper() != sym:
                raise MTError("Yahoo: wrong symbol")
            return d
        except (MTError, ValueError) as exc:
            error = str(exc)
    raise MTError(error)


def _cutoff(day, lag):
    close = 13 if mosaic.early_close(day) else 16
    return dt.datetime.combine(day, dt.time(close), eastern()).timestamp() + lag


def _window(now):
    day = dt.datetime.fromtimestamp(now, eastern()).date()
    if not mosaic.is_session(day) or now < _cutoff(day, 600):
        day -= dt.timedelta(days=1)
        while not mosaic.is_session(day):
            day -= dt.timedelta(days=1)
    nxt = mosaic.next_session(day)
    return day, _cutoff(nxt, 600), dt.datetime.combine(nxt, dt.time(9, 30), eastern()).timestamp()


def _validate(d, sym, provider, at):
    """Check even deserialised snapshots. Never trust write time or infer missing price fields."""
    if d["symbol"] != sym or d["provider"] != provider or d["basis"] not in (ADJ_BASIS, INDEX_BASIS):
        raise MTError("unexpected history identity/basis")
    ds, cs, aa = (d[k] for k in ("dates", "close", "adj"))
    if not all(isinstance(x, list) for x in (ds, cs, aa)) or not len(ds) == len(cs) == len(aa):
        raise MTError("invalid history lengths")
    if d["market"] not in ("US", "other") or not isinstance(d["source"], str):
        raise MTError("invalid market or source")
    if not isinstance(d.get("warnings", []), list) or not all(isinstance(w, str) for w in d.get("warnings", [])):
        raise MTError("invalid history warnings")
    local = dt.datetime.fromtimestamp(at, eastern()).date()
    # Yahoo dates are exchange-local and already clipped at acquisition.
    prev = None
    keep = 0
    for s, c, a in zip(ds, cs, aa):
        day = dt.date.fromisoformat(s)
        if str(day) != s or (prev and day <= prev):
            raise MTError("duplicate/out-of-order session labels")
        prev = day
        if provider != "Yahoo" and (day > local or (day == local and
                (not mosaic.is_session(day) or at < _cutoff(day, 4 * 3600 if provider == "Equibles" else 86400)))):
            continue  # Stooq's CSV has no timestamp of publication: never use same-day rows
        if not _number(c) or not _number(a):
            raise MTError("non-finite, missing or non-positive settled close")
        if d["market"] == "US" and (day > local or day.weekday() >= 5):
            raise MTError("unexpected US session date")
        keep += 1
    if keep < 30:
        raise MTError("too little settled history")
    return {**d, "dates": ds[:keep], "close": cs[:keep], "adj": aa[:keep]}


def _snapshot_path(cache, sym, provider):
    key = hashlib.sha256(sym.encode()).hexdigest()
    return cache / "forecast-history" / f"v{VERSION}" / provider / (key + ".json")


def _read(path, sym, provider, now):
    try:
        doc = json.loads(paths.read_text(path))
        at = doc["at"]
        if doc["version"] == VERSION and _number(at) and at <= now:
            return at, _validate(doc["data"], sym, provider, at)
    except (OSError, KeyError, IndexError, ValueError, TypeError, OverflowError, MTError):
        pass


def _classify(d, at, now, *, offline=False):
    dates = np.array(d["dates"], dtype="datetime64[D]")
    last = dates[-1].astype(dt.date)
    expected, fresh_until, log_until = _window(now)
    known = d["market"] == "US"
    stale = offline or (last != expected if known else (expected-last).days > 1)
    warnings = list(d.get("warnings", []))
    if offline:
        warnings.append("STALE: current history unavailable; showing the original settled snapshot")
    if stale and not offline:
        warnings.append(f"STALE: last close {last}; expected {expected}" if known else "STALE: delayed non-US history")
    if not known:
        warnings.append("Forward logging disabled: exchange session calendar is not verified")
    gaps = int(np.sum(np.diff(dates) > np.timedelta64(6, "D")))
    if gaps:
        warnings.append(f"{gaps} gaps over 6 calendar days; horizons count observed bars")
    if d["provider"] != "Yahoo":
        warnings.append(f"{d['provider']} history: {d['dates'][0]} through {last}, {len(dates)} settled bars; no other feed spliced in")
    return {**d, "dates": dates, "close": np.array(d["close"], float), "adj": np.array(d["adj"], float),
            "meta": d.get("meta", {}), "warnings": warnings, "stale": bool(stale),
            "log_eligible": bool(known and not stale and now < log_until),
            "fresh_until_epoch": fresh_until if known else now,
            "log_until_epoch": log_until if known else 0, "age_days": (dt.datetime.fromtimestamp(now, eastern()).date()-last).days,
            "retrieved_utc": dt.datetime.fromtimestamp(at, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")}


def load(sym, ttl, *, cache, clock=time.time, provider=None):
    sym = market._norm(sym)
    if not sym:
        raise MTError("empty symbol")
    order = PROVIDERS
    if os.getenv("MT_PRICE_SOURCE", "").lower() == "equibles":
        order = ("Equibles", "Yahoo", "Stooq")
    if provider is not None:
        if provider not in PROVIDERS:
            raise MTError("unknown forecast provider")
        order = (provider,)
    funcs = {"Yahoo": _yahoo, "Equibles": forecast_feeds.equibles_history, "Stooq": forecast_feeds.stooq_history}
    candidates, short, errors = [], [], []
    # Look for enough observations for even the longest supported forecast
    # before settling for a shorter listing (still useful to historical callers).
    preferred_bars = 252 + 252 + 250
    for name in order:
        path = _snapshot_path(cache, sym, name)
        now = clock()
        old = _read(path, sym, name, now)
        if old:
            prior = _classify(old[1], old[0], now)
            if not prior["stale"] and 0 <= now-old[0] < ttl:
                if len(prior["dates"]) >= preferred_bars or len(order) == 1:
                    return prior
                short.append(prior)
                continue
            candidates.append((old[1]["dates"][-1], old[0], old[1]))
        at = clock()  # before the first attempt/page, not after HTTP, JSON decoding or disk write
        try:
            d = _validate(funcs[name](sym, at), sym, name, at)
            result = _classify(d, at, clock())
        except (MTError, ValueError, IndexError, KeyError, OverflowError, TypeError) as exc:
            errors.append(f"{name}: {exc}")
            continue
        if old and (d["dates"][-1] < old[1]["dates"][-1] or d["dates"][0] > old[1]["dates"][0]):
            errors.append(f"{name}: provider history regressed")
            continue
        # Save a sound, late-ending first snapshot as historical evidence even
        # when the request crossed the settlement boundary. Never rewrite a
        # newer observation or advance the recorded clock on a cache hit.
        try:
            with paths.file_lock(path):
                latest = _read(path, sym, name, clock())
                if not latest or (latest[0] <= at and latest[1]["dates"][-1] <= d["dates"][-1]
                                  and latest[1]["dates"][0] >= d["dates"][0]):
                    paths.atomic_write_text(path, json.dumps(dict(version=VERSION, at=at, data=d), allow_nan=False))
        except OSError:
            pass
        if not result["stale"]:
            if len(result["dates"]) >= preferred_bars or len(order) == 1:
                return result
            short.append(result)
            continue
        candidates.append((d["dates"][-1], at, d))
        errors.append(f"{name}: delayed through {d['dates'][-1]}")
    if short:
        best = max(short, key=lambda d: len(d["dates"]))
        best["warnings"].append("Limited history: longer horizons or walk-forward tests may be unavailable")
        return best
    if candidates:
        _, at, d = max(candidates, key=lambda v: v[:2])
        return _classify(d, at, clock(), offline=True)
    raise MTError(f"{sym}: no usable settled history (" + "; ".join(errors) + ")")
