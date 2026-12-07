"""mt risk: RISK forecasting from the existing vol forecast. Volatility is predictable; direction is NOT (always reported UNPROVEN).

Three components, all tested under the pre-registered protocol docs/RISK_PROTOCOL.md (results: docs/RISK_RESULTS.md):
  1. P(max drawdown from today >= 5/10/20% within 21/63 trading days): filtered historical simulation (V1), empirical vol-conditional frequency (V2),
     or their average (V3), all driven by predict.py's vol forecast (sig[t], EWMA/1y blend).
  2. Vol regime label (low/normal/high/crisis) by the trailing 1260-bar percentile of forecast vol, with that regime's historical forward drawdown/dispersion.
  3. Sizing hint: vol-target scale = target_vol / forecast_vol, capped at 1.5x gross, never short. A hint, not an order.
Every component carries a tag, PASS or NO-EDGE, from the tested record in TESTED (filled from the single final run). Components that failed say NO-EDGE.

Run the study:  python -m mt.risk dev     (develop only, series truncated before the holdout; writes /tmp/risk_dev.json)
                python -m mt.risk final   (once; needs the dev file; evaluates the holdout for the dev-selected variant)
"""
import json
import math
import sys
import tempfile

import numpy as np

from . import predict as P
from .core import MTError

VERSION = "risk-v1"
HS = np.datetime64("2023-12-01")          # holdout start (last 3 years before the 2026-12-06 run)
BURN_YEARS = 8
STEP = 5                                  # weekly origin grid
HORIZONS = (21, 63)
THRESH = (0.05, 0.10, 0.20)
CELLS = [(h, k) for h in HORIZONS for k in THRESH]
CLIP = (0.002, 0.998)
UNIVERSE = ["SPY", "QQQ", "IWM", "XLK", "AAPL", "MSFT", "JPM", "XOM", "NVDA"]
VARIANTS = ("V1", "V2", "V3")
REGIMES = ("low", "normal", "high", "crisis")
REG_CUTS = (25.0, 75.0, 95.0)
REG_WIN, REG_MIN = 1260, 500
TARGET_VOL = 0.15
CAP = 1.5                                 # project rule: cap 1.5x gross, no shorting
COST_BPS = 5.0
DIRECTION = "UNPROVEN"

# Tested record from the single final run of 2026-12-06 (protocol sha256 d6c48e91..., docs/RISK_RESULTS.md). Universe SPY QQQ IWM XLK AAPL MSFT JPM XOM NVDA,
# dev = origins ending before 2023-12-01, holdout = 2023-12-01 to 2026-12-04. Pass bar failed for probabilities, regime and sizing overall.
TESTED = {
    "selected": "V1",
    "prob": {"pass": False, "dev_skill": 0.0995, "hold_skill": -0.0263, "hold_ci": [-0.1256, 0.0682], "dev_pos": 9, "hold_pos": 4, "n_sym": 9,
             "dev_logloss": 0.0937, "hold_logloss": -0.0289,
             "cells": {"21d_5pct": "NO-EDGE", "21d_10pct": "NO-EDGE", "21d_20pct": "NO-EDGE", "63d_5pct": "NO-EDGE", "63d_10pct": "NO-EDGE",
                       "63d_20pct": "NO-EDGE"}},
    "regime": {"pass": False, "dev_pass": True, "hold_pass": False},
    "sizing": {"pass": False, "sharpe_pass": False, "mdd_pass": True, "dev_sharpe_diff": 0.072, "hold_sharpe_diff": -0.065, "hold_mdd_better": 8,
               "dev_mdd_better": 9, "n_sym": 9},
}


# ============================================================ building blocks
def realized_mdd(A, h):
    """Max drawdown (peak includes today's level) over the next h bars from each bar; NaN where the window is not realized."""
    n = len(A)
    out = np.full(n, np.nan)
    if n > h:
        W = np.lib.stride_tricks.sliding_window_view(np.asarray(A, float), h + 1)
        out[:n - h] = (1 - W / np.maximum.accumulate(W, axis=1)).max(axis=1)
    return out


