"""Regime-center test for the 21d forecast. Pre-registered in PREREG.md (sha256 in PREREG.sha256). Run ONCE: python3 tools/regcenter/run.py

Reference = predict.METHOD (predict-v4, center = mean). Candidate = reference quantiles plus one constant shift
sig[t]*sqrt(h)*delta, delta = w*(mean of Ys in the current volatility regime - mean of all Ys), w = n_r/(n_r+K).
Nothing in mt/ is modified. Writes results.json and RESULTS.md next to this file and records trials in the ledger.
"""
import datetime as dt
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mt import predict as P  # noqa: E402

H = 21
START = "2010-01-01"
MIN_ORIGINS = 36
SYMBOLS = "T VZ NKE LOW GS MS C WFC AXP UPS FDX DE MMM GE LMT RTX COP SLB MO PM CL MDT BMY TGT ABT DHR LIN EOG HAL SO".split()
CLASSES = {"financials": {"GS", "MS", "C", "WFC", "AXP"}, "energy": {"COP", "SLB", "EOG", "HAL"}}
REF = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}
K_SHRINK = 60
DRAWS, BLOCK, SEED = 2000, 3, 13
PLACEBO_SEED = 5
T_BAR = 2.13
COLS = ["Lr", "Lc", "Lp", "c90r", "c90c", "c50r", "c50c", "a95r", "a95c", "b05r", "b05c"]
CI = {n: i for i, n in enumerate(COLS)}
TRIAL_SYMBOL = f"{len(SYMBOLS)}-symbol fresh test"


# ---------------------------------------------------------------- pre-registration integrity
def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def verify_prereg(folder=HERE):
    """PREREG.sha256 must match PREREG.md; raises otherwise. Returns the hash."""
    want = (Path(folder) / "PREREG.sha256").read_text().split()[0]
    got = sha256_file(Path(folder) / "PREREG.md")
    if want != got:
        raise SystemExit(f"PREREG.md does not match PREREG.sha256 ({got} != {want}); refusing to run")
    return got


# ---------------------------------------------------------------- candidate
def regime_delta_arrays(Ys, sw, sig_t, rng=None):
    """Pure core. Ys: standardized windows (s <= t-h, realized); sw: sig[s] for those windows; sig_t: sig[t].
    Terciles use the 33.3/66.7 percentiles of sw. Optional rng permutes the window labels (placebo).
    Returns (delta in standardized units, n_r)."""
    Ys = np.asarray(Ys, float)
    sw = np.asarray(sw, float)
    p1, p2 = np.percentile(sw, [33.3, 66.7])
    lab = (sw > p1).astype(int) + (sw > p2).astype(int)
    lt = int(sig_t > p1) + int(sig_t > p2)
    if rng is not None:
        lab = rng.permutation(lab)
    mask = lab == lt
    n_r = int(mask.sum())
    if n_r == 0:
        return 0.0, 0
    w = n_r / (n_r + K_SHRINK)
    return float(w * (Ys[mask].mean() - Ys.mean())), n_r


def regime_delta(prep, t, h, rng=None):
    """Point-in-time delta at origin t: uses only Y windows s <= t-h (asserted)."""
    Y, sig = prep["Y"], prep["sig"]
    if np.isnan(sig[t]):
        raise ValueError("no volatility estimate at origin")
    s = np.arange(0, t - h + 1)
    s = s[~np.isnan(Y[s])]
    if len(s) < 250:
        raise ValueError("not enough realized windows")
    assert s.max() <= t - h, "look-ahead: a Ys window with s > t-h was used"   # leak check (1)
    delta, n_r = regime_delta_arrays(Y[s], sig[s], sig[t], rng)
    return delta, n_r


def cand_quantiles(prep, t, h, rng=None):
    """-> (reference qlog, candidate qlog, delta). Reference is P.forecast_at with REF; candidate adds one shift to all 5 levels."""
    ref = P.forecast_at(prep, t, h, REF)["qlog"]
    delta, _ = regime_delta(prep, t, h, rng)
    return ref, ref + prep["sig"][t] * math.sqrt(h) * delta, delta


