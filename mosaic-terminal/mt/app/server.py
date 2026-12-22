"""Local JSON API + static file server for the Mosaic app. Binds 127.0.0.1 only."""
import gzip
import hashlib
import json
import mimetypes
import os
import stat
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from mt import __version__
from mt import paths
from mt.errors import MTError

STATIC = (Path(__file__).resolve().parent / "static").resolve()
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".woff": "font/woff", ".svg": "image/svg+xml",
        ".json": "application/json; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8"}
BAR_RANGES = {"1d": "5m", "5d": "15m", "ytd": "1d", "1mo": "1d", "3mo": "1d", "6mo": "1d", "1y": "1d", "5y": "1d", "max": "1wk"}
TTL = 60
_cache = {}
_lock = threading.Lock()


_PERSIST = {"quote", "bars", "s1", "pos", "fwd", "scout", "picks", "cal", "fc", "risk", "score",
            "macro", "sectors", "news", "flows", "movers"}
_tl = threading.local()


def _disk_file(key):
    return paths.data_dir() / "app_cache" / (hashlib.sha1(repr(key).encode()).hexdigest()[:24] + ".json")


def _disk_save(key, val):
    try:
        f = _disk_file(key)
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps({"saved": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "val": val}))
        os.replace(tmp, f)
    except (OSError, TypeError, ValueError):
        pass  # unwritable or not serialisable: skip persistence


def _disk_load(key):
    try:
        d = json.loads(_disk_file(key).read_text())
        return d["saved"], d["val"]
    except (OSError, TypeError, ValueError, KeyError):
        return None


def _mark_stale(val, warning):
    if isinstance(val, dict):
        return {**val, "stale": True, "warnings": [*(val.get("warnings") or []), warning]}
    if isinstance(val, list):
        return [{**r, "stale": True, "stale_warning": warning} if isinstance(r, dict) else r for r in val]
    return val


_flight = {}   # key -> Event: concurrent callers for one key share a single computation (the page and the prewarm often ask together)


def _cache_hit(key, hit, now, ttl):
    if not hit or now - hit[0] >= ttl:
        return False
    if key[0] == "fc":
        value = hit[1]
        boundary = value.get("fresh_until_epoch")
        return not value.get("stale") and (boundary is None or now < boundary)
    return True


def cached(key, fn, ttl=TTL):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if _cache_hit(key, hit, now, ttl):
            return hit[1]
        ev = _flight.get(key)
        if ev is None:
            _flight[key] = threading.Event()
    if ev is not None:   # another thread is computing this key: wait for it, then take its result
        ev.wait(60)
        with _lock:
            hit = _cache.get(key)
        if _cache_hit(key, hit, time.time(), max(ttl, 5)):
            return hit[1]
    try:
        return _cached_compute(key, fn)
    finally:
        with _lock:
            e = _flight.pop(key, None)
        if e is not None:
            e.set()


def _cached_compute(key, fn):
    try:
        val = fn()
    except (MTError, OSError) as e:
        if key[0] not in _PERSIST:
            raise
        saved = _disk_load(key)
        if saved is None:
            raise
        _tl.stale = True
        if key[0] == "fc":
            origin = saved[1].get("retrieved_utc") or "unavailable"
            return _mark_stale(saved[1], f"STALE: forecast history unavailable; prices captured {origin} ({e})")
        return _mark_stale(saved[1], f"stale: Yahoo unreachable, data saved {saved[0]} ({e})")
    if key[0] == "fc" and val.get("fresh_until_epoch") is not None and (time.time() >= val["fresh_until_epoch"]
            and not val.get("stale")):
        val = _mark_stale(val, "STALE: forecast crossed its session boundary during computation")
    if key[0] in {"fc", "fwd"} and val.get("stale"):
        return val  # an outage cannot advance the latest known-good snapshot
    if key[0] in _PERSIST:
        _disk_save(key, val)
    with _lock:
        _cache[key] = (time.time(), val)
        if len(_cache) > 200:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:50]:
                _cache.pop(k, None)
    return val


# ---------------------------------------------------------------- endpoint functions (each returns data or raises)
def _build():
    try:
        from mt.cli import build_id
        return build_id()
    except Exception:  # noqa: BLE001
        return "unknown"


_UNKNOWN_BUILDS = ("zip", "unknown", "", None)
_STARTED_BUILD = None   # the build this process was started from (the code it has loaded)


def started_build():
    global _STARTED_BUILD
    if _STARTED_BUILD is None:
        _STARTED_BUILD = _build()
    return _STARTED_BUILD


def builds_differ(a, b):
    """True only when both builds are known and different (a plain ZIP install reports 'zip': unknown)."""
    return a not in _UNKNOWN_BUILDS and b not in _UNKNOWN_BUILDS and a != b


def ep_health(q):
    from . import lab
    disk = _build()
    return {"version": __version__, "build": started_build(), "build_on_disk": disk, "restart_required": builds_differ(started_build(), disk),
            "static_dir": str(STATIC), "data_dir": str(paths.data_dir()), "models_dir": str(lab.models_dir())}


def ep_quote(q):
    from mt import market
    syms = [s.strip().upper() for s in (q.get("syms") or "QQQ,SPY").split(",") if s.strip()][:40]
    if not syms:
        raise MTError("syms required")
    syms = list(dict.fromkeys(syms))
    # tag each row with the symbol that was asked for: Yahoo may answer with a canonical one
    # (BRK.B -> BRK-B, SPX -> ^GSPC, VISA -> V), and the app matches tiles on what the user typed
    return cached(("quote", tuple(syms)), lambda: [{**r, "query": s} for s, r in zip(syms, market.quotes(syms))], 10)


