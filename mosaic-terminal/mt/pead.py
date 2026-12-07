"""mt pead: post-earnings-announcement drift from SEC XBRL standardized unexpected earnings (SUE), pre-registered test P1.

Protocol: docs/PEAD_PROTOCOL.md (locked before any return was computed). Results and verdict: docs/PEAD_RESULTS.md.
Not wired into the CLI (no register()); library + research entry point:

    python -m mt.pead dev        build events, freeze cutoffs, print DEVELOPMENT (pre-2019) numbers only
    python -m mt.pead holdout    ONE run on filings from 2019-01-01 (refuses to run twice)
    python -m mt.pead signal SYM latest SUE / bucket / days since filing + the tested record

Set MT_CACHE=/tmp/pead_cache/mtcache (and MT_CONTACT to a generic contact) BEFORE running so raw pulls stay out of the repo.

SUE_q = (EPS_q - EPS_{q-4}) / max(std of the 8 prior seasonal differences, 0.01); available on the `filed` date of the 10-Q/10-K that
first reports the quarter (Q4 = FY - 9M YTD). Entry = close of the first trading day AFTER the filing date; exit h = 21 / 63 trading days
later; outcome = excess adjusted-close return vs SPY; 10 bp per side; spread = long top bucket minus bottom bucket (measurement only,
the product is long-only). The tested record is NO-EDGE if the pre-registered bar fails.
"""
import datetime as dt
import json
import math
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

from . import core
from . import predict as P
from . import sec as SEC
from .core import MTError, get_json
from .market import YF, _norm

VERSION = "pead-p1"
SOURCE = "SEC EDGAR XBRL companyfacts (diluted EPS, point-in-time on `filed`) + Yahoo Finance adjusted closes vs SPY"
WORK = Path(os.environ.get("PEAD_WORK") or (Path(tempfile.gettempdir()) / "pead_cache"))
UNIVERSE = ("AAPL MSFT GOOGL AMZN META NVDA ORCL CSCO INTC TXN QCOM IBM JPM BAC WFC GS MS XOM CVX COP JNJ PFE MRK ABBV LLY UNH "
            "PG KO PEP WMT COST HD MCD NKE DIS CAT HON UNP T VZ").split()
EPS_TAGS = ["EarningsPerShareDiluted", "EarningsPerShareBasicAndDiluted", "DilutedEarningsLossPerShare",
            "BasicAndDilutedEarningsLossPerShare"]
FORMS = {"10-Q", "10-K"}
STD_FLOOR = 0.01
HOLDOUT_START = dt.date(2019, 1, 1).toordinal()
HORIZONS = (21, 63)
SIDE_BP = 10.0
MIN_LEG = 3
N_TRIALS = 4
PX_START = 1136073600            # 2006-01-01 UTC
DAY = 86400

# Frozen by `python -m mt.pead dev` (development events only, filing < 2019-01-01). Filled after the dev stage, before the holdout run.
CUTS = {"t_lo": -0.026723037984565323, "t_hi": 0.7974573804087003, "d_lo": -1.4273703630723351, "d_hi": 2.5251039605675865, "ear_med": 0.00045828586613444466}
# Tested record, filled from docs/PEAD_RESULTS.md after the single holdout run.
PEAD_RECORD = ("NO-EDGE (pead-p1, 2026-12-06, 39 large caps, SEC XBRL SUE, holdout 2019-26 single run): top-minus-bottom SUE tercile, 21d, "
                "net of 40 bp: -0.61%/event = -7.3 pt/yr-eq (t -1.01, p 0.32); 63d -0.02%/event (t -0.02); decile and SUE+EAR variants also fail. "
                "0 of 4 trials pass; long-only top tercile 21d +0.24% net/event vs SPY (t +0.77, not significant). See docs/PEAD_RESULTS.md")


def _o(s):
    return dt.date.fromisoformat(s).toordinal()


