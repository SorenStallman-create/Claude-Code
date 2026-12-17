"""Track record of the live forecast method across many tickers: `mt forecast-table`.

For each ticker the walk-forward machinery in predict.py (fhs_prepare, origins_monthly, forecast_at; every forecast uses only bars <= origin)
is run with the live method (predict.METHOD), h=21, month-end origins, >= 5 years of history before the first origin. Reported:

  1. per ticker: n origins, 90% / 50% band coverage, p05 / p95 tail hit rates, quantile pinball skill vs the unconditional expanding baseline
     (the same baseline `mt forecast-eval` uses), and a label: calibrated if 87 <= cov90 <= 93 and 45 <= cov50 <= 55, else narrow / wide;
  2. stability: coverage per rolling 5-year window (pooled over tickers) and, per ticker, first 60% of origins vs the unseen last 40%;
  3. a price-only regime view: trailing 21d realized vol tercile (against that ticker's OWN history up to the origin) and drawdown from the
     12-month high (> 10% vs not); coverage per regime. Nothing here uses VIX or any other outside series.

Pooled standard errors are clustered by calendar month (tickers share market months, so a plain binomial SE would be far too small).
The default universe is today's large caps: survivorship-biased in level, not in coverage of a forecast made without hindsight.
Results are cached to <cache dir>/track.json; `lookup(sym)` reads that cache for other panels (None when absent)."""
import datetime as dt
import json
import math

import numpy as np

from . import paths, predict as P
from .core import MTError, emit, header, table

H = 21
MIN_YEARS = 5
MIN_ORIGINS = 24                   # fewer walk-forward origins than this: ticker listed as insufficient, not labeled
CAL90 = (87.0, 93.0)
CAL50 = (45.0, 55.0)
DD_CUT = 0.10                      # drawdown from the trailing 12m high that counts as "in drawdown"
DD_WIN = 252
VOL_WIN = 21
WINDOW_YEARS = 5
MIN_WINDOW_ORIGINS = 200
CACHE_NAME = "track.json"
SCHEMA = 1

ETFS = ["SPY", "QQQ", "IWM", "DIA"]
LARGE_CAPS = ("AAPL MSFT NVDA AMZN GOOGL META BRK-B JPM V UNH XOM JNJ WMT PG MA HD CVX MRK LLY KO PEP ABBV BAC COST AVGO CSCO CRM TMO ORCL MCD").split()
NASDAQ = ("ADBE AMD NFLX INTC QCOM TXN AMGN HON SBUX GILD ISRG MDLZ ADP BKNG VRTX REGN PANW LRCX AMAT MU KLAC CMCSA TMUS INTU ADI").split()
DEFAULT_SYMBOLS = ETFS + LARGE_CAPS + NASDAQ

REGIMES = ("vol_low", "vol_mid", "vol_high", "dd_yes", "dd_no")


# ---------------------------------------------------------------- pure helpers
def label_for(cov90, cov50):
    """'calibrated' if 87<=cov90<=93 and 45<=cov50<=55 (percent), else 'narrow' (too few hits inside) or 'wide'.
    cov90 decides when it is out of range; otherwise cov50 does."""
    if CAL90[0] <= cov90 <= CAL90[1] and CAL50[0] <= cov50 <= CAL50[1]:
        return "calibrated"
    if not CAL90[0] <= cov90 <= CAL90[1]:
        return "narrow" if cov90 < CAL90[0] else "wide"
    return "narrow" if cov50 < CAL50[0] else "wide"


def trailing_vol(r, win=VOL_WIN):
    """Trailing `win`-day realized vol (std of daily log returns, NaN-safe) ending at each bar; NaN before `win` returns exist."""
    n = len(r)
    out = np.full(n, np.nan)
    rr = np.where(np.isnan(r), 0.0, r)
    c1, c2 = np.cumsum(rr), np.cumsum(rr * rr)
    if n > win:
        s1 = c1[win:] - c1[:-win]
        s2 = c2[win:] - c2[:-win]
        out[win:] = np.sqrt(np.maximum(s2 / win - (s1 / win) ** 2, 0.0))
    return out


def vol_tercile(rv, t, start=VOL_WIN + 1):
    """0/1/2 = where rv[t] sits among the ticker's own trailing vols rv[start..t] (data up to the origin only); -1 if too little history."""
    hist = rv[start:t + 1]
    hist = hist[~np.isnan(hist)]
    if len(hist) < 250 or np.isnan(rv[t]):
        return -1
    lo, hi = np.quantile(hist, [1 / 3, 2 / 3])
    return 0 if rv[t] <= lo else (2 if rv[t] > hi else 1)


