"""Volatility-ensemble / per-ticker-conformal test for the 21d forecast. Pre-registered in PREREG.md (sha256 in PREREG.sha256).
Run ONCE: python3 tools/ensemble/run.py

Reference = predict-v4 (`predict.METHOD`). Candidates: ENS (4-component variance ensemble), GUARD (ENS + vol-of-vol guard), CONF (rolling 120
month-end conformal band offsets). Forecast distributions only: no positions, returns or costs. Nothing in mt/ is modified.
"""
import datetime as dt
import hashlib
import json
import math
import re
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mt import predict as P  # noqa: E402

H = 21
START = "2010-01-01"
ETFS = ["SPY", "QQQ", "IWM"]
STOCKS = ("AZO APD BK BSX CTAS DOV DTE ECL EXC GWW HIG HPQ TSN MKC NUE ODFL ORLY PCAR PEG PGR PPG PRU ROK RSG SHW SWK SRE TRV WEC XEL").split()
MIN_ORIGINS = 36
DRAWS, BLOCK, SEED = 2000, 3, 13
ALPHA = 0.05 / 3
PLO, PHI = 100 * ALPHA / 2, 100 * (1 - ALPHA / 2)      # 0.8333, 99.1667 -> 98.33% CI
REF = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}
CANDS = ["ENS", "GUARD", "CONF"]
SIGNALS = {"ENS": "forecast:ensemble_v1", "GUARD": "forecast:ensemble_guard_v1", "CONF": "forecast:conformal_v1"}
TRIAL_SYMBOL = "33-symbol holdout"
LAM_SLOW = 0.985
LAM_FAST = 2.0 / 3.0          # 5-day EWMA, alpha = 2/(5+1)
GUARD_X = 2.0
CONF_N, CONF_MIN = 120, 60
TRUNC_EVERY = 5
COLS = (["Lr", "Lc", "c90r", "c90c", "c50r", "c50c", "w90r", "w90c", "w50r", "w50c"]
        + [f"br{i}" for i in range(5)] + [f"bc{i}" for i in range(5)] + ["dp50", "qr", "qc"])
CI = {n: i for i, n in enumerate(COLS)}
NOMINAL = np.array([5.0, 25.0, 50.0, 75.0, 95.0])

assert len(STOCKS) == 30 and len(set(STOCKS)) == 30 and not set(STOCKS) & set(ETFS)


# ---------------------------------------------------------------- pre-registration integrity
def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def verify_prereg(folder=HERE):
    want = (Path(folder) / "PREREG.sha256").read_text().split()[0]
    got = sha256_file(Path(folder) / "PREREG.md")
    if want != got:
        raise SystemExit(f"PREREG.md does not match PREREG.sha256 ({got} != {want}); refusing to run")
    return got


def check_fresh(stocks=STOCKS):
    """None of the fresh stocks may appear as a word in any other tool's PREREG / protocol / run.py."""
    tools = HERE.parent
    files = [p for p in list(tools.glob("*/PREREG.md")) + list(tools.glob("*/PROTOCOL*.md")) + list(tools.glob("*/run*.py"))
             if p.parent != HERE]
    used = {}
    for p in files:
        words = set(re.findall(r"[A-Z]{1,5}", p.read_text(errors="ignore")))
        for s in stocks:
            if s in words:
                used.setdefault(s, []).append(str(p.relative_to(tools)))
    if used:
        raise SystemExit(f"holdout stocks already used elsewhere: {used}")
    return len(files)


# ---------------------------------------------------------------- forecasts
def ewma(r2, lam):
    n = len(r2)
    ev = np.full(n, np.nan)
    if n > 26:
        v = float(np.mean(r2[1:26]))
        ev[25] = v
        for i in range(26, n):
            v = lam * v + (1 - lam) * r2[i]
            ev[i] = v
    return ev


def rolling_mean(cs2, w):
    n = len(cs2)
    out = np.full(n, np.nan)
    if n > w:
        out[w:] = (cs2[w:] - cs2[:-w]) / w
    return out


