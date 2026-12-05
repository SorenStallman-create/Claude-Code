"""mt read / mt brief: terse INTERPRETATION layer over the other mt modules. Explicit, inspectable rules only.

  mt read [SYMBOL] [--market] [--all] [--why] [--rules] [--json]
  mt brief [--all] [--why] [--json]        = mt read --market + top 3 calendar items of the next 7 days

No LLM calls, no hidden model: every bullet comes from a rule listed in RULES (`mt read --rules`) applied to data from
the other mt modules (in-process). Output is key:value lines, no prose, no advice. Every bullet carries an evidence GRADE:

  tested    our own walk-forward / bootstrap test shows an effect (grades are computed from the cached track record or
            a live measurement, never hard-coded). Today: volatility forecasts (QQQ), event-day move uplift.
  context   descriptive / regime facts and known mechanical relationships; no claim of predictive power
            (includes anything untested: COT percentiles, insider flow, breadth).
  no-edge   tested and nothing found (direction signals trend200 mom12_1 rsi2 curve volreg; direction of the forecast).

JSON (stable; UI consumers depend on it):
  {scope: 'market'|SYMBOL, headline, bullets: [{text, grade, area, source_cmd, evidence}], warnings, as_of, source,
   retrieved_utc}  + extras: as_of_by_source, hidden (bullets not shown), shown_all, calendar_top3 (brief only)
areas: risk | vol | rates | positioning | events | s1 | flow.   Honesty rule: no buy/sell words, no direction calls.

Event-day uplift (rule R-EVT): SPY |close-to-close return| on FOMC decision / CPI / jobs-report days minus the mean |return|
of non-event days within +-10 sessions, averaged over event days; iid bootstrap over events (95% CI, seed fixed).
Positioning test (rule R-COT, ONE pre-registered trial, counted in the predict trials ledger): ES asset-manager net
percentile (trailing 156 weeks, walk-forward) > 90 vs < 10 at week t -> SPY return from the first close after the Friday
release over the next 20 sessions, non-overlapping; statistic = mean(hi) - mean(lo), 95% iid bootstrap CI.
"""
import argparse
import datetime as dt
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import core
from . import paths
from .core import MTError, color, emit, get

SOURCE = ("Yahoo Finance, Treasury.gov, FRED, CFTC COT, BLS + Fed calendars, SEC EDGAR "
          "(in-process mt modules; explicit rules, no model)")
GRADES = ("tested", "context", "no-edge")
AREAS = ("risk", "vol", "rates", "positioning", "events", "s1", "flow")
BADGE = {"tested": "[TESTED]", "context": "[CONTEXT]", "no-edge": "[NO EDGE]"}
GREY = (156, 163, 175)
BADGE_RGB = {"tested": core.UP, "context": core.PURPLE, "no-edge": GREY}
DEFAULT_MAX = 7
MAX_TEXT = 110

DIRECTION_SIGNALS = ("trend200", "mom12_1", "rsi2", "curve", "volreg")
MEGA = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "AVGO", "TSLA"]
EVENT_YEARS = 5
UPLIFT_WINDOW = 10
UPLIFT_MIN_N = 20
POS = {"contract": "ES", "group": "AssetMgr", "win": 156, "hi": 90.0, "lo": 10.0, "h_weeks": 4, "h_days": 20,
       "n_boot": 5000, "seed": 17, "min_n": 8, "code": "13874A", "trial": "cot_es_am_ext_4w"}

RULES = [
    ("R-REGIME", "headline", "tag = RISK-OFF if S1 OUT or VIX pctile>=85; RISK-ON if S1 IN and VIX pctile<=60 and (HY OAS pctile<=60 or n/a); else MIXED", "context"),
    ("R-S1", "s1", "mosaic.compute_s1 levels; history = QQQ month-end dd vs trailing-12 max (n months, dd<=-20% count, 1m falls >= drop to exit)", "context"),
    ("R-VOL", "vol", "VIX pctile vs 10y closes; VRP = VIX - SPY 21d realized (ann); VRP pctile vs 10y", "context"),
    ("R-VOLFC", "vol", "predict.forecast 21d vol + walk-forward track record; grade tested iff track vol_skill (CI of QLIKE skill > 0)", "tested|context"),
    ("R-TAIL", "risk", "P(<=-10%), P(<=-20%) from predict.forecast; grade tested iff vol_skill AND p05-p95 coverage within 2se of 90%", "tested|context"),
    ("R-CURVE", "rates", "10Y level, 3m/1y change; 2s10s and 3m10y inversion state + run length (sign flips < 5 obs ignored); 10Y - 10y breakeven", "context"),
    ("R-EVT", "events", "high-importance calendar items next 7d; SPY |ret| uplift on past FOMC/CPI/NFP days vs +-10 session non-event days, bootstrap CI", "tested iff CI excludes 0 and n>=20, else context"),
    ("R-COT", "positioning", "COT 3y percentile for ES/NQ/10Y AM+LF; extreme = >90 or <10; prediction claim tested once (see module doc)", "context; test row tested|no-edge|context"),
    ("R-CRED", "risk", "HY OAS level + percentile over available FRED history", "context"),
    ("R-BREADTH", "risk", "watchlist (excl. ^ indices): share above 200d SMA; names within 5% of 52w low", "context"),
    ("R-FLOW", "flow", "Form 4 open-market P and S over 90d for 8 mega-caps, 10b5-1 share", "context"),
    ("R-DIR", "risk", "cached mt scorecard: direction signals pass counts vs 5% chance; tested only if a pass survives Bonferroni", "no-edge|tested"),
    ("R-HEALTH", "risk", "S1 data check, macro stale list, COT freshness, forecast STALE warnings, source fetch failures", "context"),
    ("R-TREND", "risk", "symbol: trend label from tech (px vs 50d/200d), 21d vs 63d vol ratio (>1.25 up, <0.8 down)", "context"),
    ("R-EARN", "events", "symbol: next earnings estimate = last 8-K item 2.02 + median gap of last <=4 gaps (inferred, not announced)", "context"),
    ("R-FUND", "flow", "symbol: revenue yoy latest quarter vs TTM (+-5pt = accel/decel); net margin vs year-ago quarter (+-2pt)", "context"),
]


# ===================================================================== helpers (pure)
def percentile_rank(vals, cur):
    """% of vals that are <= cur (same definition as mt cftc). vals should include cur."""
    vals = [v for v in vals if v is not None]
    if not vals or cur is None:
        return None
    return round(100.0 * sum(1 for v in vals if v <= cur) / len(vals), 1)


def pstr(p):
    return "p-" if p is None else f"p{p:.0f}"


def sg(x, d=1):
    return "-" if x is None else f"{x:+.{d}f}"


def mmdd(s):
    return (s or "")[5:10]


def _d(s):
    return dt.date.fromisoformat(s[:10])


def mk(text, grade, area, cmd, evidence, prio=50, hide=False):
    assert grade in GRADES and area in AREAS, (grade, area)
    return {"text": text, "grade": grade, "area": area, "source_cmd": cmd, "evidence": evidence,
            "_prio": prio, "_hide": hide}


def rolling_rv(ret, n=21):
    """Annualized realized vol (%) of the last n returns at each index (NaN before n)."""
    r = np.asarray(ret, float)
    out = np.full(len(r), np.nan)
    if len(r) < n:
        return out
    c1 = np.concatenate([[0.0], np.cumsum(r)])
    c2 = np.concatenate([[0.0], np.cumsum(r * r)])
    s1 = c1[n:] - c1[:-n]
    s2 = c2[n:] - c2[:-n]
    var = (s2 - s1 * s1 / n) / (n - 1)
    out[n - 1:] = np.sqrt(np.maximum(var, 0)) * math.sqrt(252) * 100
    return out


def vrp_stats(vix_dates, vix, spy_dates, spy_logret, cur_vix, window=2520, n=21):
    """VIX percentile, SPY realized vol and VRP (VIX - realized) with percentile vs the trailing window."""
    vix = np.asarray(vix, float)[-window:]
    p_vix = percentile_rank(list(vix) + ([cur_vix] if cur_vix not in vix else []), cur_vix)
    rv = rolling_rv(spy_logret, n)
    rd = {str(d): v for d, v in zip(np.asarray(spy_dates, "datetime64[D]"), rv) if not math.isnan(v)}
    series = []
    for d, v in zip(np.asarray(vix_dates, "datetime64[D]")[-window:], vix):
        r = rd.get(str(d))
        if r is not None:
            series.append(v - r)
    rv_now = float(rv[-1]) if len(rv) and not math.isnan(rv[-1]) else None
    vrp = None if rv_now is None else cur_vix - rv_now
    return {"vix": cur_vix, "vix_pctile": p_vix, "vix_n": len(vix), "vix_median": float(np.median(vix)),
            "rv21": rv_now, "vrp": vrp, "vrp_pctile": percentile_rank(series + [vrp], vrp) if vrp is not None and series else None,
            "vrp_median": float(np.median(series)) if series else None, "vrp_n": len(series)}