def drawdown_at(close, t, win=DD_WIN):
    """Fractional drawdown of close[t] from the max close over the trailing `win` bars (inclusive); 0 = at the high."""
    hi = float(np.max(close[max(0, t - win + 1):t + 1]))
    return 1.0 - float(close[t]) / hi


def origin_records(d, h=H, min_years=MIN_YEARS, method=None):
    """Walk-forward origins of one series with the (live) method -> dict of equal-length arrays, or None if < 12 origins.
    Keys: dates (datetime64[D]), in90, in50, lo05 (y<p05), hi95 (y>p95) as 0/1 floats, pin (model mean pinball), pinb (baseline),
    volr (-1,0,1,2), dd (drawdown fraction)."""
    m = P.method_for(d, method)
    prep = P.fhs_prepare(d, h, m["vol"])
    orgs = P.origins_monthly(d, h, min_years, prep)
    if len(orgs) < 12:
        return None
    lc = prep["lc"]
    rv = trailing_vol(prep["r"])
    rows = {k: [] for k in ("in90", "in50", "lo05", "hi95", "pin", "pinb", "volr", "dd")}
    for t in orgs:
        q = P.forecast_at(prep, t, h, m)["qlog"]
        bq, _ = P.base_quantiles(prep, t, h)
        y = float(lc[t + h] - lc[t])
        rows["in90"].append(float(q[0] <= y <= q[4]))
        rows["in50"].append(float(q[1] <= y <= q[3]))
        rows["lo05"].append(float(y < q[0]))
        rows["hi95"].append(float(y > q[4]))
        rows["pin"].append(P.pinball(y, q))
        rows["pinb"].append(P.pinball(y, bq))
        rows["volr"].append(vol_tercile(rv, t))
        rows["dd"].append(drawdown_at(d["close"], t))
    out = {k: np.array(v, float) for k, v in rows.items()}
    out["dates"] = d["dates"][orgs]
    return out


def _pct(a):
    return float(np.mean(a) * 100) if len(a) else None


def ticker_summary(rec, frac=0.6):
    """Per-ticker row from origin_records()."""
    n = len(rec["in90"])
    k = int(round(frac * n))
    c90, c50 = _pct(rec["in90"]), _pct(rec["in50"])
    skill = float((1 - rec["pin"].mean() / rec["pinb"].mean()) * 100)
    row = {"n": n, "cov90": c90, "cov50": c50, "p05_hit": _pct(rec["lo05"]), "p95_hit": _pct(rec["hi95"]),
           "pinball_skill_pct": skill, "label": label_for(c90, c50) if n >= MIN_ORIGINS else "insufficient",
           "first_origin": str(rec["dates"][0]), "last_origin": str(rec["dates"][-1]),
           "n_first": k, "n_last": n - k,
           "cov90_first60": _pct(rec["in90"][:k]), "cov50_first60": _pct(rec["in50"][:k]),
           "cov90_last40": _pct(rec["in90"][k:]), "cov50_last40": _pct(rec["in50"][k:])}
    return row


def pooled(recs, mask_fn=None, keys=("in90", "in50", "lo05", "hi95")):
    """Pool origins over tickers (optionally subset by mask_fn(rec) -> bool array). -> n, coverage %, month-clustered SE % (cov90/cov50),
    n_tickers, n_months."""
    vals = {k: [] for k in keys}
    months = []
    nt = 0
    for rec in recs.values():
        mk = np.ones(len(rec["in90"]), bool) if mask_fn is None else np.asarray(mask_fn(rec), bool)
        if not mk.any():
            continue
        nt += 1
        for k in keys:
            vals[k].append(rec[k][mk])
        months.append(rec["dates"][mk].astype("datetime64[M]"))
    if not months:
        return {"n": 0, "n_tickers": 0, "n_months": 0, "cov90": None, "cov50": None, "p05_hit": None, "p95_hit": None,
                "cov90_se": None, "cov50_se": None}
    v = {k: np.concatenate(a) for k, a in vals.items()}
    mo = np.concatenate(months)
    out = {"n": int(len(mo)), "n_tickers": nt, "n_months": int(len(np.unique(mo))),
           "cov90": _pct(v["in90"]), "cov50": _pct(v["in50"]), "p05_hit": _pct(v["lo05"]), "p95_hit": _pct(v["hi95"])}
    um, inv = np.unique(mo, return_inverse=True)
    for k, nm in (("in90", "cov90_se"), ("in50", "cov50_se")):
        # cluster by month: sum of (x - mean) within each month, SE of the mean = sqrt(sum_g S_g^2) / n   (CR0, no small-sample factor)
        res = v[k] - v[k].mean()
        sg = np.bincount(inv, weights=res, minlength=len(um))
        out[nm] = float(math.sqrt(float(np.sum(sg ** 2))) / len(res) * 100)
    return out