def with_sig2(base, sig2, h):
    """Copy of the REF prep with the vol forecast replaced and Y re-standardized exactly as fhs_prepare does."""
    p = dict(base)
    sig = np.sqrt(sig2)
    n = base["n"]
    Y = np.full(n, np.nan)
    if n > h:
        S = base["csr"][h:] - base["csr"][:-h]
        with np.errstate(invalid="ignore", divide="ignore"):
            Y[:n - h] = S / (sig[:n - h] * math.sqrt(h))
    p["sig"], p["Y"], p["cntY"] = sig, Y, np.cumsum(~np.isnan(Y))
    p["oos"] = {}
    return p


def build_preps(d, h=H):
    base = P.fhs_prepare(d, h, "blend")
    r2, cs2 = base["r2"], base["cs2"]
    ev94, rv252 = base["ev"], base["rv"]
    e985 = ewma(r2, LAM_SLOW)
    r63 = rolling_mean(cs2, 63)
    e5 = ewma(r2, LAM_FAST)
    ens = (ev94 + e985 + r63 + rv252) / 4.0
    with np.errstate(invalid="ignore"):
        cond = e5 > GUARD_X * rv252
    guard = np.where(cond, np.maximum(ens, ev94), ens)
    return {"REF": base, "ENS": with_sig2(base, ens, h), "GUARD": with_sig2(base, guard, h), "CONF": base}


def conf_q(base, t, h):
    f = P.forecast_at(base, t, h, REF)
    n_all = len(base["Y"][:t - h + 1])
    if n_all == 0:
        return f["qlog"]
    me = base["me"]
    s = me[me <= t - h]
    Y = base["Y"][s]
    Y = Y[~np.isnan(Y)][-CONF_N:]
    n = len(Y)
    if n < CONF_MIN:
        return f["qlog"]
    Z = np.sort(Y - f["med_Y"])
    k = {tau: (max(1, int(math.floor(round(tau * (n + 1), 9)))) if tau < 0.5 else min(n, int(math.ceil(round(tau * (n + 1), 9)))))
         for tau in (0.05, 0.25, 0.75, 0.95)}
    Ys = base["Y"][:t - h + 1]
    Ys = Ys[~np.isnan(Ys)]
    med_ref = float(np.quantile(Ys - f["med_Y"], 0.5))
    qY = np.sort([Z[k[0.05] - 1], Z[k[0.25] - 1], med_ref, Z[k[0.75] - 1], Z[k[0.95] - 1]])
    return f["shift"] + base["sig"][t] * math.sqrt(h) * qY


def quantiles(preps, t, h=H):
    """{name: qlog (5,)} for REF and the three candidates at bar t from the preps (which must already be restricted to bars <= t for the leak test)."""
    out = {"REF": P.forecast_at(preps["REF"], t, h, REF)["qlog"],
           "ENS": P.forecast_at(preps["ENS"], t, h, REF)["qlog"],
           "GUARD": P.forecast_at(preps["GUARD"], t, h, REF)["qlog"],
           "CONF": conf_q(preps["CONF"], t, h)}
    return out


# ---------------------------------------------------------------- metrics
def pinball_sum(y, Q):
    y = np.asarray(y, float)[:, None]
    tau = np.asarray(P.LEVELS)[None, :]
    e = y - np.asarray(Q, float)
    return np.maximum(tau * e, (tau - 1) * e).sum(1)


def qlike(sig_f, rv):
    ratio = np.maximum((rv / sig_f) ** 2, 1e-12)
    return ratio - np.log(ratio) - 1