def inversion_state(pts, min_run=5):
    """pts [(date, value)] ascending. Inverted = value < 0. Interior sign runs shorter than min_run obs are merged
    into their neighbours (noise around zero). -> state of the final run + longest inverted run in the sample."""
    pts = [(d, v) for d, v in pts if v is not None]
    if not pts:
        return None
    runs = []
    for i, (_, v) in enumerate(pts):
        s = 1 if v < 0 else 0
        if runs and runs[-1][0] == s:
            runs[-1][2] = i
        else:
            runs.append([s, i, i])
    changed = True
    while changed:
        changed = False
        for k in range(1, len(runs) - 1):
            if runs[k][2] - runs[k][1] + 1 < min_run:
                runs[k - 1:k + 2] = [[runs[k - 1][0], runs[k - 1][1], runs[k + 1][2]]]
                changed = True
                break
    span = lambda r: (_d(pts[r[2]][0]) - _d(pts[r[1]][0])).days
    last = runs[-1]
    inv = [r for r in runs if r[0] == 1]
    longest = max(inv, key=span) if inv else None
    prev_inv_end = None
    if not last[0] and inv:
        prev_inv_end = pts[inv[-1][2]][0]
    return {"inverted": bool(last[0]), "value": pts[-1][1], "since": pts[last[1]][0], "days": span(last),
            "obs": last[2] - last[1] + 1, "from_sample_start": last[1] == 0, "last_inverted_end": prev_inv_end,
            "longest_inverted_days": span(longest) if longest else 0,
            "longest_inverted": [pts[longest[1]][0], pts[longest[2]][0]] if longest else None, "n_obs": len(pts)}


def event_uplift(dates, rets, groups, window=UPLIFT_WINDOW, n_boot=5000, seed=7, min_ctrl=5):
    """Mean |ret| (pct) on event days minus mean |ret| of non-event days within +-window sessions, per event, averaged.
    groups {name: iterable of 'YYYY-MM-DD'}. Control days exclude ALL event days. iid bootstrap over events.
    -> {name: {n, event_abs_pct, control_abs_pct, uplift_pct, ci_pct, ci_excludes_zero}, 'ALL': ...}"""
    dates = np.asarray(dates, dtype="datetime64[D]")
    a = np.abs(np.asarray(rets, float)) * 100.0
    sets = {k: np.array(sorted(set(v)), dtype="datetime64[D]") for k, v in groups.items()}
    union = np.unique(np.concatenate(list(sets.values()))) if sets else np.array([], "datetime64[D]")
    is_ev = np.isin(dates, union)
    out = {}
    for name, ev in list(sets.items()) + [("ALL", union)]:
        idx = np.where(np.isin(dates, ev))[0]
        ev_v, ct_v = [], []
        for i in idx:
            lo, hi = max(0, i - window), min(len(a), i + window + 1)
            m = ~is_ev[lo:hi]
            if m.sum() < min_ctrl:
                continue
            ev_v.append(a[i])
            ct_v.append(a[lo:hi][m].mean())
        n = len(ev_v)
        if n < 3:
            out[name] = {"n": n, "event_abs_pct": None, "control_abs_pct": None, "uplift_pct": None, "ci_pct": None,
                         "ci_excludes_zero": False}
            continue
        diffs = np.array(ev_v) - np.array(ct_v)
        rng = np.random.default_rng(seed)
        boots = diffs[rng.integers(0, n, (n_boot, n))].mean(1)
        ci = [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))]
        out[name] = {"n": n, "event_abs_pct": float(np.mean(ev_v)), "control_abs_pct": float(np.mean(ct_v)),
                     "uplift_pct": float(diffs.mean()), "ci_pct": ci, "ci_excludes_zero": bool(ci[0] > 0 or ci[1] < 0)}
    return out


def grade_event_uplift(res):
    return "tested" if res and res.get("n", 0) >= UPLIFT_MIN_N and res.get("ci_excludes_zero") else "context"


def grade_from_track(fc):
    """Grades from a `mt forecast --json` dict: {'vol','tail','direction','calibrated','cov90'}. Never hard-coded."""
    tr = (fc or {}).get("track_record") or {}
    warns = (fc or {}).get("warnings") or []
    cov90 = tr.get("coverage_90_pct")
    calibrated = cov90 is not None and not any(str(w).startswith("MISCALIBRATED: walk-forward p05-p95") for w in warns)
    vol = "tested" if tr.get("vol_skill") is True else "context"
    tail = "tested" if vol == "tested" and calibrated else "context"
    if not tr or tr.get("n") is None:
        direction = "context"
    else:
        direction = "tested" if tr.get("direction_edge") else "no-edge"
    return {"vol": vol, "tail": tail, "direction": direction, "calibrated": calibrated, "cov90": cov90}


def direction_summary(sc):
    """Per-signal pass counts from a (cached) scorecard dict; grade tested only if a pass survives Bonferroni."""
    if not sc or not sc.get("rows"):
        return None
    per, n, npass, nb = {}, 0, 0, 0
    for s in DIRECTION_SIGNALS:
        rows = [r for r in sc["rows"] if r.get("signal") == s]
        ps = [r for r in rows if r.get("verdict") == "PASS"]
        bonf = [r for r in ps if (r.get("p_bonferroni") if r.get("p_bonferroni") is not None else 1.0) < 0.05]
        per[s] = {"n": len(rows), "pass": len(ps), "bonf": len(bonf)}
        n, npass, nb = n + len(rows), npass + len(ps), nb + len(bonf)
    if n == 0:
        return None
    return {"per": per, "n": n, "pass": npass, "bonf": nb, "expected": round(n * 0.05, 1),
            "grade": "tested" if nb > 0 else "no-edge", "as_of": sc.get("as_of"), "ledger_trials": sc.get("ledger_trials")}


def s1_history_stats(me_closes, drop_pct):
    """QQQ month-end closes -> drawdown vs trailing-12 max per month, count of <=-20%, 1m falls >= |drop_pct|."""
    c = [float(x) for x in me_closes]
    dd = [c[i] / max(c[i - 11:i + 1]) - 1.0 for i in range(11, len(c))]
    rets = [c[i] / c[i - 1] - 1.0 for i in range(1, len(c))]
    thr = (drop_pct or 0) / 100.0
    return {"n_dd": len(dd), "n_dd_le_20": sum(1 for x in dd if x <= -0.20 + 1e-9), "worst_dd_pct": min(dd) * 100 if dd else None,
            "dd_now_pct": dd[-1] * 100 if dd else None,
            "dd_now_rank": percentile_rank(dd, dd[-1]) if dd else None,  # % of months with dd <= now (low = deeper than usual)
            "n_ret": len(rets), "n_fall_ge_drop": sum(1 for r in rets if thr < 0 and r <= thr), "drop_pct": drop_pct,
            "worst_1m_pct": min(rets) * 100 if rets else None}


def regime_tag(s1_state, vix_p, hy_p):
    if s1_state is None and vix_p is None:
        return "N/A"
    if s1_state == "OUT" or (vix_p is not None and vix_p >= 85):
        return "RISK-OFF"
    if s1_state == "IN" and vix_p is not None and vix_p <= 60 and (hy_p is None or hy_p <= 60):
        return "RISK-ON"
    return "MIXED"