def _saved_home_bars():
    """Existing on-disk public QQQ snapshot only. Never access a provider or warm a cache."""
    import calendar
    saved = _disk_load(("bars", "QQQ", "3mo"))
    if saved:
        stamp, data = saved
        try:
            age = time.time() - calendar.timegm(time.strptime(stamp, "%Y-%m-%d %H:%M UTC"))
        except (TypeError, ValueError, OverflowError):
            age = -1
        if (0 <= age <= 86400 and isinstance(data, dict) and data.get("sym") == "QQQ"
                and not any(data.get(flag) for flag in ("stale", "fixture", "archive", "mock", "offline"))
                and isinstance(data.get("warnings", []), list)):
            return _mark_stale({**data, "stale": True}, f"Saved QQQ prices from {stamp}. Refresh pending.")
    raise MTError("No recent saved QQQ bars.")


def ep_bars(q):
    sym = (q.get("sym") or "QQQ").upper()
    rng = q.get("range", "1y")
    if rng not in BAR_RANGES:
        raise MTError(f"range must be one of {', '.join(BAR_RANGES)}")

    if q.get("saved") == "1":
        if sym != "QQQ" or rng != "3mo":
            raise MTError("Saved preview is only available for QQQ on Home.")
        return _saved_home_bars()

    def go():
        from mt import market
        meta, b = market.bars(sym, rng, BAR_RANGES[rng], ttl=60)
        return {"sym": sym, "dates": [x["t"].strftime("%Y-%m-%d %H:%M" if rng in ("1d", "5d") else "%Y-%m-%d") for x in b], "close": [round(float(x["c"]), 4) for x in b],
                "stale": bool(meta.get("mt_stale_as_of")), "source": meta.get("mt_source") or "Yahoo Finance chart API (unofficial; can be delayed ~15 min)",
                "as_of": b[-1]["t"].strftime("%Y-%m-%d") if b else None}
    return cached(("bars", sym, rng), go)


def ep_s1(q):
    from mt import mosaic

    def go():
        s = dict(mosaic.compute_s1(False))
        s.pop("_closes", None)
        return s
    return cached(("s1",), go)


def _holdings():
    """-> (raw holdings for positions_view, origin, lots). Lots come from the file's "lots" or one lot per ticker; S1 default without a file."""
    from . import tracker
    from mt import mosaic, positions as pos
    raw = mosaic.load_holdings()
    origin = str(mosaic.HOLDINGS_FILE) if raw is not None else None
    if raw is None:
        raw, origin = dict(pos.S1_DEFAULT), "s1-default"
    return tracker.positions_input(raw), origin, tracker.lots_from_holdings(raw)


def _pos_inputs():
    from mt import market, mosaic, positions as pos
    raw, origin, lots = _holdings()
    s1 = dict(mosaic.compute_s1(False))
    s1.pop("_closes", None)
    syms = sorted({"QQQ", "SPY"} | set(pos._parse(raw)[0]) | {x["sym"] for x in lots})
    quotes = market.quotes(syms)
    bars_map = {s: market.bars(s, "1y", "1d", ttl=30)[1] for s in syms}
    return raw, origin, lots, s1, quotes, bars_map


def ep_positions(q):
    from . import tracker
    from mt import positions as pos

    def go():
        raw, origin, lots, s1, quotes, bars_map = _pos_inputs()
        out = pos.positions_view(raw, quotes, bars_map, s1, origin=origin)
        qm = pos._quote_map(quotes)
        if any((qm.get(r["symbol"]) or {}).get("stale") for r in out["positions"] or []):
            out["stale"] = True
            out["warnings"].insert(0, "STALE: holdings include cached quotes")
        px = {k: v.get("price") for k, v in qm.items()}
        out["lots"] = tracker.lots_view(lots, px)
        return out
    return cached(("pos",), go)


def ep_scorecard(q):
    """Monthly position replay since entry vs SPY and QQQ."""
    from . import tracker
    import datetime as dt
    from mt import positions as pos

    def go():
        raw, origin, lots, s1, quotes, bars_map = _pos_inputs()
        shares, cost, _, entry = pos._parse(raw)
        entry = dt.date.fromisoformat(entry or pos.DEFAULT_ENTRY)
        tc = sum(cost.values()) if cost and all(s in cost for s in shares) else None
        out = tracker.live_scorecard(shares, tc, bars_map, entry)
        out["s1_default"] = origin == "s1-default"
        out["source"] = "Yahoo Finance adjusted daily closes; current lots replayed since entry"
        out["as_of"] = (out.get("summary") or {}).get("through")
        return out
    return cached(("score",), go)


def ep_scorecard_bt(q):
    """S1 backtest by month since 2000 (context only, not a forecast): vs QQQ and vs SPY."""
    from . import lab, tracker
    def go():
        r = lab.run("s1", "QQQ", 2000, 5.0, "tbill", tax=False, record=False)
        m = r["monthly"]
        try:
            spy = lab.load_data("SPY", "zero")[0]
            spy_m = tracker.monthly_returns(spy, m["months"])
        except MTError as e:
            spy_m = [None] * len(m["months"])
            r["warnings"].append(f"SPY history unavailable: {e}")
        st = tracker.backtest_monthly_stats(m["months"], m["strat_pct"], m["bench_pct"], spy_m)
        return {"since": m["months"][0], "n_months": len(m["months"]), "stats": st, "months": m["months"],
                "s1_pct": m["strat_pct"], "qqq_pct": m["bench_pct"], "spy_pct": spy_m,
                "warnings": [w for w in r["warnings"] if "SYNTHETIC" in w or "SPY" in w] + ["backtest, after costs, pre-tax; synthetic QLD before its first real bar"],
                "source": r["source"], "as_of": r["as_of"]}
    return cached(("score_bt",), go, 6 * 3600)