# ---------------------------------------------------------------- per-symbol walk-forward
def origin_metrics(y, Qr, Qc, Qp):
    """Per-origin metric matrix (n, len(COLS))."""
    y = np.asarray(y, float)
    tau = np.asarray(P.LEVELS)[None, :]

    def pin(Q):
        e = y[:, None] - Q
        return np.maximum(tau * e, (tau - 1) * e).sum(1)

    def cov(Q, lo, hi):
        return ((y >= Q[:, lo]) & (y <= Q[:, hi])).astype(float)

    vals = {"Lr": pin(Qr), "Lc": pin(Qc), "Lp": pin(Qp),
            "c90r": cov(Qr, 0, 4), "c90c": cov(Qc, 0, 4), "c50r": cov(Qr, 1, 3), "c50c": cov(Qc, 1, 3),
            "a95r": (y > Qr[:, 4]).astype(float), "a95c": (y > Qc[:, 4]).astype(float),
            "b05r": (y < Qr[:, 0]).astype(float), "b05c": (y < Qc[:, 0]).astype(float)}
    return np.column_stack([vals[c] for c in COLS])


def symbol_rows(d):
    """Walk-forward origins >= START for one series. Each forecast uses only bars <= t."""
    prep = P.fhs_prepare(d, H, "blend")
    orgs = [t for t in P.origins_monthly(d, H, 5, prep) if d["dates"][t] >= np.datetime64(START)]
    lc = prep["lc"]
    rng = np.random.default_rng(PLACEBO_SEED)       # placebo labels: one seeded stream per symbol, consumed in origin order
    Qr, Qc, Qp, y = [], [], [], []
    for t in orgs:
        r, c, _ = cand_quantiles(prep, t, H)
        p = cand_quantiles(prep, t, H, rng)[1]
        Qr.append(r)
        Qc.append(c)
        Qp.append(p)
        y.append(lc[t + H] - lc[t])
    Qr, Qc, Qp, y = (np.array(Qr).reshape(-1, 5), np.array(Qc).reshape(-1, 5), np.array(Qp).reshape(-1, 5), np.array(y))
    return {"dates": d["dates"][orgs] if orgs else np.array([], dtype="datetime64[D]"), "t": orgs, "y": y,
            "M": origin_metrics(y, Qr, Qc, Qp) if len(y) else np.zeros((0, len(COLS))), "prep": prep, "d": d}


# ---------------------------------------------------------------- aggregation and statistics
def month_means(rows, syms):
    """Equal-weight mean across the symbols that have an origin that month. -> (sorted 'YYYY-MM' months, (n, len(COLS)))."""
    tab = {}
    for s in syms:
        for dd, m in zip(rows[s]["dates"], rows[s]["M"]):
            tab.setdefault(str(dd)[:7], []).append(m)
    months = sorted(tab)
    return months, np.array([np.mean(tab[m], axis=0) for m in months]).reshape(len(months), len(COLS))


def global_cut(months, frac=0.6):
    k = int(round(frac * len(months)))
    return k, months[k]


def split_months(months, cut_month):
    return int(sum(1 for m in months if m < cut_month))