# ---------------------------------------------------------------- EPS facts -> quarters -> events
def eps_periods(cf):
    """companyfacts JSON -> {(start_ord, end_ord): [(filed_ord, val), ...] sorted by filed}. Forms 10-Q/10-K only; per period the first
    EPS tag (in EPS_TAGS order) that reports it wins."""
    facts = (cf.get("facts") or {}).get("us-gaap") or {}
    out = {}
    for tag in EPS_TAGS:
        units = ((facts.get(tag) or {}).get("units") or {}).get("USD/shares") or []
        per = {}
        for e in units:
            if e.get("form") not in FORMS or not e.get("start") or not e.get("end") or not e.get("filed"):
                continue
            try:
                key = (_o(e["start"]), _o(e["end"]))
                per.setdefault(key, set()).add((_o(e["filed"]), float(e["val"])))
            except (ValueError, TypeError):
                continue
        for k, v in per.items():
            out.setdefault(k, sorted(v))
    return out


def build_quarters(per):
    """Quarters sorted by period end: direct 3-month facts plus derived Q4 (FY minus 9M YTD, fallback FY minus Q1..Q3)."""
    qs = {}
    direct = [k for k in per if 60 <= k[1] - k[0] <= 125]
    for k in direct:
        qs[k[1]] = {"end": k[1], "kind": "direct", "key": k, "avail": min(f for f, _ in per[k])}
    for fy in [k for k in per if 340 <= k[1] - k[0] <= 380]:
        if any(abs(e - fy[1]) <= 10 for e in qs):
            continue
        nm = [k for k in per if abs(k[0] - fy[0]) <= 3 and 240 <= k[1] - k[0] <= 290 and 60 <= fy[1] - k[1] <= 125]
        nm = max(nm, key=lambda k: k[1]) if nm else None
        qs[fy[1]] = {"end": fy[1], "kind": "derived", "fy": fy, "nm": nm, "avail": min(f for f, _ in per[fy])}
    return [qs[e] for e in sorted(qs)]


def _split_div(filed, f, splits):
    r = 1.0
    for ex, ratio in splits:
        if filed < ex <= f:
            r *= ratio
    return r


def _val_at(per, key, f, splits):
    best = None
    for filed, v in per.get(key, ()):
        if filed <= f:
            best = (filed, v)
    if best is None:
        return None
    return best[1] / _split_div(best[0], f, splits)


def quarter_eps(q, per, f, splits):
    """EPS of quarter q as known on date f (latest value filed <= f, in the share units of f). None if not yet known."""
    if q["kind"] == "direct":
        return _val_at(per, q["key"], f, splits)
    fy = _val_at(per, q["fy"], f, splits)
    if fy is None:
        return None
    if q["nm"] is not None:
        nm = _val_at(per, q["nm"], f, splits)
        if nm is not None:
            return fy - nm
    parts = [k for k in per if k[0] >= q["fy"][0] - 3 and k[1] <= q["fy"][1] - 60 and 60 <= k[1] - k[0] <= 125]
    if len(parts) != 3:
        return None
    vs = [_val_at(per, k, f, splits) for k in parts]
    return None if any(v is None for v in vs) else fy - sum(vs)


def sue_from(eps13):
    """13 consecutive quarterly EPS (q-12..q) -> (SUE, d_q). d_j = EPS_j - EPS_{j-4}; std (ddof 1) of the 8 PRIOR d's, floored at 0.01."""
    e = np.asarray(eps13, float)
    d = e[4:] - e[:-4]                       # 9 diffs: d_{q-8} .. d_q
    sd = float(np.std(d[:8], ddof=1))
    return float(d[8] / max(sd, STD_FLOOR)), float(d[8])