def ep_forward(q):
    from . import tracker
    from mt import predict as P
    def go():
        entries = P.read_ledger()
        series = P.load_ledger_series(entries)
        out = tracker.forward_record(entries, series)
        out["source"] = "Forecast ledger and matching settled price histories"
        missing = set()
        for e in entries:
            if e.get("provider") and e.get("input_version") == P.FORECAST_INPUT_VERSION:
                d = series.get((e["symbol"], e["provider"]))
                if d is None or d.get("basis") != e.get("basis") or d.get("stale"):
                    missing.add(f"{e['symbol']} ({e['provider']})")
        out["stale"] = bool(missing)
        if missing:
            out["warnings"].append("STALE: matching current histories unavailable for " + ", ".join(sorted(missing)))
        out["as_of"] = out.get("last_as_of")
        return out
    return cached(("fwd", P.FORECAST_INPUT_VERSION), go, 300)


NEXT_TARGET = 60          # scored days before the measured verdict replaces the UNPROVEN tag
NEXT_TAG = f"UNPROVEN until {NEXT_TARGET} scored days"


def next_calibration(st, msg=None):
    """Forecast view's Calibration panel from mt.next.status() (pure). The tag stays UNPROVEN until n >= 60 scored days; only then
    does a measured verdict replace it. Words and signs carry the meaning, never colour alone."""
    if st is None:
        return {"has_data": False, "n_scored_days": 0, "n_logged": 0, "target_days": NEXT_TARGET, "days_to_go": NEXT_TARGET,
                "hit_rate_pct": None, "hit_n": 0, "mean_ic": None, "ic_t": None, "tag": NEXT_TAG, "proven": False, "verdict": None,
                "message": msg, "market_direction": "no skill (base rate)", "tradeable": False, "as_of": None,
                "source": "mt next ledger", "warnings": [msg] if msg else []}
    c = st.get("cumulative") or {}
    n = int(st.get("n_scored_days") or 0)
    ic, t = c.get("mean_ic"), c.get("ic_t")
    hr = c.get("hit_rate")
    proven = n >= NEXT_TARGET
    verdict = None
    if proven:
        if ic is None or t is None:
            verdict = "measured: too few scored days to read the IC t-stat"
        elif ic > 0 and t >= 2:
            verdict = f"measured: positive rank IC, t {t:.2f} (weak; NOT tradeable after costs and tax)"
        elif ic > 0:
            verdict = f"measured: rank IC positive but t {t:.2f} is below 2: no proven edge"
        else:
            verdict = f"measured: rank IC is not positive ({ic:+.3f}): no edge"
    return {"has_data": n > 0 or int(st.get("n_logged") or 0) > 0, "n_scored_days": n, "n_logged": int(st.get("n_logged") or 0),
            "target_days": NEXT_TARGET, "days_to_go": max(0, NEXT_TARGET - n), "hit_rate_pct": None if hr is None else round(hr * 100, 1),
            "hit_n": int(c.get("hit_n") or 0), "mean_ic": ic, "ic_t": t, "tag": "MEASURED" if proven else NEXT_TAG, "proven": proven,
            "verdict": verdict, "message": None if n else "no scored days yet: the daily job logs scores, then `mt next score` scores them after the next close",
            "market_direction": st.get("market_direction"), "tradeable": False, "as_of": st.get("as_of"),
            "source": st.get("source"), "warnings": list(st.get("warnings") or [])}


def ep_next(q):
    """Calibration panel: live hit rate and IC from mt.next's forward ledger (no network). Cached 30 min. An empty ledger is the
    graceful 'no data yet' state; a ledger that cannot be read raises, so the panel shows the error with Retry and nothing is cached."""
    from mt import next as NX

    def go():
        st = NX.status()
        if not st["n_logged"] and not st["n_scored_days"]:
            return next_calibration(None, "no data yet: the daily job (`mosaic schedule on`) logs the scores; they are scored after the next close")
        return next_calibration(st)
    return cached(("next",), go, 1800)


def ep_calendar(q):
    from . import tracker
    import datetime as dt
    from mt import macro
    today = dt.date.today()
    frm = dt.date.fromisoformat(q.get("from") or today.isoformat())
    to = dt.date.fromisoformat(q.get("to") or (today + dt.timedelta(days=14)).isoformat())
    imp = q.get("imp", "medium")
    if imp not in macro.LEVEL:
        raise MTError("imp must be low, medium or high")
    sym = (q.get("sym") or "").upper()

    def go():
        warns, ics, fed, earn, est = [], [], [], [], None
        try:
            ics = macro.parse_ics(macro.get(macro.BLS_ICS, ttl=21600, headers=macro.BLS_UA))
        except MTError as e:
            warns.append(f"BLS calendar unavailable: {e}")
        try:
            fed = macro.parse_fed_calendar(macro.get(macro.FED_CAL, ttl=21600))
        except (MTError, ValueError, KeyError) as e:
            warns.append(f"Fed calendar unavailable: {e}")
        if ics:
            last = max(e["date"] for e in ics)
            if to.isoformat() > last:
                warns.append(f"BLS schedule published only through {last}; later dates are missing, not empty")
        earn_note = "earnings: pass sym for a stock; mt has no earnings calendar, only past dates from SEC 8-K item 2.02 filings"
        if sym:
            try:
                from mt import read, sec
                _, fl = sec._filings(sym, form="8-K", n=60)
                earn = sorted({x["date"] for x in fl if "2.02" in (x.get("items") or "")})
                e = read.next_earnings_estimate(earn, today) if earn else None
                est = e["estimate"] if e else None
                earn_note = f"{sym}: past earnings from SEC 8-K item 2.02; the next date is inferred from filing cadence" if earn else f"{sym}: no earnings filings found (ETF or non-filer)"
            except MTError:
                earn_note = f"{sym}: no earnings filings found (ETF or non-filer), so no earnings markers"
            except Exception as e:  # noqa: BLE001
                earn_note = f"{sym}: earnings dates unavailable ({type(e).__name__})"
        ev = tracker.calendar_events(frm, to, ics, fed, earn, est, imp)
        return {"from": frm.isoformat(), "to": to.isoformat(), "events": ev, "warnings": warns, "earnings_note": earn_note,
                "source": "BLS release schedule (ICS), Federal Reserve calendar, SEC EDGAR", "as_of": today.isoformat()}
    return cached(("cal", frm, to, imp, sym), go, 1800)


