"""Live-record helpers for the Mosaic app: tax lots, monthly scorecard, forward ledger score, held-symbol risk, calendar.
Pure functions (data injected) so every number is testable offline; server.py does the fetching and caching.
Honesty rules: nothing here predicts direction; the forward record shows n and says "too early" under 30 matured entries."""
import datetime as dt
import math

import numpy as np

from mt import positions as pos
from mt import predict as P
from mt.core import MTError

ST_RATE, LT_RATE = 0.2975, 0.2075          # VA + federal short / long term (same as lab.TAX_*)
LT_DAYS = 365                               # long-term when held MORE than 365 days
TAX_NOTE = "estimate: VA + federal 29.75% short / 20.75% long, per lot, losses shown as tax saved (assumes other gains to offset)"
MIN_FWD = 30


def _d(s):
    return dt.date.fromisoformat(str(s)[:10])


# ---------------------------------------------------------------- A2 tax lots
def lots_from_holdings(raw, default_date=pos.DEFAULT_ENTRY):
    """Raw holdings dict -> [{sym, shares, cost_usd, date}]. An explicit "lots" list wins (bad rows skipped);
    otherwise one lot per ticker from the plain format (cost = total USD per ticker, date = entry_date)."""
    raw = raw or {}
    out = []
    for x in raw.get("lots") or []:
        try:
            s, sh = str(x["sym"]).upper(), float(x["shares"])
            c = x.get("cost_usd", x.get("cost"))
            out.append({"sym": s, "shares": sh, "cost_usd": None if c is None else float(c), "date": _d(x["date"]).isoformat()})
        except (KeyError, TypeError, ValueError):
            continue
    if out:
        return out
    shares, cost, _, entry = pos._parse({k: v for k, v in raw.items() if k != "lots"})
    for s, sh in shares.items():
        out.append({"sym": s, "shares": float(sh), "cost_usd": cost.get(s), "date": entry or default_date})
    return out


def positions_input(raw):
    """Holdings dict for positions_view: plain share keys are used when present; otherwise they are derived from "lots"
    (shares and cost summed per ticker, entry_date = first lot date). The file format stays backward compatible."""
    raw = dict(raw or {})
    if not raw.get("lots"):
        return raw
    plain, _, _, _ = pos._parse({k: v for k, v in raw.items() if k != "lots"})
    if plain:
        return raw
    ls = lots_from_holdings(raw)
    cost = {}
    for lo in ls:
        raw[lo["sym"]] = raw.get(lo["sym"], 0) + lo["shares"]
        if lo["cost_usd"] is not None:
            cost[lo["sym"]] = cost.get(lo["sym"], 0.0) + lo["cost_usd"]
    raw["cost"] = {**cost, **(raw.get("cost") or {})}
    raw.setdefault("entry_date", min((lo["date"] for lo in ls), default=pos.DEFAULT_ENTRY))
    return raw