def build_events(cf, splits=()):
    """-> list of {end, filed, eps, d, sue} (ordinals), one per quarter with >= 8 prior seasonal differences, all point-in-time."""
    per = eps_periods(cf)
    qs = build_quarters(per)
    out = []
    for i in range(12, len(qs)):
        win = qs[i - 12:i + 1]
        if any(not (60 <= win[j + 1]["end"] - win[j]["end"] <= 125) for j in range(12)):
            continue
        if any(not (335 <= win[j]["end"] - win[j - 4]["end"] <= 395) for j in range(4, 13)):
            continue
        f = win[-1]["avail"]
        vals = [quarter_eps(q, per, f, splits) for q in win]
        if any(v is None for v in vals) or f < win[-1]["end"]:
            continue
        sue, d = sue_from(vals)
        out.append({"end": win[-1]["end"], "filed": f, "eps": vals[-1], "d": d, "sue": sue})
    return out


# ---------------------------------------------------------------- prices
def load_px(sym, ttl=10 * DAY):
    """-> (series dict from predict.parse_chart, splits [(ex_ord, ratio)])."""
    s = _norm(sym)
    j = get_json(YF.format(s), {"period1": PX_START, "period2": 2000000000, "interval": "1d", "events": "split"}, ttl=ttl)
    d = P.parse_chart(j)
    sp = []
    try:
        for v in (j["chart"]["result"][0].get("events") or {}).get("splits", {}).values():
            if v.get("numerator") and v.get("denominator"):
                ex = (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=v["date"])).date().toordinal()
                sp.append((ex, float(v["numerator"]) / float(v["denominator"])))
    except (KeyError, TypeError, AttributeError):
        pass
    return d, sorted(sp)


def event_returns(spy_ord, spy_adj, st_ord, st_adj, filed, horizons=HORIZONS):
    """Entry = first SPY trading day strictly after `filed`; exit = entry index + h. Returns {h: excess, 'ear': EAR} (NaN if unavailable)."""
    st = np.full(len(spy_ord), np.nan)
    idx = np.searchsorted(spy_ord, st_ord)
    ok = (idx < len(spy_ord))
    ok[ok] &= spy_ord[idx[ok]] == st_ord[ok]
    st[idx[ok]] = np.asarray(st_adj)[ok]
    i0 = int(np.searchsorted(spy_ord, filed, side="right"))      # first trading day with date > filed
    res = {}
    for h in horizons:
        j = i0 + h
        if j < len(spy_ord) and i0 < len(spy_ord) and not (np.isnan(st[i0]) or np.isnan(st[j])):
            res[h] = float((st[j] / st[i0] - 1) - (spy_adj[j] / spy_adj[i0] - 1))
        else:
            res[h] = float("nan")
    k = i0 - 1                                                   # last trading day <= filed
    if k >= 2 and not (np.isnan(st[k]) or np.isnan(st[k - 2])):
        res["ear"] = float((st[k] / st[k - 2] - 1) - (spy_adj[k] / spy_adj[k - 2] - 1))
    else:
        res["ear"] = float("nan")
    return res


# ---------------------------------------------------------------- statistics (numpy only)
def _betacf(a, b, x):
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 300):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        de = d * c
        h *= de
        if abs(de - 1.0) < 1e-14:
            break
    return h