def ep_macro(q):
    from . import panels
    return cached(("macro",), panels.fetch_macro, 300)


def ep_sectors(q):
    from . import panels
    w = q.get("w", "1d")
    if w not in panels.WINDOWS:
        raise MTError("w must be 1d, 5d or 1m")
    return cached(("sectors", w), lambda: panels.fetch_sectors(w), 120)


def ep_news(q):
    from . import panels
    return cached(("news",), panels.fetch_news, 240)


def ep_flows(q):
    from . import panels
    return cached(("flows",), panels.fetch_flows, 300)


def ep_movers(q):
    from . import panels
    return cached(("movers",), panels.fetch_movers, 120)


def ep_forecast(q):
    from mt import predict as P
    from mt import track
    sym = (q.get("sym") or "QQQ").upper()
    h = int(q.get("h", 21))
    if not 1 <= h <= 252:
        raise MTError("h must be 1..252")

    def go():
        mth = dict(P.METHOD)
        d = P.attach_iv(P.load_series(sym), mth)
        try:
            tr = P.cached_eval(d, h, 5, mth)
        except MTError as e:
            tr = None
            d["warnings"].append(f"track record unavailable: {e}")
        out = P._py(P.forecast(d, h, tr, mth))
        out["record"] = None if d.get("provider") else track.lookup(sym)
        return out
    return cached(("fc", P.FORECAST_INPUT_VERSION, sym, h), go)


def _account(d=None):
    """Account value (positions + cash) from the holdings file; None when there is no file."""
    try:
        if d is None:
            d = ep_positions({})
        if (d.get("holdings") or {}).get("origin") in (None, "s1-default"):
            return None
        t = d.get("totals") or {}
        return t.get("value") or None  # positions_view already includes cash
    except (MTError, OSError, KeyError, TypeError):
        return None


def _scout_board():
    from mt import predict as P
    from . import scout
    return cached(("scout",), lambda: P._py(scout.build(_account())), 1800)


def ep_scout(q):
    d = dict(_scout_board())
    d["rows"] = d.pop("scout")[:max(1, min(int(q.get("n", 20)), 20))]
    d.pop("drops", None)
    d.pop("drops_rule", None)
    return d


def ep_drops(q):
    """Best drops = mt.drops (ONE implementation): breadth panic state + ranked 1-day drops above the 200d average."""
    from mt import drops
    top = max(1, min(int(q.get("top", drops.K)), drops.K))
    d = cached(("drops", top), lambda: drops.compute(top=top), 1800)
    return {"rows": d["rows"], "state": d["state"], "breadth_panic": d["breadth_panic"], "universe_n": d["universe_n"], "tag": "UNPROVEN",
            "evidence": d["evidence"], "rule": drops.RULE, "as_of": d["asof"], "universe": d["universe"], "warnings": d["warnings"], "source": d["source"]}