def lots_view(lots, last_px, today=None):
    """Per-lot value, unrealized P&L, holding period and the estimated tax if everything were sold today.
    last_px: {SYM: price}. tax < 0 means tax saved by realizing a loss."""
    today = today or dt.date.today()
    rows, warns = [], []
    for lo in lots:
        px = last_px.get(lo["sym"])
        held = (today - _d(lo["date"])).days
        if held < 0:
            warns.append(f"{lo['sym']} lot dated {lo['date']} is in the future; holding period shown as 0")
            held = 0
        lt = held > LT_DAYS
        val = lo["shares"] * px if px is not None else None
        c = lo["cost_usd"]
        gain = val - c if val is not None and c is not None else None
        rate = LT_RATE if lt else ST_RATE
        tax = gain * rate if gain is not None else None
        rows.append({"sym": lo["sym"], "shares": lo["shares"], "date": lo["date"], "cost_usd": pos._r(c), "last": pos._r(px, 4),
                     "value": pos._r(val), "pnl": pos._r(gain), "pnl_pct": pos._r((val / c - 1) * 100) if gain is not None and c else None,
                     "days_held": held, "term": "LT" if lt else "ST", "days_to_lt": 0 if lt else LT_DAYS + 1 - held,
                     "lt_date": (_d(lo["date"]) + dt.timedelta(days=LT_DAYS + 1)).isoformat(),
                     "tax": pos._r(tax), "tax_rate_pct": round(rate * 100, 2), "net": pos._r(val - tax) if tax is not None else None})
        if px is None:
            warns.append(f"{lo['sym']}: no price, lot value unknown")
        elif c is None:
            warns.append(f"{lo['sym']} lot {lo['date']}: no cost basis, tax not estimated")
    ok = [r for r in rows if r["tax"] is not None]
    tot = {"value": pos._r(sum(r["value"] for r in rows if r["value"] is not None)),
           "cost": pos._r(sum(r["cost_usd"] for r in ok)) if ok else None,
           "pnl": pos._r(sum(r["pnl"] for r in ok)) if ok else None,
           "tax": pos._r(sum(r["tax"] for r in ok)) if ok else None,
           "net": pos._r(sum(r["net"] for r in ok)) if ok else None,
           "complete": len(ok) == len(rows) and bool(rows)}
    nxt = [r for r in rows if r["term"] == "ST"]
    tot["next_lt_days"] = min(r["days_to_lt"] for r in nxt) if nxt else None
    tot["next_lt"] = min(nxt, key=lambda r: r["days_to_lt"])["lt_date"] if nxt else None
    return {"lots": rows, "totals": tot, "rates": {"short_pct": ST_RATE * 100, "long_pct": LT_RATE * 100}, "note": TAX_NOTE, "warnings": warns}


# ---------------------------------------------------------------- A3 scorecard
def _month_ends(pts):
    """[(date, value)] sorted -> {YYYY-MM: (last date, value)}."""
    out = {}
    for d, v in pts:
        out[d.strftime("%Y-%m")] = (d, v)
    return out


def live_scorecard(shares, cost_total, bars_map, entry, today=None):
    """Month by month since `entry`: position vs SPY (ES) vs QQQ (NQ), gap in points, cumulative.
    First month starts at the entry open (position: cost basis); later months start at the previous month-end close (adjusted)."""
    today = today or dt.date.today()
    warns = []
    ps = pos._pos_series(shares, bars_map, entry)
    if not ps:
        return {"entry": entry.isoformat(), "months": [], "summary": None, "warnings": ["no overlapping bars for the held symbols since entry"]}
    series, start = {"pos": ps}, {}
    for k in ("QQQ", "SPY"):
        bs = bars_map.get(k) or []
        pts = [(d, pos._px(b)) for d, b in sorted(pos._by_date(bs).items()) if d >= entry]
        _, o = pos._entry_open(bs, entry) if bs else (None, None)
        if not pts or o is None:
            warns.append(f"no {k} bars since entry")
            continue
        series[k], start[k] = pts, o
    if cost_total:
        start["pos"] = cost_total
    else:
        opens = [pos._entry_open(bars_map[s], entry)[1] for s in shares]
        start["pos"] = sum(sh * o for sh, o in zip(shares.values(), opens)) if all(opens) else ps[0][1]
        warns.append("no cost basis: position start = entry-day open")
    me = {k: _month_ends(v) for k, v in series.items()}
    prev = dict(start)
    last_bar = ps[-1][0]
    rows = []
    for m in sorted(me["pos"]):
        r = {"month": m, "partial": m == last_bar.strftime("%Y-%m") and m == today.strftime("%Y-%m"), "through": me["pos"][m][0].isoformat()}
        for k, key in (("pos", "pos_pct"), ("SPY", "spy_pct"), ("QQQ", "qqq_pct")):
            if k in me and m in me[k] and k in prev:
                v = me[k][m][1]
                r[key] = round((v / prev[k] - 1) * 100, 2)
                r["cum_" + key] = round((v / start[k] - 1) * 100, 2)
                prev[k] = v
            else:
                r[key] = r["cum_" + key] = None
        for k in ("spy", "qqq"):
            a, b, ca, cb = r["pos_pct"], r[k + "_pct"], r["cum_pos_pct"], r["cum_" + k + "_pct"]
            r[f"gap_{k}_pt"] = round(a - b, 2) if a is not None and b is not None else None
            r[f"cum_gap_{k}_pt"] = round(ca - cb, 2) if ca is not None and cb is not None else None
        rows.append(r)
    done = [r for r in rows if not r["partial"]]
    lastr = rows[-1]
    summ = {"months": len(rows), "closed_months": len(done), "through": last_bar.isoformat(),
            **{k: lastr[k] for k in ("cum_pos_pct", "cum_spy_pct", "cum_qqq_pct", "cum_gap_spy_pt", "cum_gap_qqq_pt")}}
    if len(done) < 6:
        warns.append(f"{len(done)} closed month(s) of live record: far too few to say anything about skill")
    return {"entry": entry.isoformat(), "months": rows, "summary": summ, "warnings": warns}