def origin_metrics(y, Qr, Qc, qr, qc):
    y = np.asarray(y, float)
    Qr, Qc = np.asarray(Qr, float), np.asarray(Qc, float)
    v = {"Lr": pinball_sum(y, Qr), "Lc": pinball_sum(y, Qc), "qr": np.asarray(qr), "qc": np.asarray(qc)}
    for tag, Q in (("r", Qr), ("c", Qc)):
        v[f"c90{tag}"] = ((y >= Q[:, 0]) & (y <= Q[:, 4])).astype(float)
        v[f"c50{tag}"] = ((y >= Q[:, 1]) & (y <= Q[:, 3])).astype(float)
        v[f"w90{tag}"] = (Q[:, 4] - Q[:, 0]) * 100.0
        v[f"w50{tag}"] = (Q[:, 3] - Q[:, 1]) * 100.0
    for i in range(5):
        v[f"br{i}"] = (y < Qr[:, i]).astype(float)
        v[f"bc{i}"] = (y < Qc[:, i]).astype(float)
    v["dp50"] = Qc[:, 2] - Qr[:, 2]
    return np.column_stack([v[c] for c in COLS])


def truncation_check(d, orgs, full, h=H, every=TRUNC_EVERY):
    idx = sorted(set(range(0, len(orgs), every)) | {len(orgs) - 1}) if orgs else []
    worst = 0.0
    for i in idx:
        t = orgs[i]
        q = quantiles(build_preps(P.slice_series(d, t + 1), h), t, h)
        for k in ["REF"] + CANDS:
            worst = max(worst, float(np.max(np.abs(q[k] - full[k][i]))))
    if not worst < 1e-9:
        raise SystemExit(f"LOOK-AHEAD: forecast from bars <= t differs from the full-series forecast by {worst:.3g}; run aborted, nothing written")
    return {"n_checked": len(idx), "max_abs_diff": worst}


def symbol_rows(d, h=H, start=START, trunc_every=TRUNC_EVERY):
    preps = build_preps(d, h)
    base = preps["REF"]
    orgs = [t for t in P.origins_monthly(d, h, 5, base) if d["dates"][t] >= np.datetime64(start)]
    for t in orgs:      # candidates must be forecastable on exactly the same origins
        for k in ("ENS", "GUARD"):
            assert preps[k]["cntY"][t - h] >= 250 and not np.isnan(preps[k]["sig"][t]), f"{k} origin set differs from REF at {t}"
    lc, cs2 = base["lc"], base["cs2"]
    full = {k: [] for k in ["REF"] + CANDS}
    y, rv = [], []
    for t in orgs:
        q = quantiles(preps, t, h)
        for k in full:
            full[k].append(q[k])
        y.append(lc[t + h] - lc[t])
        rv.append(math.sqrt((cs2[t + h] - cs2[t]) / h))
    full = {k: np.array(v).reshape(-1, 5) for k, v in full.items()}
    y, rv = np.array(y), np.array(rv)
    leak = truncation_check(d, orgs, full, h, trunc_every)
    out = {"dates": d["dates"][orgs] if orgs else np.array([], dtype="datetime64[D]"), "y": y, "leak": leak, "M": {}}
    if len(y):
        qref = qlike(np.array([base["sig"][t] for t in orgs]), rv)
        for k in CANDS:
            qc = qlike(np.array([preps[k]["sig"][t] for t in orgs]), rv)
            out["M"][k] = origin_metrics(y, full["REF"], full[k], qref, qc)
    else:
        out["M"] = {k: np.zeros((0, len(COLS))) for k in CANDS}
    return out


# ---------------------------------------------------------------- aggregation
def month_means(rows, syms, k):
    tab = {}
    for s in syms:
        r = rows[s]
        for dd, m in zip(r["dates"], r["M"][k]):
            tab.setdefault(str(dd)[:7], []).append(m)
    months = sorted(tab)
    return months, np.array([np.mean(tab[m], axis=0) for m in months]).reshape(len(months), len(COLS))


def all_months(rows, syms):
    return sorted({str(dd)[:7] for s in syms for dd in rows[s]["dates"]})


def skill_ci(a, b, idx):
    sk = (1 - a[idx].mean(1) / b[idx].mean(1)) * 100
    return [float(np.percentile(sk, PLO)), float(np.percentile(sk, PHI))]


