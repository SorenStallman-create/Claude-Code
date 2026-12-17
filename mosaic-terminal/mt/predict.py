"""mt predict: honest predictive testing. Forecasts, walk-forward evaluation, signal backtests, forward ledger.

The point of this module is OUT-OF-SAMPLE honesty. Most claimed edges fail. The earlier walk-forward studies
(macro/trend ridge, smart-money, dip mean reversion, 16 candidates) found no edge beyond S1 (QQQ with a 20%
drawdown exit). Every verdict here says "no edge" when that is what the numbers show.

Commands
  mt forecast SYMBOL [--h 21] [--json]          today's probabilistic forecast + its own walk-forward track record
  mt forecast log SYMBOL... [--h 21]            append today's forecast to $MT_DATA/forecast_ledger.jsonl (idempotent)
  mt forecast score                             score every matured ledger entry vs realized prices
  mt forecast-eval SYMBOL [--h 21] [--start-year-min 5]   strict walk-forward scoring of the forecast method
  mt backtest SIGNAL SYMBOL [--start YYYY] [--cost-bps 5] [--cash zero|tbill]   two-stage honest signal test
  mt scorecard [--symbols SPY QQQ ...]          whole battery, unseen period, one table + bottom line
  Signals: trend200 mom12_1 rsi2 s1 curve volreg random buyhold

`mt forecast SYMBOL --json` (stable keys; a UI reads it)
  symbol, horizon_days, as_of (last SETTLED close date), price (that close),
  vol_ann_pct                    annualized volatility forecast (EWMA 0.94 and 1y realized, 50/50 in variance)
  quantiles                      {p05,p25,p50,p75,p95} price levels after h trading days
  quantiles_pct                  the same as % change vs price
  p_up_pct, p_drop10_pct, p_drop20_pct   P(price higher after h days), P(<= -10%), P(<= -20%)
  track_record                   {vol_skill_pct, coverage_90_pct, coverage_50_pct, direction_edge (bool), n}
                                 vol_skill_pct = QLIKE skill vs the BETTER of two naive baselines (constant long-run vol,
                                 trailing h-day realized vol); coverage_* = actual share of walk-forward outcomes inside the
                                 p05-p95 / p25-p75 bands (nominal 90 / 50); direction_edge true only if the walk-forward
                                 Brier skill vs the base rate has a 95% block-bootstrap CI above 0 AND the hit rate is not
                                 worse than the base-rate guess; n = number of walk-forward origins.
                                 Extra keys: vol_skill_ci_pct, vol_skill (bool), brier_skill_pct, first_origin, last_origin
  verdict                        one plain line (direction edge yes/no, volatility skill yes/no)
  source, as_of, retrieved_utc, warnings
  Chart/UI data (added v3; the text output stays terse):
  fan            {days:[1..h], p05,p10,p25,p50,p75,p90,p95: price level per day} cone from the SAME simulated paths as max_drawdown_pct
                 (day-h values equal `quantiles` for the empirical-tail method; with --tail evt p05/p95 differ because paths stay empirical)
  density        {edges_pct (41 edges), counts (40 bins, normalized to sum 1 over p0.5..p99.5), mass_in_range, mean_pct, p50_pct, skew}
                 terminal h-day price return distribution
  calibration    from the cached walk-forward eval of the same method/version: {n, pit_hist:{edges,counts,chi2,chi2_p,uniform_ok},
                 reliability:{p_up:[{bin_lo,bin_hi,p_pred_mean,p_real,n}], p_drop10:[...]}, coverage_rolling:[{date,cov90,cov50}] (trailing
                 60 origins), realized_vs_band:[{date,p05,p95,realized}] (last 36 origins, % price change)} (null if no eval)
  shown_policy   {vol:'show'|'dim', tails:'show'|'dim', direction:'hide'|'dim', reasons:{vol,tails,direction}}: vol show iff the vol-skill CI
                 excludes 0; tails show iff walk-forward coverage is within 90+-3 and 50+-5; direction is hidden unless an edge is indicated
  `mt forecast-eval --json` carries the same `calibration` and `shown_policy`.
  Extras: base_rate_up_pct (share of historical h-day windows that rose), method, vol_components {ewma_ann_pct, realized_1y_ann_pct}, drift_ann_pct, dividend_drag_ann_pct, n_history_windows

Method (no trend/momentum conditioning anywhere): filtered historical simulation. For every past origin s the h-day total-return
sum is standardized by the vol forecast made at s; the empirical distribution of those (re-centered on its median) is rescaled by today's
vol forecast; median log return = 0.25 x the expanding mean daily log return x h (heavy shrink toward 0). Returns use dividend-adjusted
closes; price levels subtract the trailing-year dividend drag so they are price (not total-return) levels.

PRE-REGISTRATION (written 2026-12-04 BEFORE any candidate was run; v1 = the method above is "the current method")
Goal: make the vol/tail forecasts as good as honestly possible. Direction is NOT a goal (no demonstrated edge).
Candidates, max 4, each counted as one trial in the trials ledger (family of 4; Bonferroni alpha 0.05/4 = 0.0125 on the CI level used for "kept"):
  (a) HAR-RV: daily-variance forecast = expanding OLS (levels) of next-h-day mean r^2 on [1, r^2_t, mean r^2 last 5d, mean r^2 last 22d],
      coefficients fit only on origins whose target is realized by t (s <= t-h), >= 500 fitted origins, prediction <= 0 falls back to the 22d mean.
      Replaces the EWMA/1y blend inside the same filtered-historical-simulation machinery. Applied to every symbol.
  (b) Implied-vol blend, index ETFs only (SPY, IWM: ^VIX; QQQ: ^VXN, fallback ^VIX): expanding OLS of next-h-day mean r^2 on
      [1, (IV/100)^2/252 at close t, the v1 blend variance]; same walk-forward fitting rules as (a). Judged on SPY QQQ IWM only (n=3).
  (c) Scale calibration: multiply the standardized quantile spread (about the median) by c, where c = the 0.90 quantile of
      |outcome - median| / (distance to the p95 or p05 forecast on that side) over EARLIER month-end origins s <= t-h, each scored with the
      forecast that was itself out-of-sample at s (nested walk-forward). c clipped to [0.7, 2.0]; c = 1 with < 60 earlier origins.
      Probabilities and path simulation use the same scaled distribution.
  (d) Tail model: p05/p95 and the P(<= -10%/-20%) tail probabilities come from a generalized Pareto fit (probability-weighted moments,
      threshold = 10% / 90% empirical quantile of the standardized sums, shape clipped to [-0.2, 0.5]) instead of pure empirical.
      (Student-t was considered and NOT tested.)
Composition rule (fixed in advance, not a 5th candidate): vol model = v1 unless (a) or (b) is kept (if both, the larger develop QLIKE gain);
(c) and (d) are then re-judged as increments over that vol model.
Keep rule, judged first on DEVELOP (first 60% of walk-forward origins), then confirmed on UNSEEN (last 40%), per symbol with a paired
block bootstrap (2000 draws, block 3 origins, 95% CI) vs the reference method, symbols = SPY QQQ IWM TLT GLD XLK XLE AAPL MSFT NVDA JPM:
  (a),(b): develop pooled QLIKE skill > 0 and pinball skill > 0; unseen QLIKE skill CI > 0 AND pinball skill CI > 0 on >= 60% of symbols.
  (c): unseen pooled coverage within 90 +/- 3 and 50 +/- 5, closer to nominal than the reference on >= 60% of symbols, pooled pinball skill >= 0.
  (d): unseen pinball skill CI > 0 on >= 60% of symbols AND unseen pooled coverage within 90 +/- 3, 50 +/- 5.
  Otherwise the candidate is rejected. If none is kept, v1 stays and the output says so. Results are recorded at the bottom of this docstring.
Added regardless (not candidates; they are outputs of the same simulation): expected max drawdown over the horizon and P(touch -10% / -20%)
from h-day paths of the same standardized-return bootstrap; a `useful` block per component.

PRE-REGISTRATION RESULTS (study run 2026-12-04, 11 symbols, h=21, walk-forward month-end origins, reference = v1)
  Verdict: NONE of (a)-(d) kept; v1 stays. Develop = first 60% of origins, unseen = last 40%. All four are logged in the trials ledger.
  (a) HAR-RV   REJECTED: develop pooled QLIKE skill -20.7% (gate: > 0). Unseen QLIKE skill was +30/+32/+36% on SPY/QQQ/IWM and CI > 0 on
               4/11 symbols, but it failed the develop gate, pinball CI > 0 on 0/11, and AAPL got much worse (-114%). Not adopted.
  (b) IV blend REJECTED: develop pooled QLIKE skill -10.1% (QQQ -70% in 2004-13). Unseen QLIKE +36/+42/+52% (CI > 0 on 2/3) but pinball CI > 0
               on 0/3 (QQQ significantly worse). Promising enough to be a candidate for a NEW pre-registered round or the forward ledger; not adopted now.
  (c) scale cal REJECTED by a hair: unseen pooled coverage 86.1->87.8 (90 +/- 3 ok) but 50% band 43.3->44.8 (needs >= 45). Closer on 64% of
               symbols, pooled pinball +0.01%. QQQ unseen 85/42 -> 89/47; QQQ full walk-forward 83.1/43.4 -> 86.0/46.0.
  (d) GPD tail REJECTED: unseen pinball CI > 0 on 2/11, < 0 on 3/11, coverage unchanged (86.1/43.3). Empirical tails are as good.
  Exploratory, POST-HOC (not a registered candidate, counted as a 5th trial, NOT adopted): centering the standardized distribution on its MEAN
  instead of its median (i.e. not shrinking the drift) improves unseen pinball +2.0% pooled (CI > 0 on 10/11) and coverage to 87.8/45.6.
  Diagnosis: the specified median-drift shrink biases the distribution about 0.8%/month below the historical median return, which is the main
  source of the band under-coverage. Switching is one flag (`--center mean`). ADOPTED 2026-12-05 as predict-v4 after the fresh pre-registered confirmation tools/meancenter/ (KEEP: unseen pooled pinball +1.01% [0.27, 1.75], cov90 87.3->88.1, cov50 47.4->47.8; margins small, bands still narrow).
  Walk-forward v1 coverage (90% / 50% bands): SPY 86.4/43.9, QQQ 83.1/43.4, IWM 87.2/43.8. Vol skill vs the stronger naive baseline (QLIKE):
  SPY +16.3% [-2.1,+32.9] (not significant), QQQ +19.3% [+1.0,+33.9] (significant), IWM +15.5% [-2.9,+34.4] (not significant).
  Drawdown path simulation check (SPY): realized max drawdown exceeded the forecast p95 in 4.9% of origins (nominal 5%); P(touch -10%) forecast
  7.1% vs realized 4.9%; QQQ 8.1% vs 7.7%.

Backtest rules: signal computed at close t, position earns the return t -> t+1 (1-day lag); costs on every position change;
cash earns 0 (or FRED DGS3MO/252 with --cash tbill). Baselines: buy&hold AND an exposure-matched constant-weight buy&hold.
Verdict uses only the unseen last 40%: PASS needs >= +1.0 pt/yr over the exposure-matched baseline AND stationary-block-bootstrap
p < 0.05 AND the same sign in the first 60% (develop). Else FAIL = no edge. Every distinct backtest is logged to
$MT_DATA/trials.jsonl and a Bonferroni-adjusted p (p x trials) is printed beside the verdict.
"""
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import sys
from pathlib import Path
from statistics import NormalDist

import numpy as np

from . import paths
from .core import CACHE_DIR, MTError, emit, get, header, table
from .market import SRC as YAHOO_SRC, _norm

VERSION = "predict-v4"
FORECAST_INPUT_VERSION = 2  # provider/basis provenance and snapshot settlement policy
HIST_TTL = 12 * 3600
LEVELS = (0.05, 0.25, 0.5, 0.75, 0.95)
QN = ("p05", "p25", "p50", "p75", "p95")
LAM = 0.94
DRIFT_SHRINK = 0.25
MIN_HIST = 252                    # bars before the first usable vol forecast
MIN_EXCESS_PT = 1.0               # pass threshold, pt/yr over the exposure-matched baseline
ALPHA = 0.05
MIN_UNSEEN_DECISIONS = 8          # fewer position changes than this in the unseen period: the test has no power
SPLIT = 0.6
FRED_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_SRC = "FRED (St. Louis Fed)"


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def data_dir():
    return paths.data_dir()