def monthly_returns(series, months):
    """Calendar-month returns (%) of series['adj'] from month-end to month-end for the given YYYY-MM list; None where unknown.
    The first month needs a prior bar; months before the series starts give None."""
    d = series["dates"].astype("datetime64[D]")
    mk = d.astype("datetime64[M]")
    out = []
    for m in months:
        i = np.flatnonzero(mk == np.datetime64(m))
        if not len(i) or i[0] < 1:
            out.append(None)
            continue
        out.append(float((series["adj"][i[-1]] / series["adj"][i[0] - 1] - 1) * 100))
    return out


def backtest_monthly_stats(months, strat, qqq, spy):
    """S1 backtest monthly context: gap vs QQQ and vs SPY per month, average gap, % months ahead, worst month."""
    def stat(bench):
        gaps = [(m, s - b) for m, s, b in zip(months, strat, bench) if b is not None and np.isfinite(b)]
        if not gaps:
            return None
        g = np.array([x[1] for x in gaps])
        w = int(np.argmin(g))
        return {"n": len(gaps), "avg_gap_pt": round(float(g.mean()), 3), "median_gap_pt": round(float(np.median(g)), 3),
                "pct_ahead": round(float((g > 0).mean() * 100), 1), "worst_month": gaps[w][0], "worst_gap_pt": round(float(g[w]), 2),
                "best_month": gaps[int(np.argmax(g))][0], "best_gap_pt": round(float(g.max()), 2)}
    return {"vs_qqq": stat(qqq), "vs_spy": stat(spy)}


# ---------------------------------------------------------------- B1 forward record
def wilson(k, n, z=1.96):
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round((c - h) * 100, 1), round((c + h) * 100, 1)]


