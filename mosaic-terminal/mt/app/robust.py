"""Robustness view: re-run a model on synthetic reshuffles of real history (joint stationary block bootstrap of daily rows).
Harness method (PROTOCOL Part 2): rows = (asset return, in-sleeve return [QLD blend for s1], cash), path length = history length,
the signal is re-run on every rebuilt price path. Not a forecast: bootstrap paths only recombine pieces of the real past."""
import numpy as np

from mt import predict as P
from mt.core import MTError

from . import lab

SEED = 20261206
BLOCKS = (20, 60)
MIN_BEAT = 0.55           # harness rule: beats benchmark in >= 55% of block-20 paths
MAX_DROP_OK = -60.0       # ... and 5th-percentile max drop inside -60% in both block settings
DEFAULT_PATHS, MAX_PATHS = 500, 2000
LABEL = "Robustness (synthetic reshuffles of real history, not a forecast)"
_cache = {}


def bootstrap_idx(rng, N, T, n_paths, mean_block):
    """Stationary bootstrap row indices, shape (n_paths, T): continue the block with prob 1-1/mean_block, else jump to a random row."""
    idx = np.empty((n_paths, T), np.int32)
    idx[:, 0] = rng.integers(0, N, n_paths)
    jump = rng.random((T, n_paths)) < 1.0 / mean_block
    new = rng.integers(0, N, (T, n_paths))
    cur = idx[:, 0].astype(np.int64)
    for t in range(1, T):
        cur = np.where(jump[t], new[t], (cur + 1) % N)
        idx[:, t] = cur
    return idx


def _paths_stats(r, strat, c):
    """Per-path CAGR %, max drop %, Sharpe for rows of daily simple returns (n_paths x T)."""
    n = r.shape[1]

    def one(x):
        eq = np.cumprod(1.0 + x, axis=1)
        last = np.maximum(eq[:, -1], 1e-12)
        cagr = (last ** (252.0 / n) - 1.0) * 100
        e0 = np.concatenate([np.ones((len(x), 1)), eq], axis=1)
        mdd = (e0 / np.maximum.accumulate(e0, axis=1) - 1.0).min(axis=1) * 100
        ex = x - c
        sd = ex.std(axis=1, ddof=1)
        sh = np.where(sd > 0, ex.mean(axis=1) / np.where(sd > 0, sd, 1.0) * np.sqrt(252.0), np.nan)
        return cagr, mdd, sh
    return one(strat), one(r)


def _pct(a, qs=(5, 50, 95)):
    return {f"p{q}": float(np.percentile(a, q)) for q in qs}


def summarize(m_stats, b_stats, bins=21, rng_lim=None):
    (mc, md, ms), (bc, bd, bs) = m_stats, b_stats
    gap = mc - bc
    lo, hi = rng_lim if rng_lim else (float(np.percentile(gap, 1)), float(np.percentile(gap, 99)))
    cnt, edges = np.histogram(np.clip(gap, lo, hi), bins=bins, range=(lo, hi))
    return {"paths": int(len(mc)),
            "model_cagr": _pct(mc), "bench_cagr": _pct(bc),
            "p_beat": float((gap > 0).mean()), "gap_median": float(np.median(gap)), "gap": _pct(gap),
            "model_maxdd": {"median": float(np.median(md)), "p5": float(np.percentile(md, 5))},
            "bench_maxdd": {"median": float(np.median(bd)), "p5": float(np.percentile(bd, 5))},
            "model_sharpe_median": float(np.nanmedian(ms)), "bench_sharpe_median": float(np.nanmedian(bs)),
            "gap_hist": {"edges": [float(x) for x in edges], "counts": [int(x) for x in cnt]}}