def ep_tradecheck(q):
    """Pre-trade checklist for a hand-placed order (mt.app.tradecheck). A typed price is used as typed (invalid means FAIL); a blank one falls
    back to the last quote. Account and positions come from the holdings file; with no file, positions are unknown (the S1 placeholder is not counted
    as conviction holdings, but its QQQ/QLD value is the S1 sleeve line). side=buy|sell (default buy); recent_sales is a JSON list of
    {symbol, date, loss} (or a list) for the wash-sale check."""
    from . import tradecheck as TC
    sym = (q.get("symbol") or "").strip().upper()
    typed_px = q.get("price") not in (None, "")
    px = TC._num(q.get("price"))
    warns = []
    if not typed_px and TC._symbol(sym):
        try:
            row = (ep_quote({"syms": sym}) or [{}])[0]
            px = TC._num(row.get("price"))
            if row.get("stale") or any(w.startswith(("STALE:", "last trade ")) for w in row.get("warnings") or []):
                warns.append(f"Stale quote for {sym}: enter a current price")
                px = None
            elif px is None:
                warns.append(f"no live price for {sym}: enter one")
        except (MTError, OSError, KeyError, TypeError, IndexError) as e:
            warns.append(f"price lookup failed: {e}")
    holdings, hold_acct, pv, s1_usd = None, None, {}, None
    try:
        pv = ep_positions({})
        rows = pv.get("positions") or []
        s1_usd = sum(TC._num(r.get("value")) or 0.0 for r in rows if r.get("symbol") in TC.S1_SYMS)
        if (pv.get("holdings") or {}).get("origin") not in (None, "s1-default"):   # a real holdings file
            holdings = [{"symbol": r.get("symbol"), "value": r.get("value"), "shares": r.get("shares"), "cost": r.get("cost")} for r in rows]
        hold_acct = _account(pv)
    except (MTError, OSError, KeyError, TypeError) as e:
        warns.append(f"holdings unavailable: {e}")
    recent = q.get("recent_sales")
    if isinstance(recent, str) and recent.strip():
        try:
            recent = json.loads(recent)
        except ValueError:
            warns.append("recent_sales is not valid JSON: ignored")
            recent = None
    typed_acct = TC._num(q.get("account_usd") or q.get("account"))
    acct, src = TC.resolve_account(typed_acct, hold_acct)
    if typed_acct and hold_acct and typed_acct != hold_acct:
        warns.append(f"account_usd {typed_acct:,.0f} not used: the holdings file sets the account size ({hold_acct:,.0f})")
    out = TC.check(sym, q.get("shares"), px, q.get("hold_days") if q.get("hold_days") not in (None, "") else None,
                   acct, holdings, q.get("stop_pct") if q.get("stop_pct") not in (None, "") else None,
                   side=q.get("side") or "buy", entry_date=q.get("entry_date"), trade_date=q.get("trade_date"),
                   cost_basis=q.get("cost_basis"), recent_sales=recent, s1_held_usd=s1_usd)
    if pv.get("stale") or any(w.lower().startswith("stale:") for w in pv.get("warnings") or []):
        warns.append("Stale holdings data: verify the account and positions before relying on this check")
        if out["overall"] == "PASS":
            out["overall"] = "WARN"
    out["price_source"] = ("param" if typed_px else "quote") if px is not None and px > 0 else None
    out["account_source"] = src
    out["warnings"] = warns + out["warnings"]
    out["source"] = "Trade check: arithmetic on your inputs, holdings file for account size and positions, Yahoo last price when no price is given"
    out["as_of"] = pv.get("as_of")
    out["tag"] = "CHECKLIST"
    return out


def ep_picks(q):
    from mt import predict as P
    from . import picks
    return cached(("picks",), lambda: P._py(picks.build()), 1800)


def ep_risk(q):
    from mt import predict as P
    from mt import risk
    sym = (q.get("sym") or "QQQ").upper()
    return cached(("risk", sym), lambda: P._py(risk.risk_report(sym)))


def ep_claude_sees(q):
    from . import mcp
    watch = [x for x in (q.get("watch") or "").upper().split(",") if x.strip()]
    return mcp.claude_sees(watch, (q.get("sym") or "QQQ").upper(), int(q.get("h", 21)))


def ep_models(q):
    from . import lab
    return lab.list_models()


def ep_backtest(q):
    from . import lab
    model = q.get("model")
    if not model:
        raise MTError("model required")
    sym = q.get("sym") or None
    start = int(q.get("start", 2000))
    cost = float(q.get("cost_bps", 5))
    cash = {"none": "zero", "off": "zero", "0": "zero", "false": "zero", "1": "tbill", "true": "tbill"}.get(q.get("cash", "tbill"), q.get("cash", "tbill"))
    tax = q.get("tax", "1") not in ("0", "false", "no")
    margin = float(q.get("margin_rate", lab.MARGIN_RATE))
    if cash not in ("tbill", "zero"):
        raise MTError("cash must be tbill or zero")
    if not 0 <= cost <= 500:
        raise MTError("cost_bps must be 0..500")
    mid, _, _, _, tkey = lab.resolve(model)
    f = lab.models_dir() / f"{mid}.py"
    ver = f.stat().st_mtime_ns if f.exists() else 0
    return cached(("bt", mid, ver, sym, start, cost, cash, tax, margin),
                  lambda: lab.run(model, sym, start, cost, cash, margin, tax))


def ep_robust(q):
    from . import lab
    from . import robust
    model = q.get("model")
    if not model:
        raise MTError("model required")
    sym = q.get("sym") or None
    start = int(q.get("start", 2000))
    cash = {"none": "zero", "off": "zero", "0": "zero", "false": "zero", "1": "tbill", "true": "tbill"}.get(q.get("cash", "tbill"), q.get("cash", "tbill"))
    if cash not in ("tbill", "zero"):
        raise MTError("cash must be tbill or zero")
    paths = min(int(q.get("paths", robust.DEFAULT_PATHS)), robust.MAX_PATHS)
    mid, _, _, _, _ = lab.resolve(model)
    f = lab.models_dir() / f"{mid}.py"
    ver = f.stat().st_mtime_ns if f.exists() else 0
    return cached(("robust", mid, ver, sym, start, cash, paths), lambda: robust.run(model, sym, start, cash, paths), 6 * 3600)


def ep_update(q):
    from . import updater
    return updater.status()


def ep_search(q):
    from . import company
    return {"results": company.search(q.get("q", ""), 8), "source": "Yahoo Finance search", "as_of": None}


def ep_company(q):
    from . import company
    sym = (q.get("sym") or "").upper()
    if not sym:
        raise MTError("sym required")
    return cached(("company", sym, q.get("peers", "1")), lambda: company.company(sym, q.get("peers", "1") != "0"), 6 * 3600)


def ep_globe_groups(q):
    from . import peers_table
    from . import company
    return {"industries": peers_table.industries(), "hubs": peers_table.hubs(), "world": company.world_summary(), "source": "curated lists", "as_of": "seed"}