def prepare(d, h):
    """Per-(series, horizon) state. Everything indexed at t is computable from bars <= t, except `rm`/`ev` which are outcomes (use only s <= t-h)."""
    prep = P.fhs_prepare(d, h)
    n, sig, csr = prep["n"], prep["sig"], prep["csr"]
    fin = np.isfinite(sig)
    fv = int(np.argmax(fin)) if fin.any() else n
    Pm = np.full((n, h), np.nan)
    if n > h:
        W = np.lib.stride_tricks.sliding_window_view(csr, h + 1)
        with np.errstate(invalid="ignore", divide="ignore"):
            Pm[:n - h] = (W[:, 1:] - W[:, :1]) / sig[:n - h, None]
    rm = realized_mdd(d["adj"], h)
    ev = np.stack([(rm >= k).astype(float) for k in THRESH], 1)
    ev[np.isnan(rm)] = np.nan
    return {"h": h, "prep": prep, "fv": fv, "Pm": Pm, "rm": rm, "ev": ev, "cs": np.cumsum(np.nan_to_num(ev), axis=0), "n": n}


def baseline_at(H, t):
    """Unconditional frequency of each event over windows realized by t (s <= t-h), expanding."""
    s = t - H["h"]
    return H["cs"][s] / (s + 1)


def p_v1(H, t):
    """V1 filtered historical simulation: standardized realized paths, mean-centered (predict-v4), scaled by today's vol, drift = 0.25 x expanding mean."""
    h, prep, fv = H["h"], H["prep"], H["fv"]
    R = H["Pm"][fv:t - h + 1]
    if len(R) < 250 or not np.isfinite(prep["sig"][t]):
        return np.full(len(THRESH), np.nan)
    med = R[:, -1].mean() / math.sqrt(h)
    kk = np.arange(1, h + 1) / h
    shift = P.DRIFT_SHRINK * prep["mu"][t] * h
    L = shift * kk + prep["sig"][t] * (R - kk * math.sqrt(h) * med)
    pk = np.maximum(np.maximum.accumulate(L, axis=1), 0.0)
    dd = (pk - L).max(axis=1)
    return np.array([float(np.mean(dd >= -math.log(1 - k))) for k in THRESH])


def p_v2(H, t):
    """V2 empirical conditional: realized frequency among the M past origins whose forecast vol is nearest to today's."""
    h, fv, sig = H["h"], H["fv"], H["prep"]["sig"]
    m = t - h + 1 - fv
    if m < 250 or not np.isfinite(sig[t]):
        return np.full(len(THRESH), np.nan)
    M = max(250, int(0.15 * m))
    dist = np.abs(np.log(sig[fv:t - h + 1]) - math.log(sig[t]))
    idx = np.argpartition(dist, M - 1)[:M] + fv
    return H["ev"][idx].mean(axis=0)


def probs_at(H, t, variant):
    if variant == "V1":
        return p_v1(H, t)
    if variant == "V2":
        return p_v2(H, t)
    return 0.5 * (p_v1(H, t) + p_v2(H, t))


def burn_index(d, years=BURN_YEARS):
    return int(np.searchsorted(d["dates"], d["dates"][0] + np.timedelta64(int(years * 365.25), "D")))


def regime_pct(sig, t, fv):
    lo = max(fv, t - REG_WIN + 1)
    if t - lo + 1 < REG_MIN or not np.isfinite(sig[t]):
        return float("nan")
    return float(100.0 * np.mean(sig[lo:t + 1] <= sig[t]))


def regime_label(pct):
    if not math.isfinite(pct):
        return None
    return REGIMES[int(np.searchsorted(REG_CUTS, pct, side="right"))]


def eval_symbol(d, need=("V1", "V2")):
    """All weekly-grid origins after the burn-in with realized outcomes. Returns {h: {...arrays...}, 'reg': {...}} (21-day regime records)."""
    n = len(d["dates"])
    t0 = burn_index(d)
    out = {}
    for h in HORIZONS:
        H = prepare(d, h)
        ts = [t for t in range(t0, n - h, STEP) if np.isfinite(H["prep"]["sig"][t]) and t - h + 1 - H["fv"] >= 250]
        rec = {"t": np.array(ts, dtype=int), "p1": [], "p2": [], "base": [], "y": []}
        for t in ts:
            rec["p1"].append(p_v1(H, t) if "V1" in need else np.full(3, np.nan))
            rec["p2"].append(p_v2(H, t) if "V2" in need else np.full(3, np.nan))
            rec["base"].append(baseline_at(H, t))
            rec["y"].append(H["ev"][t])
        for k in ("p1", "p2", "base", "y"):
            rec[k] = np.array(rec[k]).reshape(-1, 3)
        rec["d0"] = d["dates"][rec["t"]]
        rec["d1"] = d["dates"][rec["t"] + h]
        out[h] = rec
        if h == 21:
            out["reg"] = _regime_records(d, H, np.array(ts, dtype=int))
    out["n"], out["t0"] = n, t0
    return out