def prepare(model_id, sym=None, start=2000, cash="tbill", cost_bps=5.0, margin_rate=lab.MARGIN_RATE, data=None, qld=None):
    """Real-history rows and the model signal, same construction as lab.run."""
    mid, name, fn, dsym, _ = lab.resolve(model_id)
    sym = (sym or dsym).upper()
    if mid == "s1" and sym != "QQQ":
        raise MTError("model s1 (80% QQQ + 20% QLD) is only defined for QQQ; use s1_qqq for other symbols")
    cash = "tbill" if cash == "tbill" else "zero"
    d, cash_arr = data if data is not None else lab.load_data(sym, cash)
    n = len(d["adj"])
    c = np.zeros(n) if cash_arr is None else np.asarray(cash_arr, float)
    ret = np.full(n, np.nan)
    ret[1:] = d["adj"][1:] / d["adj"][:-1] - 1.0
    ret_in = ret
    if mid == "s1":
        if qld is None:
            try:
                qld = lab.load_qld()
            except MTError:
                qld = None
        ret_in, _, _ = lab.s1_in_return(d, c, qld)
    e = np.clip(lab._run_signal(fn, d), 0.0, lab.CAP)
    held = np.full(n, np.nan)
    held[1:] = e[:-1]
    ok = ~np.isnan(held) & ~np.isnan(ret) & ~np.isnan(ret_in) & ~np.isnan(c)
    if start:
        ok &= d["dates"].astype("datetime64[Y]").astype(int) + 1970 >= int(start)
    if not ok.any():
        raise MTError("no valid bars for this model/start (not enough history)")
    first = int(np.argmax(ok))
    if not ok[first:].all():
        raise MTError(f"signal has a NaN gap at {P._dstr(d['dates'][int(first + np.argmin(ok[first:]))])}")
    if n - first < 500:
        raise MTError(f"only {n - first} valid bars after warm-up; need >= 500")
    fv = int(np.argmax(~np.isnan(e)))
    return dict(mid=mid, name=name, fn=fn, sym=sym, cash=cash, d=d, c=c, ret=ret, ret_in=ret_in, e=e, held=held, first=first,
                fv=fv, cost=cost_bps / 1e4, mdaily=margin_rate / 252.0, gross=lab.S1_GROSS if mid == "s1" else 1.0)


def _strat(held, ret_in, c, mdaily, cost):
    """Daily strategy return for held (..., T) exposures (turnover cost per unit traded)."""
    turn = np.zeros_like(held)
    turn[..., 1:] = np.abs(np.diff(held, axis=-1))
    return lab._lever(held, ret_in, c, mdaily) - cost * turn