def boot_stats(Mm, idx):
    """Paired stationary block-bootstrap summary of a (n, len(COLS)) month-mean block. Skill and coverage in %."""
    Lr, Lc, Lp = Mm[:, CI["Lr"]], Mm[:, CI["Lc"]], Mm[:, CI["Lp"]]
    diff = Lr - Lc
    se = float(np.std(diff[idx].mean(1), ddof=1))
    t = float(diff.mean() / se) if se > 0 else float("nan")
    sk = (1 - Lc[idx].mean(1) / Lr[idx].mean(1)) * 100
    psk = (1 - Lp[idx].mean(1) / Lr[idx].mean(1)) * 100
    out = {"n_months": int(len(Mm)), "skill_pct": float((1 - Lc.mean() / Lr.mean()) * 100),
           "skill_ci95": [float(np.percentile(sk, 2.5)), float(np.percentile(sk, 97.5))],
           "t": t, "se_loss_diff": se, "placebo_skill_pct": float((1 - Lp.mean() / Lr.mean()) * 100),
           "placebo_ci95": [float(np.percentile(psk, 2.5)), float(np.percentile(psk, 97.5))],
           "mean_loss_ref": float(Lr.mean()), "mean_loss_cand": float(Lc.mean())}
    for key in ("c90", "c50", "a95", "b05"):
        for v, tag in (("r", "ref"), ("c", "cand")):
            col = f"{key}{v}"
            out[f"{key}_{tag}"] = float(Mm[:, CI[col]].mean() * 100)
    return out


def block_summary(M, k):
    """develop = first k month rows, unseen = the rest."""
    out = {}
    for name, sl in (("develop", slice(0, k)), ("unseen", slice(k, len(M)))):
        Mi = M[sl]
        out[name] = boot_stats(Mi, P.boot_idx(len(Mi), DRAWS, BLOCK, SEED)) if len(Mi) >= 3 else None
    return out


def decide(pooled):
    """The pre-registered ADOPT rule (all four items)."""
    u, dv = pooled["unseen"], pooled["develop"]
    chk = {
        "1_unseen_skill_gt_0_and_t_ge_2.13": bool(u["skill_pct"] > 0 and u["t"] >= T_BAR),
        "2_develop_skill_point_gt_0": bool(dv["skill_pct"] > 0),
        "3_unseen_cov90_cand_not_more_than_1pt_farther": bool(abs(u["c90_cand"] - 90) <= abs(u["c90_ref"] - 90) + 1.0),
        "4_placebo_skill_below_half_candidate": bool(u["placebo_skill_pct"] < 0.5 * u["skill_pct"]),
    }
    return {"checks": chk, "verdict": "ADOPT" if all(chk.values()) else "NO IMPROVEMENT"}


def analyze(rows):
    syms = sorted(rows)
    months, M = month_means(rows, syms)
    k, cut = global_cut(months)
    res = {"n_months": len(months), "n_develop_months": k, "n_unseen_months": len(months) - k, "first_unseen_month": cut,
           "first_month": months[0], "last_month": months[-1], "pooled": block_summary(M, k), "classes": {}, "per_symbol": {}}
    for name, members in CLASSES.items():
        grp = [s for s in syms if s in members]
        if not grp:
            continue
        mo, Mc = month_means(rows, grp)
        res["classes"][name] = {"symbols": grp, **block_summary(Mc, split_months(mo, cut))}
    other = [s for s in syms if not any(s in m for m in CLASSES.values())]
    if other:
        mo, Mc = month_means(rows, other)
        res["classes"]["other"] = {"symbols": other, **block_summary(Mc, split_months(mo, cut))}
    for s in syms:
        mo, Ms = month_means(rows, [s])
        res["per_symbol"][s] = {"n_origins": int(len(rows[s]["y"])), **block_summary(Ms, split_months(mo, cut))}
    res["decision"] = decide(res["pooled"])
    return res


# ---------------------------------------------------------------- leak checks
def truncation_check(rows, n=20):
    """Candidate forecast from the series truncated at t (bars <= t) must equal the full-series forecast, at ~n origins."""
    pairs = [(s, t) for s in sorted(rows) for t in rows[s]["t"]]
    step = max(1, len(pairs) // n)
    sample = pairs[::step][:n]
    worst = 0.0
    for s, t in sample:
        full = cand_quantiles(rows[s]["prep"], t, H)[1]
        trunc_prep = P.fhs_prepare(P.slice_series(rows[s]["d"], t + 1), H, "blend")
        cut = cand_quantiles(trunc_prep, t, H)[1]
        assert np.allclose(full, cut, rtol=0, atol=1e-12), f"truncation changed the forecast: {s} {t}"
        worst = max(worst, float(np.max(np.abs(full - cut))))
    return len(sample), worst


# ---------------------------------------------------------------- data + report
def load_all():
    rows, dropped = {}, {}
    for s in SYMBOLS:
        try:
            r = symbol_rows(P.load_series(s))
            if len(r["y"]) < MIN_ORIGINS:
                dropped[s] = f"only {len(r['y'])} usable origins >= {START}"
            else:
                rows[s] = r
        except Exception as e:  # reported, not replaced
            dropped[s] = f"{type(e).__name__}: {e}"
        print("loaded", s, "dropped: " + dropped[s] if s in dropped else f"{len(rows[s]['y'])} origins", flush=True)
    return rows, dropped


def _f(x, d=2):
    return "-" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x:.{d}f}"