def boot_stats(Mm, idx):
    Lr, Lc, qr, qc = (Mm[:, CI[c]] for c in ("Lr", "Lc", "qr", "qc"))
    out = {"n_months": int(len(Mm)),
           "pinball_skill_pct": float((1 - Lc.mean() / Lr.mean()) * 100), "pinball_ci98_33": skill_ci(Lc, Lr, idx),
           "qlike_skill_pct": float((1 - qc.mean() / qr.mean()) * 100), "qlike_ci98_33": skill_ci(qc, qr, idx),
           "mean_loss_ref": float(Lr.mean()), "mean_loss_cand": float(Lc.mean()),
           "mean_qlike_ref": float(qr.mean()), "mean_qlike_cand": float(qc.mean()),
           "p50_shift_pct": float(Mm[:, CI["dp50"]].mean() * 100)}
    for k in ("90", "50"):
        for tag, name in (("r", "ref"), ("c", "cand")):
            out[f"cov{k}_{name}"] = float(Mm[:, CI[f"c{k}{tag}"]].mean() * 100)
            out[f"width{k}_{name}"] = float(Mm[:, CI[f"w{k}{tag}"]].mean())
    br = np.array([Mm[:, CI[f"br{i}"]].mean() for i in range(5)]) * 100
    bc = np.array([Mm[:, CI[f"bc{i}"]].mean() for i in range(5)]) * 100
    out["pit_ref"], out["pit_cand"] = br.tolist(), bc.tolist()
    out["pit_mad_ref"], out["pit_mad_cand"] = float(np.abs(br - NOMINAL).mean()), float(np.abs(bc - NOMINAL).mean())
    return out


def block_summary(M, k, B=DRAWS):
    out = {}
    for name, sl in (("develop", slice(0, k)), ("unseen", slice(k, len(M)))):
        Mi = M[sl]
        out[name] = None if len(Mi) < 3 else boot_stats(Mi, P.boot_idx(len(Mi), B, BLOCK, SEED))
    return out


def decide(cand, pooled):
    u, dv = pooled["unseen"], pooled["develop"]
    d90r, d90c = abs(u["cov90_ref"] - 90), abs(u["cov90_cand"] - 90)
    chk = {"1_unseen_pinball_ci_lower_gt_0": bool(u["pinball_ci98_33"][0] > 0),
           "2_develop_pinball_skill_gt_0": bool(dv["pinball_skill_pct"] > 0)}
    if cand != "CONF":
        chk["3_unseen_qlike_skill_gt_0"] = bool(u["qlike_skill_pct"] > 0)
    chk["4_unseen_cov90_in_87_93_or_closer"] = bool(87 <= u["cov90_cand"] <= 93 or d90c < d90r)
    chk["5_unseen_cov50_closer_to_50"] = bool(abs(u["cov50_cand"] - 50) < abs(u["cov50_ref"] - 50))
    return {"checks": chk, "verdict": "KEEP" if all(chk.values()) else "REJECT"}


def analyze(rows):
    syms = sorted(rows)
    etf = [s for s in ETFS if s in rows]
    stk = [s for s in syms if s not in ETFS]
    months = all_months(rows, syms)
    k = int(round(0.6 * len(months)))
    cut = months[k]
    res = {"n_months": len(months), "n_develop_months": k, "n_unseen_months": len(months) - k, "first_unseen_month": cut,
           "first_month": months[0], "last_month": months[-1], "cands": {}}
    for c in CANDS:
        mo, M = month_means(rows, syms, c)
        assert mo == months
        r = {"pooled": block_summary(M, k), "classes": {}, "per_symbol": {}}
        for name, grp in (("index_etfs", etf), ("stocks", stk)):
            if grp:
                mo2, Mc = month_means(rows, grp, c)
                kk = int(sum(1 for m in mo2 if m < cut))
                r["classes"][name] = block_summary(Mc, kk)
        for s in syms:
            mo2, Ms = month_means(rows, [s], c)
            kk = int(sum(1 for m in mo2 if m < cut))
            b = block_summary(Ms, kk)
            r["per_symbol"][s] = {"unseen_pinball_skill_pct": b["unseen"]["pinball_skill_pct"] if b["unseen"] else None,
                                  "unseen_qlike_skill_pct": b["unseen"]["qlike_skill_pct"] if b["unseen"] else None,
                                  "n_origins": int(len(rows[s]["y"]))}
        r["decision"] = decide(c, r["pooled"])
        res["cands"][c] = r
    return res