def positioning_test(rep_dates, nets, px_dates, px, win=POS["win"], hi=POS["hi"], lo=POS["lo"], h_weeks=POS["h_weeks"],
                     h_days=POS["h_days"], n_boot=POS["n_boot"], seed=POS["seed"], min_n=POS["min_n"]):
    """Pre-registered walk-forward test. rep_dates ascending report (Tuesday) dates; nets net position per report.
    pct_t = share of the trailing `win` nets (incl. t) <= net_t. Entry = first px date strictly after report+3d (Friday
    release); exit = entry + h_days sessions; non-overlapping (>= h_weeks reports apart). Base = every h_weeks-th week.
    Statistic = mean(hi) - mean(lo) (pct pts) with iid bootstrap 95% CI."""
    rep = np.asarray(rep_dates, dtype="datetime64[D]")
    nets = np.asarray(nets, float)
    pxd = np.asarray(px_dates, dtype="datetime64[D]")
    px = np.asarray(px, float)
    ent = np.searchsorted(pxd, rep + np.timedelta64(3, "D"), side="right")
    ext = ent + h_days
    ok = ext < len(px)
    fwd = np.full(len(rep), np.nan)
    fwd[ok] = (px[ext[ok]] / px[ent[ok]] - 1.0) * 100.0
    n = len(rep)
    pct = np.full(n, np.nan)
    for t in range(win - 1, n):
        w = nets[t - win + 1:t + 1]
        pct[t] = 100.0 * np.sum(w <= nets[t]) / len(w)
    hi_r, lo_r, last = [], [], -10 ** 9
    for t in range(win - 1, n):
        if not ok[t] or t - last < h_weeks or math.isnan(pct[t]):
            continue
        if pct[t] > hi:
            hi_r.append(fwd[t]); last = t
        elif pct[t] < lo:
            lo_r.append(fwd[t]); last = t
    base = [fwd[t] for t in range(win - 1, n, h_weeks) if ok[t]]
    res = {"n_hi": len(hi_r), "n_lo": len(lo_r), "n_base": len(base), "hi_mean_pct": None, "lo_mean_pct": None,
           "base_mean_pct": None, "spread_pct": None, "ci_pct": None, "hi_vs_base": None, "lo_vs_base": None,
           "mde_pct": None, "verdict": "insufficient", "spec": dict(POS, win=win, hi=hi, lo=lo, h_weeks=h_weeks, h_days=h_days),
           "first_report": str(rep[win - 1]) if n >= win else None, "last_report": str(rep[-1]) if n else None}
    if len(hi_r) < min_n or len(lo_r) < min_n or len(base) < min_n:
        return res
    rng = np.random.default_rng(seed)
    bm = lambda x: np.asarray(x)[rng.integers(0, len(x), (n_boot, len(x)))].mean(1)
    mh, ml, mb = bm(hi_r), bm(lo_r), bm(base)
    ci = lambda v: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))]
    spread = mh - ml
    res.update({"hi_mean_pct": float(np.mean(hi_r)), "lo_mean_pct": float(np.mean(lo_r)), "base_mean_pct": float(np.mean(base)),
                "spread_pct": float(np.mean(hi_r) - np.mean(lo_r)), "ci_pct": ci(spread),
                "hi_vs_base": {"diff_pct": float(np.mean(hi_r) - np.mean(base)), "ci_pct": ci(mh - mb)},
                "lo_vs_base": {"diff_pct": float(np.mean(lo_r) - np.mean(base)), "ci_pct": ci(ml - mb)},
                "mde_pct": float(2.8 * np.std(spread))})
    res["verdict"] = "edge" if (res["ci_pct"][0] > 0 or res["ci_pct"][1] < 0) else "no-edge"
    return res


def next_earnings_estimate(dates, today):
    """dates: filing dates (str) of 8-K item 2.02, any order. Next ~ last + median of up to 4 most recent gaps."""
    ds = sorted({_d(x) for x in dates}, reverse=True)
    clean = []
    for d in ds:                     # drop duplicates within 10 days (same release, several filings)
        if not clean or (clean[-1] - d).days > 10:
            clean.append(d)
    if len(clean) < 3:
        return None
    gaps = sorted((clean[i] - clean[i + 1]).days for i in range(min(4, len(clean) - 1)))
    med = gaps[len(gaps) // 2] if len(gaps) % 2 else (gaps[len(gaps) // 2 - 1] + gaps[len(gaps) // 2]) / 2
    est = clean[0] + dt.timedelta(days=int(round(med)))
    return {"last": clean[0].isoformat(), "gap_days": int(round(med)), "n_gaps": len(gaps), "estimate": est.isoformat(),
            "overdue": est < today}


def fund_trend(f):
    """valuation-free: revenue growth acceleration and net-margin direction from `mt fund` output."""
    q = f.get("quarters") or []
    ttl, lq = f.get("revenue_yoy_pct"), f.get("latest_quarter_revenue_yoy_pct")
    growth = None
    if ttl is not None and lq is not None:
        growth = "accel" if lq - ttl > 5 else "decel" if lq - ttl < -5 else "steady"
    nm_now = nm_ago = margin = None
    if len(q) >= 5 and q[0].get("revenue") and q[4].get("revenue") and q[0].get("net_income") is not None and q[4].get("net_income") is not None:
        nm_now = q[0]["net_income"] / q[0]["revenue"] * 100
        nm_ago = q[4]["net_income"] / q[4]["revenue"] * 100
        margin = "exp" if nm_now - nm_ago > 2 else "contr" if nm_now - nm_ago < -2 else "flat"
    return {"rev_yoy_ttm": ttl, "rev_yoy_q": lq, "growth": growth, "nm_now": nm_now, "nm_ago": nm_ago, "margin": margin,
            "period_end": f.get("as_of")}


def aggregate_insider(summaries):
    """summaries: list of `mt insider --json` summary dicts -> pooled open-market P/S values (USD)."""
    acq = sum(s.get("open_mkt_buy_value") or 0 for s in summaries)
    disp = sum(s.get("open_mkt_sell_value") or 0 for s in summaries)
    plan = sum(s.get("open_mkt_sell_value_10b5_1") or 0 for s in summaries)
    return {"acq": acq, "disp": disp, "plan_share_pct": (plan / disp * 100) if disp else None,
            "names": len(summaries), "names_with_acq": sum(1 for s in summaries if (s.get("buy_count") or 0) > 0),
            "n_acq": sum(s.get("buy_count") or 0 for s in summaries), "n_disp": sum(s.get("sell_count") or 0 for s in summaries)}


def usd(x):
    a = abs(x)
    for div, s in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= div:
            return f"${x / div:.1f}{s}"
    return f"${x:.0f}"


# ---------------------------------------------------------------- calendar parsing (historical event dates)
def parse_bls_year(html):
    """BLS yearly schedule page -> {'CPI': [iso dates], 'NFP': [...]}."""
    out = {"CPI": [], "NFP": []}
    for m in re.finditer(r'<td class="date-cell"><p>([^<]+)</p></td>\s*<td class="time-cell"><p>[^<]*</p></td>\s*'
                         r'<td class="desc-cell"><p><strong>([^<]+)</strong>', html):
        title = m.group(2).strip()
        key = "CPI" if title == "Consumer Price Index" else "NFP" if title == "Employment Situation" else None
        if not key:
            continue
        try:
            out[key].append(dt.datetime.strptime(m.group(1).strip(), "%A, %B %d, %Y").date().isoformat())
        except ValueError:
            pass
    return out


_MON = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}