def ep_globe_companies(q):
    from . import company
    rows = company.world_seed()
    reg = q.get("region", "")
    if reg:
        rows = [r for r in rows if r["region"] == reg.upper()]
    return {"companies": rows, "n": len(rows), "source": "hand-curated seed (tools/globe/build_globe.py)", "as_of": "seed",
            "warnings": ["Market caps are rounded approximations in $B written from memory, not live; HQ is city-level."]}


def ep_globe_links(q):
    """Precomputed sourced links (tools/globe/build_links.py). Read once, cached; missing file -> empty set, never invented links."""
    import json as _j
    from pathlib import Path
    f = Path(__file__).parent / "data" / "globe_links.json"
    def load():
        try:
            return _j.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"supply": [], "peers": [], "named": {}, "filings": {}, "stats": {}, "note": "links file not built yet (python tools/globe/build_links.py)"}
    try:
        info = f.stat()
        version = (info.st_mtime_ns, info.st_size, info.st_ino)
    except OSError:
        version = None
    return cached(("globelinks", version), load, 3600)


def ep_globe_batch(q):
    from . import company
    kind, key = q.get("kind", ""), q.get("key", "")
    if kind not in ("industry", "hub") or not key:
        raise MTError("kind (industry|hub) and key required")
    return cached(("gbatch", kind, key), lambda: company.batch(kind, key), 6 * 3600)


def post_update(body):
    from . import updater
    return updater.start()


GET_ROUTES = {"/api/update": ep_update, "/api/search": ep_search, "/api/globe/groups": ep_globe_groups, "/api/globe/companies": ep_globe_companies, "/api/globe/batch": ep_globe_batch, "/api/globe/links": ep_globe_links, "/api/company": ep_company, "/api/health": ep_health, "/api/quote": ep_quote, "/api/bars": ep_bars, "/api/s1": ep_s1,
              "/api/positions": ep_positions, "/api/forecast": ep_forecast, "/api/scout": ep_scout, "/api/drops": ep_drops, "/api/tradecheck": ep_tradecheck, "/api/picks": ep_picks,
              "/api/models": ep_models, "/api/backtest": ep_backtest, "/api/robust": ep_robust,
              "/api/scorecard": ep_scorecard, "/api/scorecard_bt": ep_scorecard_bt, "/api/forward": ep_forward, "/api/next": ep_next,
              "/api/calendar": ep_calendar, "/api/claude_sees": ep_claude_sees,
              "/api/macro": ep_macro, "/api/sectors": ep_sectors, "/api/news": ep_news, "/api/flows": ep_flows, "/api/movers": ep_movers}


def envelope(data):
    env = {"ok": True, "data": data, "warnings": [], "source": None, "as_of": None}
    if getattr(_tl, "stale", False) or (isinstance(data, dict) and data.get("stale")):
        _tl.stale = False
        env["stale"] = True
    if isinstance(data, dict):
        env["warnings"] = [w for w in (data.get("warnings") or []) if isinstance(w, str)]
        env["source"] = data.get("source")
        env["as_of"] = data.get("as_of")
    return env


def dispatch_get(path, q):
    fn = GET_ROUTES.get(path)
    if fn is None:
        return None
    return fn(q)


_GZ_TYPES = {"text/html", "text/css", "application/javascript", "text/javascript", "application/json", "image/svg+xml", "text/plain"}
_STATIC_CACHE = {}   # Path -> ((mtime_ns, size), raw bytes, gzip bytes|None, etag): static files are read and compressed once


def _encode_json(obj):
    # Bars and bundled data are already ordinary JSON. Only numerical endpoints
    # may need the model engine's array and nonfinite value conversion.
    try:
        return json.dumps(obj, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError):
        from mt import predict as P
        return json.dumps(P._py(obj), default=str, allow_nan=False).encode("utf-8")


def _wire_json(obj):
    body = _encode_json(obj)
    return body, '"' + hashlib.sha1(body).hexdigest()[:20] + '"'


_links_lock = threading.Lock()
_links_wire = None


def _encoded_links(env):
    """One immutable, bundled graph. File version/TTL changes replace the source object."""
    global _links_wire
    data = env["data"]
    with _links_lock:
        if _links_wire is None or _links_wire[0] is not data:
            body, tag = _wire_json(env)
            gz = gzip.compress(body, 5, mtime=0) if len(body) > 1024 else None
            _links_wire = (data, (body, tag, gz))
        return _links_wire[1]