def _betainc(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_pvalue(t, df):
    """Two-sided Student-t p-value."""
    if not np.isfinite(t) or df < 1:
        return float("nan")
    return float(_betainc(df / 2.0, 0.5, df / (df + t * t)))


def cohort_of(filed_ord):
    d = dt.date.fromordinal(int(filed_ord))
    return d.year * 10 + (d.month - 1) // 3 + 1


def spread_stats(rows, side, h, cost_side_bp=SIDE_BP):
    """rows: dicts with filed, ex{h}. side(row) -> 'L' | 'S' | None. Cohort = calendar quarter of the filing date.
    Net spread per cohort = mean(L) - mean(S) - 4 x side cost (2 legs x round trip); long-only = mean(L) - 2 x side cost."""
    by = {}
    for r in rows:
        x = r["ex"].get(str(h))
        if x is None or not np.isfinite(x):
            continue
        s = side(r)
        if s:
            by.setdefault(cohort_of(r["filed"]), {"L": [], "S": []})[s].append(x)
    gross, longs, nl, ns, dropped = [], [], 0, 0, 0
    for c in sorted(by):
        L, S = by[c]["L"], by[c]["S"]
        if len(L) < MIN_LEG or len(S) < MIN_LEG:
            dropped += 1
            continue
        gross.append(float(np.mean(L) - np.mean(S)))
        longs.append(float(np.mean(L)))
        nl += len(L)
        ns += len(S)
    cost_spread = 4 * cost_side_bp / 1e4
    cost_long = 2 * cost_side_bp / 1e4
    ann = 252.0 / h
    res = {"h": h, "n_cohorts": len(gross), "dropped_cohorts": dropped, "n_long": nl, "n_short": ns}
    if len(gross) < 3:
        res.update(mean_gross=float("nan"), mean_net=float("nan"), t=float("nan"), p=float("nan"), ann_net_pt=float("nan"),
                   ann_net_pt_x4=float("nan"), ann_gross_pt=float("nan"), long_net=float("nan"), long_t=float("nan"))
        return res
    g = np.array(gross)
    net = g - cost_spread
    n = len(net)
    t = float(net.mean() / (net.std(ddof=1) / math.sqrt(n))) if net.std(ddof=1) > 0 else float("nan")
    ln = np.array(longs) - cost_long
    lt = float(ln.mean() / (ln.std(ddof=1) / math.sqrt(n))) if ln.std(ddof=1) > 0 else float("nan")
    res.update(mean_gross=float(g.mean()), mean_net=float(net.mean()), t=t, p=t_pvalue(t, n - 1),
               ann_net_pt=float(net.mean() * ann * 100), ann_net_pt_x4=float(net.mean() * 4 * 100),
               ann_gross_pt=float(g.mean() * ann * 100), long_net=float(ln.mean()), long_t=lt)
    return res


def sides(trial, cuts):
    """Bucket rule of a pre-registered trial -> side(row)."""
    if trial in ("T1", "T2"):
        lo, hi = cuts["t_lo"], cuts["t_hi"]
        return lambda r: "L" if r["sue"] >= hi else ("S" if r["sue"] <= lo else None)
    if trial == "T3":
        lo, hi = cuts["d_lo"], cuts["d_hi"]
        return lambda r: "L" if r["sue"] >= hi else ("S" if r["sue"] <= lo else None)
    if trial == "T4":
        lo, hi, m = cuts["t_lo"], cuts["t_hi"], cuts["ear_med"]

        def f(r):
            if not np.isfinite(r["ear"]):
                return None
            if r["sue"] >= hi and r["ear"] >= m:
                return "L"
            if r["sue"] <= lo and r["ear"] < m:
                return "S"
            return None
        return f
    raise ValueError(trial)


TRIALS = {"T1": 21, "T2": 63, "T3": 21, "T4": 21}


def compute_cuts(dev_rows):
    s = np.array([r["sue"] for r in dev_rows])
    e = np.array([r["ear"] for r in dev_rows if np.isfinite(r["ear"])])
    return {"t_lo": float(np.percentile(s, 100 / 3)), "t_hi": float(np.percentile(s, 200 / 3)),
            "d_lo": float(np.percentile(s, 10)), "d_hi": float(np.percentile(s, 90)), "ear_med": float(np.median(e)),
            "n_dev_events": int(len(s))}


def bucket_of(sue, cuts=None):
    c = cuts or CUTS
    if sue is None or c.get("t_lo") is None:
        return None
    return "top" if sue >= c["t_hi"] else ("bottom" if sue <= c["t_lo"] else "mid")


def judge(hold, dev_gross_mean, n_trials=N_TRIALS):
    """Pre-registered bar: net >= +1.0 pt/yr-eq AND t >= 2 AND dev gross same sign (positive) AND Bonferroni p < 0.05."""
    p_adj = min(1.0, hold["p"] * n_trials) if np.isfinite(hold["p"]) else float("nan")
    checks = {"net_ge_1pt": bool(hold["ann_net_pt"] >= 1.0), "t_ge_2": bool(hold["t"] >= 2.0),
              "dev_same_sign": bool(dev_gross_mean > 0), "bonferroni_p_lt_05": bool(p_adj < 0.05)}
    return {"p_bonferroni": p_adj, "checks": checks, "pass": all(checks.values())}


# ---------------------------------------------------------------- research pipeline
def _facts(sym, ttl):
    cik = SEC.cik_for(sym)
    return SEC._sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", ttl=ttl)


def build_rows(universe=UNIVERSE, log=print):
    """Fetch (cached) EDGAR + Yahoo for the universe -> rows with SUE, EAR, excess returns. Dropped names are listed."""
    spy, _ = load_px("SPY")
    spy_ord = np.array([int(x.astype(dt.date).toordinal()) for x in spy["dates"]])
    rows, dropped, unmatured = [], [], 0
    for sym in universe:
        try:
            cf = json.loads(_facts(sym, 30 * DAY))
            px, splits = load_px(sym)
            evs = build_events(cf, splits)
            if not evs:
                raise MTError("no SUE events")
        except Exception as e:           # noqa: BLE001  (list and move on; names are never substituted)
            dropped.append((sym, str(e)[:80]))
            log(f"DROP {sym}: {e}")
            continue
        st_ord = np.array([int(x.astype(dt.date).toordinal()) for x in px["dates"]])
        for ev in evs:
            r = event_returns(spy_ord, spy["adj"], st_ord, px["adj"], ev["filed"])
            row = {"sym": sym, "filed": ev["filed"], "end": ev["end"], "eps": ev["eps"], "sue": ev["sue"],
                   "ear": r["ear"], "ex": {str(h): r[h] for h in HORIZONS}}
            if not np.isfinite(r[21]):
                unmatured += 1
            rows.append(row)
        log(f"{sym}: {len(evs)} events, first {dt.date.fromordinal(evs[0]['filed'])}, last {dt.date.fromordinal(evs[-1]['filed'])}")
    return {"rows": rows, "dropped": dropped, "unmatured_or_missing_21": unmatured,
            "spy_last_bar": str(spy["dates"][-1]), "retrieved_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}


def _fmt(r):
    return (f"cohorts {r['n_cohorts']} (dropped {r['dropped_cohorts']}), legs {r['n_long']}/{r['n_short']}, gross {r['mean_gross'] * 100:+.2f}%/event, "
            f"net {r['mean_net'] * 100:+.2f}%/event = {r['ann_net_pt']:+.1f} pt/yr-eq (x4: {r['ann_net_pt_x4']:+.1f}), t {r['t']:+.2f}, p {r['p']:.3f}, "
            f"long-only net {r['long_net'] * 100:+.2f}% (t {r['long_t']:+.2f})")


def stage_dev(log=print):
    WORK.mkdir(parents=True, exist_ok=True)
    data = build_rows(log=log)
    (WORK / "events.json").write_text(json.dumps(data), encoding="utf-8")
    dev = [r for r in data["rows"] if r["filed"] < HOLDOUT_START]
    cuts = compute_cuts(dev)
    (WORK / "cutoffs.json").write_text(json.dumps(cuts, indent=2), encoding="utf-8")
    log(f"events total {len(data['rows'])}, develop {len(dev)}, holdout {len(data['rows']) - len(dev)}; dropped names {data['dropped']}")
    log(f"frozen cutoffs {cuts}")
    out = {}
    for t, h in TRIALS.items():
        out[t] = spread_stats(dev, sides(t, cuts), h)
        log(f"DEV {t} h={h}: {_fmt(out[t])}")
    (WORK / "results_dev.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def stage_holdout(log=print):
    lock = WORK / "holdout.lock"
    if lock.exists():
        raise SystemExit("holdout already run (protocol: ONE run): " + lock.read_text(encoding="utf-8"))
    cuts = json.loads((WORK / "cutoffs.json").read_text(encoding="utf-8"))
    data = json.loads((WORK / "events.json").read_text(encoding="utf-8"))
    dev_res = json.loads((WORK / "results_dev.json").read_text(encoding="utf-8"))
    lock.write_text(dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), encoding="utf-8")
    hold = [r for r in data["rows"] if r["filed"] >= HOLDOUT_START]
    out = {"cuts": cuts, "n_holdout_events": len(hold), "trials": {}}
    for t, h in TRIALS.items():
        s = spread_stats(hold, sides(t, cuts), h)
        out["trials"][t] = {"holdout": s, "dev": dev_res[t], "verdict": judge(s, dev_res[t]["mean_gross"])}
        log(f"HOLDOUT {t} h={h}: {_fmt(s)} | dev gross {dev_res[t]['mean_gross'] * 100:+.2f}% | {out['trials'][t]['verdict']}")
    out["overall_pass"] = any(v["verdict"]["pass"] for v in out["trials"].values())
    log("OVERALL: " + ("PASS" if out["overall_pass"] else "FAIL (NO-EDGE)"))
    (WORK / "results_holdout.json").write_text(json.dumps(out, indent=2, default=float), encoding="utf-8")
    return out


# ---------------------------------------------------------------- live read
def pead_signal(sym, today=None, cf=None, splits=None):
    """Latest SUE for `sym` from EDGAR with its frozen-tercile bucket and the tested record.

    Returns {symbol, sue, bucket ('top'|'mid'|'bottom'|None), filed, period_end, days_since_filing, eps, tag, record, source, as_of, warnings}.
    `tag` is 'NO-EDGE' unless the pre-registered holdout passed. Context only: never a buy/sell instruction.
    cf / splits can be injected (tests); otherwise EDGAR companyfacts and Yahoo splits are fetched (cached 1 day).
    """
    today = today or dt.date.today()
    warns = []
    if cf is None:
        cf = json.loads(_facts(sym, DAY))
    if splits is None:
        try:
            splits = load_px(sym, ttl=12 * 3600)[1]
        except MTError as e:
            splits = []
            warns.append(f"splits unavailable ({e}); EPS history not split-adjusted")
    evs = build_events(cf, splits)
    tag = "NO-EDGE" if PEAD_RECORD.startswith("NO-EDGE") else "TESTED"
    base = {"symbol": _norm(sym), "tag": tag, "record": PEAD_RECORD, "source": SOURCE, "as_of": today.isoformat(), "warnings": warns}
    if not evs:
        warns.append("fewer than 13 consecutive quarters of XBRL EPS: no SUE")
        return {**base, "sue": None, "bucket": None, "filed": None, "period_end": None, "days_since_filing": None, "eps": None}
    e = evs[-1]
    if CUTS["t_lo"] is None:
        warns.append("bucket cutoffs not frozen yet (run `python -m mt.pead dev`)")
    return {**base, "sue": round(e["sue"], 3), "bucket": bucket_of(e["sue"]), "filed": dt.date.fromordinal(e["filed"]).isoformat(),
            "period_end": dt.date.fromordinal(e["end"]).isoformat(), "days_since_filing": today.toordinal() - e["filed"],
            "eps": round(e["eps"], 4)}


def main(argv):
    cmd = argv[0] if argv else ""
    if cmd == "dev":
        stage_dev()
    elif cmd == "holdout":
        stage_holdout()
    elif cmd == "signal" and len(argv) > 1:
        print(json.dumps(pead_signal(argv[1]), indent=2))
    else:
        print(__doc__)
        return 2
    return 0


def _cmd_pead(a):
    r = pead_signal(a.symbol.upper())
    print(json.dumps(r, indent=2, default=str) if a.json else
          f"{r['symbol']} SUE {r['sue']} bucket {r['bucket']} filed {r['filed']} ({r['days_since_filing']}d)\n{r['record']}\nsrc {r['source']} as-of {r['as_of']}")


def register(sub):
    p = sub.add_parser("pead", help="earnings-surprise (SUE) drift signal with its tested record (tested: NO-EDGE)")
    p.add_argument("symbol")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_pead)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