def _regime_records(d, H, ts):
    prep = H["prep"]
    r = np.where(np.isnan(prep["r"]), 0.0, prep["r"])
    W = np.lib.stride_tricks.sliding_window_view(r, 21)
    pct = np.array([regime_pct(prep["sig"], t, H["fv"]) for t in ts])
    fvol = W[ts + 1].std(axis=1, ddof=1) * math.sqrt(252) * 100
    ret = prep["csr"][ts + 21] - prep["csr"][ts]
    return {"t": ts, "pct": pct, "fvol": fvol, "mdd": H["rm"][ts] * 100, "ret": (np.exp(ret) - 1) * 100,
            "d0": d["dates"][ts], "d1": d["dates"][ts + 21]}


def period_mask(rec, period):
    return (rec["d1"] < HS) if period == "dev" else (rec["d0"] >= HS)


# ============================================================ scoring
def _clip(p):
    return np.clip(p, CLIP[0], CLIP[1])


def _loss(p, y):
    p = _clip(p)
    return (p - y) ** 2, -(y * np.log(p) + (1 - y) * np.log(1 - p))


def model_p(rec, variant):
    return {"V1": rec["p1"], "V2": rec["p2"], "V3": 0.5 * (rec["p1"] + rec["p2"])}[variant]


def month_idx(d64):
    return d64.astype("datetime64[M]").astype(int)


def bucket(res, variant, period, m_lo, m_hi):
    """Monthly loss buckets (M, S, C, 4): Brier model, Brier baseline, log-loss model, log-loss baseline; C = CELLS order."""
    M, syms = m_hi - m_lo + 1, list(res)
    B = np.zeros((M, len(syms), len(CELLS), 4))
    for si, s in enumerate(syms):
        for ci, (h, k) in enumerate(CELLS):
            rec = res[s][h]
            ki = THRESH.index(k)
            mk = period_mask(rec, period)
            if not mk.any():
                continue
            p, b, y = model_p(rec, variant)[mk, ki], rec["base"][mk, ki], rec["y"][mk, ki]
            bm, lm = _loss(p, y)
            bb, lb = _loss(b, y)
            mo = month_idx(rec["d0"][mk]) - m_lo
            for j, v in enumerate((bm, bb, lm, lb)):
                B[:, si, ci, j] += np.bincount(mo, weights=v, minlength=M)
    return B


def month_range(res, periods=("dev", "hold")):
    lo, hi = 10 ** 9, -10 ** 9
    for s in res:
        for h in HORIZONS:
            rec = res[s][h]
            for pr in periods:
                mk = period_mask(rec, pr)
                if mk.any():
                    m = month_idx(rec["d0"][mk])
                    lo, hi = min(lo, int(m.min())), max(hi, int(m.max()))
    return lo, hi


def boot_skill(B, kind="brier", cells=None, draws=2000, block=6, seed=17, alphas=(0.05,)):
    """Skill = 1 - sum(model loss)/sum(baseline loss) per symbol, pooled = equal-weight mean over symbols; stationary block bootstrap over months."""
    ci = (0, 1) if kind == "brier" else (2, 3)
    X = B[:, :, list(range(B.shape[2])) if cells is None else list(cells), :][..., list(ci)].sum(axis=2)       # (M, S, 2)
    M, S = X.shape[0], X.shape[1]

    def sk(sums):
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(sums[..., 1] > 0, 1 - sums[..., 0] / sums[..., 1], np.nan)

    per = sk(X.sum(axis=0))
    pooled = float(np.nanmean(per)) if np.isfinite(per).any() else float("nan")
    idx = P.boot_idx(M, draws, block, seed)
    sums = X[idx].sum(axis=1)                       # (D, S, 2)
    sd = sk(sums)
    with np.errstate(invalid="ignore"):
        pd_ = np.nanmean(sd, axis=1)
    out = {"pooled": pooled, "per_sym": [None if not math.isfinite(v) else float(v) for v in per], "n_pos": int(np.sum(per > 0)),
           "n_sym": int(np.isfinite(per).sum()), "ci": {}}
    for a in alphas:
        out["ci"][str(a)] = [float(np.nanpercentile(pd_, 100 * a / 2)), float(np.nanpercentile(pd_, 100 * (1 - a / 2)))]
    out["per_sym_ci"] = [[float(np.nanpercentile(sd[:, i], 2.5)), float(np.nanpercentile(sd[:, i], 97.5))] if np.isfinite(per[i]) else None
                         for i in range(S)]
    return out