def parse_fomc_page(html):
    """Fed fomccalendars.htm -> sorted ISO decision dates (last day of each scheduled meeting), all years on the page."""
    out = []
    for panel in re.split(r'<div class="panel panel-default">', html):
        ym = re.search(r"(\d{4}) FOMC Meetings", panel)
        if not ym:
            continue
        year = int(ym.group(1))
        for m in re.finditer(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>\s*([^<]+?)\s*<', panel, re.S):
            months = [_MON.get(x.strip()[:3]) for x in m.group(1).split("/")]
            if re.search(r"notation|unscheduled|conference call", m.group(2), re.I):
                continue                      # notation votes / unscheduled calls are not scheduled decision days
            days = re.findall(r"\d+", m.group(2))
            if not months or None in months or not days:
                continue
            try:
                out.append(dt.date(year, months[-1], int(days[-1])).isoformat())
            except ValueError:
                pass
    return sorted(set(out))


# ===================================================================== gatherers (network; each returns plain dicts)
def _try(name, fn, *a, **k):
    try:
        return fn(*a, **k), []
    except Exception as e:  # noqa: BLE001 - partial reads beat none; reported as warnings
        return None, [f"{name}: {type(e).__name__}: {e}"[:170]]


def _cache_file(name):
    return core.CACHE_DIR / "read" / name


def _disk(name, ttl, fn):
    p = _cache_file(name)
    try:
        if p.exists() and time.time() - p.stat().st_mtime < ttl:
            return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    v = fn()
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        paths.atomic_write_text(p, json.dumps(v, default=str))
    except OSError:
        pass
    return v


def _series(sym):
    from . import predict
    return predict.load_series(sym)


def gather_s1():
    from . import mosaic
    d = mosaic.compute_s1()
    closes = d.pop("_closes")
    me = mosaic.month_ends(closes)
    d["stats"] = s1_history_stats([c for _, c in me], d["levels"]["drop_to_exit_pct"])
    d["stats"]["first_month"] = me[0][0].isoformat()
    return d


def gather_macro():
    from . import macro
    m = macro.macro_data()
    today = macro.now_utc().date()
    ten = next((y for y in m["yields"] if y["tenor"] == "10y"), None)
    other = {o["key"]: o for o in m.get("rates_other", [])}
    vix = next((x for x in m.get("markets", []) if x["key"] == "vix"), None)
    since = (today - dt.timedelta(days=2300)).isoformat()
    out = {"ten": ten, "vix": vix, "be10": other.get("breakeven_10y"), "hy": other.get("hy_oas"), "spreads": m.get("spreads", {}),
           "stale": m.get("stale", []), "warnings": m.get("warnings", []), "asof": m.get("asof")}
    h10, w1 = _try("FRED DGS10", macro.fred_series, "DGS10", (today - dt.timedelta(days=420)).isoformat())
    s2, w2 = _try("FRED T10Y2Y", macro.fred_series, "T10Y2Y", since)
    s3, w3 = _try("FRED T10Y3M", macro.fred_series, "T10Y3M", since)
    hy, w4 = _try("FRED BAMLH0A0HYM2", macro.fred_series, "BAMLH0A0HYM2")
    out["w"] = w1 + w2 + w3 + w4
    out["dgs10"], out["t10y2y"], out["t10y3m"], out["hy_hist"] = h10, s2, s3, hy
    return out


def derive_rates(mac):
    """macro gather -> rates facts (pure given gather output)."""
    ten = mac.get("ten")
    if not ten:
        return None
    asof, cur = ten["as_of"], ten["yield"]
    pts = mac.get("dgs10") or []
    ch = {}
    for lab, days in (("3m", 91), ("1y", 365)):
        tgt = (_d(asof) - dt.timedelta(days=days)).isoformat()
        prior = [(d, v) for d, v in pts if d <= tgt]
        ch[lab] = round((cur - prior[-1][1]) * 100, 0) if prior else None
    inv = {}
    for key, name in (("t10y2y", "2s10s"), ("t10y3m", "3m10y")):
        pts2 = list(mac.get(key) or [])
        sp = (mac.get("spreads") or {}).get("2s10s" if key == "t10y2y" else "3m10y")
        if sp and pts2 and sp["as_of"] > pts2[-1][0]:
            pts2.append((sp["as_of"], sp["bp"] / 100.0))
        st = inversion_state(pts2) if pts2 else None
        if st:
            st["bp"] = round(st["value"] * 100, 0)
        inv[name] = st
    be = mac.get("be10")
    return {"y10": cur, "asof": asof, "d3m_bp": ch["3m"], "d1y_bp": ch["1y"], "curve": inv,
            "be10": be["value"] if be else None, "real_proxy": round(cur - be["value"], 2) if be else None}


def fetch_event_dates(today, years=EVENT_YEARS):
    """Past+scheduled FOMC decision, CPI, NFP dates (ISO) from the Fed calendars page and BLS yearly schedules."""
    from . import macro
    groups = {"FOMC": set(), "CPI": set(), "NFP": set()}
    warns = []
    try:
        groups["FOMC"] |= set(parse_fomc_page(get("https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm", ttl=86400 * 3,
                                                   headers=macro.BLS_UA)))
    except MTError as e:
        warns.append(f"FOMC history unavailable: {e}")
    for y in range(today.year - years, today.year + 1):
        try:
            h = parse_bls_year(get(f"https://www.bls.gov/schedule/{y}/home.htm", ttl=86400 * (7 if y < today.year else 1),
                                   headers=macro.BLS_UA))
            for k in ("CPI", "NFP"):
                groups[k] |= set(h[k])
        except MTError as e:
            warns.append(f"BLS {y} schedule unavailable: {e}")
    try:
        for e in macro.parse_ics(get(macro.BLS_ICS, ttl=21600, headers=macro.BLS_UA)):
            if e["title"] == "Consumer Price Index":
                groups["CPI"].add(e["date"])
            elif e["title"] == "Employment Situation":
                groups["NFP"].add(e["date"])
    except MTError:
        pass
    return groups, warns


def gather_events(today):
    from . import macro
    cal = macro.cal_data(argparse.Namespace(days=7, importance="high"))
    out = {"upcoming": cal["events"], "cal_warnings": cal.get("warnings", []), "uplift": None, "w": [],
           "window": [cal["from"], cal["to"]]}
    groups, w = fetch_event_dates(today)
    out["w"] += w
    spy = _series("SPY")
    adj = np.asarray(spy["adj"], float)
    dates = np.asarray(spy["dates"], "datetime64[D]")
    cut = np.datetime64((today - dt.timedelta(days=int(EVENT_YEARS * 365.25))).isoformat())
    rets = adj[1:] / adj[:-1] - 1.0
    d1 = dates[1:]
    keep = d1 >= cut
    last = str(d1[-1])
    g = {k: {x for x in v if x <= last and x >= str(cut)} for k, v in groups.items()}
    res = event_uplift(d1[keep], rets[keep], g)
    res["window"] = [str(cut), last]
    out["uplift"] = res
    return out


def gather_forecast(sym, h=21):
    from . import predict
    d = _series(sym)
    track, w = _try(f"track record {sym}", predict.cached_eval, d, h)
    fc = predict._py(predict.forecast(d, h, track))
    fc["_cov90_ok"] = None
    if track:
        fc["_cov90_ok"] = bool(track.get("quantiles", {}).get("coverage_90", {}).get("within_2se", False))
    return fc


def gather_vol():
    from . import predict
    vix, spy = _series("^VIX"), _series("SPY")
    adj = np.asarray(spy["adj"], float)
    lr = np.log(adj[1:] / adj[:-1])
    cur, live = float(vix["close"][-1]), False
    try:
        from . import market
        q = market.quote_one("^VIX")
        if q.get("price") and q.get("market_state") in ("open", "pre", "post", "regular"):
            cur, live = float(q["price"]), True
    except MTError:
        pass
    return vrp_stats(vix["dates"], vix["close"], spy["dates"][1:], lr, cur) | {"last_close_date": str(vix["dates"][-1]), "live": live}


def gather_positioning(record=True):
    from . import flows, predict
    keys = [k for k in flows.KEY if k[0] in ("S&P 500 E-mini", "Nasdaq-100 E-mini", "UST 10Y")]
    with ThreadPoolExecutor(3) as ex:
        sums = list(ex.map(lambda k: flows._summ(*k), keys))
    short = {"S&P 500 E-mini": "ES", "Nasdaq-100 E-mini": "NQ", "UST 10Y": "10Y"}
    rows = []
    for s in sums:
        if s.get("error"):
            continue
        rows.append({"label": short[s["label"]], "date": s["date"], "n": s["pctile_n"],
                     "groups": {g["group"]: {"pctile": g["pctile_3y"], "net": g["net"]} for g in s["groups"]}})
    out = {"rows": rows, "test": None, "w": []}
    try:
        raw = flows._soda(flows.TFF, **{"$where": f"cftc_contract_market_code='{POS['code']}' AND report_date_as_yyyy_mm_dd>='2006-01-01'",
                                       "$order": "report_date_as_yyyy_mm_dd ASC", "$limit": 5000})
        h = flows._rows_to_hist(raw, flows.TFF)[::-1]
        spy = _series("SPY")
        t = positioning_test([x["date"] for x in h], [x["groups"][POS["group"]]["net"] for x in h], spy["dates"], spy["adj"])
        out["test"] = t
        if record and t["verdict"] != "insufficient":
            predict.record_trial({"timestamp": predict._now(), "signal": POS["trial"], "symbol": "SPY", "start": None, "cost_bps": 0,
                                  "cash": "n/a", "spread_pct": t["spread_pct"], "ci_pct": t["ci_pct"], "n_hi": t["n_hi"],
                                  "n_lo": t["n_lo"], "verdict": t["verdict"]})
    except (MTError, KeyError, ValueError) as e:
        out["w"].append(f"COT test: {type(e).__name__}: {e}"[:170])
    from . import flows as fl
    if rows:
        st = fl.cot_status(dt.date.fromisoformat(max(r["date"] for r in rows)))
        if st.get("warning"):
            out["w"].append(st["warning"])
    return out


def gather_breadth():
    from . import market
    wl = [s for s in market._load_watch() if not s.startswith("^")]

    def one(s):
        try:
            t = market.tech_one(s)
            q = market.quote_one(s)
            px, lo = q.get("price") or t["price"], q.get("wk52_low")
            return {"symbol": s, "above200": (t["sma200"] is not None and px > t["sma200"]) if t["sma200"] else None,
                    "near_low": (lo is not None and px <= lo * 1.05) if lo else None, "as_of": t["as_of"]}
        except MTError:
            return {"symbol": s, "above200": None, "near_low": None}
    with ThreadPoolExecutor(4) as ex:
        rows = list(ex.map(one, wl))
    return {"rows": rows}


def gather_flow():
    from . import sec

    def run():
        def one(t):
            try:
                return sec._insider_data(t, 5, 90, 40, False)["summary"]
            except MTError:
                return None
        with ThreadPoolExecutor(2) as ex:
            sm = [s for s in ex.map(one, MEGA) if s]
        return {"agg": aggregate_insider(sm), "asof": dt.date.today().isoformat()}
    return _disk("insider_mega_v1.json", 6 * 3600, run)


def cached_scorecard():
    """Newest cached `mt scorecard` result (never recomputes: that is a ~minute-long run). None if absent."""
    d = core.CACHE_DIR / "predict"
    try:
        fs = sorted(d.glob("scorecard-*.json"), key=lambda p: p.stat().st_mtime)
        if not fs:
            return None
        sc = json.loads(fs[-1].read_text(encoding="utf-8-sig"))
        return sc if sc.get("rows") else None
    except (OSError, ValueError):
        return None


def gather_market(now=None):
    """-> facts dict (JSON-serializable; also the offline-test fixture format)."""
    now = now or dt.datetime.now(dt.timezone.utc)
    today = now.astimezone().date()
    jobs = {"s1": gather_s1, "macro": gather_macro, "vol": gather_vol, "fcQQQ": lambda: gather_forecast("QQQ"),
            "fcSPY": lambda: gather_forecast("SPY"), "events": lambda: gather_events(today), "positioning": gather_positioning,
            "breadth": gather_breadth, "flow": gather_flow}
    facts, warns = {}, []
    with ThreadPoolExecutor(5) as ex:
        futs = {k: ex.submit(_try, k, fn) for k, fn in jobs.items()}
        for k, f in futs.items():
            v, w = f.result()
            facts[k] = v
            warns += w
    facts["scorecard"] = cached_scorecard()
    facts["fetch_warnings"] = warns
    facts["today"] = today.isoformat()
    facts["retrieved_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return facts


# ===================================================================== market bullets (pure given facts)
def health_issues(f):
    iss = []
    s1 = f.get("s1") or {}
    dc = s1.get("data_check") or {}
    if dc and dc.get("status") not in (None, "OK"):
        iss.append(f"S1 chk {dc.get('status')}")
    for w in s1.get("warnings") or []:
        iss.append(str(w)[:60])
    mac = f.get("macro") or {}
    if mac.get("stale"):
        iss.append("stale " + ",".join(str(x if isinstance(x, str) else x.get("series", x.get("key", "?"))) for x in mac["stale"])[:50])
    for w in (mac.get("warnings") or []) + (mac.get("w") or []):
        iss.append(str(w)[:70])
    for k in ("fcQQQ", "fcSPY"):
        for w in ((f.get(k) or {}).get("warnings") or []):
            if str(w).startswith("STALE"):
                iss.append(f"{k[2:]} {str(w)[:50]}")
    pos = f.get("positioning") or {}
    iss += [str(w)[:70] for w in pos.get("w", [])]
    ev = f.get("events") or {}
    iss += [str(w)[:70] for w in (ev.get("cal_warnings") or []) + (ev.get("w") or [])]
    iss += [str(w)[:90] for w in f.get("fetch_warnings") or []]
    return iss


def _forecast_bullets(sym, fc, prio_v, prio_t):
    if not fc:
        return []
    g = grade_from_track(fc)
    tr = fc.get("track_record") or {}
    q = fc["quantiles_pct"]
    cov = tr.get("coverage_90_pct")
    sk = tr.get("vol_skill_pct")
    skill = (f"skill {sk:+.0f}%" if g["vol"] == "tested" else "skill n.s.") if sk is not None else "skill n/a"
    v = mk(f"{sym} 21d vol {fc['vol_ann_pct']:.1f} | p05..p95 {q['p05']:+.1f}..{q['p95']:+.1f} | "
           f"cov90 {'-' if cov is None else format(cov, '.0f') + '%'} | {skill}",
           g["vol"], "vol", f"mt forecast {sym}",
           f"R-VOLFC n={tr.get('n')} {tr.get('first_origin')}..{tr.get('last_origin')} skill CI {sg((tr.get('vol_skill_ci_pct') or [None, None])[0])}.."
           f"{sg((tr.get('vol_skill_ci_pct') or [None, None])[1])} cov50 {tr.get('coverage_50_pct') and round(tr['coverage_50_pct'])}% "
           f"ewma {fc['vol_components']['ewma_ann_pct']} rv1y {fc['vol_components']['realized_1y_ann_pct']} as_of {fc['as_of']}", prio_v)
    cal = "ok" if g["calibrated"] else ("n/a" if cov is None else "narrow" if cov < 90 else "wide")
    t = mk(f"{sym} P(<=-10%) {fc['p_drop10_pct']:.1f}% P(<=-20%) {fc['p_drop20_pct']:.1f}% | band {cal}",
           g["tail"], "risk", f"mt forecast {sym}",
           f"R-TAIL n_windows={fc.get('n_hist') or fc.get('n_history_windows')} (~{(fc.get('n_history_windows') or 0) // 21} indep) P(up) {fc['p_up_pct']}% "
           f"base {fc['base_rate_up_pct']}% cov90 {cov} calibrated={g['calibrated']} vol_skill={tr.get('vol_skill')}", prio_t)
    return [v, t]


def _bases_txt(s1, line):
    """Distance to the S1 line on its two bases, from mosaic.line_bases (the single source the POS tab and `mt pos` also use):
    `LIVE -9.56% CLOSE -11.95%`, or `CLOSE=LIVE -11.95%` when they are the same price. Fall (exit) / rise (re-entry) needed."""
    from . import mosaic
    b = mosaic.line_bases(s1, line)
    if b["same"]:
        return f"CLOSE=LIVE {b['close']['fall_pct']:+.2f}%"
    return f"LIVE {b['live']['fall_pct']:+.2f}% CLOSE {b['close']['fall_pct']:+.2f}%"


def market_bullets(f, now_date=None):
    today = _d(f.get("today") or dt.date.today().isoformat())
    B = []
    s1 = f.get("s1")
    if s1:
        lv, nc, st = s1["levels"], s1["next_check"], s1.get("stats") or {}
        if s1["state"] == "IN":
            core_txt = f"exit {lv['exit_line']:.2f} {_bases_txt(s1, 'exit')}"
        else:
            core_txt = f"re-entry {lv['reentry_line']:.2f} {_bases_txt(s1, 'reentry')}"
        flags = (" prov" if s1.get("provisional") else "") + (f" asif {s1['state_asif']}" if s1.get("asif_differs") else "")
        near = abs(lv["drop_to_exit_pct"]) < 5 or nc["sessions"] <= 3
        B.append(mk(f"S1 {s1['state']}{flags} | {core_txt} | dd12m {lv['dd_pct']:+.1f}% | chk {mmdd(nc['date'])} {nc['sessions']}s",
                    "context", "s1", "mt s1",
                    f"R-S1 confirmed {s1['state_date']} bar {s1['as_of']} | n={st.get('n_dd')} month-ends since {st.get('first_month')}: dd<=-20% "
                    f"{st.get('n_dd_le_20')}x worst {sg(st.get('worst_dd_pct'))}% | 1m falls <= {lv['drop_to_exit_pct']:+.1f}%: "
                    f"{st.get('n_fall_ge_drop')}/{st.get('n_ret')} worst {sg(st.get('worst_1m_pct'))}% | chk {s1['data_check']['status'] if s1.get('data_check') else 'n/a'}",
                    125 if near else 100))
    v = f.get("vol")
    if v:
        B.append(mk(f"VIX {v['vix']:.1f} {pstr(v['vix_pctile'])} 10y | RV21 {'-' if v['rv21'] is None else format(v['rv21'], '.1f')} | "
                    f"VRP {sg(v['vrp'])} {pstr(v['vrp_pctile'])}", "context", "vol", "mt macro",
                    f"R-VOL n={v['vix_n']} closes median {v['vix_median']:.1f} | VRP=VIX-SPY rv21 n={v['vrp_n']} median {sg(v['vrp_median'])} "
                    f"| {'live' if v.get('live') else 'settled'} (last close {v.get('last_close_date')})", 80 + (10 if (v['vix_pctile'] or 0) >= 85 else 0)))
    for sym, key, pv, pt in (("QQQ", "fcQQQ", 90, 85), ("SPY", "fcSPY", 60, 55)):
        B += _forecast_bullets(sym, f.get(key), pv, pt)
    mac = f.get("macro")
    rt = derive_rates(mac) if mac else f.get("rates")
    if rt:
        def tok(name):
            c = (rt["curve"] or {}).get(name)
            if not c:
                return f"{name} -"
            run = ("INV " if c["inverted"] else "norm ") + (">" if c["from_sample_start"] else "") + f"{c['days']}d"
            return f"{name} {c['bp']:+.0f} {run}"
        B.append(mk(f"10Y {rt['y10']:.2f} d3m {sg(rt['d3m_bp'], 0)} d1y {sg(rt['d1y_bp'], 0)}bp | {tok('2s10s')} | {tok('3m10y')} | real~{'-' if rt['real_proxy'] is None else format(rt['real_proxy'], '.2f')}",
                    "context", "rates", "mt rates",
                    f"R-CURVE as_of {rt['asof']} | BE10 {rt['be10']} real=10Y-BE (proxy, not TIPS) | longest inv "
                    + "; ".join(f"{k} {c['longest_inverted_days']}d {c['longest_inverted'][0] if c['longest_inverted'] else '-'}.."
                                f"{c['longest_inverted'][1] if c['longest_inverted'] else '-'}" for k, c in (rt['curve'] or {}).items() if c)
                    + " | sign flips <5 obs ignored", 70))
    ev = f.get("events")
    if ev:
        lab = {"FOMC Meeting": "FOMC", "Consumer Price Index": "CPI", "Employment Situation": "NFP"}
        items = [e for e in ev["upcoming"] if e["title"] in lab or e["title"].startswith(("Gross Domestic", "Personal Income", "PCE"))]
        parts, seen = [], set()
        for e in items:
            nm = lab.get(e["title"], "GDP" if e["title"].startswith("Gross") else "PCE")
            if (nm, e["date"]) in seen:
                continue
            seen.add((nm, e["date"]))
            parts.append(f"{nm} {mmdd(e['date'])}" + (f" {e['time_et']}" if nm == "FOMC" and e.get("time_et") else ""))
        up = (ev.get("uplift") or {}).get("ALL")
        grade = grade_event_uplift(up)
        if up and up.get("uplift_pct") is not None:
            u = f"SPY |ret| {up['event_abs_pct']:.2f}% vs {up['control_abs_pct']:.2f}% CI {up['ci_pct'][0]:+.2f}..{up['ci_pct'][1]:+.2f} n={up['n']}"
        else:
            u = "SPY |ret| uplift n/a"
        soon = any(0 <= (_d(e["date"]) - today).days <= 2 for e in items)
        txt = (" | ".join(parts) if parts else "EVT none FOMC/CPI/NFP 7d") + " | " + u
        types = "; ".join(f"{k} {v['uplift_pct']:+.2f} n={v['n']} CI {v['ci_pct'][0]:+.2f}..{v['ci_pct'][1]:+.2f}"
                          for k, v in (ev.get("uplift") or {}).items() if k not in ("ALL", "window") and v.get("uplift_pct") is not None)
        B.append(mk(txt, grade, "events", "mt cal --days 7 --importance high",
                    f"R-EVT uplift pct pts vs +-{UPLIFT_WINDOW}-session non-event days; window {(ev.get('uplift') or {}).get('window')} | {types} | "
                    f"iid bootstrap 5000 seed 7; tested iff CI excl 0 and n>={UPLIFT_MIN_N}", 95 if soon and parts else (88 if parts else 40)))
    pos = f.get("positioning")
    if pos and pos.get("rows"):
        ab = {"AssetMgr": "AM", "LevFunds": "LF"}
        toks, ext = [], 0
        for r in pos["rows"]:
            gs = []
            for g, a in ab.items():
                p = (r["groups"].get(g) or {}).get("pctile")
                if p is None:
                    continue
                x = p > 90 or p < 10
                ext += x
                gs.append(f"{a} p{p:.0f}{'*' if x else ''}")
            toks.append(f"{r['label']} " + " ".join(gs))
        B.append(mk("COT " + " | ".join(toks), "context", "positioning", "mt cftc",
                    f"R-COT 3y pctile n={pos['rows'][0]['n']} wk; *=>90 or <10 ({ext}); report {pos['rows'][0]['date']}; prediction untested except ES AM row", 65 if ext else 40))
        t = pos.get("test")
        if t and t.get("verdict") != "insufficient" and t.get("spread_pct") is not None:
            gr = "tested" if t["verdict"] == "edge" else "no-edge"
            B.append(mk(f"COT ES AM>p90 {t['hi_mean_pct']:+.1f}% n={t['n_hi']} | <p10 {t['lo_mean_pct']:+.1f}% n={t['n_lo']} | "
                        f"SPY 4w diff {t['spread_pct']:+.1f} CI {t['ci_pct'][0]:+.1f}..{t['ci_pct'][1]:+.1f}",
                        gr, "positioning", "mt read --rules",
                        f"R-COT pre-registered 1 trial; base {t['base_mean_pct']:+.1f}% n={t['n_base']}; MDE~{t['mde_pct']:.1f}pt; "
                        f"{t['first_report']}..{t['last_report']}; entry 1st close after Fri release, +20 sessions, non-overlap; iid boot 5000",
                        62 if gr == "tested" else 30, hide=(gr != "tested")))
        elif t:
            B.append(mk(f"COT ES AM ext->SPY 4w | n_hi={t['n_hi']} n_lo={t['n_lo']} (<{POS['min_n']})", "context", "positioning", "mt read --rules",
                        "R-COT test underpowered; untested for prediction", 28, hide=True))
    mac = f.get("macro")
    if mac and mac.get("hy") and mac.get("hy_hist"):
        pts = mac["hy_hist"]
        vals = [v for _, v in pts]
        cur = mac["hy"]["value"]
        p = percentile_rank(vals + ([cur] if cur not in vals else []), cur)
        B.append(mk(f"HY OAS {cur:.2f} {pstr(p)} | d1d {sg(mac['hy'].get('chg_bp'), 0)}bp | n={len(vals)} since {pts[0][0][:7]}",
                    "context", "risk", "mt fred BAMLH0A0HYM2", f"R-CRED as_of {mac['hy']['as_of']}; FRED serves ~3y of this series; pctile over available window",
                    50 + (30 if (p or 0) >= 85 else 0)))
    br = f.get("breadth")
    if br and br.get("rows"):
        rows = br["rows"]
        a = [r for r in rows if r["above200"] is not None]
        nl = [r for r in rows if r["near_low"] is not None]
        B.append(mk(f"BREADTH >200d {sum(r['above200'] for r in a)}/{len(a)} | near 52wL {sum(r['near_low'] for r in nl)}/{len(nl)} | watchlist n={len(rows)}",
                    "context", "risk", "mt watch", "R-BREADTH watchlist ex ^indices; near low = within 5% of 52w low; not index breadth", 45))
    fl = (f.get("flow") or {}).get("agg")
    if fl:
        plan = "-" if fl["plan_share_pct"] is None else f"{fl['plan_share_pct']:.0f}%"
        B.append(mk(f"INSIDER 90d MEGA{fl['names']} acq {usd(fl['acq'])} ({fl['n_acq']}) disp {usd(fl['disp'])} ({fl['n_disp']}) | 10b5-1 {plan}",
                    "context", "flow", "mt insider NVDA --days 90",
                    f"R-FLOW Form 4 codes P/S only; untested as predictor; names with acq {fl['names_with_acq']}/{fl['names']}; {','.join(MEGA)}", 30))
    ds = direction_summary(f.get("scorecard"))
    if ds:
        per = " ".join(f"{k} {v['pass']}/{v['n']}" for k, v in ds["per"].items())
        B.append(mk(f"DIR {per} | Bonf {ds['bonf']} | exp {ds['expected']}", ds["grade"], "risk", "mt scorecard",
                    f"R-DIR unseen last 40%; pass needs >=+1pt/yr and bootstrap p<0.05; trials {ds['ledger_trials']}; scorecard as_of {ds['as_of']}", 10, hide=True))
    elif f.get("scorecard") is None:
        B.append(mk("DIR scorecard not cached", "context", "risk", "mt scorecard", "R-DIR run `mt scorecard` to cache direction verdicts", 9, hide=True))
    iss = health_issues(f)
    s1dc = ((f.get("s1") or {}).get("data_check") or {}).get("status", "n/a")
    B.append(mk(("DATA WARN | " + " ; ".join(iss[:3])) if iss else f"DATA OK | S1 chk {s1dc} | 0 stale",
                "context", "risk", "mt verify", "R-HEALTH in-process freshness; run `mt verify` for 11 cross-source checks" + (f" | {len(iss)} issues" if iss else ""),
                98 if iss else 20, hide=not iss))
    return B


def market_headline(f):
    s1 = f.get("s1")
    v = f.get("vol") or {}
    mac = f.get("macro") or {}
    hy_p = None
    if mac.get("hy") and mac.get("hy_hist"):
        vals = [x for _, x in mac["hy_hist"]]
        hy_p = percentile_rank(vals + [mac["hy"]["value"]], mac["hy"]["value"])
    tag = regime_tag(s1["state"] if s1 else None, v.get("vix_pctile"), hy_p)
    parts = [tag]
    if v.get("vix_pctile") is not None:
        parts.append(f"VOL {pstr(v['vix_pctile'])}")
    sp = (mac.get("spreads") or {}).get("2s10s")
    if sp:
        parts.append(f"CURVE {sp['bp']:+.0f}bp")
    if s1:
        parts.append(f"S1 {s1['state']} {_bases_txt(s1, 'exit')} to exit" if s1["state"] == "IN"
                     else f"S1 OUT {_bases_txt(s1, 'reentry')} to re-entry")
    ev = f.get("events") or {}
    today = _d(f.get("today") or dt.date.today().isoformat())
    lab = {"FOMC Meeting": "FOMC", "Consumer Price Index": "CPI", "Employment Situation": "NFP"}
    soon = [e for e in ev.get("upcoming", []) if e["title"] in lab and 0 <= (_d(e["date"]) - today).days <= 2]
    if soon:
        parts.append(f"EVT {lab[soon[0]['title']]} {mmdd(soon[0]['date'])}")
    return " | ".join(parts)


# ===================================================================== symbol read
def gather_symbol(sym, today):
    from . import market, sec
    sym = sym.upper()
    facts, warns = {"symbol": sym, "today": today.isoformat()}, []

    def fund():
        return sec._fund_data(sym)

    def earn():
        _, fl = sec._filings(sym, form="8-K", n=60)
        return [x["date"] for x in fl if "2.02" in (x.get("items") or "")]

    def ins():
        return sec._insider_data(sym, 5, 90, 60, False)["summary"]

    jobs = {"tech": lambda: market.tech_one(sym), "fc": lambda: gather_forecast(sym), "fund": fund, "earn": earn, "insider": ins}
    with ThreadPoolExecutor(5) as ex:
        futs = {k: ex.submit(_try, k, fn) for k, fn in jobs.items()}
        for k, fu in futs.items():
            v, w = fu.result()
            facts[k] = v
            if v is None and k in ("tech", "fc"):
                warns += w
    facts["scorecard"] = cached_scorecard()
    facts["fetch_warnings"] = warns
    facts["retrieved_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return facts


def symbol_bullets(f):
    sym, B = f["symbol"], []
    today = _d(f["today"])
    t = f.get("tech")
    if t:
        r = t["vol_21d_ann_pct"] / t["vol_63d_ann_pct"] if t.get("vol_63d_ann_pct") else None
        vs = "up" if r and r > 1.25 else "dn" if r and r < 0.8 else "flat"
        B.append(mk(f"TREND {t['trend']} | px {t['price']:.2f} v200d {sg(t['vs_sma200_pct'])}% v50d {sg(t['vs_sma50_pct'])}% | dd252 {sg(t['dd_from_252d_high_pct'])}%",
                    "context", "risk", f"mt tech {sym}", f"R-TREND as_of {t['as_of']} sma50 {t['sma50']:.2f} sma200 {t['sma200']:.2f} maxdd2y {sg(t['max_dd_2y_pct'])}% bars {t['bars_used']}", 90))
        B.append(mk(f"VOL 21d {t['vol_21d_ann_pct']:.0f} 63d {t['vol_63d_ann_pct']:.0f} ({vs}) | ATR {t['atr_pct']:.1f}% | 1m {sg(t['ret_1m_pct'])}% 3m {sg(t['ret_3m_pct'])}%",
                    "context", "vol", f"mt tech {sym}", f"R-TREND vol ratio 21d/63d {r and round(r, 2)} (>1.25 up, <0.8 dn); realized = stdev log ret x sqrt(252)", 80))
    fc = f.get("fc")
    g = {}
    if fc:
        B += _forecast_bullets(sym, fc, 88, 85)
        g = grade_from_track(fc)
        tr = fc.get("track_record") or {}
        if g["direction"] == "tested":
            B.append(mk(f"Direction: walk-forward Brier skill CI > 0 | P(up) {fc['p_up_pct']:.1f}% base {fc['base_rate_up_pct']:.1f}%",
                        "tested", "risk", f"mt forecast {sym}", f"R-VOLFC Brier skill {sg(tr.get('brier_skill_pct'))}% n={tr.get('n')}; unconfirmed until forward ledger agrees", 86))
        elif g["direction"] == "no-edge":
            B.append(mk(f"Direction: no demonstrated edge | P(up) {fc['p_up_pct']:.1f}% vs base {fc['base_rate_up_pct']:.1f}% | Brier {sg(tr.get('brier_skill_pct'))}%",
                        "no-edge", "risk", f"mt forecast {sym}", f"R-VOLFC walk-forward n={tr.get('n')} {tr.get('first_origin')}..{tr.get('last_origin')}; no trend/momentum conditioning", 86))
        else:
            B.append(mk("Direction: no track record", "context", "risk", f"mt forecast {sym}", "R-VOLFC track record unavailable", 86))
    ds = direction_summary(f.get("scorecard"))
    if t and ds:
        per = " ".join(f"{k} {v['pass']}/{v['n']}" for k, v in ds["per"].items() if k in ("trend200", "mom12_1", "rsi2"))
        B.append(mk(f"SIGNALS {per} | RSI2 {t['rsi2']:.0f} RSI14 {t['rsi14']:.0f} | no edge", "no-edge" if ds["grade"] == "no-edge" else "context", "risk", "mt scorecard",
                    f"R-DIR trend200 mom12_1 rsi2 pass counts across scorecard symbols; as_of {ds['as_of']}", 10, hide=True))
    es = next_earnings_estimate(f["earn"], today) if f.get("earn") else None
    if es:
        B.append(mk(f"EARN est ~{es['estimate']}{' overdue' if es['overdue'] else ''} | last {es['last']} | gap {es['gap_days']}d",
                    "context", "events", f"mt filings {sym} --form 8-K", f"R-EARN inferred from 8-K item 2.02 cadence (median of {es['n_gaps']} gaps), not announced", 75))
    ins = f.get("insider")
    if ins:
        plan = (ins.get("open_mkt_sell_value_10b5_1") or 0) / ins["open_mkt_sell_value"] * 100 if ins.get("open_mkt_sell_value") else None
        B.append(mk(f"INSIDER 90d acq {usd(ins['open_mkt_buy_value'])} ({ins['buy_count']}) disp {usd(ins['open_mkt_sell_value'])} ({ins['sell_count']}) | 10b5-1 {'-' if plan is None else format(plan, '.0f') + '%'}",
                    "context", "flow", f"mt insider {sym} --days 90", f"R-FLOW Form 4 P/S only; untested as predictor; filings {ins['filings_scanned']}", 60))
    fu = fund_trend(f["fund"]) if f.get("fund") else None
    if fu and (fu["growth"] or fu["margin"]):
        B.append(mk(f"FUND rev yoy ttm {sg(fu['rev_yoy_ttm'], 0)}% q {sg(fu['rev_yoy_q'], 0)}% {fu['growth'] or '-'} | net mgn {'-' if fu['nm_now'] is None else format(fu['nm_now'], '.0f')}% "
                    f"vs {'-' if fu['nm_ago'] is None else format(fu['nm_ago'], '.0f')}% 1y {fu['margin'] or '-'}",
                    "context", "flow", f"mt fund {sym}", f"R-FUND period_end {fu['period_end']}; accel/decel = q yoy minus ttm yoy beyond +-5pt; margin +-2pt; valuation excluded", 55))
    return B


def symbol_headline(f):
    sym, t, fc = f["symbol"], f.get("tech"), f.get("fc")
    parts = [sym]
    if t:
        parts += [f"TREND {t['trend']}", f"VOL21 {t['vol_21d_ann_pct']:.0f}", f"DD252 {sg(t['dd_from_252d_high_pct'])}%"]
    if fc:
        g = grade_from_track(fc)
        parts.append(f"VOLFC {fc['vol_ann_pct']:.0f} {'skill' if g['vol'] == 'tested' else 'n.s.'}")
        if g["direction"] == "no-edge":
            parts.append("Direction: no demonstrated edge")
    return " | ".join(parts)


# ===================================================================== assemble + output
def _finish(scope, headline, bullets, f, warns, as_of, aso, show_all, max_n, source=SOURCE):
    bullets = sorted(bullets, key=lambda b: -b["_prio"])
    vis = bullets if show_all else [b for b in bullets if not b["_hide"]][:max_n]
    out_b = [{k: v for k, v in b.items() if not k.startswith("_")} for b in vis]
    for b in out_b:
        b["text"] = b["text"][:MAX_TEXT] if len(b["text"]) > MAX_TEXT else b["text"]
    return {"scope": scope, "headline": headline, "bullets": out_b, "warnings": warns, "as_of": as_of, "source": source,
            "retrieved_utc": f["retrieved_utc"], "as_of_by_source": aso, "hidden": len(bullets) - len(vis), "shown_all": bool(show_all)}


def build_market(f, show_all=False, max_n=DEFAULT_MAX):
    B = market_bullets(f)
    warns = list(f.get("fetch_warnings") or [])
    s1 = f.get("s1") or {}
    mac = f.get("macro") or {}
    for w in (s1.get("warnings") or []) + (mac.get("warnings") or []) + (mac.get("w") or []) + (f.get("events") or {}).get("w", []) \
            + (f.get("events") or {}).get("cal_warnings", []) + (f.get("positioning") or {}).get("w", []):
        if w not in warns:
            warns.append(w)
    for k in ("fcQQQ", "fcSPY"):
        for w in ((f.get(k) or {}).get("warnings") or []):
            if str(w).startswith(("MISCALIBRATED: walk-forward p05-p95", "STALE")) and f"{k[2:]}: {w}" not in warns:
                warns.append(f"{k[2:]}: {w}")
    aso = {k: v for k, v in {"s1": s1.get("as_of"), "yields": (mac.get("ten") or {}).get("as_of"), "vix": (mac.get("vix") or {}).get("as_of"),
                             "forecast": (f.get("fcQQQ") or {}).get("as_of"), "cot": ((f.get("positioning") or {}).get("rows") or [{}])[0].get("date"),
                             "hy_oas": (mac.get("hy") or {}).get("as_of")}.items() if v}
    return _finish("market", market_headline(f), B, f, warns, s1.get("as_of") or max(aso.values(), default=f["today"]), aso, show_all, max_n)


def build_symbol(f, show_all=False, max_n=DEFAULT_MAX):
    if not f.get("tech") and not f.get("fc"):
        raise MTError(f"{f['symbol']}: no data")
    B = symbol_bullets(f)
    t, fc = f.get("tech") or {}, f.get("fc") or {}
    warns = list(f.get("fetch_warnings") or []) + [w for w in fc.get("warnings", []) if str(w).startswith(("MISCALIBRATED: walk-forward p05-p95", "STALE"))]
    aso = {k: v for k, v in {"tech": t.get("as_of"), "forecast": fc.get("as_of")}.items() if v}
    return _finish(f["symbol"], symbol_headline(f), B, f, warns, t.get("as_of") or fc.get("as_of") or f["today"], aso, show_all, max_n,
                   "Yahoo Finance daily bars, SEC EDGAR (8-K, Form 4, XBRL); forecast = predict-v1 walk-forward (explicit rules, no model)")


def calendar_top3(f):
    """Top 3 calendar items next 7d: high importance first (FOMC press conference folded into the decision), then date."""
    ev = (f.get("events") or {}).get("upcoming") or []
    seen, items = set(), []
    for e in ev:
        if e["title"] == "FOMC Press Conference" and any(x["title"] == "FOMC Meeting" and x["date"] == e["date"] for x in ev):
            continue
        key = (e["date"], e["title"])
        if key in seen:
            continue
        seen.add(key)
        items.append(e)
    rank = {"high": 0, "medium": 1, "low": 2}
    items.sort(key=lambda e: (rank.get(e.get("importance"), 3), e["date"], e.get("time_et") or ""))
    return [{"date": e["date"], "time_et": e.get("time_et"), "title": e["title"], "importance": e.get("importance")} for e in items[:3]]


def forbidden_words(text):
    """Words that would imply advice or a direction call (tested over all generated text)."""
    return re.findall(r"\b(buy|buys|buying|bought|sell|sells|selling|sold|bullish|bearish|recommend\w*|should|advice|upside|outperform\w*)\b",
                      text, re.I)


def render(d):
    print(color(d["headline"], core.PURPLE, bold=True))
    for b in d["bullets"]:
        print(f"{color(BADGE[b['grade']].ljust(9), BADGE_RGB[b['grade']])} {b['text']}")
        if d.get("_why"):
            print(f"{' ' * 10}{b['evidence']}")
    if d.get("calendar_top3") is not None:
        print(color("NEXT 7D", core.PURPLE))
        for e in d["calendar_top3"]:
            print(f"  {e['date'][5:]} {e.get('time_et') or '--:--'} {e['title']} ({e.get('importance')})")
    if d["hidden"] and not d["shown_all"]:
        print(f"(+{d['hidden']} more: --all)")
    for w in d["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {d['source']} | as of {d['as_of']} | retrieved {d['retrieved_utc']}")


def run_read(a, brief=False):
    if getattr(a, "rules", False):
        rows = [{"id": i, "area": ar, "rule": r, "grade": g} for i, ar, r, g in RULES]
        emit(a, rows, lambda rs: [print(f"{r['id']:<10} {r['area']:<12} {r['grade']:<28} {r['rule']}") for r in rs])
        return
    now = dt.datetime.now(dt.timezone.utc)
    sym = None if (brief or a.market) else a.symbol
    if sym:
        f = gather_symbol(sym, now.astimezone().date())
        out = build_symbol(f, a.all, a.max)
    else:
        f = gather_market(now)
        out = build_market(f, a.all, a.max)
        if brief:
            out["calendar_top3"] = calendar_top3(f)
    out["_why"] = a.why
    emit(a, {k: v for k, v in out.items() if k != "_why"}, lambda d: render(dict(d, _why=a.why)))


def register(sub):
    for name, brief, help in (("read", False, "interpretation layer: terse graded read of the market (default) or one symbol"),
                              ("brief", True, "= mt read --market + top 3 calendar items of the next 7 days")):
        p = sub.add_parser(name, help=help)
        if not brief:
            p.add_argument("symbol", nargs="?", help="ticker for a symbol read; omit for the market read")
            p.add_argument("--market", action="store_true", help="market read (default without a symbol)")
            p.add_argument("--rules", action="store_true", help="print the rule table (id, area, grade logic) and exit")
        else:
            p.set_defaults(market=True, symbol=None, rules=False)
        p.add_argument("--all", action="store_true", help="show every bullet incl. no-edge / untested / hidden-by-default")
        p.add_argument("--why", action="store_true", help="print evidence line under each bullet")
        p.add_argument("--max", type=int, default=DEFAULT_MAX, help=f"max bullets by default (default {DEFAULT_MAX})")
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(func=(lambda a: run_read(a, True)) if brief else (lambda a: run_read(a, False)))