def run(model_id, sym=None, start=2000, cash="tbill", paths=DEFAULT_PATHS, cost_bps=5.0, margin_rate=lab.MARGIN_RATE,
        seed=SEED, data=None, qld=None, blocks=BLOCKS, chunk=250):
    paths = int(paths)
    if not 10 <= paths <= MAX_PATHS:
        raise MTError(f"paths must be 10..{MAX_PATHS}")
    X = prepare(model_id, sym, start, cash, cost_bps, margin_rate, data, qld)
    d, first, fv, n = X["d"], X["first"], X["fv"], len(X["d"]["adj"])
    # --- real history, full window (not split) vs buy & hold
    sl = slice(first, n)
    S = _strat(X["held"][sl], X["ret_in"][sl], X["c"][sl], X["mdaily"], X["cost"])
    (mc, md, ms), (bc, bd, bs) = _paths_stats(X["ret"][sl][None], S[None], X["c"][sl])
    real = {"from": P._dstr(d["dates"][first]), "to": P._dstr(d["dates"][-1]), "bars": int(n - first),
            "model_cagr": float(mc[0]), "bench_cagr": float(bc[0]), "gap": float(mc[0] - bc[0]),
            "model_maxdd": float(md[0]), "bench_maxdd": float(bd[0]), "model_sharpe": float(ms[0]), "bench_sharpe": float(bs[0]),
            "decisions": int((np.abs(np.diff(X["held"][sl])) > 0.02).sum())}
    # --- synthetic: lead-in so the signal has its warm-up, evaluated on exactly the real window length
    nwin = n - first
    pre = min(first - 1, fv + 40)
    T = pre + 1 + nwin
    dates = d["dates"][first - 1 - pre:]
    pool = np.stack([X["ret"][sl], X["ret_in"][sl], X["c"][sl]], axis=1)       # N x 3 rows resampled jointly
    N = len(pool)
    res = {}
    for blk in blocks:
        rng = np.random.default_rng(seed)
        idx = bootstrap_idx(rng, N, T - 1, paths, blk)
        M, B, dec = [[], [], []], [[], [], []], []
        for a in range(0, paths, chunk):
            ix = idx[a:a + chunk]
            R = np.zeros((len(ix), T)); R[:, 1:] = pool[ix, 0]
            RI = np.zeros((len(ix), T)); RI[:, 1:] = pool[ix, 1]
            C = np.zeros((len(ix), T)); C[:, 1:] = pool[ix, 2]
            px = 100.0 * np.cumprod(1.0 + R, axis=1)
            E = np.empty((len(ix), T))
            for j in range(len(ix)):
                sd = P.make_series(dates, px[j], symbol=X["sym"])
                E[j] = lab._run_signal(X["fn"], sd)
            E = np.clip(np.nan_to_num(E, nan=0.0), 0.0, lab.CAP)
            H = np.zeros_like(E); H[:, 1:] = E[:, :-1]
            sv = _strat(H, RI, C, X["mdaily"], X["cost"])
            ev = slice(pre + 1, T)
            (c1, d1, s1), (c2, d2, s2) = _paths_stats(R[:, ev], sv[:, ev], C[:, ev])
            for lst, v in zip(M, (c1, d1, s1)):
                lst.append(v)
            for lst, v in zip(B, (c2, d2, s2)):
                lst.append(v)
            dec.append((np.abs(np.diff(H[:, ev], axis=1)) > 0.02).sum(axis=1))
        ms_, bs_ = tuple(np.concatenate(x) for x in M), tuple(np.concatenate(x) for x in B)
        out = summarize(ms_, bs_)
        out["decisions_median"] = float(np.median(np.concatenate(dec)))
        res[blk] = out
    b20 = res[blocks[0]]
    robust = bool(b20["p_beat"] >= MIN_BEAT and all(res[b]["model_maxdd"]["p5"] >= MAX_DROP_OK for b in blocks))
    failed = []
    if b20["p_beat"] < MIN_BEAT:
        failed.append(f"beats {X['sym']} buy & hold in {b20['p_beat'] * 100:.0f}% of block-{blocks[0]} paths (needs >= {MIN_BEAT * 100:.0f}%)")
    for b in blocks:
        if res[b]["model_maxdd"]["p5"] < MAX_DROP_OK:
            failed.append(f"5th-worst max drop {res[b]['model_maxdd']['p5']:.0f}% at block {b} is beyond {MAX_DROP_OK:.0f}%")
    warns = [f"synthetic paths recombine real daily rows ({real['from']} to {real['to']}); they cannot invent a crash worse or slower than the pool",
             "model signal is re-run on every synthetic price path; slow switchers get many more decision points than in the one real path"]
    if X["mid"] == "s1":
        warns.append("S1 rows: QQQ price path drives the signal; IN sleeve = 0.8*r_QQQ + 0.2*r_QLD from the same bootstrapped day (QLD synthetic before its first bar)")
    return P._py({"label": LABEL, "model": {"id": X["mid"], "name": X["name"]}, "sym": X["sym"], "start": start, "cash": X["cash"],
                  "cost_bps": cost_bps, "seed": seed, "paths": paths, "mean_blocks": list(blocks), "benchmark": f"{X['sym']} buy & hold",
                  "real": real, "synthetic": {str(b): res[b] for b in blocks},
                  "rule": {"min_beat": MIN_BEAT, "max_drop_ok": MAX_DROP_OK, "robust": robust, "failed": failed,
                           "block20": bool(b20["p_beat"] >= MIN_BEAT and res[blocks[0]]["model_maxdd"]["p5"] >= MAX_DROP_OK),
                           "block60": bool(res[blocks[1]]["p_beat"] >= MIN_BEAT and res[blocks[1]]["model_maxdd"]["p5"] >= MAX_DROP_OK)},
                  "warnings": warns, "source": "bootstrap of Yahoo Finance adjclose" + (" + FRED DGS3MO" if X["cash"] == "tbill" else ""),
                  "as_of": P._dstr(d["dates"][-1])})