# ---------------------------------------------------------------- data + report
def load_all():
    rows, dropped, leak = {}, {}, {}
    for s in ETFS + STOCKS:
        try:
            d = P.load_series(s)
        except P.MTError as e:
            dropped[s] = f"data: {e}"
            print("dropped", s, dropped[s], flush=True)
            continue
        r = symbol_rows(d)
        if len(r["y"]) < MIN_ORIGINS:
            dropped[s] = f"only {len(r['y'])} usable origins >= {START}"
            print("dropped", s, dropped[s], flush=True)
        else:
            rows[s] = r
            leak[s] = r["leak"]
            print("loaded", s, f"{len(r['y'])} origins, leak {r['leak']}", flush=True)
    return rows, dropped, leak


def _f(x, d=2):
    return f"{x:.{d}f}"


def render(res, dropped, meta):
    leak = res["leak"]
    nchk = sum(v["n_checked"] for v in leak.values())
    mx = max((v["max_abs_diff"] for v in leak.values()), default=0.0)
    L = [f"# Ensemble / conformal test: RESULTS (run {meta['run_utc']})", "",
         "**Verdicts: " + "; ".join(f"{c} {res['cands'][c]['decision']['verdict']}" for c in CANDS) + "** (predict-v4 stays unless a candidate is KEEP and the owner adopts it)", "",
         f"Pre-registration: tools/ensemble/PREREG.md, sha256 `{meta['prereg_sha256']}` (verified by run.py before computing). mt/predict.py sha256 at run time: `{meta['predict_sha256']}`.",
         "Reference = predict-v4 `METHOD`. ENS = equal-weight mean of EWMA(0.94), EWMA(0.985), 63d and 252d realized variance. GUARD = ENS, but max(ENS, EWMA0.94) when 5d-EWMA var > 2 x 252d realized var. "
         "CONF = last-120-month-end split-conformal p05/p25/p75/p95 offsets (REF's centering, p50 and vol). Forecast distributions only: no positions, returns or costs. Nothing in mt/ changed.",
         f"Origins: month-ends {res['first_month']} to {res['last_month']} ({res['n_months']} months); develop = first {res['n_develop_months']}, UNSEEN = last {res['n_unseen_months']} (from {res['first_unseen_month']}). "
         f"Symbols kept: {meta['n_kept']} of {len(ETFS) + len(STOCKS)}; dropped: {', '.join(f'{k} ({v})' for k, v in dropped.items()) or 'none'}.",
         f"Leak check (truncation, every {TRUNC_EVERY}th origin plus last, REF and all candidates): {nchk} origin checks, max abs quantile difference {mx:.2g}.",
         f"CIs are 98.33% (Bonferroni, 3 trials), paired month-block bootstrap (block {BLOCK}, {DRAWS} draws, seed {SEED}).", ""]
    for c in CANDS:
        r = res["cands"][c]
        u, dv, ch = r["pooled"]["unseen"], r["pooled"]["develop"], r["decision"]["checks"]
        L += [f"## {c}: {r['decision']['verdict']}", "", "| # | check | value | pass |", "|---|---|---|---|",
              f"| 1 | unseen pinball skill CI lower > 0 | {_f(u['pinball_skill_pct'])}% [{_f(u['pinball_ci98_33'][0])}, {_f(u['pinball_ci98_33'][1])}] | {ch['1_unseen_pinball_ci_lower_gt_0']} |",
              f"| 2 | develop pinball skill > 0 | {_f(dv['pinball_skill_pct'])}% [{_f(dv['pinball_ci98_33'][0])}, {_f(dv['pinball_ci98_33'][1])}] | {ch['2_develop_pinball_skill_gt_0']} |"]
        if c != "CONF":
            L.append(f"| 3 | unseen QLIKE skill > 0 | {_f(u['qlike_skill_pct'])}% [{_f(u['qlike_ci98_33'][0])}, {_f(u['qlike_ci98_33'][1])}] (develop {_f(dv['qlike_skill_pct'])}%) | {ch['3_unseen_qlike_skill_gt_0']} |")
        L += [f"| 4 | unseen cov90 in 87-93 or closer to 90 | ref {_f(u['cov90_ref'])} -> cand {_f(u['cov90_cand'])} | {ch['4_unseen_cov90_in_87_93_or_closer']} |",
              f"| 5 | unseen cov50 closer to 50 | ref {_f(u['cov50_ref'])} -> cand {_f(u['cov50_cand'])} | {ch['5_unseen_cov50_closer_to_50']} |", "",
              "| group | period | pinball skill % [CI] | QLIKE skill % | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | PIT below p05/p95 ref -> cand |", "|---|---|---|---|---|---|---|---|"]

        def row(name, per, b):
            if not b:
                return f"| {name} | {per} | - | - | - | - | - | - |"
            return (f"| {name} | {per} | {_f(b['pinball_skill_pct'])} [{_f(b['pinball_ci98_33'][0])}, {_f(b['pinball_ci98_33'][1])}] | {_f(b['qlike_skill_pct'])} | "
                    f"{_f(b['cov90_ref'])} -> {_f(b['cov90_cand'])} | {_f(b['cov50_ref'])} -> {_f(b['cov50_cand'])} | {_f(b['width90_ref'])} -> {_f(b['width90_cand'])} | "
                    f"{_f(b['pit_ref'][0], 1)}/{_f(b['pit_ref'][4], 1)} -> {_f(b['pit_cand'][0], 1)}/{_f(b['pit_cand'][4], 1)} |")
        L += [row("ALL", "develop", dv), row("ALL", "unseen", u)]
        for n, b in r["classes"].items():
            L += [row(n, "develop", b["develop"]), row(n, "unseen", b["unseen"])]
        ps = r["per_symbol"]
        npos = sum(1 for v in ps.values() if v["unseen_pinball_skill_pct"] is not None and v["unseen_pinball_skill_pct"] > 0)
        L += ["", f"Symbols with unseen pinball skill > 0: {npos} of {len(ps)} (info only).", ""]
    L += ["## Trials", "", f"Ledger entries: {meta['trials']}. Adoption in mt/predict.py is a separate decision; this run changes nothing."]
    return "\n".join(L) + "\n"