def render(res, dropped, meta):
    pu, pdv = res["pooled"]["unseen"], res["pooled"]["develop"]
    dec = res["decision"]
    c = dec["checks"]
    L = [f"# Regime-center test: RESULTS (run {meta['run_utc']})", "",
         f"**Verdict: {dec['verdict']}**" + ("" if dec["verdict"] == "ADOPT" else " (predict-v4 stays unchanged)"), "",
         f"Pre-registration: tools/regcenter/PREREG.md, sha256 `{meta['prereg_sha256']}` (verified before computing).",
         f"mt/predict.py sha256 at run time: `{meta['predict_sha256']}`. Reference = predict.METHOD; candidate = reference + regime shift. Nothing in mt/ was changed.",
         f"Origins: month-ends {res['first_month']} to {res['last_month']} ({res['n_months']} months); develop = first {res['n_develop_months']} months, "
         f"UNSEEN = last {res['n_unseen_months']} months (from {res['first_unseen_month']}). Symbols kept: {meta['n_kept']} of {len(SYMBOLS)}; "
         f"dropped: {', '.join(f'{k} ({v})' for k, v in dropped.items()) or 'none'}.", "",
         "## ADOPT rule (all required)", "", "| # | check | value | pass |", "|---|---|---|---|",
         f"| 1 | unseen pooled skill > 0 and t >= {T_BAR} | {_f(pu['skill_pct'])}% (t = {_f(pu['t'])}) | {c['1_unseen_skill_gt_0_and_t_ge_2.13']} |",
         f"| 2 | develop pooled skill point > 0 | {_f(pdv['skill_pct'])}% | {c['2_develop_skill_point_gt_0']} |",
         f"| 3 | unseen cov90 cand no more than 1.0 pt farther from 90 | ref {_f(pu['c90_ref'])} -> cand {_f(pu['c90_cand'])} | {c['3_unseen_cov90_cand_not_more_than_1pt_farther']} |",
         f"| 4 | placebo skill < half candidate skill | placebo {_f(pu['placebo_skill_pct'])}% vs cand {_f(pu['skill_pct'])}% | {c['4_placebo_skill_below_half_candidate']} |", "",
         "## Pooled and by class (informational beyond the rule)", "",
         "Skill = 1 - mean loss(cand)/mean loss(ref), %. t from paired month-block bootstrap (block 3, 2000 draws, seed 13). Coverage in %.", "",
         "| group | period | months | skill % | 95% CI | t | placebo % | cov90 ref -> cand | cov50 ref -> cand | >p95 ref -> cand | <p05 ref -> cand |",
         "|---|---|---|---|---|---|---|---|---|---|---|"]

    def row(name, per, b):
        if not b:
            return f"| {name} | {per} | - | - | - | - | - | - | - | - | - |"
        return (f"| {name} | {per} | {b['n_months']} | {_f(b['skill_pct'])} | [{_f(b['skill_ci95'][0])}, {_f(b['skill_ci95'][1])}] | {_f(b['t'])} | "
                f"{_f(b['placebo_skill_pct'])} | {_f(b['c90_ref'])} -> {_f(b['c90_cand'])} | {_f(b['c50_ref'])} -> {_f(b['c50_cand'])} | "
                f"{_f(b['a95_ref'])} -> {_f(b['a95_cand'])} | {_f(b['b05_ref'])} -> {_f(b['b05_cand'])} |")
    L.append(row("ALL", "develop", pdv))
    L.append(row("ALL", "unseen", pu))
    for n, b in res["classes"].items():
        L.append(row(n, "develop", b["develop"]))
        L.append(row(n, "unseen", b["unseen"]))
    L += ["", "## Per symbol (information only)", "",
          "| symbol | origins | unseen skill % | unseen 95% CI | unseen cov90 ref -> cand | unseen cov50 ref -> cand |", "|---|---|---|---|---|---|"]
    for s, b in res["per_symbol"].items():
        u = b["unseen"]
        if u:
            L.append(f"| {s} | {b['n_origins']} | {_f(u['skill_pct'])} | [{_f(u['skill_ci95'][0])}, {_f(u['skill_ci95'][1])}] | "
                     f"{_f(u['c90_ref'])} -> {_f(u['c90_cand'])} | {_f(u['c50_ref'])} -> {_f(u['c50_cand'])} |")
        else:
            L.append(f"| {s} | {b['n_origins']} | - | - | - | - |")
    L += ["", "## Leak checks", "",
          f"(1) every Ys window used at every origin has s <= t-h: asserted for all {meta['n_forecasts']} candidate forecasts (run aborts otherwise).",
          f"(2) truncated-series (bars <= t) vs full-series candidate forecasts: identical at {meta['trunc_n']} origins (max abs diff {meta['trunc_maxdiff']:.2e}).",
          f"(3) placebo (regime labels permuted among windows, seed {PLACEBO_SEED}): unseen skill {_f(pu['placebo_skill_pct'])}% "
          f"[{_f(pu['placebo_ci95'][0])}, {_f(pu['placebo_ci95'][1])}]. Informational beyond check 4.", "",
          "## Trials", "",
          f"Ledger rows: `{meta['trial_registered']}` (registered before computing, {'new' if meta['trial_reg_new'] else 'already present'}) and "
          f"`{meta['trial_signal']}` ({'new' if meta['trial_new'] else 'already present'}). Adoption in mt/predict.py is a separate decision."]
    return "\n".join(L) + "\n"