class Handler(BaseHTTPRequestHandler):
    # Send small loopback responses without waiting for an ACK on the headers.
    disable_nagle_algorithm = True
    server_version = "Mosaic"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        if os.environ.get("MOSAIC_APP_LOG"):
            sys.stderr.write("app: " + fmt % a + "\n")

    # --- plumbing
    def _send(self, code, body, ctype, extra=None, gz=None):
        """gz: precompressed gzip body for the same content (static files); else JSON/text over 1 KB is compressed here."""
        extra = dict(extra or {})
        if (self.headers.get("Accept-Encoding") or "").find("gzip") >= 0 and ctype.split(";")[0] in _GZ_TYPES and (gz or len(body) > 1024):
            body = gz or gzip.compress(body, 5, mtime=0)
            extra["Content-Encoding"] = "gzip"
        if ctype.split(";")[0] in _GZ_TYPES:
            extra["Vary"] = "Accept-Encoding"
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if "Cache-Control" not in extra:
            self.send_header("Cache-Control", "no-store")
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        body = _encode_json(obj)
        self._send(code, body, "application/json; charset=utf-8")

    def _json_etag(self, obj, *, links=False):
        """API GET: ETag + 'no-cache' so the client revalidates each time and a 304 skips the body (the data is cached in-process anyway)."""
        if links:
            body, tag, gz = _encoded_links(obj)
        else:
            body, tag = _wire_json(obj)
            gz = None
        hdr = {"ETag": tag, "Cache-Control": "private, no-cache"}
        if tag in [t.strip() for t in (self.headers.get("If-None-Match") or "").split(",")]:
            self.send_response(304)
            for k, v in hdr.items():
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send(200, body, "application/json; charset=utf-8", hdr, gz=gz)

    def _err(self, msg, code=200):
        self._json({"ok": False, "error": str(msg)}, code)

    def _origins(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host_ok(self):
        return (self.headers.get("Host") or "") in self._origins()

    # --- verbs
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self._host_ok():
                return self._err("bad Host header", 403)
            u = urlparse(self.path)
            if u.path.startswith("/api/"):
                q = {k: v[-1] for k, v in parse_qs(u.query).items()}
                try:
                    data = dispatch_get(u.path, q)
                except Exception as e:  # noqa: BLE001  app errors never become a traceback page
                    return self._err(_msg(e))
                if data is None:
                    return self._err("unknown endpoint", 404)
                env = envelope(data)
                if u.path in ("/api/update", "/api/health", "/api/tradecheck") or env.get("stale"):
                    return self._json(env)
                return self._json_etag(env, links=u.path == "/api/globe/links")
            return self._static(u.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            try:
                self._err(_msg(e))
            except Exception:  # noqa: BLE001
                pass

    def do_POST(self):
        try:
            if not self._host_ok():
                return self._err("bad Host header", 403)
            if self.headers.get("X-Mosaic") != "1":
                return self._err("missing X-Mosaic header", 403)
            origin = self.headers.get("Origin")
            if origin is not None and origin not in {"http://" + h for h in self._origins()}:
                return self._err("bad Origin", 403)
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                return self._err("body too large", 413)
            raw = self.rfile.read(n) if n else b""
            if u.path != "/api/update":
                return self._err("unknown endpoint", 404)
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
                return self._json(envelope(post_update(body)))
            except Exception as e:  # noqa: BLE001
                return self._err(_msg(e))
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _static(self, path):
        rel = unquote(path).lstrip("/") or "index.html"
        # STATIC is already resolved. Resolve each requested path and check
        # its boundary before consulting the cache, including directory indexes.
        try:
            f = (STATIC / rel).resolve()
            f.relative_to(STATIC)
            st = f.stat()
            if stat.S_ISDIR(st.st_mode):
                f = (f / "index.html").resolve()
                f.relative_to(STATIC)
                st = f.stat()
            if not stat.S_ISREG(st.st_mode):
                return self._err("not found", 404)
        except (OSError, ValueError):
            if rel == "index.html":
                return self._send(404, b"Mosaic UI files are missing (mt/app/static/index.html)", "text/plain; charset=utf-8")
            return self._err("not found", 404)
        ext = f.suffix.lower()
        ctype = MIME.get(ext) or mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        ent = _STATIC_CACHE.get(f)
        if not ent or ent[0] != (st.st_mtime_ns, st.st_size):
            raw = f.read_bytes()
            tag = '"' + hashlib.sha1(raw).hexdigest()[:20] + '"'
            gz = gzip.compress(raw, 6, mtime=0) if ctype.split(";")[0] in _GZ_TYPES and len(raw) > 1024 else None
            ent = _STATIC_CACHE[f] = ((st.st_mtime_ns, st.st_size), raw, gz, tag)
        _, raw, gz, tag = ent
        # fonts never change under one name: long cache. Everything else revalidates with an ETag (304, no body), so an update is seen at once.
        cc = "no-store" if ext == ".html" else ("public, max-age=86400" if ext == ".woff2" else "no-cache")
        hdr = {"Cache-Control": cc, "ETag": tag}
        if tag in [t.strip() for t in (self.headers.get("If-None-Match") or "").split(",")]:
            self.send_response(304)
            for k, v in hdr.items():
                self.send_header(k, v)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self._send(200, raw, ctype, hdr, gz=gz)


def _msg(e):
    if isinstance(e, MTError):
        return str(e)
    if os.environ.get("MOSAIC_APP_DEBUG"):
        traceback.print_exc()
    return f"{type(e).__name__}: {e}"


def make_server(port=8765, host="127.0.0.1"):
    class _Srv(ThreadingHTTPServer):
        request_queue_size = 32
        if os.name == "nt":
            # Windows SO_REUSEADDR would let an older server keep answering.
            allow_reuse_address = False

    return _Srv((host, port), Handler)


# ---------------------------------------------------------------- window launcher
def _browser_candidates():
    if sys.platform == "darwin":
        base = "/Applications"
        return [f"{base}/{n}.app/Contents/MacOS/{n}" for n in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")]
    if os.name == "nt":
        out = []
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            root = os.environ.get(env)
            if root:
                out += [os.path.join(root, r) for r in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                                                       r"BraveSoftware\Brave-Browser\Application\brave.exe")]
        return out
    import shutil
    return [p for p in (shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                                                   "microsoft-edge", "brave-browser")) if p]


def launch_window(url):
    import webbrowser
    profile = paths.data_dir() / "app-profile"
    for exe in _browser_candidates():
        if os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1440,900"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    return webbrowser.open(url)


def _running_health(port):
    """The /api/health payload of a Mosaic app server already on this port, else None."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        d = d.get("data") if isinstance(d, dict) and isinstance(d.get("data"), dict) else d
        return d if isinstance(d, dict) and "version" in d else None
    except Exception:  # noqa: BLE001
        return None


def _running_observatory(port):
    """Confirm the existing local server has the actual Observatory document."""
    from http.client import HTTPConnection, HTTPException

    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request("GET", "/vnext/")
        response = conn.getresponse()
        return response.status == 200 and b'id="vnext-content"' in response.read(32768)
    except (HTTPException, OSError):
        return False
    finally:
        conn.close()


def _already_running(port):
    """True when a Mosaic app server already answers /api/health on this port."""
    return _running_health(port) is not None


AUTOLOG_EVERY = 6 * 3600
AUTOLOG_STATUS = {"last_run_utc": None, "new": 0, "have": 0, "errors": []}


def autolog_once(syms=None):
    """Append today's 21-day forecast for the tracked symbols to the forward ledger (idempotent per symbol/as_of/h).
    Runs inside the app so the forward record fills even when the daily scheduled job was never switched on."""
    from mt import predict as P
    from mt import launcher
    syms = syms or list(dict.fromkeys([*launcher.sched_symbols(), "QQQ", "QLD", "SPY"]))
    new = have = 0
    errs = []
    for s in syms:
        try:
            d = P.attach_iv(P.load_series(s), dict(P.METHOD))
            _, added = P.log_forecast(d, 21, dict(P.METHOD))
            new += bool(added)
            have += not added
        except Exception as e:  # one bad ticker or a network blip must not stop the rest
            errs.append(f"{s}: {e}")
    AUTOLOG_STATUS.update(last_run_utc=time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), new=new, have=have, errors=errs[:5])
    return AUTOLOG_STATUS


def _autolog_loop(delay=20):
    time.sleep(delay)   # let the window and first panels load first
    while True:
        try:
            autolog_once()
        except Exception:
            pass
        time.sleep(AUTOLOG_EVERY)


def prewarm():
    """Fill the in-process cache for the Overview and sibling views, concurrently, right after start (errors ignored: the page asks again)."""
    from concurrent.futures import ThreadPoolExecutor
    jobs = [ep_s1, ep_positions, ep_macro, ep_news, ep_sectors, ep_movers, ep_flows, ep_picks, ep_scout, ep_forward, ep_next, ep_scorecard]

    def run(fn):
        try:
            fn({})
        except Exception:  # noqa: BLE001
            pass
    with ThreadPoolExecutor(max_workers=6, thread_name_prefix="mosaic-prewarm") as ex:
        list(ex.map(run, jobs))


def serve(port=8765, open_window=True, browser=False, dry_run=False, vnext=False):
    """Open a local native window, falling back to a browser; Observatory remains opt-in."""
    started_build()   # pin the build this process loaded before any update can rewrite BUILD on disk
    from . import native
    entry = "/vnext/" if vnext else "/"
    if vnext and not (STATIC / "vnext" / "index.html").is_file():
        raise MTError("Observatory is not installed in this checkout. Use mt app for the classic terminal.")
    if dry_run:
        if vnext:
            print("dry-run: Observatory preview (/vnext/); classic remains the default")
        try:
            name, detail = native.backend()
            print(f"dry-run: native window via pywebview/{name} ({detail}); no browser would be used")
        except native.NativeUnavailable as e:
            print(f"dry-run: native window unavailable: {e}\ndry-run: would fall back to the browser --app window")
        return
    try:
        srv = make_server(port)
    except OSError as e:
        other = _running_health(port) if port else None
        if other is not None and builds_differ(other.get("build"), started_build()):
            print(f"An old Mosaic is still running on port {port} (build {other.get('build')}; this is build {started_build()}).\n"
                  "Quit it (tray icon, or Task Manager / Activity Monitor: end the python/pythonw process) and start Mosaic again.",
                  file=sys.stderr, flush=True)
            if sys.stderr is None:   # pythonw has no console: print is invisible, so fall through and open the old app, whose banner says Restart
                pass
            else:
                raise SystemExit(3)
        if other is not None:
            if vnext and not _running_observatory(port):
                raise MTError(f"The Mosaic server on port {port} has no Observatory preview. Quit that app or choose --port.")
            url = f"http://127.0.0.1:{port}{entry}"
            print(f"Mosaic app already running at {url}; opening a window to it.", flush=True)
            if open_window:
                if not browser:
                    try:
                        native.open_window(url, paths.data_dir() / "webview")
                        return
                    except native.NativeUnavailable as ne:
                        print(f"Native window unavailable: {ne}", flush=True)
                launch_window(url)
            return
        raise MTError(f"cannot bind 127.0.0.1:{port}: {e} (try --port)")
    url = f"http://127.0.0.1:{srv.server_address[1]}{entry}"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    if not vnext and os.environ.get("MT_NO_PREWARM") != "1":
        threading.Thread(target=prewarm, daemon=True, name="mosaic-prewarm").start()
    if not vnext and os.environ.get("MT_NO_AUTOLOG") != "1":
        threading.Thread(target=_autolog_loop, daemon=True, name="mosaic-autolog").start()
    try:
        if open_window and not browser:
            try:
                print("Mosaic starting (native window).", flush=True)
                native.open_window(url, paths.data_dir() / "webview")
                return   # window closed -> quit
            except native.NativeUnavailable as e:
                print(f"Native window unavailable: {e}. Falling back to the browser window.", flush=True)
        print(f"Mosaic app running at {url}  (close this window or press Ctrl-C to quit)", flush=True)
        if open_window:
            launch_window(url)
        while t.is_alive():
            t.join(1)
    except KeyboardInterrupt:
        pass
    finally:
        if t.is_alive():
            srv.shutdown()
        srv.server_close()