def rolling_windows(recs, years=WINDOW_YEARS, min_origins=MIN_WINDOW_ORIGINS):
    """Pooled coverage per calendar window [Jan 1 Y, Jan 1 Y+years) stepping one year; windows with too few pooled origins are dropped."""
    allyears = [int(str(r["dates"][0])[:4]) for r in recs.values()] + [int(str(r["dates"][-1])[:4]) for r in recs.values()]
    if not allyears:
        return []
    out = []
    last = max(allyears)
    for y0 in range(min(allyears), last - years + 3):          # keep a trailing partial window only if it covers >= years-1 calendar years
        a, b = np.datetime64(f"{y0}-01-01"), np.datetime64(f"{y0 + years}-01-01")
        p = pooled(recs, lambda r: (r["dates"] >= a) & (r["dates"] < b))
        if p["n"] >= min_origins:
            out.append({"start": f"{y0}-01-01", "end": f"{min(y0 + years - 1, last)}-12-31", "partial": y0 + years - 1 > last, **p})
    return out


def regime_table(recs):
    """Pooled coverage per price-only regime: vol terciles (own history) and drawdown > 10% from the 12m high vs not."""
    masks = {"vol_low": lambda r: r["volr"] == 0, "vol_mid": lambda r: r["volr"] == 1, "vol_high": lambda r: r["volr"] == 2,
             "dd_yes": lambda r: r["dd"] > DD_CUT, "dd_no": lambda r: r["dd"] <= DD_CUT}
    out = {}
    for k in REGIMES:
        p = pooled(recs, masks[k])
        p["flag"] = regime_flag(p)
        out[k] = p
    return out


def regime_flag(p):
    """'fails' when pooled 90% coverage is outside 87..93 and more than 2 clustered SE from 90 (or the same for the 50% band); else 'ok'."""
    if not p["n"]:
        return "n/a"
    bad = []
    for key, nominal, (lo, hi) in (("cov90", 90.0, CAL90), ("cov50", 50.0, CAL50)):
        v, se = p[key], p[key + "_se"]
        if (v < lo or v > hi) and abs(v - nominal) > 2 * se:
            bad.append(f"{key[3:]}% {'narrow' if v < nominal else 'wide'}")
    return "ok" if not bad else "fails: " + ", ".join(bad)


# ---------------------------------------------------------------- build / cache
def _method_tag(m):
    return " ".join(f"{k}={m[k]}" for k in ("vol", "cal", "tail", "center") if k in m)


def build(symbols=None, h=H, loader=None, method=None, progress=None):
    """Compute the whole table. loader(sym) -> series dict (default predict.load_series; tests pass synthetic series).
    Failures and too-short series go to `skipped`, never silently."""
    symbols = list(symbols or DEFAULT_SYMBOLS)
    loader = loader or P.load_series
    meth = dict(method or P.METHOD)
    recs, tickers, skipped, last = {}, {}, {}, []
    for i, s in enumerate(symbols):
        if progress:
            progress(i, len(symbols), s)
        try:
            d = loader(s)
            rec = origin_records(d, h, MIN_YEARS, meth)
        except MTError as e:
            skipped[s] = str(e)
            continue
        if rec is None:
            skipped[s] = "fewer than 12 walk-forward origins (history too short)"
            continue
        recs[s] = rec
        tickers[s] = {**ticker_summary(rec), **P.series_provenance(d)}
        last.append(str(d["dates"][-1]))
    if not recs:
        raise MTError("no ticker produced a walk-forward track record: " + "; ".join(f"{k}: {v}" for k, v in list(skipped.items())[:3]))
    elig = {s: r for s, r in recs.items() if tickers[s]["n"] >= MIN_ORIGINS}
    k60 = lambda r, a: (np.arange(len(r["in90"])) < int(round(0.6 * len(r["in90"])))) == a   # noqa: E731
    pool = {"all": pooled(elig),
            "first60": pooled(elig, lambda r: k60(r, True)),
            "last40": pooled(elig, lambda r: k60(r, False))}
    labels = [t["label"] for t in tickers.values()]
    counts = {k: labels.count(k) for k in ("calibrated", "narrow", "wide", "insufficient")}
    return {"schema": SCHEMA, "version": P.VERSION, "method": _method_tag(meth), "horizon_days": h,
            "date": dt.date.today().isoformat(), "data_as_of": max(last), "min_years": MIN_YEARS,
            "bands": {"calibrated_cov90": list(CAL90), "calibrated_cov50": list(CAL50)},
            "n_tickers": len(tickers), "label_counts": counts, "tickers": tickers, "pooled": pool,
            "rolling": rolling_windows(elig), "regimes": regime_table(elig), "skipped": skipped,
            "note": "pooled SEs are clustered by month; universe is today's large caps (survivorship-biased level, not a coverage bias)"}