def calibration(res, variant, period, edges=(0.0, 0.02, 0.05, 0.10, 0.20, 0.40, 1.0001)):
    ps, ys = [], []
    for s in res:
        for h in HORIZONS:
            rec = res[s][h]
            mk = period_mask(rec, period)
            p, y = model_p(rec, variant)[mk], rec["y"][mk]
            ps.append(p.ravel())
            ys.append(y.ravel())
    p, y = np.concatenate(ps), np.concatenate(ys)
    rows = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (p >= lo) & (p < hi)
        rows.append({"lo": lo, "hi": min(hi, 1.0), "n": int(m.sum()), "pred": float(p[m].mean()) if m.any() else None,
                     "real": float(y[m].mean()) if m.any() else None})
    return rows


def yearly_skill(res, variant, period):
    """Calendar-year fold skill (pooled Brier over cells, equal-weight symbols)."""
    lo, hi = month_range(res)
    B = bucket(res, variant, period, lo, hi)
    yrs = (np.arange(lo, hi + 1) // 12 + 1970)
    out = {}
    for y in np.unique(yrs):
        sub = B[yrs == y][..., :2].sum(axis=2)
        sums = sub.sum(axis=0)
        with np.errstate(invalid="ignore", divide="ignore"):
            sk = np.where(sums[:, 1] > 0, 1 - sums[:, 0] / sums[:, 1], np.nan)
        if np.isfinite(sk).any():
            out[int(y)] = float(np.nanmean(sk))
    return out


def prob_period_stats(res, variant, period, alphas):
    lo, hi = month_range(res)
    B = bucket(res, variant, period, lo, hi)
    nz = np.where(B[..., 1].sum(axis=(1, 2)) > 0)[0]
    B = B[nz[0]:nz[-1] + 1]                         # bootstrap over this period's months only
    st = {"brier": boot_skill(B, "brier", alphas=alphas), "logloss": boot_skill(B, "logloss", alphas=alphas), "cells": {}}
    for ci, (h, k) in enumerate(CELLS):
        st["cells"][f"{h}d_{int(k * 100)}pct"] = boot_skill(B, "brier", cells=[ci], alphas=(0.05 / 6,))
    return st


# ============================================================ regime component
def regime_table(res, period):
    """Pooled and per-symbol forward stats by regime for one period (all weekly origins with a regime label)."""
    rows = {r: {"fvol": [], "mdd": [], "ret": []} for r in REGIMES}
    per_sym = {}
    for s in res:
        g = res[s]["reg"]
        mk = period_mask(g, period) & np.isfinite(g["pct"])
        lab = np.searchsorted(REG_CUTS, g["pct"][mk], side="right")
        per_sym[s] = {}
        for i, r in enumerate(REGIMES):
            m = lab == i
            for key in ("fvol", "mdd", "ret"):
                rows[r][key].append(g[key][mk][m])
            per_sym[s][r] = {"n": int(m.sum()), "fvol": float(g["fvol"][mk][m].mean()) if m.any() else None}
    tab = []
    for r in REGIMES:
        fv, md, rt = (np.concatenate(rows[r][k]) for k in ("fvol", "mdd", "ret"))
        tab.append({"regime": r, "n": int(len(fv)), "fvol": float(fv.mean()) if len(fv) else None, "mdd": float(md.mean()) if len(fv) else None,
                    "p_mdd10": float(np.mean(md >= 10)) if len(fv) else None, "ret_std": float(rt.std()) if len(fv) else None,
                    "ret_p05": float(np.percentile(rt, 5)) if len(fv) else None, "ret_mean": float(rt.mean()) if len(fv) else None})
    return {"table": tab, "per_sym": per_sym}


def _strict_inc(v):
    return all(x is not None for x in v) and all(b > a for a, b in zip(v, v[1:]))


def regime_checks(rt):
    tab = rt["table"]
    a = _strict_inc([r["fvol"] for r in tab])
    b = _strict_inc([r["mdd"] for r in tab])
    c = all(r["n"] >= 20 for r in tab)
    ok_sym = 0
    for s, v in rt["per_sym"].items():
        seq = [v[r]["fvol"] for r in REGIMES if v[r]["n"] >= 5]
        ok_sym += int(len(seq) >= 2 and all(y >= x for x, y in zip(seq, seq[1:])))
    n_sym = len(rt["per_sym"])
    dd = ok_sym >= math.ceil(2 * n_sym / 3)
    return {"vol_monotone": a, "mdd_monotone": b, "min_n_ok": c, "sym_monotone": ok_sym, "n_sym": n_sym, "sym_ok": dd, "pass": bool(a and b and c and dd)}


# ============================================================ sizing component
def vol_target_weight(sig, target=TARGET_VOL, cap=CAP):
    """w[t] = min(cap, target / annualized forecast vol at t), floored at 0 (no shorting). NaN where the forecast is not available."""
    with np.errstate(invalid="ignore", divide="ignore"):
        w = np.minimum(cap, target / (np.asarray(sig, float) * math.sqrt(252)))
    return np.where(np.isfinite(w), np.maximum(w, 0.0), np.nan)


def sizing_returns(adj, w, a, b, cost_bps=COST_BPS):
    """Daily returns for days i in [a, b]: position w[i-1] (set at the close of i-1) earns the return i-1 -> i; cost on the change in position."""
    ret = np.full(len(adj), np.nan)
    ret[1:] = adj[1:] / adj[:-1] - 1
    i = np.arange(a, b + 1)
    pos, prev = w[i - 1], w[i - 2]
    vt = pos * ret[i] - cost_bps * 1e-4 * np.abs(pos - prev)
    bh = ret[i]
    em = np.nanmean(pos) * ret[i]
    return vt, bh, em, i


def _perf(r):
    r = np.asarray(r, float)
    eq = np.cumprod(1 + r)
    pk = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    sd = r.std(ddof=1)
    return {"sharpe": float(r.mean() / sd * math.sqrt(252)) if sd > 0 else float("nan"), "mdd": float(((pk - eq) / pk).max() * 100),
            "cagr": float((eq[-1] ** (252 / len(r)) - 1) * 100), "vol": float(sd * math.sqrt(252) * 100)}


def sizing_symbol(d, period):
    n = len(d["dates"])
    prep = P.fhs_prepare(d, 21)
    w = vol_target_weight(prep["sig"])
    t0 = burn_index(d)
    ihs = int(np.searchsorted(d["dates"], HS))
    a, b = (t0 + 1, ihs - 1) if period == "dev" else (ihs, n - 1)
    if b - a < 60 or a < 2:
        return None
    vt, bh, em, i = sizing_returns(d["adj"], w, a, b)
    return {"vt": vt, "bh": bh, "em": em, "mo": month_idx(d["dates"][i]), "w_mean": float(np.nanmean(w[a - 1:b])),
            "perf": {"vt": _perf(vt), "bh": _perf(bh), "em": _perf(em)}}


def sizing_boot(parts, draws=2000, block=3, seed=19):
    """Pooled (equal-weight over symbols) Sharpe difference VT - buy-hold with a stationary block bootstrap over months, from monthly moments."""
    lo = min(int(p["mo"].min()) for p in parts)
    hi = max(int(p["mo"].max()) for p in parts)
    M, S = hi - lo + 1, len(parts)
    X = np.zeros((M, S, 2, 3))
    for si, p in enumerate(parts):
        mo = p["mo"] - lo
        for j, key in enumerate(("vt", "bh")):
            r = p[key]
            X[:, si, j, 0] = np.bincount(mo, minlength=M)
            X[:, si, j, 1] = np.bincount(mo, weights=r, minlength=M)
            X[:, si, j, 2] = np.bincount(mo, weights=r * r, minlength=M)

    def sh(T):
        N, S1, Q = T[..., 0], T[..., 1], T[..., 2]
        with np.errstate(invalid="ignore", divide="ignore"):
            mean = S1 / N
            var = (Q - N * mean ** 2) / (N - 1)
            return mean / np.sqrt(var) * math.sqrt(252)

    point = sh(X.sum(axis=0))[:, 0] - sh(X.sum(axis=0))[:, 1]
    T = X[P.boot_idx(M, draws, block, seed)].sum(axis=1)       # (D, S, 2, 3)
    s = sh(T)
    diff = s[:, :, 0] - s[:, :, 1]
    pooled = np.nanmean(diff, axis=1)
    return {"per_sym_diff": [float(x) for x in point], "pooled": float(np.nanmean(point)),
            "ci": [float(np.percentile(pooled, 2.5)), float(np.percentile(pooled, 97.5))]}


def sizing_period(parts):
    b = sizing_boot(parts)
    mdd_em = sum(int(p["perf"]["vt"]["mdd"] < p["perf"]["em"]["mdd"]) for p in parts)
    mdd_bh = sum(int(p["perf"]["vt"]["mdd"] < p["perf"]["bh"]["mdd"]) for p in parts)
    return {"boot": b, "n_sym": len(parts), "sharpe_pos": sum(int(x > 0) for x in b["per_sym_diff"]), "mdd_better_em": mdd_em, "mdd_better_bh": mdd_bh,
            "pooled": {k: float(np.mean([p["perf"][k2][m] for p in parts])) for k, (k2, m) in
                       {"sharpe_vt": ("vt", "sharpe"), "sharpe_bh": ("bh", "sharpe"), "mdd_vt": ("vt", "mdd"), "mdd_bh": ("bh", "mdd"),
                        "mdd_em": ("em", "mdd"), "cagr_vt": ("vt", "cagr"), "cagr_bh": ("bh", "cagr"), "vol_vt": ("vt", "vol"),
                        "vol_bh": ("bh", "vol")}.items()},
            "w_mean": float(np.mean([p["w_mean"] for p in parts])),
            "per_sym": {}}


def sizing_verdict(dev, hold):
    need = lambda s: math.ceil(2 * s["n_sym"] / 3)
    a = all(x["boot"]["ci"][0] > 0 and x["boot"]["pooled"] > 0 and x["sharpe_pos"] >= need(x) for x in (dev, hold))
    b = all(x["mdd_better_em"] >= need(x) for x in (dev, hold))
    return {"sharpe": bool(a), "drawdown": bool(b), "pass": bool(a and b)}


# ============================================================ probability verdict
def prob_verdict(dev, hold):
    """dev/hold: prob_period_stats of the selected variant (dev CI at alpha 0.05/3, hold CI at 0.05)."""
    need = lambda s: math.ceil(2 * s["brier"]["n_sym"] / 3)
    p1 = hold["brier"]["pooled"] > 0 and hold["brier"]["ci"]["0.05"][0] > 0
    p2 = dev["brier"]["pooled"] > 0 and dev["brier"]["ci"][str(0.05 / 3)][0] > 0
    p3 = dev["brier"]["n_pos"] >= need(dev)
    p4 = hold["brier"]["n_pos"] >= need(hold)
    p5 = dev["logloss"]["pooled"] > 0 and hold["logloss"]["pooled"] > 0
    return {"P1": bool(p1), "P2": bool(p2), "P3": bool(p3), "P4": bool(p4), "P5": bool(p5), "pass": bool(p1 and p2 and p3 and p4 and p5)}


def cell_tags(dev, hold):
    out = {}
    for k in dev["cells"]:
        a = str(0.05 / 6)
        ok = dev["cells"][k]["ci"][a][0] > 0 and hold["cells"][k]["ci"][a][0] > 0
        out[k] = "SKILL" if ok else "NO-EDGE"
    return out


# ============================================================ the study
def load_universe(truncate):
    out = {}
    for s in UNIVERSE:
        d = P.load_series(s)
        if truncate:
            d = P.slice_series(d, int(np.searchsorted(d["dates"], HS)))
        out[s] = d
    return out


def study(phase, path=None):
    import hashlib
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    prot = hashlib.sha256((root / "docs" / "RISK_PROTOCOL.md").read_bytes()).hexdigest()
    series = load_universe(truncate=(phase == "dev"))
    need = ("V1", "V2") if phase == "dev" else None
    out = {"phase": phase, "protocol_sha256": prot, "universe": UNIVERSE, "data_end": {s: str(series[s]["dates"][-1]) for s in series}}
    dev_json = Path(tempfile.gettempdir()) / "risk_dev.json"
    if phase == "final":
        sel = json.loads(dev_json.read_text(encoding="utf-8"))["selected"]
        need = ("V1", "V2")
    else:
        sel = None
    res = {s: eval_symbol(series[s], need) for s in series}
    a3 = (0.05 / 3, 0.05)
    out["variants_dev"] = {}
    for v in VARIANTS:
        lo, hi = month_range(res, ("dev",))
        B = bucket(res, v, "dev", lo, hi)
        out["variants_dev"][v] = boot_skill(B, "brier", alphas=a3)
    if phase == "dev":
        v1, best = out["variants_dev"]["V1"]["pooled"], max(VARIANTS, key=lambda v: out["variants_dev"][v]["pooled"])
        out["selected"] = best if out["variants_dev"][best]["pooled"] >= v1 + 0.01 else "V1"
        sel = out["selected"]
    else:
        out["selected"] = sel
    out["dev"] = prob_period_stats(res, sel, "dev", a3)
    out["dev"]["calibration"] = calibration(res, sel, "dev")
    out["dev"]["years"] = yearly_skill(res, sel, "dev")
    out["regime"] = {"dev": regime_table(res, "dev")}
    out["sizing"] = {"dev": sizing_period([p for p in (sizing_symbol(series[s], "dev") for s in series) if p])}
    if phase == "final":
        out["hold"] = prob_period_stats(res, sel, "hold", (0.05,))
        out["hold"]["calibration"] = calibration(res, sel, "hold")
        out["regime"]["hold"] = regime_table(res, "hold")
        out["sizing"]["hold"] = sizing_period([p for p in (sizing_symbol(series[s], "hold") for s in series) if p])
        out["verdict"] = {"prob": prob_verdict(out["dev"], out["hold"]), "cells": cell_tags(out["dev"], out["hold"]),
                          "regime": {"dev": regime_checks(out["regime"]["dev"]), "hold": regime_checks(out["regime"]["hold"])},
                          "sizing": sizing_verdict(out["sizing"]["dev"], out["sizing"]["hold"])}
        out["verdict"]["regime"]["pass"] = bool(out["verdict"]["regime"]["dev"]["pass"] and out["verdict"]["regime"]["hold"]["pass"])
    p = Path(path or Path(tempfile.gettempdir()) / f"risk_{phase}.json")
    p.write_text(json.dumps(out, default=P._py, indent=1), encoding="utf-8")
    return out


# ============================================================ live report
def _tag(ok):
    return "PASS" if ok else "NO-EDGE"


def tested_tags():
    """Component tags from the tested record; 'NOT-TESTED' if TESTED is not filled."""
    if not TESTED:
        return {"probability": "NOT-TESTED", "regime": "NOT-TESTED", "sizing": "NOT-TESTED", "cells": {}}
    return {"probability": _tag(TESTED["prob"]["pass"]), "regime": _tag(TESTED["regime"]["pass"]), "sizing": _tag(TESTED["sizing"]["pass"]),
            "cells": TESTED["prob"].get("cells", {})}


def record_string():
    if not TESTED:
        return "not tested"
    pr, rg, sz = TESTED["prob"], TESTED["regime"], TESTED["sizing"]
    return (f"Brier skill {pr['hold_skill']:+.3f} holdout ({pr['dev_skill']:+.3f} dev), {pr['hold_pos']}/{pr['n_sym']} syms holdout [{_tag(pr['pass'])}]; "
            f"regime sorts forward risk dev {'yes' if rg.get('dev_pass') else 'no'} / holdout {'yes' if rg.get('hold_pass') else 'no'} [{_tag(rg['pass'])}]; "
            f"vol-target Sharpe diff {sz['hold_sharpe_diff']:+.2f} holdout [{_tag(sz.get('sharpe_pass'))}], max drawdown better than exposure-matched "
            f"{sz['hold_mdd_better']}/{sz['n_sym']} holdout [{_tag(sz.get('mdd_pass'))}]")


def risk_report(sym, d=None, target_vol=TARGET_VOL):
    """Risk read for one symbol from the last settled close. Returns a JSON-safe dict; `record` is the tested record, tags are PASS / NO-EDGE.
    d: optional pre-loaded series (make_series / load_series dict); loaded from Yahoo if omitted."""
    d = d if d is not None else P.load_series(sym)
    n = len(d["dates"])
    tags = tested_tags()
    variant = (TESTED or {}).get("selected", "V1")
    probs, cells = {}, {}
    sig = None
    H21 = None
    for h in HORIZONS:
        H = prepare(d, h)
        if n - 1 - h + 1 - H["fv"] < 250:
            raise MTError(f"{sym}: not enough history for a {h}-day risk read (need > {P.MIN_HIST + h + 250} bars)")
        p = probs_at(H, n - 1, variant)
        probs[str(h)] = {f"{int(k * 100)}": float(pv) for k, pv in zip(THRESH, p)}
        for k in THRESH:
            cells[f"{h}d_{int(k * 100)}pct"] = {"p": float(p[THRESH.index(k)]), "base": float(baseline_at(H, n - 1)[THRESH.index(k)]),
                                               "tag": tags["cells"].get(f"{h}d_{int(k * 100)}pct", "NOT-TESTED")}
        if h == 21:
            H21 = H
    prep = H21["prep"]
    sig = float(prep["sig"][n - 1])
    vol_ann = sig * math.sqrt(252)
    # regime: label now + this symbol's own history by label (descriptive; weekly grid, realized outcomes only)
    pct = regime_pct(prep["sig"], n - 1, H21["fv"])
    ts = np.array([t for t in range(burn_index(d), n - 21, STEP) if math.isfinite(regime_pct(prep["sig"], t, H21["fv"]))], dtype=int)
    hist = {}
    if len(ts):
        g = _regime_records(d, H21, ts)
        lab = np.searchsorted(REG_CUTS, g["pct"], side="right")
        for i, r in enumerate(REGIMES):
            m = lab == i
            if m.sum() >= 5:
                hist[r] = {"n": int(m.sum()), "fwd_vol_ann_pct": float(g["fvol"][m].mean()), "fwd_mdd21_mean_pct": float(g["mdd"][m].mean()),
                           "p_mdd21_ge10": float(np.mean(g["mdd"][m] >= 10)), "fwd_ret21_std_pct": float(g["ret"][m].std()),
                           "fwd_ret21_p05_pct": float(np.percentile(g["ret"][m], 5))}
    label = regime_label(pct)
    w = float(vol_target_weight([sig], target_vol)[0])
    rep = {
        "symbol": str(d.get("symbol", sym)), "as_of": str(d["dates"][-1]), "price": float(d["close"][-1]), "version": VERSION,
        "vol_ann_pct": round(vol_ann * 100, 2), "method": f"{variant}: " + {"V1": "filtered historical simulation", "V2": "vol-conditional empirical frequency",
                                                                          "V3": "average of V1 and V2"}[variant] + f" on {P.VERSION} vol forecast",
        "prob_mdd_pct": {h: {k: round(v * 100, 2) for k, v in x.items()} for h, x in probs.items()}, "cells": cells,
        "regime": {"label": label, "percentile": None if not math.isfinite(pct) else round(pct, 1), "history": hist, "tag": tags["regime"]},
        "sizing": {"target_vol_pct": target_vol * 100, "scale": round(w, 3), "cap": CAP, "capped": bool(w >= CAP - 1e-12), "hint_only": True,
                   "text": f"vol-target hint {w:.2f}x gross (target {target_vol * 100:.0f}% / forecast {vol_ann * 100:.0f}%, cap {CAP}x, no shorting); a hint, not an order",
                   "tag": tags["sizing"]},
        "direction": DIRECTION, "tags": {k: tags[k] for k in ("probability", "regime", "sizing")}, "record": record_string(),
        "warnings": list(d.get("warnings", [])),
    }
    if tags["probability"] == "NO-EDGE":
        rep["warnings"].append("NO-EDGE: drawdown probabilities did not beat the unconditional frequency out of sample; shown as context only")
    if tags["regime"] == "NO-EDGE":
        rep["warnings"].append("NO-EDGE: regime label did not sort forward risk monotonically out of sample")
    if tags["sizing"] == "NO-EDGE":
        sz = (TESTED or {}).get("sizing", {})
        rep["warnings"].append("NO-EDGE: vol-target sizing: Sharpe uplift " + _tag(sz.get("sharpe_pass")) + ", drawdown control " + _tag(sz.get("mdd_pass"))
                               + " (component needs both); the scale is a risk-control convention, not a return edge")
    return rep


def render_risk(rep):
    lines = [f"RISK {rep['symbol']}  as of {rep['as_of']}  forecast vol {rep['vol_ann_pct']:.1f}% ann  [{rep['method']}]",
             f"  P(max drawdown from today >= x) in h trading days   tag: {rep['tags']['probability']}"]
    for h, x in rep["prob_mdd_pct"].items():
        lines.append(f"    h={h}: " + "  ".join(f"{k}%: {v:.1f}%" for k, v in x.items()))
    r = rep["regime"]
    lines.append(f"  Vol regime: {r['label']} (pctile {r['percentile']})   tag: {r['tag']}")
    h = r["history"].get(r["label"])
    if h:
        lines.append(f"    history in this regime: P(21d MDD>=10%) {h['p_mdd21_ge10'] * 100:.1f}%, mean 21d MDD {h['fwd_mdd21_mean_pct']:.1f}%, 21d return std {h['fwd_ret21_std_pct']:.1f}% (n={h['n']})")
    lines.append(f"  Sizing: {rep['sizing']['text']}   tag: {rep['sizing']['tag']}")
    lines.append(f"  Direction: {rep['direction']} (no edge shown for direction)")
    lines.append(f"  Tested record: {rep['record']}")
    lines += [f"  ! {w}" for w in rep["warnings"]]
    return "\n".join(lines)


def _cmd_risk(a):
    import json
    rep = risk_report(a.symbol.upper(), target_vol=a.target_vol)
    print(json.dumps(rep, indent=2, default=str) if a.json else render_risk(rep))


def register(sub):
    p = sub.add_parser("risk", help="drawdown odds, vol regime, sizing hint, each with its tested record (direction stays UNPROVEN)")
    p.add_argument("symbol")
    p.add_argument("--target-vol", type=float, default=TARGET_VOL)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=_cmd_risk)


if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in ("dev", "final"):
        raise SystemExit("usage: python -m mt.risk dev|final")
    r = study(sys.argv[1])
    print(json.dumps({k: r[k] for k in ("phase", "selected", "variants_dev") if k in r}, default=P._py, indent=1))
