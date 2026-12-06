"""Cross-asset volatility spillover test for the 21d forecast. Pre-registered in PREREG.md (sha256 in PREREG.sha256). Run ONCE: python3 tools/spillover/run.py

Reference = predict-v4 (`predict.METHOD`). Candidates replace only the daily-variance series:
  S: 0.7*blend2 + 0.3*(beta^2 * SPY blend2 + idio)      X: 0.8*blend2 + 0.2*mean(peer blend2)
Forecast distributions only. Nothing in mt/ is modified. Writes results.json and RESULTS.md next to this file.
"""
import datetime as dt
import hashlib
import json
import math
import sys
import warnings
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mt import predict as P  # noqa: E402

H = 21
START = "2010-01-01"
REF = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}
W_S, W_X = 0.3, 0.2
BETA_WIN, MIN_PAIRS, MIN_PEERS = 252, 200, 3
MIN_ORIGINS = 36
DRAWS, BLOCK, SEED = 2000, 3, 13
TRUNC_EVERY = 6
CANDS = ("S", "X")
TRIAL_SYMBOL = "33-symbol holdout"
TRIAL_SIGNAL = {"S": "forecast:spillover_mkt_v1", "X": "forecast:spillover_xsec_v1"}
ETFS = ["SPY", "QQQ", "IWM"]
JUDGED = {
    "tech": "CRM ACN AVGO KLAC ADSK NTAP".split(),
    "financial": "BLK SCHW USB PNC MET CB".split(),
    "energy": "OXY PSX MPC VLO KMI WMB".split(),
    "health": "TMO BDX SYK CVS CI REGN".split(),
    "other": "KMB GIS MDLZ HSY ITW EMR".split(),
}
PEERS = {
    "tech": "AAPL MSFT NVDA GOOGL META INTC CSCO ADBE AMD QCOM".split(),
    "financial": "JPM BAC GS MS C WFC AXP V MA COF".split(),
    "energy": "XOM CVX COP SLB EOG HAL DVN APA BKR HES".split(),
    "health": "JNJ PFE UNH MRK ABT LLY AMGN GILD BMY MDT".split(),
    "other": "PG KO WMT PEP COST MO PM CL MCD HD".split(),
    "etf": ETFS,
}
GROUP_OF = {s: g for g, l in JUDGED.items() for s in l}
GROUP_OF.update({s: "etf" for s in ETFS})
NOMINAL = np.array([5.0, 25.0, 50.0, 75.0, 95.0])
METHODS = ("r", "s", "x")
COLS = ([f"{k}_{m}" for k in ("L", "ql", "c90", "c50", "w90", "w50") for m in METHODS] + ["dp50_s", "dp50_x"])
CI = {n: i for i, n in enumerate(COLS)}

assert len(GROUP_OF) == 33 and sum(len(v) for v in JUDGED.values()) == 30
assert all(len(v) == 10 for k, v in PEERS.items() if k != "etf")
_used = set(sum(PEERS.values(), []))
assert not (_used - set(ETFS)) & set(GROUP_OF), "peers must be disjoint from judged symbols"
PRE_USED = set(("AAPL MSFT NVDA AMZN GOOGL META JPM BAC XOM CVX JNJ PFE UNH PG KO WMT HD CAT BA DIS INTC CSCO PEP MRK TXN "
                "T VZ NKE LOW GS MS C WFC AXP UPS FDX DE MMM GE LMT RTX COP SLB MO PM CL MDT BMY TGT ABT DHR LIN EOG HAL SO "
                "ADBE AMD COST NFLX QCOM CMCSA INTU AMGN GILD ISRG LRCX AMAT MU ADI SBUX MCD V MA LLY ORCL IBM HON TLT GLD XLK XLE").split())
assert not PRE_USED & {s for l in JUDGED.values() for s in l}, "judged stocks must not be in an earlier PREREG"


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def verify_prereg(folder=HERE):
    want = (Path(folder) / "PREREG.sha256").read_text().split()[0]
    got = sha256_file(Path(folder) / "PREREG.md")
    if want != got:
        raise SystemExit(f"PREREG.md does not match PREREG.sha256 ({got} != {want}); refusing to run")
    return got