def forward_record(entries, series_by_sym):
    """Score the forecast ledger against realized closes (mt.predict.score_ledger): band hit-rates and P(up) Brier vs the 0.5 coin."""
    sc = P.score_ledger(entries, series_by_sym)
    rows, n = sc["rows"], sc["n_matured"]
    out = {"n_logged": len(entries), "n_matured": n, "n_pending": sc["n_pending"], "min_n": MIN_FWD, "too_early": n < MIN_FWD,
           "label": f"n < {MIN_FWD}: too early to conclude" if n < MIN_FWD else f"n = {n}",
           "pending": sc["pending"][:12], "symbols": sorted({e["symbol"] for e in entries}),
           "first_as_of": min((e["as_of"] for e in entries), default=None), "last_as_of": max((e["as_of"] for e in entries), default=None),
           "distinct_origins": len({(e["symbol"], e["as_of"]) for e in entries}), "warnings": []}
    if n:
        k90, k50 = sum(r["in90"] for r in rows), sum(r["in50"] for r in rows)
        up = np.array([r["realized_pct"] > 0 for r in rows], float)
        bm = float(np.mean([r["brier_model"] for r in rows]))
        bh = float(np.mean((0.5 - up) ** 2))
        out.update({"hit90": {"k": int(k90), "n": n, "pct": round(k90 / n * 100, 1), "ci95": wilson(k90, n)},
                    "hit50": {"k": int(k50), "n": n, "pct": round(k50 / n * 100, 1), "ci95": wilson(k50, n)},
                    "brier": {"model": round(bm, 4), "coin": round(bh, 4), "base_rate": round(sc["brier_base"], 4),
                              "skill_vs_coin_pct": round((1 - bm / bh) * 100, 1) if bh > 0 else None},
                    "pinball_skill_pct": round(sc["pinball_skill_pct"], 1), "up_share_pct": round(float(up.mean() * 100), 1)})
        out.update(_fwd_extras(rows, entries, n, k90, k50))
        out["warnings"].append("matured forecasts of one symbol overlap in time and are not independent; the effective n is smaller")
        if n < MIN_FWD:
            out["warnings"].append(f"n = {n}: hit-rates this small are noise (a 90% band misses twice in ten by chance fairly often)")
    elif entries:
        out["warnings"].append("no logged forecast has matured yet (needs h trading bars after as_of)")
    else:
        out["warnings"].append("forecast ledger is empty: the app logs a 21-day forecast for QQQ, QLD, SPY and your holdings about 20 s after it opens, then every 6 h")
    out.setdefault("by_week", [])
    out.setdefault("by_symbol", [])
    out["n_issued"], out["n_scored"], out["min_show"] = len(entries), n, MIN_SHOW
    out["issued_by_symbol"] = {s_: sum(1 for e in entries if e["symbol"] == s_) for s_ in out["symbols"]}
    try:
        out["first_scorable"] = min(str(np.busday_offset(e["as_of"], int(e["h"]), roll="forward")) for e in entries) if entries else None
    except (ValueError, KeyError, TypeError):
        out["first_scorable"] = None
    return out


MIN_SHOW = 10


def _band_word(k, n, nominal):
    """Word + sign: calibrated when the Wilson range holds the nominal rate, else too narrow (-) / too wide (+)."""
    lo, hi = wilson(k, n)
    if lo <= nominal <= hi:
        return {"word": "calibrated", "sign": "="}
    return {"word": "too narrow", "sign": "-"} if hi < nominal else {"word": "too wide", "sign": "+"}


def _fwd_extras(rows, entries, n, k90, k50):
    """Band words, per-symbol and by-issue-week hit rates, mean pinball. Ledger-only: QLIKE is not recorded there, so it is not reported."""
    def agg(rs):
        m = len(rs)
        a, b = sum(r["in90"] for r in rs), sum(r["in50"] for r in rs)
        return {"n": m, "hit90_pct": round(a / m * 100, 1), "hit50_pct": round(b / m * 100, 1), "hit90_ci95": wilson(a, m), "hit50_ci95": wilson(b, m)}
    wk = {}
    for r in rows:
        d = np.datetime64(r["as_of"], "D")
        wk.setdefault(str(d - ((d.astype(int) + 3) % 7)), []).append(r)  # Monday of the issue week
    by_sym = {}
    for r in rows:
        by_sym.setdefault(r["symbol"], []).append(r)
    return {"hit90_word": _band_word(k90, n, 90), "hit50_word": _band_word(k50, n, 50),
            "pinball_mean": round(float(np.mean([r["pinball_model"] for r in rows])), 5),
            "by_symbol": [{"symbol": s_, **agg(v)} for s_, v in sorted(by_sym.items())],
            "by_week": [{"week": w, **agg(v)} for w, v in sorted(wk.items())]}