def main(folder=HERE, record=True):
    folder = Path(folder)
    sha = verify_prereg(folder)
    assert P.METHOD == REF, f"predict.METHOD changed: {P.METHOD}"
    meta = {"prereg_sha256": sha, "predict_sha256": sha256_file(Path(P.__file__)), "trial_signal": "forecast:regcenter_v1",
            "trial_registered": "forecast:regcenter_v1_registered", "trial_new": False, "trial_reg_new": False}
    if record:
        meta["trial_reg_new"] = P.record_trial({"timestamp": P._now(), "signal": meta["trial_registered"], "symbol": TRIAL_SYMBOL,
                                                "start": 2010, "cost_bps": None, "cash": None, "verdict": "REGISTERED",
                                                "note": "regime-center PREREG sha256 " + sha[:12]})
    rows, dropped = load_all()
    meta["n_kept"] = len(rows)
    meta["n_forecasts"] = int(sum(len(r["y"]) for r in rows.values()))
    meta["trunc_n"], meta["trunc_maxdiff"] = truncation_check(rows)
    res = analyze(rows)
    meta["run_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if record:
        meta["trial_new"] = P.record_trial({"timestamp": P._now(), "signal": meta["trial_signal"], "symbol": TRIAL_SYMBOL,
                                            "start": 2010, "cost_bps": None, "cash": None, "verdict": res["decision"]["verdict"],
                                            "note": "regime-center vs predict-v4, PREREG sha256 " + sha[:12]})
    (folder / "results.json").write_text(json.dumps(P._py({"meta": meta, "dropped": dropped, "results": res}), indent=1))
    (folder / "RESULTS.md").write_text(render(res, dropped, meta))
    print((folder / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