# ---------------------------------------------------------------- variance candidates
def blend2_of(d, h=H):
    """predict-v4 blend daily variance for every bar (NaN where undefined) = fhs_prepare sig^2."""
    if len(d["dates"]) < 2:
        return np.full(len(d["dates"]), np.nan)
    return P.fhs_prepare(d, h, "blend")["sig"] ** 2


def asof_values(dates, src_dates, src_vals, max_gap_days=5):
    """Value of src at the latest src bar dated <= each date (NaN if none or stale by > max_gap_days)."""
    if len(src_dates) == 0:
        return np.full(len(dates), np.nan)
    j = np.searchsorted(src_dates, dates, side="right") - 1
    jc = np.clip(j, 0, None)
    ok = (j >= 0) & ((dates - src_dates[jc]) <= np.timedelta64(max_gap_days, "D"))
    return np.where(ok, src_vals[jc], np.nan)


def rolling_beta_idio(r, rm, win=BETA_WIN, min_pairs=MIN_PAIRS):
    """Trailing-window OLS beta of r on rm and residual variance, using bars s-win+1..s (pairs where both finite). NaN if too few pairs."""
    n = len(r)
    ok = np.isfinite(r) & np.isfinite(rm)
    x, y = np.where(ok, rm, 0.0), np.where(ok, r, 0.0)

    def roll(a):
        c = np.concatenate([[0.0], np.cumsum(a)])
        out = np.full(n, np.nan)
        if n >= win:
            out[win - 1:] = c[win:] - c[:-win]
        return out
    cnt, sx, sy, sxx, syy, sxy = roll(ok.astype(float)), roll(x), roll(y), roll(x * x), roll(y * y), roll(x * y)
    with np.errstate(invalid="ignore", divide="ignore"):
        good = cnt >= min_pairs
        vx = (sxx - sx * sx / cnt) / (cnt - 1)
        vy = (syy - sy * sy / cnt) / (cnt - 1)
        cv = (sxy - sx * sy / cnt) / (cnt - 1)
        beta = cv / vx
        idio = np.maximum(vy - beta * beta * vx, 0.0)
    return np.where(good & (vx > 0), beta, np.nan), np.where(good & (vx > 0), idio, np.nan)


def spy_aligned_returns(d, spy):
    """SPY daily log return on each own bar's date (exact date match, else NaN)."""
    rs = P.log_returns(spy["adj"])
    j = np.searchsorted(spy["dates"], d["dates"], side="left")
    jc = np.clip(j, 0, len(spy["dates"]) - 1)
    ok = (j < len(spy["dates"])) & (spy["dates"][jc] == d["dates"])
    return np.where(ok, rs[jc], np.nan)