def cache_path():
    return paths.cache_dir() / CACHE_NAME


def save(res, path=None):
    paths.atomic_write_text(path or cache_path(), json.dumps(res, indent=2, default=str) + "\n")


def load_cache(path=None):
    try:
        d = json.loads(paths.read_text(path or cache_path()))
        return d if isinstance(d, dict) and isinstance(d.get("tickers"), dict) else None
    except (OSError, ValueError):
        return None


def lookup(sym):
    """-> {cov90, cov50, n, label, as_of} from the cached table, or None when there is no cache / the symbol is not in it.
    as_of = the date the cache was computed. Cheap: one small JSON read."""
    c = load_cache()
    if not c:
        return None
    t = c["tickers"].get(str(sym).strip().upper())
    if not t:
        return None
    return {"cov90": t["cov90"], "cov50": t["cov50"], "n": t["n"], "label": t["label"], "as_of": c.get("date")}


# ---------------------------------------------------------------- rendering
def _f(x, d=1):
    return "-" if x is None else f"{x:.{d}f}"


def _se(p, k):
    return "" if p.get(k + "_se") is None else f" +-{p[k + '_se']:.1f}"


def ticker_rows(res):
    rows = []
    for s, t in sorted(res["tickers"].items(), key=lambda kv: (kv[1]["label"] == "calibrated", kv[0])):
        rows.append({"symbol": s, "n": t["n"], "cov90": _f(t["cov90"]), "cov50": _f(t["cov50"]), "p05": _f(t["p05_hit"]),
                     "p95": _f(t["p95_hit"]), "skill%": _f(t["pinball_skill_pct"], 1), "label": t["label"],
                     "90 first60": _f(t["cov90_first60"]), "90 last40": _f(t["cov90_last40"]),
                     "50 first60": _f(t["cov50_first60"]), "50 last40": _f(t["cov50_last40"])})
    return rows


def pooled_rows(res):
    rows = []
    for k, nm in (("all", "all origins"), ("first60", "first 60%"), ("last40", "unseen last 40%")):
        p = res["pooled"][k]
        rows.append({"set": nm, "n": p["n"], "tickers": p["n_tickers"], "cov90": _f(p["cov90"]) + _se(p, "cov90"),
                     "cov50": _f(p["cov50"]) + _se(p, "cov50"), "p05": _f(p["p05_hit"]), "p95": _f(p["p95_hit"])})
    return rows


def rolling_rows(res):
    return [{"window": f"{w['start'][:4]}-{w['end'][:4]}" + ("*" if w.get("partial") else ""), "n": w["n"], "tickers": w["n_tickers"],
             "cov90": _f(w["cov90"]) + _se(w, "cov90"), "cov50": _f(w["cov50"]) + _se(w, "cov50"),
             "p05": _f(w["p05_hit"]), "p95": _f(w["p95_hit"])} for w in res["rolling"]]


REGIME_NAMES = {"vol_low": "21d vol: low tercile", "vol_mid": "21d vol: middle tercile", "vol_high": "21d vol: high tercile",
                "dd_yes": "drawdown > 10% from 12m high", "dd_no": "drawdown <= 10%"}


def regime_rows(res):
    return [{"regime": REGIME_NAMES[k], "n": p["n"], "cov90": _f(p["cov90"]) + _se(p, "cov90"), "cov50": _f(p["cov50"]) + _se(p, "cov50"),
             "p05": _f(p["p05_hit"]), "p95": _f(p["p95_hit"]), "verdict": p["flag"]} for k, p in res["regimes"].items()]


TCOLS = ["symbol", "n", "cov90", "cov50", "p05", "p95", "skill%", "label", "90 first60", "90 last40", "50 first60", "50 last40"]
PCOLS = ["set", "n", "tickers", "cov90", "cov50", "p05", "p95"]
WCOLS = ["window", "n", "tickers", "cov90", "cov50", "p05", "p95"]
RCOLS = ["regime", "n", "cov90", "cov50", "p05", "p95", "verdict"]