# ---------------------------------------------------------------- B2 held-symbol risk
def portfolio_series(series_by_sym, values):
    """Daily-rebalanced portfolio at today's weights, as a series dict (adj and close = index level). Common dates only."""
    syms = [s for s in values if values[s] and s in series_by_sym]
    if not syms:
        raise MTError("no held symbols with history")
    common = None
    for s in syms:
        ds = set(series_by_sym[s]["dates"].astype("datetime64[D]").tolist())
        common = ds if common is None else common & ds
    dates = np.array(sorted(common), dtype="datetime64[D]")
    if len(dates) < 600:
        raise MTError(f"portfolio history too short ({len(dates)} common bars)")
    tot = sum(values[s] for s in syms)
    r = np.zeros(len(dates) - 1)
    for s in syms:
        d = series_by_sym[s]
        a = d["adj"][np.searchsorted(d["dates"].astype("datetime64[D]"), dates)]
        r += values[s] / tot * (a[1:] / a[:-1] - 1.0)
    out = P.make_series(dates, 100.0 * np.r_[1.0, np.cumprod(1.0 + r)], symbol="PORTFOLIO")
    out["warnings"] = ["portfolio = today's weights rebalanced daily, history from " + str(dates[0]) + ": "
                       + ", ".join(f"{s} {values[s] / tot * 100:.0f}%" for s in syms)]
    return out


def held_risk_row(label, rep):
    """Compact row from mt.risk.risk_report: drawdown odds, vol regime, sizing hint, tested tags. No direction."""
    c, rg, sz = rep.get("cells") or {}, rep.get("regime") or {}, rep.get("sizing") or {}
    p = lambda k: (c.get(k) or {}).get("p")  # noqa: E731
    return {"label": label, "symbol": rep.get("symbol"), "as_of": rep.get("as_of"), "vol_ann_pct": rep.get("vol_ann_pct"),
            "p21_5": p("21d_5pct"), "p21_10": p("21d_10pct"), "base21_10": (c.get("21d_10pct") or {}).get("base"),
            "p63_10": p("63d_10pct"), "p63_20": p("63d_20pct"),
            "regime": rg.get("label"), "regime_pct": rg.get("percentile"), "regime_tag": rg.get("tag"),
            "sizing": {"scale": sz.get("scale"), "text": sz.get("text"), "tag": sz.get("tag"), "capped": sz.get("capped")},
            "prob_tag": (rep.get("tags") or {}).get("probability"), "warnings": [w for w in rep.get("warnings", []) if not w.startswith("NO-EDGE")]}


# ---------------------------------------------------------------- B4 calendar
def calendar_events(frm, to, ics_events=(), fed_events=(), earnings=(), earn_est=None, min_importance="medium"):
    """Merge macro events (macro.parse_ics / parse_fed_calendar output) and earnings dates into one dated list inside [frm, to]."""
    from mt import macro
    need = macro.LEVEL[min_importance]
    f, t = frm.isoformat(), to.isoformat()
    seen, out = set(), []
    for it in list(ics_events) + list(fed_events):
        if not f <= it["date"] <= t:
            continue
        imp = macro.importance(it["title"])
        if macro.LEVEL[imp] < need or (it["date"], it["title"]) in seen:
            continue
        seen.add((it["date"], it["title"]))
        out.append({"date": it["date"], "kind": "macro", "title": it["title"], "time_et": it.get("time_et"), "importance": imp, "source": it["source"]})
    for d in earnings:
        if f <= d <= t:
            out.append({"date": d, "kind": "earnings", "title": "Earnings release (8-K item 2.02)", "time_et": None, "importance": "high", "source": "SEC EDGAR"})
    if earn_est and f <= earn_est <= t:
        out.append({"date": earn_est, "kind": "earnings", "title": "Next earnings (estimated from filing cadence, not announced)", "time_et": None,
                    "importance": "high", "source": "SEC EDGAR (inferred)", "est": True})
    out.sort(key=lambda e: (e["date"], e["time_et"] or "99:99", e["title"]))
    return out