def candidate_variances(d, spy, peers):
    """-> (blend2, sig2_S, sig2_X, n_peers_defined) arrays over d's bars. spy/peers: series dicts (already restricted to what is allowed)."""
    b2 = blend2_of(d)
    r = P.log_returns(d["adj"])
    beta, idio = rolling_beta_idio(r, spy_aligned_returns(d, spy))
    spy_b2 = asof_values(d["dates"], spy["dates"], blend2_of(spy))
    mkt = beta * beta * spy_b2 + idio
    s2 = np.where(np.isfinite(b2) & np.isfinite(mkt), (1 - W_S) * b2 + W_S * mkt, b2)
    if peers:
        pm = np.vstack([asof_values(d["dates"], p["dates"], blend2_of(p)) for p in peers])
        cnt = np.isfinite(pm).sum(0)
        with np.errstate(invalid="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            pmean = np.where(cnt >= MIN_PEERS, np.nanmean(np.where(np.isfinite(pm), pm, np.nan), axis=0), np.nan)
    else:
        cnt, pmean = np.zeros(len(b2), int), np.full(len(b2), np.nan)
    x2 = np.where(np.isfinite(b2) & np.isfinite(pmean), (1 - W_X) * b2 + W_X * pmean, b2)
    return b2, s2, x2, cnt


def with_variance(prep, sig2, h=H):
    """Copy of a fhs_prepare dict with sig/Y/cntY recomputed from a different daily-variance series (same formulas as fhs_prepare)."""
    p = dict(prep)
    n = prep["n"]
    sig = np.sqrt(sig2)
    Y = np.full(n, np.nan)
    if n > h:
        S = prep["csr"][h:] - prep["csr"][:-h]
        with np.errstate(invalid="ignore", divide="ignore"):
            Y[:n - h] = S / (sig[:n - h] * math.sqrt(h))
    p.update(sig=sig, Y=Y, cntY=np.cumsum(~np.isnan(Y)), oos={})
    return p


def build_preps(d, spy, peers, h=H):
    prep = P.fhs_prepare(d, h, "blend")
    b2, s2, x2, cnt = candidate_variances(d, spy, peers)
    assert np.allclose(np.sqrt(b2), prep["sig"], equal_nan=True)
    return {"r": prep, "s": with_variance(prep, s2, h), "x": with_variance(prep, x2, h)}, cnt


def trunc_series(d, last_date):
    return P.slice_series(d, int(np.searchsorted(d["dates"], last_date, side="right")))


# ---------------------------------------------------------------- metrics
def pinball_sum(y, Q):
    y = np.asarray(y, float)[:, None]
    tau = np.asarray(P.LEVELS)[None, :]
    e = y - np.asarray(Q, float)
    return np.maximum(tau * e, (tau - 1) * e).sum(1)


def qlike(sig, rv):
    ratio = (rv / sig) ** 2
    return ratio - np.log(ratio) - 1


def origin_metrics(y, Q, sig, rv):
    """Per-origin matrix (n, len(COLS)). Q: {m: (n,5)}, sig: {m: (n,)}, rv: (n,)."""
    v = {}
    for m in METHODS:
        q = Q[m]
        v[f"L_{m}"] = pinball_sum(y, q)
        v[f"ql_{m}"] = qlike(sig[m], rv)
        v[f"c90_{m}"] = ((y >= q[:, 0]) & (y <= q[:, 4])).astype(float)
        v[f"c50_{m}"] = ((y >= q[:, 1]) & (y <= q[:, 3])).astype(float)
        v[f"w90_{m}"] = (q[:, 4] - q[:, 0]) * 100
        v[f"w50_{m}"] = (q[:, 3] - q[:, 1]) * 100
    v["dp50_s"], v["dp50_x"] = Q["s"][:, 2] - Q["r"][:, 2], Q["x"][:, 2] - Q["r"][:, 2]
    return np.column_stack([v[c] for c in COLS])


def forecasts(preps, orgs, h=H):
    Q = {m: [] for m in METHODS}
    sg = {m: [] for m in METHODS}
    for t in orgs:
        for m in METHODS:
            f = P.forecast_at(preps[m], t, h, REF)
            Q[m].append(f["qlog"])
            sg[m].append(f["sig_daily"])
    return {m: np.array(Q[m]).reshape(-1, 5) for m in METHODS}, {m: np.array(sg[m]) for m in METHODS}


def truncation_check(d, spy, peers, orgs, Q, sg, h=H, every=TRUNC_EVERY):
    idx = sorted(set(range(0, len(orgs), every)) | {len(orgs) - 1}) if orgs else []
    worst = 0.0
    for i in idx:
        t = orgs[i]
        ld = d["dates"][t]
        preps, _ = build_preps(P.slice_series(d, t + 1), trunc_series(spy, ld), [trunc_series(p, ld) for p in peers], h)
        for m in METHODS:
            f = P.forecast_at(preps[m], t, h, REF)
            worst = max(worst, float(np.max(np.abs(f["qlog"] - Q[m][i]))), abs(f["sig_daily"] - sg[m][i]))
    if not worst < 1e-9:
        raise SystemExit(f"LOOK-AHEAD: forecast from bars <= t differs from the full-data forecast by {worst:.3g}; run aborted, nothing written")
    return {"n_checked": len(idx), "max_abs_diff": worst}


def symbol_rows(d, spy, peers, h=H, start=START, check=True):
    preps, cnt = build_preps(d, spy, peers, h)
    orgs = [t for t in P.origins_monthly(d, h, 5, preps["r"]) if d["dates"][t] >= np.datetime64(start)]
    empty = {"dates": np.array([], dtype="datetime64[D]"), "y": np.array([]), "M": np.zeros((0, len(COLS))),
             "leak": {"n_checked": 0, "max_abs_diff": 0.0}, "n_peers_mean": None, "beta_mean": None}
    if not orgs:
        return empty
    Q, sg = forecasts(preps, orgs, h)
    lc, cs2 = preps["r"]["lc"], preps["r"]["cs2"]
    o = np.array(orgs)
    y = lc[o + h] - lc[o]
    rv = np.sqrt((cs2[o + h] - cs2[o]) / h)
    leak = truncation_check(d, spy, peers, orgs, Q, sg, h) if check else {"n_checked": 0, "max_abs_diff": 0.0}
    r = P.log_returns(d["adj"])
    beta, _ = rolling_beta_idio(r, spy_aligned_returns(d, spy))
    return {"dates": d["dates"][o], "y": y, "M": origin_metrics(y, Q, sg, rv), "leak": leak,
            "n_peers_mean": float(np.mean(cnt[o])), "beta_mean": float(np.nanmean(beta[o]))}


def month_means(rows, syms):
    tab = {}
    for s in syms:
        r = rows[s]
        for dd, m in zip(r["dates"], r["M"]):
            tab.setdefault(str(dd)[:7], []).append(m)
    months = sorted(tab)
    return months, np.array([np.mean(tab[m], axis=0) for m in months]).reshape(len(months), len(COLS))


def split_months(months, cut_month):
    return int(sum(1 for m in months if m < cut_month))


def pct(a, lo, hi):
    return [float(np.percentile(a, lo)), float(np.percentile(a, hi))]


def boot_stats(Mm, idx, c):
    """Candidate c ('s'|'x') vs reference over a (n, len(COLS)) month-mean block."""
    out = {"n_months": int(len(Mm))}
    for k, name in (("L", "pinball"), ("ql", "qlike")):
        a, b = Mm[:, CI[f"{k}_r"]], Mm[:, CI[f"{k}_{c}"]]
        sk = (1 - b[idx].mean(1) / a[idx].mean(1)) * 100
        out[f"{name}_skill_pct"] = float((1 - b.mean() / a.mean()) * 100)
        out[f"{name}_ci95"], out[f"{name}_ci975"] = pct(sk, 2.5, 97.5), pct(sk, 1.25, 98.75)
        out[f"{name}_mean_ref"], out[f"{name}_mean_cand"] = float(a.mean()), float(b.mean())
    for k in ("90", "50"):
        for tag, nm in (("r", "ref"), ("c", "cand")):
            col = f"c{k}_{'r' if tag == 'r' else c}"
            v = Mm[:, CI[col]]
            out[f"cov{k}_{nm}"] = float(v.mean() * 100)
            out[f"width{k}_{nm}"] = float(Mm[:, CI[f"w{k}_{'r' if tag == 'r' else c}"]].mean())
    out["p50_shift_pct"] = float(Mm[:, CI[f"dp50_{c}"]].mean() * 100)
    return out


def block_summary(M, k, c):
    out = {}
    for name, sl in (("develop", slice(0, k)), ("unseen", slice(k, len(M)))):
        Mi = M[sl]
        out[name] = None if len(Mi) < 3 else boot_stats(Mi, P.boot_idx(len(Mi), DRAWS, BLOCK, SEED), c)
    return out


def decide(pooled):
    u, dv = pooled["unseen"], pooled["develop"]
    d_r, d_c = abs(u["cov90_ref"] - 90), abs(u["cov90_cand"] - 90)
    chk = {"1_unseen_pinball_ci975_lower_gt_0": bool(u["pinball_ci975"][0] > 0),
           "2_develop_pinball_skill_gt_0": bool(dv["pinball_skill_pct"] > 0),
           "3_unseen_qlike_skill_gt_0": bool(u["qlike_skill_pct"] > 0),
           "4_unseen_cov90_in_87_93_or_closer": bool(87 <= u["cov90_cand"] <= 93 or d_c < d_r)}
    return {"checks": chk, "verdict": "KEEP" if all(chk.values()) else "REJECT"}


def analyze(rows, group_of=GROUP_OF):
    syms = sorted(rows)
    months, M = month_means(rows, syms)
    k = int(round(0.6 * len(months)))
    cut = months[k]
    res = {"n_months": len(months), "n_develop_months": k, "n_unseen_months": len(months) - k, "first_unseen_month": cut,
           "first_month": months[0], "last_month": months[-1], "cands": {}}
    classes = {"index_etfs": [s for s in syms if s in ETFS], "stocks": [s for s in syms if s not in ETFS]}
    groups = {g: [s for s in syms if group_of[s] == g] for g in sorted(set(group_of[s] for s in syms))}
    for c in "sx":
        r = {"pooled": block_summary(M, k, c), "classes": {}, "groups": {}, "per_symbol": {}}
        for store, defs in (("classes", classes), ("groups", groups)):
            for name, grp in defs.items():
                if grp:
                    mo, Mc = month_means(rows, grp)
                    r[store][name] = block_summary(Mc, split_months(mo, cut), c)
                    r[store][name]["symbols"] = grp
        for s in syms:
            mo, Ms = month_means(rows, [s])
            r["per_symbol"][s] = block_summary(Ms, split_months(mo, cut), c)
            r["per_symbol"][s]["n_origins"] = int(len(rows[s]["y"]))
            r["per_symbol"][s]["beta_mean"] = rows[s]["beta_mean"]
            r["per_symbol"][s]["n_peers_mean"] = rows[s]["n_peers_mean"]
        r["decision"] = decide(r["pooled"])
        res["cands"][c.upper()] = r
    return res


# ---------------------------------------------------------------- data + report
def load_all():
    spy = P.load_series("SPY")
    peer_data, peer_dropped = {}, {}
    for s in sorted(set(sum(PEERS.values(), [])) - {"SPY", "QQQ", "IWM"}):
        try:
            peer_data[s] = P.load_series(s)
        except P.MTError as e:
            peer_dropped[s] = f"data: {e}"
            print("peer dropped", s, flush=True)
    rows, dropped, leak = {}, {}, {}
    cache = {"SPY": spy}
    for s in ETFS + [x for l in JUDGED.values() for x in l]:
        try:
            d = cache[s] if s in cache else P.load_series(s)
            cache[s] = d
        except P.MTError as e:
            dropped[s] = f"data: {e}"
            print("dropped", s, dropped[s], flush=True)
            continue
        g = GROUP_OF[s]
        if g == "etf":
            peers = [cache.get(p) or P.load_series(p) for p in ETFS if p != s]
            for p, dd in zip([p for p in ETFS if p != s], peers):
                cache[p] = dd
        else:
            peers = [peer_data[p] for p in PEERS[g] if p in peer_data]
        r = symbol_rows(d, spy, peers)
        if len(r["y"]) < MIN_ORIGINS:
            dropped[s] = f"only {len(r['y'])} usable origins >= {START}"
        else:
            rows[s] = r
            leak[s] = r["leak"]
        print("loaded", s, ("dropped: " + dropped[s]) if s in dropped else f"{len(rows[s]['y'])} origins, peers {r['n_peers_mean']:.1f}, beta {r['beta_mean']:.2f}, leak {r['leak']}", flush=True)
    return rows, dropped, peer_dropped, leak


def _f(x, d=2):
    return f"{x:.{d}f}"


def render(res, dropped, peer_dropped, meta):
    leak = res["leak"]
    L = [f"# Spillover test: RESULTS (run {meta['run_utc']})", "",
         "Verdicts: " + "; ".join(f"**{c}: {res['cands'][c]['decision']['verdict']}**" for c in "SX") + " (predict-v4 stays unchanged unless KEEP; nothing in mt/ was changed).", "",
         f"Pre-registration: tools/spillover/PREREG.md, sha256 `{meta['prereg_sha256']}` (verified by run.py before computing). mt/predict.py sha256 at run time: `{meta['predict_sha256']}`.",
         "S = 0.7*own blend var + 0.3*(beta^2*SPY blend var + idio var), trailing 252d beta. X = 0.8*own blend var + 0.2*mean blend var of 10 group peers. Reference = predict-v4. Forecast distributions only (no positions, returns or costs).",
         f"Origins: month-ends {res['first_month']} to {res['last_month']} ({res['n_months']} months); develop = first {res['n_develop_months']}, UNSEEN = last {res['n_unseen_months']} (from {res['first_unseen_month']}). "
         f"Judged symbols kept: {meta['n_kept']} of 33; dropped: {', '.join(f'{k} ({v})' for k, v in dropped.items()) or 'none'}. Peers dropped: {', '.join(peer_dropped) or 'none'}.",
         f"Leak check (truncation test, every {TRUNC_EVERY}th origin plus last; own series, SPY and peers truncated; REF, S, X): {sum(v['n_checked'] for v in leak.values())} origin checks, "
         f"max abs diff {max((v['max_abs_diff'] for v in leak.values()), default=0):.2g}; the run would have aborted otherwise.",
         "Index ETFs have only 2 peers, so X equals REF for them by the pre-registered MIN_PEERS=3 rule; SPY under S equals REF by construction.", ""]
    for c in "SX":
        r = res["cands"][c]
        pu, pdv = r["pooled"]["unseen"], r["pooled"]["develop"]
        ck = r["decision"]["checks"]
        L += [f"## Candidate {c}: {r['decision']['verdict']}", "", "| # | check | value | pass |", "|---|---|---|---|",
              f"| 1 | unseen pooled pinball skill, 97.5% CI lower > 0 | {_f(pu['pinball_skill_pct'], 3)}% 97.5% CI [{_f(pu['pinball_ci975'][0], 3)}, {_f(pu['pinball_ci975'][1], 3)}] (95% [{_f(pu['pinball_ci95'][0], 3)}, {_f(pu['pinball_ci95'][1], 3)}]) | {ck['1_unseen_pinball_ci975_lower_gt_0']} |",
              f"| 2 | develop pooled pinball skill > 0 | {_f(pdv['pinball_skill_pct'], 3)}% | {ck['2_develop_pinball_skill_gt_0']} |",
              f"| 3 | unseen QLIKE skill > 0 | {_f(pu['qlike_skill_pct'], 2)}% (97.5% CI [{_f(pu['qlike_ci975'][0], 2)}, {_f(pu['qlike_ci975'][1], 2)}]) | {ck['3_unseen_qlike_skill_gt_0']} |",
              f"| 4 | unseen cov90 in 87-93 or closer to 90 | ref {_f(pu['cov90_ref'])} -> cand {_f(pu['cov90_cand'])} | {ck['4_unseen_cov90_in_87_93_or_closer']} |", "",
              "| group | period | months | pinball skill % | 97.5% CI | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | p50 shift % |", "|---|---|---|---|---|---|---|---|---|---|"]

        def row(name, per, b):
            if not b:
                return f"| {name} | {per} | - | - | - | - | - | - | - | - |"
            return (f"| {name} | {per} | {b['n_months']} | {_f(b['pinball_skill_pct'], 3)} | [{_f(b['pinball_ci975'][0], 3)}, {_f(b['pinball_ci975'][1], 3)}] | {_f(b['qlike_skill_pct'])} | "
                    f"{_f(b['cov90_ref'])} -> {_f(b['cov90_cand'])} | {_f(b['cov50_ref'])} -> {_f(b['cov50_cand'])} | {_f(b['width90_ref'])} -> {_f(b['width90_cand'])} | {_f(b['p50_shift_pct'], 3)} |")
        L += [row("ALL", "develop", pdv), row("ALL", "unseen", pu)]
        for store in ("classes", "groups"):
            for n, b in r[store].items():
                L += [row(n, "develop", b["develop"]), row(n, "unseen", b["unseen"])]
        npos = sum(1 for b in r["per_symbol"].values() if b["unseen"] and b["unseen"]["pinball_skill_pct"] > 0)
        nq = sum(1 for b in r["per_symbol"].values() if b["unseen"] and b["unseen"]["qlike_skill_pct"] > 0)
        neg = [n for n, b in list(r["classes"].items()) + list(r["groups"].items()) if b["unseen"] and b["unseen"]["pinball_ci95"][1] < 0]
        L += ["", f"Per symbol (unseen): pinball skill > 0 on {npos} of {len(r['per_symbol'])}; QLIKE skill > 0 on {nq}. Classes/groups with a significantly negative unseen pinball skill (95% CI upper < 0; caveat only): {', '.join(neg) or 'none'}.", ""]
    L += ["## Per symbol (information only)", "", "| symbol | origins | mean beta | S unseen pinball % | S unseen QLIKE % | X unseen pinball % | X unseen QLIKE % |", "|---|---|---|---|---|---|---|"]
    for s in sorted(res["cands"]["S"]["per_symbol"]):
        a, b = res["cands"]["S"]["per_symbol"][s], res["cands"]["X"]["per_symbol"][s]
        ua, ub = a["unseen"], b["unseen"]
        L.append(f"| {s} | {a['n_origins']} | {_f(a['beta_mean'])} | " + " | ".join(
            (_f(u[k]) if u else "-") for u, k in ((ua, "pinball_skill_pct"), (ua, "qlike_skill_pct"), (ub, "pinball_skill_pct"), (ub, "qlike_skill_pct"))) + " |")
    L += ["", "## Trials", "", f"Ledger: {meta['trials']}. Adoption in mt/predict.py is a separate decision by the project owner."]
    return "\n".join(L) + "\n"


def main(folder=HERE, record=True):
    folder = Path(folder)
    sha = verify_prereg(folder)
    if P.METHOD != REF:
        raise SystemExit(f"predict.METHOD is {P.METHOD}, not the pre-registered reference {REF}; refusing to run")
    rows, dropped, peer_dropped, leak = load_all()
    res = analyze(rows)
    res["leak"] = leak
    meta = {"run_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "prereg_sha256": sha,
            "predict_sha256": sha256_file(Path(P.__file__)), "n_kept": len(rows), "trials": "not recorded"}
    if record:
        try:
            new = [P.record_trial({"timestamp": P._now(), "signal": TRIAL_SIGNAL[c], "symbol": TRIAL_SYMBOL, "start": 2010, "cost_bps": None,
                                   "cash": None, "verdict": res["cands"][c]["decision"]["verdict"],
                                   "note": "cross-asset vol spillover vs predict-v4, PREREG sha256 " + sha[:12]}) for c in "SX"]
            meta["trials"] = "recorded " + ", ".join(TRIAL_SIGNAL[c] + (" (new)" if n else " (already present)") for c, n in zip("SX", new))
        except Exception as e:  # noqa: BLE001
            meta["trials"] = f"NOT recorded ({type(e).__name__}: {e})"
    (folder / "results.json").write_text(json.dumps(P._py({"meta": meta, "dropped": dropped, "peers_dropped": peer_dropped, "results": res}), indent=1))
    (folder / "RESULTS.md").write_text(render(res, dropped, peer_dropped, meta))
    print((folder / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