def render(res):
    c = res["label_counts"]
    print(f"Forecast track record: {res['method']} ({res['version']}), h={res['horizon_days']}d, month-end origins, >= {res['min_years']}y history | "
          f"{res['n_tickers']} tickers | computed {res['date']}, data to {res['data_as_of']}")
    print("Nominal: p05/p95 tails 5.0 each, 90% band 90.0, 50% band 50.0. 'calibrated' = 87<=cov90<=93 and 45<=cov50<=55. Values in percent; +- is month-clustered SE.")
    print(f"Labels: calibrated {c['calibrated']}, narrow {c['narrow']}, wide {c['wide']}, insufficient history {c['insufficient']}")
    header("per ticker (off-calibration first)")
    table(ticker_rows(res), TCOLS, right=set(TCOLS) - {"symbol", "label"})
    header("pooled across tickers")
    table(pooled_rows(res), PCOLS, right=set(PCOLS) - {"set"})
    header(f"rolling {WINDOW_YEARS}-year windows (pooled; * = latest window still filling)")
    table(rolling_rows(res), WCOLS, right=set(WCOLS) - {"window"})
    header("price-only regimes (vol tercile vs own history up to origin; drawdown from 12m high)")
    table(regime_rows(res), RCOLS, right=set(RCOLS) - {"regime", "verdict"})
    for s, why in res["skipped"].items():
        print(f"WARNING: {s} skipped: {why}")
    sources = sorted({v.get("source", "unspecified (legacy record)") for v in res["tickers"].values()})
    print(f"Source: {', '.join(sources)} via mt.predict walk-forward | data as of {res['data_as_of']}")


def _md_table(rows, cols):
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    out += ["| " + " | ".join(str(r.get(c, "")) for c in cols) + " |" for r in rows]
    return "\n".join(out)


def render_markdown(res):
    c = res["label_counts"]
    parts = [f"# Forecast track record by ticker ({res['date']})", "",
             f"Method `{res['method']}` ({res['version']}), h={res['horizon_days']} trading days, month-end origins, >= {res['min_years']}y history before the first origin, "
             f"{res['n_tickers']} tickers, data to {res['data_as_of']}. All numbers percent. Nominal: 90% band 90, 50% band 50, each tail 5. "
             "`calibrated` = 87<=cov90<=93 and 45<=cov50<=55. +- = standard error clustered by month. `skill%` = quantile pinball skill vs the unconditional expanding baseline.",
             "", f"Labels: calibrated {c['calibrated']}, narrow {c['narrow']}, wide {c['wide']}, insufficient {c['insufficient']}.", "",
             "## Per ticker (off-calibration first)", "", _md_table(ticker_rows(res), TCOLS), "",
             "## Pooled", "", _md_table(pooled_rows(res), PCOLS), "",
             f"## Rolling {WINDOW_YEARS}-year windows (pooled; * = latest window still filling)", "", _md_table(rolling_rows(res), WCOLS), "",
             "## Price-only regimes", "",
             "Vol tercile = trailing 21d realized vol vs that ticker's own history up to the origin; drawdown = close vs trailing 12m high.", "",
             _md_table(regime_rows(res), RCOLS), ""]
    if res["skipped"]:
        parts += ["## Skipped", ""] + [f"- {s}: {w}" for s, w in res["skipped"].items()] + [""]
    parts += [f"Note: {res['note']}.", ""]
    return "\n".join(parts)


# ---------------------------------------------------------------- CLI
def cmd_table(a):
    syms = [s.upper() for s in a.symbols] if a.symbols else None
    custom = syms is not None or a.h != H
    res = None
    if not custom and not a.fresh:
        c = load_cache()
        if c and c.get("date") == dt.date.today().isoformat() and c.get("schema") == SCHEMA:
            res = c
    if res is None:
        import sys
        def prog(i, n, s):
            if sys.stderr.isatty():
                print(f"\r{i + 1}/{n} {s:<8}", end="", file=sys.stderr, flush=True)
        res = build(syms, a.h, progress=prog)
        if sys.stderr.isatty():
            print(file=sys.stderr)
        if not custom:
            save(res)
    if a.markdown:
        print(render_markdown(res))
        return
    emit(a, res, render)


def register(sub):
    p = sub.add_parser("forecast-table", help="walk-forward band coverage / skill of the live forecast across ~60 tickers, rolling stability, price-only regimes")
    p.add_argument("--symbols", nargs="+", help=f"default: {len(DEFAULT_SYMBOLS)} symbols (SPY QQQ IWM DIA + large caps + Nasdaq-100 names)")
    p.add_argument("--h", type=int, default=H, help="horizon in trading days (default 21; a custom list or horizon is not cached)")
    p.add_argument("--fresh", action="store_true", help="ignore today's cached table and recompute")
    p.add_argument("--markdown", action="store_true", help="print the tables as Markdown")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_table)