def main(folder=HERE, record=True):
    folder = Path(folder)
    sha = verify_prereg(folder)
    if P.METHOD != REF:
        raise SystemExit(f"predict.METHOD is {P.METHOD}, not the pre-registered reference {REF}; refusing to run")
    nf = check_fresh()
    print("fresh-symbol check passed against", nf, "files; prereg sha256", sha, flush=True)
    rows, dropped, leak = load_all()
    res = analyze(rows)
    res["leak"] = leak
    meta = {"run_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "prereg_sha256": sha,
            "predict_sha256": sha256_file(Path(P.__file__)), "n_kept": len(rows), "trials": {}}
    if record:
        for c in CANDS:
            meta["trials"][SIGNALS[c]] = "new entry" if P.record_trial({
                "timestamp": P._now(), "signal": SIGNALS[c], "symbol": TRIAL_SYMBOL, "start": 2010, "cost_bps": None, "cash": None,
                "verdict": res["cands"][c]["decision"]["verdict"], "note": f"{c} vs predict-v4, PREREG sha256 " + sha[:12]}) else "already present"
    (folder / "results.json").write_text(json.dumps(P._py({"meta": meta, "dropped": dropped, "results": res}), indent=1))
    (folder / "RESULTS.md").write_text(render(res, dropped, meta))
    print((folder / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