def _py(x):
    """JSON-safe: numpy scalars/arrays -> python, NaN/inf -> None."""
    if isinstance(x, dict):
        return {k: _py(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_py(v) for v in x]
    if isinstance(x, np.ndarray):
        return _py(x.tolist())
    if isinstance(x, (np.bool_, bool)):
        return bool(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (float, np.floating)):
        x = float(x)
        return x if math.isfinite(x) else None
    return x


def _r(x, d=2):
    return None if x is None or not math.isfinite(x) else round(float(x), d)


def _dstr(d64):
    return str(np.datetime64(d64, "D"))


# ============================================================ data
def parse_chart(j, now=None, *, close_only=False):
    """Parse Yahoo at the supplied acquisition time (compatibility for raw-data callers)."""
    from .forecast_history import parse_yahoo
    d = parse_yahoo(j, time_now() if now is None else now, close_only=close_only)
    return {**d, "dates": np.array(d["dates"], dtype="datetime64[D]"),
            "close": np.array(d["close"]), "adj": None if close_only else np.array(d["adj"])}


def time_now():
    import time
    return time.time()


def load_series(sym, ttl=HIST_TTL, *, provider=None):
    from .forecast_history import load
    return load(sym, ttl, cache=CACHE_DIR, clock=time_now, provider=provider)


def load_fred(series_id, ttl=HIST_TTL):
    t = get(FRED_URL, {"id": series_id}, ttl=ttl, sec=True)
    ds, vs = [], []
    for row in list(csv.reader(io.StringIO(t)))[1:]:
        if len(row) >= 2 and row[1] not in (".", ""):
            try:
                ds.append(row[0])
                vs.append(float(row[1]))
            except ValueError:
                ds.pop()
    if not ds:
        raise MTError(f"FRED {series_id}: empty")
    return np.array(ds, dtype="datetime64[D]"), np.array(vs)


def fred_asof(dates, fdates, fvals, strict=True):
    """Latest FRED value observed STRICTLY before each bar date (1 business-day publication lag). NaN before the first obs."""
    idx = np.searchsorted(fdates, dates, side="left" if strict else "right") - 1
    out = np.where(idx >= 0, fvals[np.clip(idx, 0, None)], np.nan)
    return out


def make_series(dates, price, adj=None, symbol="SYN"):
    """Build a series dict from arrays (tests, synthetic data)."""
    price = np.asarray(price, float)
    return {"symbol": symbol, "dates": np.asarray(dates, dtype="datetime64[D]"), "close": price,
            "adj": price.copy() if adj is None else np.asarray(adj, float), "meta": {}, "warnings": []}


def slice_series(d, stop):
    out = dict(d)
    for k in ("dates", "close", "adj"):
        out[k] = d[k][:stop]
    if len(out["dates"]) != len(d["dates"]) and "provider" in d:
        out["log_eligible"] = False
    return out


def series_provenance(d):
    """Stable output metadata for forecast data; never label supplied prices as Yahoo."""
    info = {"source": d.get("source", "Supplied daily series"), "retrieved_utc": d.get("retrieved_utc", _now()),
            "stale": bool(d.get("stale")), "input_version": FORECAST_INPUT_VERSION,
            "history_coverage": {"first": _dstr(d["dates"][0]), "last": _dstr(d["dates"][-1]), "bars": len(d["dates"])}}
    for k in ("provider", "basis", "fresh_until_epoch", "iv_source"):
        if k in d:
            info[k] = d[k]
    return info


def _series_signature(d):
    h = hashlib.sha256(json.dumps([FORECAST_INPUT_VERSION, d.get("provider"), d.get("basis")],
                                  separators=(",", ":")).encode("ascii"))
    for values in (d["dates"], d["close"], d["adj"], *d.get("iv", ())):
        a = np.asarray(values)
        h.update(str((a.dtype.str, a.shape)).encode("ascii"))
        h.update(a.tobytes(order="C"))
    return h.hexdigest()



# ============================================================ numeric helpers
def sma(x, n):
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.cumsum(np.insert(np.asarray(x, float), 0, 0.0))
        out[n - 1:] = (c[n:] - c[:-n]) / n
    return out


def wilder_rsi(x, n=14):
    """Wilder RSI array (same seeding as market._rsi: simple mean of the first n changes, then Wilder smoothing)."""
    x = np.asarray(x, float)
    out = np.full(len(x), np.nan)
    if len(x) <= n:
        return out
    dx = np.diff(x)
    g, l = np.maximum(dx, 0), np.maximum(-dx, 0)
    ag, al = g[:n].mean(), l[:n].mean()
    for i in range(n, len(x)):
        if i > n:
            ag = (ag * (n - 1) + g[i - 1]) / n
            al = (al * (n - 1) + l[i - 1]) / n
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def log_returns(x):
    r = np.full(len(x), np.nan)
    r[1:] = np.diff(np.log(x))
    return r


def month_end_flags(dates):
    """True where the bar is the last session of its month. Last bar: NYSE calendar (no peeking at future bars)."""
    n = len(dates)
    mk = dates.astype("datetime64[M]")
    f = np.zeros(n, bool)
    f[:-1] = mk[1:] != mk[:-1]
    last = dates[-1].astype(dt.date)
    try:
        from .mosaic import last_session_of_month
        f[-1] = last == last_session_of_month(last.year, last.month)
    except Exception:
        nxt = last + dt.timedelta(1)
        while nxt.weekday() >= 5:
            nxt += dt.timedelta(1)
        f[-1] = nxt.month != last.month
    return f


# ============================================================ signals (position decided at close t; NaN = warm-up)
def sig_buyhold(d):
    return np.ones(len(d["adj"]))


def sig_trend200(d):
    a = d["adj"]
    m = sma(a, 200)
    return np.where(np.isnan(m), np.nan, (a > m).astype(float))


def sig_mom12_1(d):
    a = d["adj"]
    out = np.full(len(a), np.nan)
    if len(a) > 252:
        out[252:] = (a[231:-21] / a[:-252] - 1.0 > 0).astype(float)    # price 21 bars ago vs 252 bars ago
    return out


def sig_rsi2(d):
    rsi = wilder_rsi(d["adj"], 2)
    out = np.full(len(rsi), np.nan)
    pos = 0.0
    for i in range(len(rsi)):
        if np.isnan(rsi[i]):
            continue
        if pos == 0.0 and rsi[i] < 10:
            pos = 1.0
        elif pos == 1.0 and rsi[i] > 70:
            pos = 0.0
        out[i] = pos
    return out


def s1_state(dates, px):
    """S1 month-end rule on PRICE closes: OUT when close <= 0.80 x max of the last 12 month-end closes;
    back IN when close > mean of the last 10 month-end closes. Same state machine as mt.mosaic.replay."""
    n = len(px)
    me = month_end_flags(dates)
    out = np.full(n, np.nan)
    state, vals = None, []
    for i in range(n):
        if me[i]:
            vals.append(float(px[i]))
            if len(vals) >= 12:
                c, hi, avg = vals[-1], max(vals[-12:]), sum(vals[-10:]) / 10.0
                out_cond = c / hi - 1.0 <= -0.20 + 1e-9
                if state is None:
                    state = 0.0 if (out_cond and c <= avg) else 1.0
                elif state == 1.0:
                    state = 0.0 if out_cond else 1.0
                else:
                    state = 1.0 if c > avg else 0.0
        if state is not None:
            out[i] = state
    return out


def sig_s1(d):
    return s1_state(d["dates"], d["close"])


def sig_curve(d):
    if "curve" not in d:
        raise MTError("curve signal needs FRED T10Y2Y (d['curve'] = (dates, values))")
    fd, fv = d["curve"]
    v = fred_asof(d["dates"], fd, fv, strict=True)
    return np.where(np.isnan(v), np.nan, (v >= 0).astype(float))


def sig_volreg(d):
    r = log_returns(d["adj"])
    n = len(r)
    r2 = np.where(np.isnan(r), 0.0, r * r)
    c = np.cumsum(r2)
    rv = np.full(n, np.nan)
    if n > 21:
        rv[21:] = np.sqrt(252.0 * (c[21:] - c[:-21]) / 21.0)
    out = np.full(n, np.nan)
    import bisect
    W = 756
    sl = []
    for i in range(21, n):
        bisect.insort(sl, rv[i])
        if i - 21 >= W:
            del sl[bisect.bisect_left(sl, rv[i - W])]
        if len(sl) == W:
            out[i] = 1.0 if rv[i] < (sl[W // 2 - 1] + sl[W // 2]) / 2.0 else 0.0
    return out


def sig_random(d, seed=None):
    """Noise reference: persistent seeded coin flip with the same time-in-market and switch rate as trend200,
    estimated point-in-time (expanding) so the signal is itself leak-free."""
    import zlib
    t = sig_trend200(d)
    n = len(t)
    out = np.full(n, np.nan)
    if seed is None:           # independent stream per symbol so the control is not one shared draw across the scorecard
        seed = 20261204 + zlib.crc32(str(d.get("symbol", "")).encode())
    u = np.random.default_rng(seed).random(n)
    start = int(np.argmax(~np.isnan(t))) + 250 if (~np.isnan(t)).any() else n
    valid = ~np.isnan(t)
    tin = np.cumsum(np.where(valid, t, 0.0))
    cnt = np.cumsum(valid)
    chg = np.cumsum(np.r_[0.0, np.abs(np.diff(np.where(valid, t, 0.0)))] * valid)
    pos = 1.0 if (start < n and u[start] < 0.5) else 0.0
    for i in range(start, n):
        pi = min(0.95, max(0.05, tin[i] / cnt[i]))
        s = max(1e-3, chg[i] / max(cnt[i] - 1, 1))
        b = min(1.0, s / (2 * pi))              # P(in -> out)
        a = min(1.0, s / (2 * (1 - pi)))        # P(out -> in)
        if i > start:
            if pos == 1.0 and u[i] < b:
                pos = 0.0
            elif pos == 0.0 and u[i] < a:
                pos = 1.0
        out[i] = pos
    return out


SIGNALS = {
    "trend200": (sig_trend200, "hold if adj close > 200d SMA else cash"),
    "mom12_1": (sig_mom12_1, "hold if 12-1 month momentum > 0 (price 21d ago vs 252d ago)"),
    "rsi2": (sig_rsi2, "long-only: buy RSI(2) < 10, sell RSI(2) > 70"),
    "s1": (sig_s1, "S1 month-end rule: out at <= 0.80 x 12-month-end max, back above 10-month-end average (price closes)"),
    "curve": (sig_curve, "hold equities unless FRED T10Y2Y < 0 (1 business-day publication lag)"),
    "volreg": (sig_volreg, "hold when 21d realized vol < its trailing 3y median"),
    "random": (sig_random, "seeded persistent coin flip at trend200's time-in-market (noise reference)"),
    "buyhold": (sig_buyhold, "always invested (baseline)"),
}
CANDIDATES = [k for k in SIGNALS if k != "buyhold"]


# ============================================================ metrics + bootstrap
def perf(r, dates=None, rf=None, ppy=252):
    """CAGR, vol, Sharpe, max drawdown, worst calendar year for a daily simple-return array."""
    r = np.asarray(r, float)
    n = len(r)
    if n < 2:
        return {"n": n, "cagr_pct": None, "vol_pct": None, "sharpe": None, "max_dd_pct": None, "worst_year_pct": None}
    eq = np.cumprod(1.0 + r)
    cagr = eq[-1] ** (ppy / n) - 1.0 if eq[-1] > 0 else -1.0
    sd = r.std(ddof=1)
    ex = r - (0.0 if rf is None else np.asarray(rf, float))
    sdx = ex.std(ddof=1)
    sharpe = float(ex.mean() / sdx * math.sqrt(ppy)) if sdx > 0 else None
    e0 = np.r_[1.0, eq]
    dd = (e0 / np.maximum.accumulate(e0) - 1.0).min()
    worst = None
    if dates is not None:
        yrs = np.asarray(dates).astype("datetime64[Y]").astype(int) + 1970
        ys = []
        for y in np.unique(yrs):
            m = yrs == y
            if m.sum() >= ppy // 2:
                ys.append(float(np.prod(1.0 + r[m]) - 1.0))
        worst = min(ys) * 100 if ys else None
    return {"n": n, "cagr_pct": cagr * 100, "vol_pct": sd * math.sqrt(ppy) * 100, "sharpe": sharpe,
            "max_dd_pct": dd * 100, "worst_year_pct": worst}


_IDX_CACHE = {}


def boot_idx(n, B, mean_block, seed):
    """Stationary (Politis-Romano) bootstrap indices, shape (B, n), seeded and cached."""
    key = (n, B, float(mean_block), seed)
    if key in _IDX_CACHE:
        return _IDX_CACHE[key]
    rng = np.random.default_rng(seed)
    out = np.empty((B, n), dtype=np.int32)
    pos = np.arange(n)
    chunk = max(1, 3_000_000 // max(n, 1))
    for a in range(0, B, chunk):
        m = min(B, a + chunk) - a
        starts = rng.integers(0, n, size=(m, n))
        restart = rng.random((m, n)) < 1.0 / mean_block
        restart[:, 0] = True
        last = np.maximum.accumulate(np.where(restart, pos, 0), axis=1)
        base = np.take_along_axis(starts, last, axis=1)
        out[a:a + m] = (base + pos - last) % n
    if len(_IDX_CACHE) >= 3:
        _IDX_CACHE.pop(next(iter(_IDX_CACHE)))
    _IDX_CACHE[key] = out
    return out


def boot_compare(s, e, rf=None, B=2000, block=21, seed=11, ppy=252):
    """Paired stationary block bootstrap of strategy s vs baseline e (daily returns, same dates).
    -> one-sided p for mean(s-e) > 0 (centered bootstrap null), 95% CIs on annualized excess return and Sharpe difference."""
    s, e = np.asarray(s, float), np.asarray(e, float)
    n = len(s)
    idx = boot_idx(n, B, block, seed)
    d = s - e
    obs = d.mean()
    dm = d[idx].mean(axis=1)
    p = (1 + int(np.sum(dm - obs >= obs))) / (B + 1)
    rf = np.zeros(n) if rf is None else np.asarray(rf, float)
    sx, ex = (s - rf)[idx], (e - rf)[idx]
    with np.errstate(divide="ignore", invalid="ignore"):
        sh = (sx.mean(1) / sx.std(1, ddof=1) - ex.mean(1) / ex.std(1, ddof=1)) * math.sqrt(ppy)
    sh = sh[np.isfinite(sh)]
    return {"p": float(p), "excess_ann_ci_pct": [float(np.percentile(dm, 2.5) * ppy * 100), float(np.percentile(dm, 97.5) * ppy * 100)],
            "sharpe_diff_ci": [float(np.percentile(sh, 2.5)), float(np.percentile(sh, 97.5))] if len(sh) else [None, None],
            "n": n, "draws": B, "block": block}


def deflated_sharpe(r, n_trials):
    """Approximate deflated Sharpe (Bailey/Lopez de Prado): probability the true Sharpe exceeds the expected maximum
    Sharpe of n_trials no-skill trials. Cross-trial variance is proxied by the estimator variance of this SR."""
    r = np.asarray(r, float)
    T = len(r)
    sd = r.std(ddof=1)
    if T < 30 or sd == 0:
        return {"sr_ann": None, "sr0_ann": None, "prob": None}
    sr = r.mean() / sd
    z = (r - r.mean()) / sd
    g3, g4 = float((z ** 3).mean()), float((z ** 4).mean())
    var = max((1 - g3 * sr + (g4 - 1) / 4 * sr * sr) / (T - 1), 1e-12)
    nd = NormalDist()
    N = max(int(n_trials), 1)
    if N > 1:
        gm = 0.5772156649
        sr0 = math.sqrt(var) * ((1 - gm) * nd.inv_cdf(1 - 1 / N) + gm * nd.inv_cdf(1 - 1 / (N * math.e)))
    else:
        sr0 = 0.0
    return {"sr_ann": float(sr * math.sqrt(252)), "sr0_ann": float(sr0 * math.sqrt(252)),
            "prob": float(nd.cdf((sr - sr0) / math.sqrt(var)))}


# ============================================================ backtest engine
def simulate(d, signal, start=None, cost_bps=5.0, lag=1, cash=None):
    """-> dict of aligned arrays. held[i] = position decided `lag` bars earlier (lag=1: signal at close i-1 earns bar i).
    lag=0 is the LEAK (same-bar knowledge); it exists only so the leak detector can be tested."""
    pos = SIGNALS[signal][0](d) if isinstance(signal, str) else signal(d)
    n = len(pos)
    ret = np.full(n, np.nan)
    ret[1:] = d["adj"][1:] / d["adj"][:-1] - 1.0
    held = np.full(n, np.nan)
    if lag == 0:
        held[:] = pos
    else:
        held[lag:] = pos[:-lag]
    c = np.zeros(n) if cash is None else np.asarray(cash, float)
    ok = ~np.isnan(held) & ~np.isnan(ret) & ~np.isnan(c)
    if start is not None:
        ok &= d["dates"].astype("datetime64[Y]").astype(int) + 1970 >= int(start)
    if not ok.any():
        raise MTError("no valid bars for this signal/start (not enough history)")
    first = int(np.argmax(ok))
    if not ok[first:].all():
        bad = int(first + np.argmin(ok[first:]))
        raise MTError(f"gap in valid bars at {_dstr(d['dates'][bad])}")
    turn = np.zeros(n)
    turn[first + 1:] = np.abs(np.diff(held[first:]))
    strat = held * ret + (1.0 - held) * c - cost_bps / 1e4 * turn
    sl = slice(first, n)
    return {"dates": d["dates"][sl], "ret": ret[sl], "held": held[sl], "cash": c[sl], "strat": strat[sl],
            "turn": turn[sl], "first": first}


def period_stats(sim, a, b, dates_ok=True):
    """Strategy, buy&hold and exposure-matched stats on sim[a:b]."""
    ret, held, c, st, turn = (sim[k][a:b] for k in ("ret", "held", "cash", "strat", "turn"))
    dts = sim["dates"][a:b]
    w = float(held.mean())
    em = w * ret + (1.0 - w) * c
    ps, pb, pe = perf(st, dts, c), perf(ret, dts, c), perf(em, dts, c)
    yrs = len(st) / 252.0
    return {"from": _dstr(dts[0]), "to": _dstr(dts[-1]), "n": int(len(st)), "time_in_market_pct": w * 100,
            "trades_per_year": float((turn > 0).sum() / yrs) if yrs else None,
            "strategy": ps, "buyhold": pb, "exposure_matched": pe,
            "excess_vs_buyhold_pt": ps["cagr_pct"] - pb["cagr_pct"],
            "excess_vs_matched_pt": ps["cagr_pct"] - pe["cagr_pct"],
            "_s": st, "_e": em, "_c": c}


def run_backtest(d, signal, start=None, cost_bps=5.0, cash=None, n_boot=2000, seed=11, block=21, lag=1):
    sim = simulate(d, signal, start, cost_bps, lag, cash)
    m = len(sim["strat"])
    if m < 500:
        raise MTError(f"only {m} valid bars after warm-up; need >= 500 for a two-stage test")
    k = int(round(SPLIT * m))
    dev = period_stats(sim, 0, k)
    uns = period_stats(sim, k, m)
    full = period_stats(sim, 0, m)
    bt = boot_compare(uns["_s"], uns["_e"], uns["_c"], B=n_boot, block=block, seed=seed)
    p = bt["p"]
    ex = uns["excess_vs_matched_pt"]
    dsr_in = uns["_s"] - uns["_e"]          # deflate the information ratio of the thing being tested: excess vs matched
    sign_ok = dev["excess_vs_matched_pt"] > 0
    if signal == "buyhold":
        verdict, reason = "BASELINE", "reference only; nothing to test"
    else:
        passed = ex >= MIN_EXCESS_PT and p < ALPHA and sign_ok
        verdict = "PASS" if passed else "FAIL"
        why = []
        if ex < MIN_EXCESS_PT:
            why.append(f"unseen excess {ex:+.2f} pt/yr < +{MIN_EXCESS_PT:.1f}")
        if p >= ALPHA:
            why.append(f"p={p:.3f} >= {ALPHA}")
        if not sign_ok:
            why.append(f"develop-period excess {dev['excess_vs_matched_pt']:+.2f} pt/yr has the wrong sign")
        reason = ("no edge: " + "; ".join(why)) if not passed else \
            f"unseen excess {ex:+.2f} pt/yr over exposure-matched, p={p:.3f}, develop sign holds"
    out = {"signal": signal, "window": {"first": _dstr(sim["dates"][0]), "last": _dstr(sim["dates"][-1]), "bars": m},
           "develop": dev, "unseen": uns, "full": full, "bootstrap": bt, "p_value": p, "verdict": verdict,
           "verdict_reason": reason, "cost_bps": cost_bps, "lag_bars": lag,
           "dsr_inputs": dsr_in}
    return out


def _strip(per):
    return {k: v for k, v in per.items() if not k.startswith("_")}


def _clean_result(res):
    out = {k: v for k, v in res.items() if k != "dsr_inputs"}
    for k in ("develop", "unseen", "full"):
        out[k] = _strip(out[k])
    return out


# ---------------------------------------------------------- trials ledger
def trials_path():
    return data_dir() / "trials.jsonl"


def read_trials():
    p = trials_path()
    out = []
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def _tkey(rec):
    return (rec.get("signal"), rec.get("symbol"), rec.get("start"), rec.get("cost_bps"), rec.get("cash"))


def count_trials():
    return len({_tkey(r) for r in read_trials()})


def record_trial(rec):
    """Append once per distinct (signal, symbol, start, cost, cash). Re-running the identical test is not a new trial."""
    keys = {_tkey(r) for r in read_trials()}
    if _tkey(rec) in keys:
        return False
    paths.append_text(trials_path(), json.dumps(_py(rec)) + "\n")
    return True


def trial_record(sym, res, start, cash):
    u = res["unseen"]
    return {"timestamp": _now(), "signal": res["signal"], "symbol": sym, "start": start, "cost_bps": res["cost_bps"],
            "cash": cash or "zero", "unseen_excess_vs_matched_pt": _r(u["excess_vs_matched_pt"], 3),
            "unseen_sharpe": _r(u["strategy"]["sharpe"], 3), "p": _r(res["p_value"], 4), "verdict": res["verdict"]}


def multiplicity(p, n_trials):
    return {"trials": n_trials, "p_bonferroni": min(1.0, p * n_trials),
            "expected_false_passes": n_trials * ALPHA}


def load_context(sym, signal, cash_mode=None):
    d = load_series(sym)
    if signal == "curve":
        fd, fv = load_fred("T10Y2Y")
        d["curve"] = (fd, fv)
        d["curve_last"] = _dstr(fd[-1])
        if fd[-1] < d["dates"][-1] - np.timedelta64(10, "D"):
            d["warnings"].append(f"FRED T10Y2Y last observation {_dstr(fd[-1])} is behind the price data")
    cash = None
    if cash_mode == "tbill":
        fd, fv = load_fred("DGS3MO")
        cash = fred_asof(d["dates"], fd, fv, strict=True) / 100.0 / 252.0
        cash = np.where(np.isnan(cash), 0.0, cash)
    return d, cash


def backtest(sym, signal, start=None, cost_bps=5.0, cash_mode=None, n_boot=2000, seed=11, data=None, record=True):
    if signal not in SIGNALS:
        raise MTError(f"unknown signal {signal!r}; choose from {', '.join(SIGNALS)}")
    d, cash = data if data is not None else load_context(sym, signal, cash_mode)
    res = run_backtest(d, signal, start, cost_bps, cash, n_boot, seed)
    warns = list(d.get("warnings", []))
    if signal == "s1":
        if _norm(sym) != "QQQ":
            warns.append("S1 is defined for QQQ; on other symbols it is the same rule applied to that symbol's price")
        res["s1_crosscheck"] = s1_crosscheck(d)
        if not res["s1_crosscheck"]["match"]:
            warns.append("WARNING: S1 state differs from mt.mosaic replay logic on the same closes")
    if cost_bps == 0:
        warns.append("cost 0 bp: not a realistic test")
    if cash_mode != "tbill":
        warns.append("cash earns 0% while out: this understates a timing signal when rates are positive "
                     "(the exposure-matched baseline gets the same 0%); compare with --cash tbill")
    if signal == "random":
        warns.append("random is the noise control: a PASS here is a false positive, and counts as one")
    tr_u = res["unseen"]["trades_per_year"] * res["unseen"]["n"] / 252.0
    if tr_u < MIN_UNSEEN_DECISIONS:
        warns.append(f"only ~{tr_u:.0f} position changes in the unseen period: a verdict on so few decisions has very low power "
                     "(a real edge can fail here; so can a lucky one pass)")
    if res["unseen"]["n"] < 1000:
        warns.append(f"unseen period is only {res['unseen']['n']} bars (<4y): low power")
    trial = trial_record(sym, res, start, cash_mode)
    if signal != "buyhold" and record:
        record_trial(trial)
    n_tr = count_trials() if record else max(count_trials(), 1)
    mult = multiplicity(res["p_value"], max(n_tr, 1))
    dsr = deflated_sharpe(res["dsr_inputs"], max(n_tr, 1))
    out = _clean_result(res)
    out.update({"symbol": d["symbol"], "start": start, "cash": cash_mode or "zero (0%)", "multiple_testing": mult,
                "deflated_sharpe": dsr, "warnings": warns, **series_provenance(d),
                "as_of": _dstr(d["dates"][-1]),
                "bonferroni_pass": bool(res["verdict"] == "PASS" and mult["p_bonferroni"] < ALPHA)})
    if signal == "curve":
        out["source"] += " + " + FRED_SRC + " T10Y2Y"
    return out


def s1_crosscheck(d):
    """Compare my S1 state series with mt.mosaic.replay on the same price closes (every month-end)."""
    from . import mosaic
    px = {x.astype(dt.date): float(c) for x, c in zip(d["dates"], d["close"])}
    me = mosaic.month_ends(px)
    ref = {dd: st for dd, st, _ in mosaic.replay(me)}
    mine = s1_state(d["dates"], d["close"])
    bad = []
    n = 0
    for i, x in enumerate(d["dates"]):
        dd = x.astype(dt.date)
        if dd in ref and not (i == len(d["dates"]) - 1 and dd != me[-1][0]):
            n += 1
            if ("IN" if mine[i] == 1.0 else "OUT") != ref[dd]:
                bad.append(str(dd))
    cur = "IN" if mine[-1] == 1.0 else "OUT"
    return {"match": not bad, "month_ends_compared": n, "mismatches": bad[:5], "my_state_now": cur,
            "note": "compare with `mt s1 --json` state_asif"}


# ============================================================ forecast core
METHOD = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}   # the live method; see PRE-REGISTRATION RESULTS in the docstring
IV_MAP = {"SPY": "^VIX", "IWM": "^VIX", "QQQ": "^VXN"}
CAL_MIN_ORIGINS = 60


def _roll_mean(cs, n):
    out = np.full(len(cs), np.nan)
    out[n:] = (cs[n:] - cs[:-n]) / n
    return out


def reg_forecast(X, y, h, min_obs=500):
    """Walk-forward expanding OLS. Prediction at origin i uses coefficients fit on origins s <= i-h only (targets realized by i)."""
    n, k = X.shape
    ok = np.isfinite(X).all(1) & np.isfinite(y)
    Xs = X.copy()
    Xs[:, 1:] *= 1e4                                   # variances ~1e-4 -> O(1) for a well-conditioned solve
    ys = y * 1e4
    Xz = np.where(ok[:, None], Xs, 0.0)
    yz = np.where(ok, ys, 0.0)
    A = np.cumsum(Xz[:, :, None] * Xz[:, None, :], axis=0)
    b = np.cumsum(Xz * yz[:, None], axis=0)
    cnt = np.cumsum(ok)
    out = np.full(n, np.nan)
    if n <= h:
        return out
    i = np.arange(h, n)
    s = i - h
    g = cnt[s] >= min_obs
    i, s = i[g], s[g]
    if len(i):
        As = A[s] + (np.trace(A[s], axis1=1, axis2=2) / k * 1e-9)[:, None, None] * np.eye(k)
        coef = np.linalg.solve(As, b[s][:, :, None])[:, :, 0]
        out[i] = (Xs[i] * coef).sum(1) / 1e4
    return out


def iv_aligned(d):
    """Implied-vol index close known at each bar's close (same date, <= 4 days stale), as annualized % (NaN if missing)."""
    fd, fv = d["iv"]
    j = np.searchsorted(fd, d["dates"], side="right") - 1
    ok = (j >= 0) & ((d["dates"] - fd[np.clip(j, 0, None)]) <= np.timedelta64(4, "D"))
    return np.where(ok, fv[np.clip(j, 0, None)], np.nan)


def fhs_prepare(d, h, vol="blend"):
    adj, close = d["adj"], d["close"]
    n = len(adj)
    r = log_returns(adj)
    rp = log_returns(close)
    r2 = np.where(np.isnan(r), 0.0, r * r)
    ev = np.full(n, np.nan)
    if n > 26:
        v = float(np.mean(r2[1:26]))
        ev[25] = v
        for i in range(26, n):
            v = LAM * v + (1 - LAM) * r2[i]
            ev[i] = v
    cs2 = np.cumsum(r2)
    rv = np.full(n, np.nan)
    if n > MIN_HIST:
        rv[MIN_HIST:] = (cs2[MIN_HIST:] - cs2[:-MIN_HIST]) / MIN_HIST
    sig2 = 0.5 * ev + 0.5 * rv                          # v1 blend (variance space)
    blend2 = sig2.copy()
    if vol in ("har", "iv"):
        yv = np.full(n, np.nan)
        yv[:n - h] = (cs2[h:] - cs2[:-h]) / h           # realized mean r^2 over the next h bars (known only h bars later)
        if vol == "har":
            rv1, rv5, rv22 = r2.copy(), _roll_mean(cs2, 5), _roll_mean(cs2, 22)
            rv1[0] = np.nan
            X = np.column_stack([np.ones(n), rv1, rv5, rv22])
            pred = reg_forecast(X, yv, h)
            fall = rv22
        else:
            if "iv" not in d:
                raise MTError("implied-vol model needs d['iv']")
            ivv = (iv_aligned(d) / 100.0) ** 2 / 252.0
            X = np.column_stack([np.ones(n), ivv, blend2])
            pred = reg_forecast(X, yv, h)
            fall = blend2
        sig2 = np.where(np.isfinite(pred), np.where(pred > 0, pred, fall), np.nan)
    sig = np.sqrt(sig2)
    csr = np.cumsum(np.where(np.isnan(r), 0.0, r))
    Y = np.full(n, np.nan)
    if n > h:
        S = csr[h:] - csr[:-h]                 # S[i] = sum r[i+1..i+h]
        with np.errstate(invalid="ignore", divide="ignore"):
            Y[:n - h] = S / (sig[:n - h] * math.sqrt(h))
    mu = np.full(n, np.nan)
    mu[1:] = csr[1:] / np.arange(1, n)
    dd = np.where(np.isnan(r), 0.0, r - rp)
    csd = np.cumsum(dd)
    drag = np.full(n, np.nan)
    if n > MIN_HIST:
        drag[MIN_HIST:] = (csd[MIN_HIST:] - csd[:-MIN_HIST]) / MIN_HIST
    mk = d["dates"].astype("datetime64[M]")
    me = np.where(mk[1:] != mk[:-1])[0]
    return {"r": r, "r2": r2, "sig": sig, "ev": ev, "rv": rv, "Y": Y, "mu": mu, "drag": drag, "lc": np.log(close), "n": n,
            "cs2": cs2, "csr": csr, "h": h, "vol": vol, "me": me, "oos": {}, "cntY": np.cumsum(~np.isnan(Y))}


def gpd_fit(x):
    """Generalized Pareto fit to exceedances by probability-weighted moments (Hosking-Wallis); shape clipped to [-0.2, 0.5]."""
    x = np.sort(np.asarray(x, float))
    n = len(x)
    a0 = x.mean()
    a1 = np.mean((1 - (np.arange(1, n + 1) - 0.35) / n) * x)
    den = a0 - 2 * a1
    xi = 2 - a0 / den if den > 1e-12 else 0.0
    xic = min(0.5, max(-0.2, xi))
    beta = 2 * a0 * a1 / den if (den > 1e-12 and xic == xi) else a0 * (1 - xic)
    return float(xic), float(max(beta, 1e-9))


class TailModel:
    """GPD tails of the (median-centered) standardized sums Yc; thresholds at the 10% / 90% quantiles."""
    def __init__(self, Yc, p_u=0.10):
        self.p_u = p_u
        self.lo_u = float(-np.quantile(Yc, p_u))        # loss-side threshold (positive)
        self.up_u = float(np.quantile(Yc, 1 - p_u))
        self.lo = gpd_fit(-Yc[-Yc > self.lo_u] - self.lo_u)
        self.up = gpd_fit(Yc[Yc > self.up_u] - self.up_u)

    @staticmethod
    def _q(u, fit, p_u, p):
        xi, beta = fit
        x = beta * math.log(p_u / p) if abs(xi) < 1e-9 else beta / xi * ((p_u / p) ** xi - 1)
        return u + x

    def lower_q(self, p):
        return -self._q(self.lo_u, self.lo, self.p_u, p)

    def upper_q(self, p):
        return self._q(self.up_u, self.up, self.p_u, p)

    def lower_cdf(self, z):
        """P(Yc <= z) for z below -lo_u."""
        xi, beta = self.lo
        x = -z - self.lo_u
        if abs(xi) < 1e-9:
            return self.p_u * math.exp(-x / beta)
        base = 1 + xi * x / beta
        return 0.0 if base <= 0 else self.p_u * base ** (-1 / xi)


def forecast_at(prep, t, h, method=None, minhist=250):
    """Forecast made at the close of bar t using ONLY bars <= t (Y windows must be fully realized by t)."""
    m = method or METHOD
    Ys = prep["Y"][:t - h + 1]
    Ys = Ys[~np.isnan(Ys)]
    if len(Ys) < minhist or np.isnan(prep["sig"][t]):
        raise MTError(f"not enough history for a {h}-day forecast (need > {MIN_HIST + h + minhist} bars)")
    med = float(np.mean(Ys)) if m.get("center") == "mean" else float(np.median(Ys))
    Yc = Ys - med                                # median log return = shrunk drift (spec); skew is kept, not removed
    qY = np.quantile(Yc, LEVELS)
    tm = None
    if m["tail"] == "evt":
        tm = TailModel(Yc)
        qY[0] = min(tm.lower_q(0.05), qY[1])
        qY[4] = max(tm.upper_q(0.05), qY[3])
    c = cal_factor(prep, t, h, m) if m["cal"] else 1.0
    sd = prep["sig"][t]
    scale = c * sd * math.sqrt(h)
    shift = (DRIFT_SHRINK * prep["mu"][t] - prep["drag"][t]) * h
    q = shift + scale * qY
    ret = shift + scale * Yc

    def p_below(x):
        z = (x - shift) / scale
        if tm is not None and z < -tm.lo_u:
            return tm.lower_cdf(z)
        return float(np.mean(Yc <= z))

    return {"sig_daily": float(sd), "qlog": q, "p_up": float(np.mean(ret > 0)),
            "p_d10": p_below(math.log(0.9)), "p_d20": p_below(math.log(0.8)),
            "n_hist": int(len(Ys)), "n_d10": int(np.sum(ret <= math.log(0.9))), "n_d20": int(np.sum(ret <= math.log(0.8))),
            "ewma_ann": float(math.sqrt(prep["ev"][t] * 252)), "rv_ann": float(math.sqrt(prep["rv"][t] * 252)),
            "mu_ann": float(DRIFT_SHRINK * prep["mu"][t] * 252), "drag_ann": float(prep["drag"][t] * 252),
            "scale_c": float(c), "shift": float(shift), "med_Y": med, "evt": tm is not None, "p_below": p_below,
            "evt_shape": None if tm is None else (tm.lo[0], tm.up[0])}


def cal_factor(prep, t, h, m):
    """(c) scale calibration from EARLIER month-end origins, each scored with its own out-of-sample forecast (nested)."""
    key = (m["vol"], m["tail"])
    if key not in prep["oos"]:
        base = {"vol": m["vol"], "cal": False, "tail": m["tail"]}
        rows = []
        for s in prep["me"]:
            if s + h > prep["n"] - 1:
                break
            if prep["cntY"][max(s - h, 0)] < 250 or np.isnan(prep["sig"][s]):
                continue
            f = forecast_at(prep, int(s), h, base)
            q = f["qlog"]
            rows.append((int(s), q[0], q[2], q[4], prep["lc"][s + h] - prep["lc"][s]))
        prep["oos"][key] = np.array(rows).reshape(-1, 5)
    o = prep["oos"][key]
    o = o[o[:, 0] <= t - h]
    if len(o) < CAL_MIN_ORIGINS:
        return 1.0
    y, q05, q50, q95 = o[:, 4], o[:, 1], o[:, 2], o[:, 3]
    e = np.where(y > q50, (y - q50) / np.maximum(q95 - q50, 1e-12), (q50 - y) / np.maximum(q50 - q05, 1e-12))
    return float(min(2.0, max(0.7, np.quantile(e, 0.90))))


def path_matrix(prep, t, h, f):
    """(m, h) simulated log-return paths from the same standardized-path bootstrap used for the quantiles."""
    csr = prep["csr"]
    idx = np.where(~np.isnan(prep["Y"][:t - h + 1]))[0]
    W = np.lib.stride_tricks.sliding_window_view(csr, h + 1)[idx]
    P = (W[:, 1:] - W[:, :1]) / prep["sig"][idx][:, None]
    k = np.arange(1, h + 1)
    P = P - (k / h) * math.sqrt(h) * f["med_Y"]                 # same median centering as the terminal distribution
    return f["shift"] * k / h + f["scale_c"] * prep["sig"][t] * P


def path_stats(prep, t, h, f):
    """Max drawdown and touch probabilities over the next h bars from whole standardized h-day paths (same bootstrap as the quantiles)."""
    L = path_matrix(prep, t, h, f)
    peak = np.maximum(np.maximum.accumulate(L, axis=1), 0.0)
    mdd = (1 - np.exp(-(peak - L).max(axis=1))) * 100
    mn = L.min(axis=1)
    return {"mdd_mean": float(mdd.mean()), "mdd_p50": float(np.percentile(mdd, 50)), "mdd_p75": float(np.percentile(mdd, 75)),
            "mdd_p95": float(np.percentile(mdd, 95)), "touch10": float(np.mean(mn <= math.log(0.9))),
            "touch20": float(np.mean(mn <= math.log(0.8)))}


FAN_LEVELS = (0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95)
FAN_KEYS = ("p05", "p10", "p25", "p50", "p75", "p90", "p95")


def chart_data(prep, t, h, f, px):
    """Fan (cone over time) and terminal-return density from the simulated paths."""
    L = path_matrix(prep, t, h, f)
    q = np.quantile(L, FAN_LEVELS, axis=0)
    fan = {"days": list(range(1, h + 1))}
    for key, row in zip(FAN_KEYS, q):
        fan[key] = [round(float(px * math.exp(v)), 4) for v in row]
    term = (np.exp(L[:, -1]) - 1) * 100
    lo, hi = np.quantile(term, [0.005, 0.995])
    edges = np.linspace(lo, hi, 41)
    cnt, _ = np.histogram(term, bins=edges)
    tot = cnt.sum()
    z = (term - term.mean()) / term.std() if term.std() > 0 else np.zeros_like(term)
    dens = {"edges_pct": [round(float(e), 4) for e in edges], "counts": [float(c / tot) for c in cnt],
            "mass_in_range": float(tot / len(term)), "mean_pct": float(term.mean()), "p50_pct": float(np.median(term)),
            "skew": float((z ** 3).mean()), "n_paths": int(len(term))}
    return fan, dens


def base_quantiles(prep, t, h):
    """Unconditional expanding quantiles of h-day price log returns from windows fully realized by t."""
    lc = prep["lc"]
    R = lc[h:t + 1] - lc[:t + 1 - h]
    return np.quantile(R, LEVELS), float(np.mean(R > 0))


def pinball(y, q):
    q = np.asarray(q)
    tau = np.asarray(LEVELS)
    e = y - q
    return float(np.mean(np.maximum(tau * e, (tau - 1) * e)))


def method_for(d, method=None):
    """The method actually usable for this series (implied-vol model only where an IV series is attached)."""
    m = dict(method or METHOD)
    if m["vol"] == "iv" and "iv" not in d:
        m["vol"] = "blend"
    return m


def attach_iv(d, method=None):
    m = method or METHOD
    if m["vol"] == "iv" and "iv" not in d:
        sym = IV_MAP.get(str(d["symbol"]).upper())
        if sym:
            try:
                x = load_series(sym)
                if x.get("stale"):
                    raise MTError("stale volatility index history")
                d["iv"] = (x["dates"], x["close"])
                d["iv_source"] = x.get("source", "Supplied volatility-index history")
            except MTError as e:
                d["warnings"].append(f"implied-vol series {sym} unavailable ({e}); using the blend")
    return d


def method_label(m):
    return (f"{VERSION}: filtered historical simulation, vol = " +
            {"blend": f"EWMA({LAM}) + 1y realized 50/50 (variance)", "har": "HAR-RV expanding OLS", "iv": "implied-vol regression (walk-forward)"}[m["vol"]]
            + (", scale-calibrated from earlier origins" if m["cal"] else "") + (", GPD tails" if m["tail"] == "evt" else ", empirical tails")
            + f", drift {DRIFT_SHRINK} x expanding mean, no trend/momentum conditioning")


def forecast(d, h=21, track=None, method=None):
    """Today's forecast from the last settled close. track: dict from evaluate() or None."""
    m = method_for(d, method)
    prep = fhs_prepare(d, h, m["vol"])
    t = prep["n"] - 1
    f = forecast_at(prep, t, h, m)
    ps = path_stats(prep, t, h, f)
    px = float(d["close"][t])
    fan, dens = chart_data(prep, t, h, f, px)
    qp = {k: px * math.exp(v) for k, v in zip(QN, f["qlog"])}
    qpct = {k: (math.exp(v) - 1) * 100 for k, v in zip(QN, f["qlog"])}
    warns = list(d.get("warnings", []))
    if f["n_d10"] < 5 and not f["evt"]:
        warns.append(f"P(drop>10%) rests on {f['n_d10']} historical windows (<5): treat as a lower bound")
    if f["n_d20"] < 5 and not f["evt"]:
        warns.append(f"P(drop>20%) rests on {f['n_d20']} historical windows (<5): treat as a lower bound, tail risk is understated by any history")
    _, pb = base_quantiles(prep, t, h)
    warns.append(f"{f['n_hist']} overlapping history windows are ~{f['n_hist'] // h} independent ones")
    tr = None
    useful = {"vol": {"skill": False}, "tails": {"calibrated": False}, "direction": {"edge": False}}
    if track:
        v = track.get("vol", {})
        qd = track.get("quantiles", {})
        pu = track.get("prob_up", {})
        c90, c50 = qd.get("coverage_90", {}), qd.get("coverage_50", {})
        tr = {"vol_skill_pct": v.get("skill_pct"), "vol_skill_ci_pct": v.get("skill_ci_pct"), "vol_skill": v.get("skill"),
              "coverage_90_pct": c90.get("actual_pct"), "coverage_50_pct": c50.get("actual_pct"),
              "direction_edge": bool(track.get("direction", {}).get("edge", False)),
              "brier_skill_pct": pu.get("skill_pct"), "n": track.get("n_origins"),
              "first_origin": track.get("first_origin"), "last_origin": track.get("last_origin")}
        useful = {"vol": {"skill": bool(v.get("skill", False))},
                  "tails": {"calibrated": bool(c90 and c50 and abs(c90["actual_pct"] - 90) <= 3 and abs(c50["actual_pct"] - 50) <= 5)},
                  "direction": {"edge": bool(tr["direction_edge"])}}
        warns += [w for w in track.get("warnings", []) if w.startswith(("SMALL", "OVERLAP"))]
        for key, lab in (("coverage_90", "p05-p95"), ("coverage_50", "p25-p75")):
            c = qd.get(key, {})
            if c and not c.get("within_2se", True):
                way = "too narrow (outcomes escaped more often than stated)" if c["actual_pct"] < c["nominal_pct"] else "too wide"
                warns.append(f"MISCALIBRATED: walk-forward {lab} band hit {c['actual_pct']:.0f}% vs nominal {c['nominal_pct']:.0f}%: bands were {way}")
    verdict = verdict_line(tr)
    out = {"symbol": d["symbol"], "horizon_days": h, "as_of": _dstr(d["dates"][t]), "price": round(px, 4),
           "vol_ann_pct": _r(f["sig_daily"] * math.sqrt(252) * 100),
           "quantiles": {k: round(v, 4) for k, v in qp.items()},
           "quantiles_pct": {k: _r(v) for k, v in qpct.items()},
           "p_up_pct": _r(f["p_up"] * 100), "p_drop10_pct": _r(f["p_d10"] * 100), "p_drop20_pct": _r(f["p_d20"] * 100),
           "p_touch10_pct": _r(ps["touch10"] * 100), "p_touch20_pct": _r(ps["touch20"] * 100),
           "max_drawdown_pct": {"mean": _r(-ps["mdd_mean"]), "p50": _r(-ps["mdd_p50"]), "p75": _r(-ps["mdd_p75"]), "p95": _r(-ps["mdd_p95"])},
           "track_record": tr, "tested_band_record": None if d.get("provider") else _band_record(d["symbol"]),
           "useful": useful, "verdict": verdict, "method": method_label(m),
           "vol_components": {"ewma_ann_pct": _r(f["ewma_ann"] * 100), "realized_1y_ann_pct": _r(f["rv_ann"] * 100)},
           "drift_ann_pct": _r(f["mu_ann"] * 100), "dividend_drag_ann_pct": _r(f["drag_ann"] * 100),
           "scale_calibration_c": _r(f["scale_c"], 3), "fan": fan, "density": dens,
           "calibration": (track or {}).get("calibration"), "shown_policy": shown_policy(track),
           "history": {"dates": [_dstr(x) for x in d["dates"][-max(16, round(h * 1.2) + 1):]],
                       "close": d["close"][-max(16, round(h * 1.2) + 1):].tolist()},
           "n_history_windows": f["n_hist"], "base_rate_up_pct": _r(pb * 100), **series_provenance(d), "warnings": warns}
    return out


def _band_record(sym):
    try:
        from . import track as _tk
        return _tk.lookup(sym)
    except Exception:
        return None


def shown_policy(track):
    """What the UI should emphasize, from the walk-forward evidence only."""
    if not track:
        why = "no walk-forward track record"
        return {"vol": "dim", "tails": "dim", "direction": "hide", "reasons": {"vol": why, "tails": why, "direction": "no demonstrated edge"}}
    v, q, di = track["vol"], track["quantiles"], track["direction"]
    c90, c50 = q["coverage_90"]["actual_pct"], q["coverage_50"]["actual_pct"]
    ci = v["skill_ci_pct"]
    measured = (isinstance(ci, (list, tuple, np.ndarray)) and len(ci) == 2
                and all(x is not None and math.isfinite(x) for x in (*ci, v.get("skill_pct"))))
    vol_ok = bool(measured and ci[0] > 0)
    tails_ok = abs(c90 - 90) <= 3 and abs(c50 - 50) <= 5
    return {"vol": "show" if vol_ok else "dim", "tails": "show" if tails_ok else "dim",
            "direction": "dim" if di["edge"] else "hide",
            "reasons": {"vol": (f"QLIKE skill {v['skill_pct']:+.1f}% vs the stronger naive baseline, 95% CI {ci[0]:+.1f}..{ci[1]:+.1f} "
                               + ("excludes 0" if vol_ok else "includes 0") if measured else "volatility skill unavailable for this horizon"),
                        "tails": f"walk-forward 90% band hit {c90:.1f}% (needs 87-93), 50% band hit {c50:.1f}% (needs 45-55)"
                                 + ("" if tails_ok else ": bands not reliable, treat as indicative"),
                        "direction": ("edge indicated in walk-forward but unconfirmed until the forward ledger agrees" if di["edge"]
                                      else "no demonstrated edge over the base rate")}}


def _gammaincc(a, x):
    """Regularized upper incomplete gamma Q(a, x) (series / continued fraction)."""
    if x <= 0:
        return 1.0
    g = a * math.log(x) - x - math.lgamma(a)
    if x < a + 1:
        ap, sm = a, 1.0 / a
        dl = sm
        for _ in range(1000):
            ap += 1
            dl *= x / ap
            sm += dl
            if abs(dl) < abs(sm) * 1e-15:
                break
        return 1.0 - sm * math.exp(g)
    b = x + 1 - a
    c, dd = 1e300, 1.0 / b
    hh = dd
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2
        dd = an * dd + b
        dd = 1e-300 if abs(dd) < 1e-300 else dd
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        dd = 1.0 / dd
        de = dd * c
        hh *= de
        if abs(de - 1) < 1e-15:
            break
    return math.exp(g) * hh


def chi2_sf(x, k):
    return _gammaincc(k / 2.0, x / 2.0)


def verdict_line(tr):
    if not tr or tr.get("n") is None:
        return "No track record available: treat this forecast as unvalidated."
    edge = tr["direction_edge"]
    ds = ("Direction: walk-forward Brier skill vs base rate is positive with CI above 0 (unconfirmed until the forward ledger agrees)"
          if edge else "Direction: no demonstrated edge over base rate")
    vs = tr.get("vol_skill_pct")
    ci = tr.get("vol_skill_ci_pct")
    vol = ("volatility forecast skill: " + ("yes" if tr.get("vol_skill") else "no") +
           (f" ({vs:+.1f}% vs naive" + ("" if tr.get("vol_skill") or not ci else f", 95% CI {ci[0]:+.1f}..{ci[1]:+.1f} includes 0") + ")"
            if vs is not None else ""))
    return f"{ds}; {vol}"


# ============================================================ walk-forward evaluation
def origins_monthly(d, h, min_years, prep=None):
    dates = d["dates"]
    n = len(dates)
    mk = dates.astype("datetime64[M]")
    me = np.where(mk[1:] != mk[:-1])[0]
    cut = dates[0] + np.timedelta64(int(round(min_years * 365.25)), "D")
    lo = MIN_HIST + h + 250
    return [int(t) for t in me if dates[t] >= cut and t >= lo and t + h <= n - 1
            and (prep is None or (prep["cntY"][t - h] >= 250 and not np.isnan(prep["sig"][t])))]


def _ci_skill(la, lb, idx):
    num, den = la[idx].mean(1), lb[idx].mean(1)
    sk = (1 - num / den) * 100
    return [float(np.percentile(sk, 2.5)), float(np.percentile(sk, 97.5))]


def evaluate(d, h=21, min_years=5, n_boot=2000, seed=7, method=None, arrays=False):
    m = meth = method_for(d, method)
    prep = fhs_prepare(d, h, m["vol"])
    orgs = origins_monthly(d, h, min_years, prep)
    if len(orgs) < 12:
        raise MTError(f"only {len(orgs)} walk-forward origins (need >= 12): not enough history")
    n_o = len(orgs)
    r, lc = prep["r"], prep["lc"]
    cs2 = prep["cs2"]
    sig_f, rv_t, rv_const, rv_pers = [], [], [], []
    qm, qb, y, pup, pbase = [], [], [], [], []
    dd_p95, dd_p50, dd_real, touch10, real_touch10 = [], [], [], [], []
    pit, pd10 = [], []
    for t in orgs:
        f = forecast_at(prep, t, h, m)
        ps = path_stats(prep, t, h, f)
        dd_p95.append(ps["mdd_p95"]); dd_p50.append(ps["mdd_p50"]); touch10.append(ps["touch10"])
        path = prep["lc"][t + 1:t + h + 1] - prep["lc"][t]
        dd_real.append((1 - math.exp(-float((np.maximum(np.maximum.accumulate(path), 0.0) - path).max()))) * 100)
        real_touch10.append(float(path.min() <= math.log(0.9)))
        bq, pb = base_quantiles(prep, t, h)
        sig_f.append(f["sig_daily"])
        rv_t.append(math.sqrt((cs2[t + h] - cs2[t]) / h))                  # realized daily vol over the next h bars
        rv_const.append(math.sqrt(cs2[t] / t))                             # constant long-run vol (expanding)
        rv_pers.append(math.sqrt((cs2[t] - cs2[t - h]) / h))               # trailing h-day realized vol
        qm.append(f["qlog"]); qb.append(bq)
        y.append(lc[t + h] - lc[t]); pup.append(f["p_up"]); pbase.append(pb)
        pit.append(f["p_below"](lc[t + h] - lc[t])); pd10.append(f["p_d10"])
    sig_f, rv_t, rv_const, rv_pers = map(np.array, (sig_f, rv_t, rv_const, rv_pers))
    qm, qb, y, pup, pbase = map(np.array, (qm, qb, y, pup, pbase))
    spacing = float(np.mean(np.diff(orgs))) if n_o > 1 else float("nan")
    block = max(2, math.ceil(h / 21)) + 1
    idx = boot_idx(n_o, n_boot, block, seed)
    warns = []
    if n_o < 60:
        warns.append(f"SMALL n: {n_o} walk-forward origins; CIs are wide and coverage is noisy")
    if h > 21:
        warns.append(f"OVERLAP: h={h} > monthly spacing (~{spacing:.0f} bars): outcome windows overlap; "
                     f"bootstrap block = {block} origins (~{block * spacing:.0f} bars >= h) but effective n is smaller than {n_o}")
    # ---- volatility
    def qlike(f, t_):
        ratio = (t_ / f) ** 2
        return ratio - np.log(ratio) - 1
    def mse(f, t_):
        return ((t_ - f) * math.sqrt(252) * 100) ** 2
    L = {}
    for name, fn in (("qlike", qlike), ("mse", mse)):
        lm, lc_, lp = fn(sig_f, rv_t), fn(rv_const, rv_t), fn(rv_pers, rv_t)
        L[name] = {"model": float(lm.mean()), "const_vol": float(lc_.mean()), "persistence": float(lp.mean()),
                   "skill_vs_const_pct": float((1 - lm.mean() / lc_.mean()) * 100),
                   "skill_vs_persistence_pct": float((1 - lm.mean() / lp.mean()) * 100),
                   "skill_vs_const_ci_pct": _ci_skill(lm, lc_, idx), "skill_vs_persistence_ci_pct": _ci_skill(lm, lp, idx)}
    lm = qlike(sig_f, rv_t)
    lbs = {"const": qlike(rv_const, rv_t), "pers": qlike(rv_pers, rv_t)}
    best = min(lbs, key=lambda k: 1 - lm.mean() / lbs[k].mean())      # the stronger (smaller-skill) baseline
    lb = lbs[best]
    ci = _ci_skill(lm, lb, idx)
    vol = {"qlike": L["qlike"], "mse": L["mse"], "baseline_used": "constant long-run vol" if best == "const" else "trailing h-day realized vol",
           "skill_pct": float((1 - lm.mean() / lb.mean()) * 100), "skill_ci_pct": ci, "skill": bool(ci[0] > 0),
           "mean_forecast_vol_ann_pct": float(sig_f.mean() * math.sqrt(252) * 100),
           "mean_realized_vol_ann_pct": float(rv_t.mean() * math.sqrt(252) * 100)}
    # ---- quantiles
    pm = np.array([pinball(yy, q) for yy, q in zip(y, qm)])
    pb_ = np.array([pinball(yy, q) for yy, q in zip(y, qb)])
    qskill = float((1 - pm.mean() / pb_.mean()) * 100)
    in90 = (y >= qm[:, 0]) & (y <= qm[:, 4])
    in50 = (y >= qm[:, 1]) & (y <= qm[:, 3])
    def cov(m, nominal):
        a = float(m.mean())
        se = math.sqrt(nominal * (1 - nominal) / n_o)
        return {"nominal_pct": nominal * 100, "actual_pct": a * 100, "se_pct": se * 100, "within_2se": bool(abs(a - nominal) <= 2 * se)}
    below = {k: float(np.mean(y < qm[:, i])) * 100 for i, k in enumerate(QN)}
    quant = {"pinball": {"model": float(pm.mean()), "baseline_unconditional": float(pb_.mean()), "skill_pct": qskill,
                         "skill_ci_pct": _ci_skill(pm, pb_, idx)},
             "coverage_90": cov(in90, 0.9), "coverage_50": cov(in50, 0.5), "share_below_quantile_pct": below}
    # ---- P(up) calibration and direction
    up = (y > 0).astype(float)
    bm, bb = (pup - up) ** 2, (pbase - up) ** 2
    edges = [0, 0.4, 0.5, 0.6, 0.7, 1.0001]
    rel = []
    for a, b in zip(edges[:-1], edges[1:]):
        m = (pup >= a) & (pup < b)
        if m.any():
            rel.append({"bin": f"{a:.1f}-{min(b, 1):.1f}", "n": int(m.sum()), "mean_forecast_pct": float(pup[m].mean() * 100),
                        "observed_pct": float(up[m].mean() * 100)})
    brier = {"model": float(bm.mean()), "base_rate": float(bb.mean()), "skill_pct": float((1 - bm.mean() / bb.mean()) * 100),
             "skill_ci_pct": _ci_skill(bm, bb, idx), "reliability": rel}
    hit_m = ((pup > 0.5) == (up == 1)).astype(float)
    hit_b = ((pbase > 0.5) == (up == 1)).astype(float)
    hd = hit_m - hit_b
    dsb = hd[idx].mean(1) * 100
    hd_ci = [float(np.percentile(dsb, 2.5)), float(np.percentile(dsb, 97.5))]
    edge = bool(brier["skill_ci_pct"][0] > 0 and hit_m.mean() >= hit_b.mean())
    direction = {"hit_model_pct": float(hit_m.mean() * 100), "hit_base_rate_pct": float(hit_b.mean() * 100),
                 "diff_pts": float(hd.mean() * 100), "diff_ci_pts": hd_ci, "realized_up_pct": float(up.mean() * 100),
                 "edge": edge}
    dd_p95, dd_p50, dd_real = map(np.array, (dd_p95, dd_p50, dd_real))
    pit, pd10 = np.array(pit), np.array(pd10)
    cal = calibration_block(d, orgs, h, pit, pup, up, pd10, y, qm, in90, in50)
    drawdown = {"realized_above_forecast_p95_pct": float(np.mean(dd_real > dd_p95) * 100), "nominal_p95_pct": 5.0,
                "realized_above_forecast_p50_pct": float(np.mean(dd_real > dd_p50) * 100), "nominal_p50_pct": 50.0,
                "touch10_forecast_mean_pct": float(np.mean(touch10) * 100), "touch10_realized_pct": float(np.mean(real_touch10) * 100)}
    res = {"symbol": d["symbol"], "horizon_days": h, "n_origins": n_o, "first_origin": _dstr(d["dates"][orgs[0]]),
            "last_origin": _dstr(d["dates"][orgs[-1]]), "mean_origin_spacing_bars": spacing,
            "bootstrap": {"draws": n_boot, "mean_block_origins": block, "seed": seed}, "vol": vol, "quantiles": quant,
            "prob_up": brier, "direction": direction, "drawdown": drawdown, "calibration": cal, "warnings": warns,
            "data_as_of": _dstr(d["dates"][-1]), "version": VERSION, "method": meth}
    if arrays:
        res["_arrays"] = {"orgs": np.array(orgs), "qlike": lm, "pinball": pm, "in90": in90, "in50": in50,
                          "pit": pit, "qlike_const": lbs["const"], "qlike_pers": lbs["pers"], "pinball_base": pb_}
    return res


def reliability(pred, obs, nb=5):
    """Equal-count bins by forecast probability: [{bin_lo, bin_hi, p_pred_mean, p_real, n}] (percent)."""
    pred, obs = np.asarray(pred, float), np.asarray(obs, float)
    order = np.argsort(pred, kind="stable")
    out = []
    for g in np.array_split(order, nb):
        if len(g):
            out.append({"bin_lo": float(pred[g].min() * 100), "bin_hi": float(pred[g].max() * 100),
                        "p_pred_mean": float(pred[g].mean() * 100), "p_real": float(obs[g].mean() * 100), "n": int(len(g))})
    return out


def calibration_block(d, orgs, h, pit, pup, up, pd10, y, qm, in90, in50):
    n = len(orgs)
    cnt, edges = np.histogram(pit, bins=10, range=(0.0, 1.0))
    exp = n / 10.0
    chi = float(((cnt - exp) ** 2 / exp).sum())
    pv = chi2_sf(chi, 9)
    dates = [_dstr(d["dates"][t]) for t in orgs]
    win = 60
    roll = [{"date": dates[i], "cov90": float(in90[i - win + 1:i + 1].mean() * 100), "cov50": float(in50[i - win + 1:i + 1].mean() * 100)}
            for i in range(win - 1, n)]
    last = range(max(0, n - 36), n)
    band = [{"date": dates[i], "p05": float((math.exp(qm[i, 0]) - 1) * 100), "p95": float((math.exp(qm[i, 4]) - 1) * 100),
             "realized": float((math.exp(y[i]) - 1) * 100)} for i in last]
    return {"n": n, "horizon_days": h,
            "pit_hist": {"edges": [round(float(e), 2) for e in edges], "counts": [int(c) for c in cnt], "chi2": chi, "chi2_p": float(pv),
                         "uniform_ok": bool(pv >= 0.05),
                         "note": "origins are monthly" + ("" if h <= 21 else f"; h={h} > 21 so outcomes overlap and the chi-square p is too optimistic")},
            "reliability": {"p_up": reliability(pup, up), "p_drop10": reliability(pd10, (np.asarray(y) <= math.log(0.9)).astype(float))},
            "coverage_rolling": roll, "realized_vs_band": band}


def cached_eval(d, h, min_years=5, method=None):
    key = f"{VERSION}-{d['symbol']}-{h}-{min_years}-{_series_signature(d)}-{json.dumps(method_for(d, method), sort_keys=True)}"
    p = CACHE_DIR / "predict" / (hashlib.sha1(key.encode()).hexdigest() + ".json")
    try:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        pass
    ev = _py(evaluate(d, h, min_years, method=method))
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        paths.atomic_write_text(p, json.dumps(ev))
    except OSError:
        pass
    return ev


def eval_report(d, h, min_years, method=None):
    ev = cached_eval(d, h, min_years, method)
    v, q, pr, di = ev["vol"], ev["quantiles"], ev["prob_up"], ev["direction"]
    ev = dict(ev)
    ev["verdict"] = verdict_line({"n": ev["n_origins"], "direction_edge": di["edge"], "vol_skill_pct": v["skill_pct"],
                                  "vol_skill": v["skill"]})
    ev["shown_policy"] = shown_policy(ev)
    ev.update({**series_provenance(d), "as_of": ev["data_as_of"]})
    ev["warnings"] = list(d.get("warnings", [])) + ev["warnings"]
    return ev


# ============================================================ forward ledger
def ledger_path():
    from . import paths as _p
    _p.ensure_data_dir()
    return data_dir() / "forecast_ledger.jsonl"


def read_ledger():
    p = ledger_path()
    out = []
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            try:
                e = json.loads(line)
                if isinstance(e, dict) and {"symbol", "as_of", "h"} <= e.keys():
                    out.append(e)
            except ValueError:
                pass
    return out


def _log_window(day, provider):
    """Earliest safe data availability through the next regular US session open."""
    from . import mosaic
    from .tz import eastern
    if not mosaic.is_session(day):
        raise MTError("forecast origin was not a scheduled US trading session")
    eastern_zone = eastern()
    nxt = dt.datetime.combine(mosaic.next_session(day), dt.time(9, 30), eastern_zone)
    if provider == "Stooq":
        # This CSV never qualifies a same-day close.
        start = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(), eastern_zone)
    else:
        close = dt.datetime.combine(day, dt.time(13 if mosaic.early_close(day) else 16), eastern_zone)
        start = close + (dt.timedelta(hours=4) if provider == "Equibles" else dt.timedelta(minutes=10))
    return start.timestamp(), nxt.timestamp()


def _valid_ledger_time(e):
    try:
        day = dt.date.fromisoformat(e["as_of"])
        first, end = _log_window(day, e["provider"])
        stamp = dt.datetime.strptime(e["logged_utc"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
        return first <= stamp.timestamp() < end
    except (MTError, KeyError, TypeError, ValueError, OverflowError, OSError):
        return False


def _horizon_continuous(dates, start, h):
    from . import mosaic
    expected = dates[start].astype(dt.date)
    for day in dates[start + 1:start + h + 1]:
        expected = mosaic.next_session(expected)
        if day.astype(dt.date) != expected:
            return False
    return True


def _require_live_origin(d, now):
    if d.get("stale"):
        raise MTError("cannot log a new forecast from stale prices")
    if d.get("log_eligible") is False or ("provider" in d and not d.get("log_eligible")):
        raise MTError("cannot log a new forecast outside the validated window for its settled close")
    if d.get("log_until_epoch") is not None and now >= d["log_until_epoch"]:
        raise MTError("cannot log a new forecast after the next session has opened")
    if d.get("provider"):
        first, end = _log_window(d["dates"][-1].astype(dt.date), d["provider"])
        if not first <= now < end:
            raise MTError("cannot log a new forecast outside the settled-close forward window")


def log_forecast(d, h=21, method=None):
    _require_live_origin(d, time_now())
    m = method_for(d, method)
    prep = fhs_prepare(d, h, m["vol"])
    t = prep["n"] - 1
    f = forecast_at(prep, t, h, m)
    bq, pb = base_quantiles(prep, t, h)
    entry = {"symbol": d["symbol"], "h": h, "as_of": _dstr(d["dates"][t]), "price": float(d["close"][t]),
             "vol_ann_pct": f["sig_daily"] * math.sqrt(252) * 100,
             "q_logret": dict(zip(QN, map(float, f["qlog"]))), "q_price": dict(zip(QN, (float(d["close"][t] * math.exp(v)) for v in f["qlog"]))),
             "p_up": f["p_up"], "base_q_logret": dict(zip(QN, map(float, bq))), "base_p_up": pb,
             "method": method_label(m), **series_provenance(d)}
    entry.pop("fresh_until_epoch", None)
    entry.pop("history_coverage", None)
    for e in read_ledger():
        if (e["symbol"], e["as_of"], e["h"]) == (entry["symbol"], entry["as_of"], h):
            return e, False
    now = time_now()
    _require_live_origin(d, now)
    entry["logged_utc"] = dt.datetime.fromtimestamp(now, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    paths.append_text(ledger_path(), json.dumps(_py(entry)) + "\n")
    return entry, True


def load_ledger_series(entries):
    """Request the same feed as the original forecast, independent of current provider priority."""
    series = {}
    keys = {(e["symbol"], e.get("provider")) for e in entries}
    for sym, provider in sorted(keys, key=lambda k: (k[0], k[1] or "")):
        try:
            series[sym, provider] = load_series(sym, provider=provider) if provider else load_series(sym)
        except MTError:
            pass
    return series


def score_ledger(entries, series_by_sym):
    """Score matured entries (h trading bars elapsed after as_of) against realized settled closes."""
    rows, pending = [], []
    for e in entries:
        d = series_by_sym.get((e["symbol"], e.get("provider")), series_by_sym.get(e["symbol"]))
        if d is None:
            pending.append({**_head(e), "reason": "no matching price history"})
            continue
        if (e.get("provider"), e.get("basis")) != (d.get("provider"), d.get("basis")):
            pending.append({**_head(e), "reason": "original provider or price basis unavailable"})
            continue
        if d.get("provider") and e.get("input_version") != FORECAST_INPUT_VERSION:
            pending.append({**_head(e), "reason": "original forecast lacks verified price provenance"})
            continue
        if d.get("provider") and not _valid_ledger_time(e):
            pending.append({**_head(e), "reason": "forecast was not logged in the verified forward window"})
            continue
        i = np.searchsorted(d["dates"], np.datetime64(e["as_of"]))
        if i >= len(d["dates"]) or d["dates"][i] != np.datetime64(e["as_of"]):
            pending.append({**_head(e), "reason": "as_of bar not found"})
            continue
        if i + e["h"] > len(d["dates"]) - 1:
            pending.append({**_head(e), "bars_elapsed": int(len(d["dates"]) - 1 - i), "reason": f"{len(d['dates']) - 1 - i}/{e['h']} bars elapsed"})
            continue
        if d.get("provider") and not _horizon_continuous(d["dates"], i, e["h"]):
            pending.append({**_head(e), "reason": "missing or unexpected session within forecast horizon"})
            continue
        y = math.log(d["close"][i + e["h"]] / d["close"][i])
        qm = np.array([e["q_logret"][k] for k in QN])
        qb = np.array([e["base_q_logret"][k] for k in QN])
        up = float(y > 0)
        rows.append({"symbol": e["symbol"], "as_of": e["as_of"], "h": e["h"], "realized_pct": (math.exp(y) - 1) * 100,
                     "pinball_model": pinball(y, qm), "pinball_base": pinball(y, qb),
                     "in90": bool(qm[0] <= y <= qm[4]), "in50": bool(qm[1] <= y <= qm[3]),
                     "brier_model": (e["p_up"] - up) ** 2, "brier_base": (e["base_p_up"] - up) ** 2,
                     "hit_model": float((e["p_up"] > 0.5) == (up == 1)), "hit_naive_up": up})
    n = len(rows)
    out = {"n_matured": n, "n_pending": len(pending), "pending": pending, "rows": rows}
    if n:
        pm, pb = np.mean([r["pinball_model"] for r in rows]), np.mean([r["pinball_base"] for r in rows])
        out.update({"pinball_model": float(pm), "pinball_base": float(pb), "pinball_skill_pct": float((1 - pm / pb) * 100),
                    "coverage_90_pct": float(np.mean([r["in90"] for r in rows]) * 100),
                    "coverage_50_pct": float(np.mean([r["in50"] for r in rows]) * 100),
                    "brier_model": float(np.mean([r["brier_model"] for r in rows])),
                    "brier_base": float(np.mean([r["brier_base"] for r in rows])),
                    "hit_model_pct": float(np.mean([r["hit_model"] for r in rows]) * 100),
                    "hit_naive_up_pct": float(np.mean([r["hit_naive_up"] for r in rows]) * 100)})
    out["warnings"] = ([f"TOO FEW TO CONCLUDE: {n} matured entries (< 30); overlapping entries for the same symbol are not independent"]
                       if n < 30 else [])
    return out


def _head(e):
    return {"symbol": e["symbol"], "as_of": e["as_of"], "h": e["h"]}


# ============================================================ scorecard
DEFAULT_SYMBOLS = ["SPY", "QQQ", "IWM", "TLT", "GLD", "XLK", "XLE", "AAPL", "MSFT", "NVDA", "JPM"]


def scorecard(symbols, signals=None, start=None, cost_bps=5.0, n_boot=2000, seed=11, use_cache=True, record=True):
    signals = signals or CANDIDATES
    key = json.dumps([symbols, signals, start, cost_bps, n_boot, seed, VERSION, FORECAST_INPUT_VERSION,
                      os.environ.get("MT_PRICE_SOURCE"), str(dt.date.today())])
    cp = CACHE_DIR / "predict" / ("scorecard-" + hashlib.sha1(key.encode()).hexdigest() + ".json")
    if use_cache and cp.exists():
        try:
            out = json.loads(cp.read_text(encoding="utf-8-sig"))
            out["cached"] = True
            return out
        except (OSError, ValueError):
            pass
    rows, errors, warns, as_ofs, sources = [], [], [], [], set()
    stale = False
    for sym in symbols:
        try:
            base = load_series(sym)
        except MTError as e:
            errors.append(str(e))
            continue
        as_ofs.append(_dstr(base["dates"][-1]))
        sources.add(series_provenance(base)["source"])
        stale |= bool(base.get("stale"))
        if base.get("stale"):
            warns.extend(f"{sym}: {w}" for w in base.get("warnings", ()))
        for sg in signals:
            try:
                d = dict(base)
                cash = None
                if sg == "curve":
                    d["curve"] = load_fred("T10Y2Y")
                res = backtest(sym, sg, start, cost_bps, None, n_boot, seed, data=(d, cash), record=record)
            except MTError as e:
                errors.append(f"{sym}/{sg}: {e}")
                continue
            u = res["unseen"]
            rows.append({"signal": sg, "symbol": d["symbol"], "unseen_excess_pt": _r(u["excess_vs_matched_pt"]),
                         "unseen_excess_vs_buyhold_pt": _r(u["excess_vs_buyhold_pt"]), "time_in_market_pct": _r(u["time_in_market_pct"], 0),
                         "p": _r(res["p_value"], 3), "verdict": res["verdict"], "unseen_from": u["from"], "unseen_to": u["to"]})
    n_tr = max(count_trials(), len(rows)) if record else len(rows)
    for r in rows:
        r["p_bonferroni"] = _r(min(1.0, r["p"] * n_tr), 3)
    npass = sum(r["verdict"] == "PASS" for r in rows)
    passed = [f"{r['signal']}/{r['symbol']}" for r in rows if r["verdict"] == "PASS"]
    bonf = [f"{r['signal']}/{r['symbol']}" for r in rows if r["verdict"] == "PASS" and r["p_bonferroni"] < ALPHA]
    N = len(rows)
    exp = N * ALPHA
    if N == 0:
        bottom = "No trials could be run."
    elif npass == 0:
        bottom = f"0 of {N} trials passed (about {exp:.1f} expected by chance alone). No edge found."
    else:
        bottom = (f"{npass} of {N} trials passed (about {exp:.1f} expected by chance alone): {', '.join(passed)}. "
                  + (f"{len(bonf)} survive Bonferroni across {n_tr} trials." if bonf else
                     f"None survives Bonferroni across {n_tr} trials; a pass count near the chance level is not evidence of an edge."))
    ctl = [r for r in rows if r["signal"] == "random"]
    if any(r["verdict"] == "PASS" for r in ctl):
        warns.append("the noise control (random) passed: the pass rate is partly false positives")
    out = {"rows": rows, "n_trials": N, "n_pass": npass, "expected_by_chance": exp, "passed": passed,
           "passed_bonferroni": bonf, "ledger_trials": n_tr, "bottom_line": bottom, "errors": errors, "warnings": warns,
           "cost_bps": cost_bps, "start": start, "source": " + ".join(sorted(sources)) or "No validated price history",
           "as_of": max(as_ofs) if as_ofs else None, "retrieved_utc": _now(), "cached": False, "stale": stale}
    if sources and "curve" in signals:
        out["source"] += " + " + FRED_SRC + " T10Y2Y"
    if N and not errors and not stale:
        try:
            cp.parent.mkdir(parents=True, exist_ok=True)
            paths.atomic_write_text(cp, json.dumps(_py(out)))
        except OSError:
            pass
    return out


# ============================================================ rendering / commands
def _f(x, d=2, sign=False, suf=""):
    if x is None:
        return "-"
    return (f"{x:+.{d}f}" if sign else f"{x:.{d}f}") + suf


def render_forecast(o):
    h = o["horizon_days"]
    print(f"FORECAST {o['symbol']}  horizon {h} trading days  |  made from the {o['as_of']} settled close ({o['price']:,.2f})")
    vc = o["vol_components"]
    print(f"Volatility (annualized): {o['vol_ann_pct']:.1f}%   [EWMA 0.94: {vc['ewma_ann_pct']:.1f}%, 1y realized: {vc['realized_1y_ann_pct']:.1f}%]")
    rows = [{"q": k, "price": f"{o['quantiles'][k]:,.2f}", "chg": f"{o['quantiles_pct'][k]:+.2f}%"} for k in QN]
    table(rows, ["q", "price", "chg"], right={"price", "chg"})
    print(f"P(up) {o['p_up_pct']:.1f}%   P(drop > 10%) {o['p_drop10_pct']:.2f}%   P(drop > 20%) {o['p_drop20_pct']:.2f}%"
          f"   (drift {o['drift_ann_pct']:+.1f}%/yr shrunk toward 0; {o['base_rate_up_pct']:.0f}% of past windows rose)")
    md = o["max_drawdown_pct"]
    print(f"Path risk over {h} days: P(touch -10%) {o['p_touch10_pct']:.1f}%  P(touch -20%) {o['p_touch20_pct']:.2f}%   "
          f"max drawdown mean {md['mean']:.1f}%  median {md['p50']:.1f}%  p75 {md['p75']:.1f}%  p95 {md['p95']:.1f}%")
    tr = o["track_record"]
    if tr and tr["n"]:
        print(f"Track record (walk-forward, {tr['n']} monthly origins {tr['first_origin']}..{tr['last_origin']}): "
              f"vol skill {_f(tr['vol_skill_pct'], 1, True, '%')} vs better naive baseline "
              f"(95% CI {_f(tr['vol_skill_ci_pct'][0], 1)}..{_f(tr['vol_skill_ci_pct'][1], 1)}); "
              f"p05-p95 band hit {_f(tr['coverage_90_pct'], 1)}% (nominal 90), p25-p75 {_f(tr['coverage_50_pct'], 1)}% (nominal 50); "
              f"Brier skill vs base rate {_f(tr['brier_skill_pct'], 1, True, '%')}")
    else:
        print("Track record: unavailable")
    lk = o.get("tested_band_record")
    if lk:
        print(f"Tested band record ({o['symbol']}, {lk['n']} month-end origins, as of {lk['as_of']}): 90% band hit {lk['cov90']:.1f}%, "
              f"50% band {lk['cov50']:.1f}% -> {lk['label'].upper()}. Direction: no demonstrated edge (unproven).")
    else:
        print("Tested band record: not in the cache (run `mt forecast-table` once).")
    u = o["useful"]
    print(f"Useful: volatility {'YES' if u['vol']['skill'] else 'no'} | tails calibrated {'YES' if u['tails']['calibrated'] else 'no'} "
          f"(90% band within 3 pts and 50% band within 5 pts in walk-forward) | direction edge {'YES' if u['direction']['edge'] else 'no'}")
    print(f"VERDICT: {o['verdict']}")
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o['as_of']} close | retrieved {o['retrieved_utc']}")


def render_eval(o):
    v, q, pr, di = o["vol"], o["quantiles"], o["prob_up"], o["direction"]
    print(f"FORECAST-EVAL {o['symbol']}  h={o['horizon_days']}  walk-forward n={o['n_origins']} month-end origins "
          f"{o['first_origin']}..{o['last_origin']}  (fit on data[:t] only; bootstrap block {o['bootstrap']['mean_block_origins']} origins, "
          f"{o['bootstrap']['draws']} draws)")
    header("Volatility forecast vs naive baselines (lower loss is better; skill = 1 - model/baseline)")
    rows = []
    for nm in ("qlike", "mse"):
        x = v[nm]
        rows.append({"loss": nm.upper(), "model": f"{x['model']:.4g}", "const": f"{x['const_vol']:.4g}", "persist": f"{x['persistence']:.4g}",
                     "skill_vs_const": f"{x['skill_vs_const_pct']:+.1f}% [{x['skill_vs_const_ci_pct'][0]:+.1f},{x['skill_vs_const_ci_pct'][1]:+.1f}]",
                     "skill_vs_persist": f"{x['skill_vs_persistence_pct']:+.1f}% [{x['skill_vs_persistence_ci_pct'][0]:+.1f},{x['skill_vs_persistence_ci_pct'][1]:+.1f}]"})
    table(rows, ["loss", "model", "const", "persist", "skill_vs_const", "skill_vs_persist"], right={"model", "const", "persist"})
    print(f"Headline vol skill (QLIKE vs {v['baseline_used']}, the stronger baseline): {v['skill_pct']:+.1f}% "
          f"[95% CI {v['skill_ci_pct'][0]:+.1f}, {v['skill_ci_pct'][1]:+.1f}] -> {'skill' if v['skill'] else 'no demonstrated skill'}")
    print(f"mean forecast vol {v['mean_forecast_vol_ann_pct']:.1f}% vs mean realized {v['mean_realized_vol_ann_pct']:.1f}% (annualized)")
    header("Quantiles (log-return space)")
    pb = q["pinball"]
    print(f"pinball loss {pb['model']:.5f} vs unconditional {pb['baseline_unconditional']:.5f}: skill {pb['skill_pct']:+.1f}% "
          f"[{pb['skill_ci_pct'][0]:+.1f}, {pb['skill_ci_pct'][1]:+.1f}]")
    for k, nom in (("coverage_90", "p05-p95"), ("coverage_50", "p25-p75")):
        c = q[k]
        print(f"coverage {nom}: nominal {c['nominal_pct']:.0f}%  actual {c['actual_pct']:.1f}% (+/-{c['se_pct']:.1f} 1se)  "
              f"{'ok' if c['within_2se'] else 'MISCALIBRATED (outside 2se)'}")
    print("share of outcomes below each quantile: " + "  ".join(f"{k} {x:.1f}% (nom {float(k[1:]):.0f})" for k, x in q["share_below_quantile_pct"].items()))
    dd = o["drawdown"]
    print(f"path simulation: realized max drawdown exceeded the forecast p95 in {dd['realized_above_forecast_p95_pct']:.1f}% of origins (nominal 5), "
          f"the median in {dd['realized_above_forecast_p50_pct']:.1f}% (nominal 50); P(touch -10%) forecast {dd['touch10_forecast_mean_pct']:.1f}% vs realized {dd['touch10_realized_pct']:.1f}%")
    header("P(up) calibration and direction")
    table([{"bin": r["bin"], "n": r["n"], "forecast": f"{r['mean_forecast_pct']:.1f}%", "observed": f"{r['observed_pct']:.1f}%"} for r in pr["reliability"]],
          ["bin", "n", "forecast", "observed"], right={"n", "forecast", "observed"})
    print(f"Brier {pr['model']:.4f} vs always-base-rate {pr['base_rate']:.4f}: skill {pr['skill_pct']:+.2f}% "
          f"[95% CI {pr['skill_ci_pct'][0]:+.2f}, {pr['skill_ci_pct'][1]:+.2f}]")
    print(f"direction hit rate {di['hit_model_pct']:.1f}% vs base-rate guess {di['hit_base_rate_pct']:.1f}% "
          f"(diff {di['diff_pts']:+.1f} pts, 95% CI {di['diff_ci_pts'][0]:+.1f}..{di['diff_ci_pts'][1]:+.1f}); realized up {di['realized_up_pct']:.1f}% of origins")
    print(f"VERDICT: {o['verdict']}")
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | data as of {o['as_of']} | retrieved {o['retrieved_utc']}")


def render_backtest(o):
    w = o["window"]
    print(f"BACKTEST {o['signal']} on {o['symbol']}  |  {w['first']}..{w['last']} ({w['bars']} bars)  |  cost {o['cost_bps']:g} bp/trade  |  cash {o['cash']}  |  1-day signal lag")
    print(f"rule: {SIGNALS[o['signal']][1]}")
    rows = []
    for lab, per in (("develop (first 60%)", o["develop"]), ("UNSEEN (last 40%)", o["unseen"])):
        for who, key in (("strategy", "strategy"), ("buy&hold", "buyhold"), ("exposure-matched", "exposure_matched")):
            m = per[key]
            rows.append({"period": f"{lab} {per['from']}..{per['to']}" if who == "strategy" else "", "series": who,
                         "CAGR%": _f(m["cagr_pct"]), "vol%": _f(m["vol_pct"], 1), "Sharpe": _f(m["sharpe"]),
                         "maxDD%": _f(m["max_dd_pct"], 1), "worstYr%": _f(m["worst_year_pct"], 1),
                         "in-mkt%": _f(per["time_in_market_pct"], 0) if who != "buy&hold" else "100"})
    table(rows, ["period", "series", "CAGR%", "vol%", "Sharpe", "maxDD%", "worstYr%", "in-mkt%"],
          right={"CAGR%", "vol%", "Sharpe", "maxDD%", "worstYr%", "in-mkt%"})
    for lab, per in (("develop", o["develop"]), ("unseen", o["unseen"])):
        print(f"{lab}: excess CAGR vs buy&hold {per['excess_vs_buyhold_pt']:+.2f} pt/yr, vs exposure-matched {per['excess_vs_matched_pt']:+.2f} pt/yr; "
              f"{per['trades_per_year']:.1f} trades/yr")
    bt = o["bootstrap"]
    ci = bt["excess_ann_ci_pct"]
    sd = bt["sharpe_diff_ci"]
    print(f"unseen bootstrap ({bt['draws']} draws, stationary block ~{bt['block']}d): one-sided p = {o['p_value']:.3f}; "
          f"excess return 95% CI {ci[0]:+.1f}..{ci[1]:+.1f} pt/yr; Sharpe difference vs matched 95% CI "
          f"{_f(sd[0], 2, True)}..{_f(sd[1], 2, True)}")
    m = o["multiple_testing"]
    print(f"VERDICT (unseen only): {o['verdict']} - {o['verdict_reason']}")
    print(f"Multiple testing: {m['trials']} distinct backtests logged in {trials_path()}; Bonferroni-adjusted p = {m['p_bonferroni']:.3f} "
          f"(p x {m['trials']}); about {m['expected_false_passes']:.1f} false passes expected by chance at 5%."
          + (" This PASS does NOT survive Bonferroni." if o["verdict"] == "PASS" and not o["bonferroni_pass"] else ""))
    ds = o["deflated_sharpe"]
    if m["trials"] > 1 and ds["prob"] is not None:
        print(f"DEFLATED SHARPE WARNING: with {m['trials']} trials the best no-skill info ratio (excess vs exposure-matched) is expected near {ds['sr0_ann']:.2f}; "
              f"unseen info ratio vs matched {ds['sr_ann']:.2f} -> probability it beats that bar {ds['prob'] * 100:.0f}%")
    if "s1_crosscheck" in o:
        c = o["s1_crosscheck"]
        print(f"S1 cross-check vs mt.mosaic replay: {'MATCH' if c['match'] else 'MISMATCH'} on {c['month_ends_compared']} month-ends; my state now {c['my_state_now']} ({c['note']})")
    for x in o["warnings"]:
        print(f"WARNING: {x}")
    print(f"Source: {o['source'].strip()} | as of {o['as_of']} | retrieved {o['retrieved_utc']}")


def render_scorecard(o):
    rows = [{"signal": r["signal"], "symbol": r["symbol"], "unseen_excess_pt/yr": f"{r['unseen_excess_pt']:+.2f}",
             "in-mkt%": _f(r["time_in_market_pct"], 0), "p": f"{r['p']:.3f}", "p_bonf": f"{r['p_bonferroni']:.2f}", "verdict": r["verdict"]}
            for r in o["rows"]]
    print("SCORECARD: unseen last 40% of each history, excess CAGR over the exposure-matched baseline, "
          f"{o['cost_bps']:g} bp costs, PASS needs >= +{MIN_EXCESS_PT:.1f} pt/yr and p < 0.05 and the develop-period sign")
    table(rows, ["signal", "symbol", "unseen_excess_pt/yr", "in-mkt%", "p", "p_bonf", "verdict"],
          right={"unseen_excess_pt/yr", "in-mkt%", "p", "p_bonf"})
    print(f"BOTTOM LINE: {o['bottom_line']}")
    for w in o["warnings"] + o["errors"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o['as_of']} | retrieved {o['retrieved_utc']}{' | cached today' if o.get('cached') else ''}")


def render_score(o):
    print(f"FORWARD LEDGER {ledger_path()}: {o['n_matured']} matured, {o['n_pending']} pending")
    if o["n_matured"]:
        table([{"symbol": r["symbol"], "as_of": r["as_of"], "h": r["h"], "realized": f"{r['realized_pct']:+.2f}%",
                "pinball": f"{r['pinball_model']:.4f}", "base": f"{r['pinball_base']:.4f}", "in90": "y" if r["in90"] else "N",
                "in50": "y" if r["in50"] else "N"} for r in o["rows"]],
              ["symbol", "as_of", "h", "realized", "pinball", "base", "in90", "in50"], right={"h", "realized", "pinball", "base"})
        print(f"pinball skill vs unconditional {o['pinball_skill_pct']:+.1f}%; p05-p95 coverage {o['coverage_90_pct']:.0f}% (nom 90), "
              f"p25-p75 {o['coverage_50_pct']:.0f}% (nom 50); Brier {o['brier_model']:.4f} vs base {o['brier_base']:.4f}; "
              f"direction hit {o['hit_model_pct']:.0f}% vs always-up {o['hit_naive_up_pct']:.0f}%")
    for p in o["pending"][:12]:
        print(f"pending: {p['symbol']} {p['as_of']} h={p['h']} ({p.get('reason')})")
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o.get('as_of')} | retrieved {o['retrieved_utc']}")


def arg_method(a):
    """Experimental method switches (all rejected or unconfirmed in the pre-registered study; defaults = the live method)."""
    m = dict(METHOD)
    for k in ("vol", "cal", "tail", "center"):
        v = getattr(a, "m_" + k, None)
        if v is not None:
            m[k] = v
    return m


def cmd_forecast(a):
    words = a.words
    act = words[0].lower()
    if act == "log":
        syms = words[1:]
        if not syms:
            raise MTError("usage: mt forecast log SYMBOL... [--h 21]")
        res, warns = [], []
        for s in syms:
            d = attach_iv(load_series(s), arg_method(a))
            e, new = log_forecast(d, a.h, arg_method(a))
            res.append({**e, "new": new})
            warns += [f"{e['symbol']}: {w}" for w in d["warnings"]]
        out = {"entries": res, "ledger": str(ledger_path()),
               "source": " + ".join(sorted({r.get("source", "Legacy forecast (source unverified)") for r in res})),
               "as_of": max(r["as_of"] for r in res),
               "retrieved_utc": _now(), "warnings": warns}
        def render(o):
            table([{"symbol": r["symbol"], "as_of": r["as_of"], "h": r["h"], "price": f"{r['price']:,.2f}", "vol%": f"{r['vol_ann_pct']:.1f}",
                    "p05": f"{r['q_price']['p05']:,.2f}", "p50": f"{r['q_price']['p50']:,.2f}", "p95": f"{r['q_price']['p95']:,.2f}",
                    "p_up": f"{r['p_up'] * 100:.0f}%", "status": "logged" if r["new"] else "already logged"} for r in o["entries"]],
                  ["symbol", "as_of", "h", "price", "vol%", "p05", "p50", "p95", "p_up", "status"], right={"h", "price", "vol%", "p05", "p50", "p95", "p_up"})
            for w in o["warnings"]:
                print(f"WARNING: {w}")
            print(f"Ledger: {o['ledger']} (idempotent per symbol/as_of/h). Score later with `mt forecast score`.")
            print(f"Source: {o['source']} | as of {o['as_of']} close | retrieved {o['retrieved_utc']}")
        emit(a, _py(out), render)
        return
    if act == "score":
        ents = read_ledger()
        series = load_ledger_series(ents)
        out = score_ledger(ents, series)
        out.update({"source": "Forecast ledger and matching settled price histories",
                    "as_of": max((d_["dates"][-1] for d_ in series.values()), default=None),
                    "retrieved_utc": _now()})
        out["as_of"] = _dstr(out["as_of"]) if out["as_of"] is not None else None
        emit(a, _py(out), render_score)
        return
    if len(words) != 1:
        raise MTError("usage: mt forecast SYMBOL | mt forecast log SYMBOL... | mt forecast score")
    mth = arg_method(a)
    d = attach_iv(load_series(words[0]), mth)
    try:
        track = cached_eval(d, a.h, 5, mth)
    except MTError as e:
        track = None
        d["warnings"].append(f"track record unavailable: {e}")
    emit(a, _py(forecast(d, a.h, track, mth)), render_forecast)


def cmd_eval(a):
    mth = arg_method(a)
    d = attach_iv(load_series(a.symbol), mth)
    emit(a, _py(eval_report(d, a.h, a.start_year_min, mth)), render_eval)


def cmd_backtest(a):
    out = backtest(a.symbol, a.signal.lower(), a.start, a.cost_bps, None if a.cash == "zero" else a.cash, a.boot, a.seed)
    emit(a, _py(out), render_backtest)


def cmd_scorecard(a):
    syms = a.symbols or DEFAULT_SYMBOLS
    out = scorecard(syms, None, a.start, a.cost_bps, a.boot, a.seed, use_cache=not a.fresh)
    emit(a, _py(out), render_scorecard)


def add_method_flags(p):
    g = p.add_argument_group("experimental method switches (see PRE-REGISTRATION RESULTS: none beat the default)")
    g.add_argument("--vol", dest="m_vol", choices=["blend", "har", "iv"], help="vol model (default blend)")
    g.add_argument("--cal", dest="m_cal", action="store_const", const=True, help="scale calibration from earlier origins")
    g.add_argument("--tail", dest="m_tail", choices=["emp", "evt"], help="tail model")
    g.add_argument("--center", dest="m_center", choices=["median", "mean"], help="center the distribution on its median (default, drift shrunk) or mean")


def register(sub):
    def mk(name, fn, help):
        p = sub.add_parser(name, help=help)
        p.add_argument("--json", action="store_true", help="machine-readable output")
        p.set_defaults(func=fn)
        return p
    p = mk("forecast", cmd_forecast, "probabilistic h-day forecast + track record; `forecast log SYM...` / `forecast score` = forward ledger")
    p.add_argument("words", nargs="+", metavar="SYMBOL|log|score")
    p.add_argument("--h", type=int, default=21, help="horizon in trading days (default 21)")
    add_method_flags(p)
    p = mk("forecast-eval", cmd_eval, "strict walk-forward scoring of the forecast method on one symbol")
    p.add_argument("symbol")
    p.add_argument("--h", type=int, default=21)
    p.add_argument("--start-year-min", type=float, default=5, help="first origin after this many years of history")
    add_method_flags(p)
    p = mk("backtest", cmd_backtest, "honest two-stage signal backtest: " + ", ".join(SIGNALS))
    p.add_argument("signal", choices=list(SIGNALS))
    p.add_argument("symbol")
    p.add_argument("--start", help="first calendar year to test (default: all history)")
    p.add_argument("--cost-bps", type=float, default=5.0)
    p.add_argument("--cash", choices=["zero", "tbill"], default="zero", help="return on cash while out (default 0)")
    p.add_argument("--boot", type=int, default=2000, help="bootstrap draws")
    p.add_argument("--seed", type=int, default=11)
    p = mk("scorecard", cmd_scorecard, "run every signal on every symbol (unseen period) and count passes vs chance")
    p.add_argument("--symbols", nargs="+", help="default: " + " ".join(DEFAULT_SYMBOLS))
    p.add_argument("--start")
    p.add_argument("--cost-bps", type=float, default=5.0)
    p.add_argument("--boot", type=int, default=2000)
    p.add_argument("--seed", type=int, default=11)
    p.add_argument("--fresh", action="store_true", help="ignore today's cached scorecard")
