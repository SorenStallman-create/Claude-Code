"""Band-calibration test for the 21d forecast. Pre-registered in PREREG.md (sha256 in PREREG.sha256). Run ONCE: python3 tools/bandcal/run.py

Reference = predict-v4 (`predict.METHOD`); candidate = the same method with cal=True (nested scale calibration, predict.cal_factor).
Forecast distributions only: no positions, returns or costs. Nothing in mt/ is modified. Writes results.json and RESULTS.md next to
this file and records one trial in the trials ledger (predict.record_trial).
"""
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mt import predict as P  # noqa: E402

H = 21
START = "2010-01-01"
ETFS = ["QQQ", "SPY", "IWM"]
STOCKS = ("ADBE AMD COST NFLX QCOM CMCSA INTU AMGN GILD ISRG LRCX AMAT MU ADI SBUX "
          "MCD NKE V MA LLY ABT ORCL IBM TGT MS WFC HON UPS LMT DE").split()
MEANCENTER_STOCKS = ("AAPL MSFT NVDA AMZN GOOGL META JPM BAC XOM CVX JNJ PFE UNH PG KO WMT HD CAT BA DIS INTC CSCO PEP MRK TXN").split()
MIN_ORIGINS = 36
DRAWS, BLOCK, SEED = 2000, 3, 13
REF = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}
CAND = {"vol": "blend", "cal": True, "tail": "emp", "center": "mean"}
TRUNC_EVERY = 5
TRIAL_SIGNAL = "forecast:bandcal_v1"
TRIAL_SYMBOL = "33-symbol holdout"
COLS = (["Lr", "Lc", "c90r", "c90c", "c50r", "c50c", "w90r", "w90c", "w50r", "w50c"]
        + [f"br{i}" for i in range(5)] + [f"bc{i}" for i in range(5)] + ["dp50"])
CI = {n: i for i, n in enumerate(COLS)}
NOMINAL = np.array([5.0, 25.0, 50.0, 75.0, 95.0])

assert len(STOCKS) == 30 and len(set(STOCKS)) == 30, "the holdout is 30 stocks"
assert not set(STOCKS) & set(MEANCENTER_STOCKS), "holdout stocks must differ from the meancenter list"
assert ETFS == ["QQQ", "SPY", "IWM"]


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


# ---------------------------------------------------------------- pure functions
def pinball_sum(y, Q):
    """Sum over the 5 levels of the pinball loss. y: (n,), Q: (n,5) -> (n,)."""
    y = np.asarray(y, float)[:, None]
    Q = np.asarray(Q, float)
    tau = np.asarray(P.LEVELS)[None, :]
    e = y - Q
    return np.maximum(tau * e, (tau - 1) * e).sum(1)


def origin_metrics(y, Qr, Qc):
    """Per-origin metric matrix (n, len(COLS)) in COLS order: losses, inside-band flags, band widths (x100), below-quantile flags, p50 shift."""
    y = np.asarray(y, float)
    Qr, Qc = np.asarray(Qr, float), np.asarray(Qc, float)
    v = {"Lr": pinball_sum(y, Qr), "Lc": pinball_sum(y, Qc)}
    for tag, Q in (("r", Qr), ("c", Qc)):
        v[f"c90{tag}"] = ((y >= Q[:, 0]) & (y <= Q[:, 4])).astype(float)
        v[f"c50{tag}"] = ((y >= Q[:, 1]) & (y <= Q[:, 3])).astype(float)
        v[f"w90{tag}"] = (Q[:, 4] - Q[:, 0]) * 100.0
        v[f"w50{tag}"] = (Q[:, 3] - Q[:, 1]) * 100.0
    for i in range(5):
        v[f"br{i}"] = (y < Qr[:, i]).astype(float)
        v[f"bc{i}"] = (y < Qc[:, i]).astype(float)
    v["dp50"] = Qc[:, 2] - Qr[:, 2]
    return np.column_stack([v[c] for c in COLS]).reshape(len(y), len(COLS))


def truncation_check(d, orgs, Qr, Qc, h=H, every=TRUNC_EVERY):
    """Leak test: rebuild the series truncated to bars <= t, forecast at t from that alone, and require the same quantiles as the full series."""
    idx = sorted(set(range(0, len(orgs), every)) | {len(orgs) - 1}) if orgs else []
    worst = 0.0
    for i in idx:
        t = orgs[i]
        pt = P.fhs_prepare(P.slice_series(d, t + 1), h, "blend")
        worst = max(worst,
                    float(np.max(np.abs(P.forecast_at(pt, t, h, REF)["qlog"] - Qr[i]))),
                    float(np.max(np.abs(P.forecast_at(pt, t, h, CAND)["qlog"] - Qc[i]))))
    if not worst < 1e-9:
        raise SystemExit(f"LOOK-AHEAD: forecast from bars <= t differs from the full-series forecast by {worst:.3g}; run aborted, nothing written")
    return {"n_checked": len(idx), "max_abs_diff": worst}


def symbol_rows(d, h=H, start=START):
    """Walk-forward origins >= start for one series: dict(dates, y, Qr, Qc, M, leak). Every forecast uses only bars <= t (checked)."""
    prep = P.fhs_prepare(d, h, "blend")
    orgs = [t for t in P.origins_monthly(d, h, 5, prep) if d["dates"][t] >= np.datetime64(start)]
    lc = prep["lc"]
    Qr, Qc, y = [], [], []
    for t in orgs:
        Qr.append(P.forecast_at(prep, t, h, REF)["qlog"])
        Qc.append(P.forecast_at(prep, t, h, CAND)["qlog"])
        y.append(lc[t + h] - lc[t])
    Qr, Qc, y = np.array(Qr).reshape(-1, 5), np.array(Qc).reshape(-1, 5), np.array(y)
    leak = truncation_check(d, orgs, Qr, Qc, h)
    return {"dates": d["dates"][orgs] if orgs else np.array([], dtype="datetime64[D]"), "y": y, "Qr": Qr, "Qc": Qc,
            "M": origin_metrics(y, Qr, Qc) if len(y) else np.zeros((0, len(COLS))), "leak": leak}


def month_means(rows, syms):
    """Equal-weight mean across the symbols that have an origin that month. -> (sorted months 'YYYY-MM', (n_months, len(COLS)))."""
    tab = {}
    for s in syms:
        r = rows[s]
        for dd, m in zip(r["dates"], r["M"]):
            tab.setdefault(str(dd)[:7], []).append(m)
    months = sorted(tab)
    return months, np.array([np.mean(tab[m], axis=0) for m in months]).reshape(len(months), len(COLS))


def split_months(months, cut_month):
    """Index of the first month >= cut_month."""
    return int(sum(1 for m in months if m < cut_month))


def global_cut(months, frac=0.6):
    """(index of first unseen month, its 'YYYY-MM')."""
    k = int(round(frac * len(months)))
    return k, months[k]


def boot_stats(Mm, idx):
    """Paired block-bootstrap summary of a (n, len(COLS)) month-mean block. Skill and CI in %, coverage in %, widths in %."""
    Lr, Lc = Mm[:, CI["Lr"]], Mm[:, CI["Lc"]]
    sk = (1 - Lc[idx].mean(1) / Lr[idx].mean(1)) * 100
    out = {"n_months": int(len(Mm)), "pinball_skill_pct": float((1 - Lc.mean() / Lr.mean()) * 100),
           "pinball_ci95": [float(np.percentile(sk, 2.5)), float(np.percentile(sk, 97.5))],
           "mean_loss_ref": float(Lr.mean()), "mean_loss_cand": float(Lc.mean()),
           "p50_shift_pct": float(Mm[:, CI["dp50"]].mean() * 100)}
    for k in ("90", "50"):
        for tag, name in (("r", "ref"), ("c", "cand")):
            v = Mm[:, CI[f"c{k}{tag}"]]
            out[f"cov{k}_{name}"] = float(v.mean() * 100)
            out[f"cov{k}_{name}_ci95"] = [float(np.percentile(v[idx].mean(1) * 100, 2.5)), float(np.percentile(v[idx].mean(1) * 100, 97.5))]
            out[f"width{k}_{name}"] = float(Mm[:, CI[f"w{k}{tag}"]].mean())
    br = np.array([Mm[:, CI[f"br{i}"]].mean() for i in range(5)]) * 100
    bc = np.array([Mm[:, CI[f"bc{i}"]].mean() for i in range(5)]) * 100
    out["pit_ref"], out["pit_cand"] = br.tolist(), bc.tolist()
    out["pit_mad_ref"], out["pit_mad_cand"] = float(np.abs(br - NOMINAL).mean()), float(np.abs(bc - NOMINAL).mean())
    return out


def block_summary(M, k, B=DRAWS):
    """develop/unseen stats for a month-mean matrix whose first k rows are develop."""
    out = {}
    for name, sl in (("develop", slice(0, k)), ("unseen", slice(k, len(M)))):
        Mi = M[sl]
        if len(Mi) < 3:
            out[name] = None
            continue
        out[name] = boot_stats(Mi, P.boot_idx(len(Mi), B, BLOCK, SEED))
    return out


def decide(pooled, classes):
    """The pre-registered KEEP rule. pooled: block_summary of all symbols; classes: {name: block_summary}. -> dict of checks + verdict."""
    u, dv = pooled["unseen"], pooled["develop"]
    d90r, d90c = abs(u["cov90_ref"] - 90), abs(u["cov90_cand"] - 90)
    chk = {
        "1_unseen_pinball_ci_lower_gt_0": bool(u["pinball_ci95"][0] > 0),
        "2_develop_pinball_skill_gt_0": bool(dv["pinball_skill_pct"] > 0),
        "3_unseen_cov90_within_3_or_2pts_closer": bool(d90c <= 3 or (d90r - d90c) >= 2.0),
        "4_unseen_cov50_closer_to_50": bool(abs(u["cov50_cand"] - 50) < abs(u["cov50_ref"] - 50)),
    }
    bad = [n for n, c in classes.items() if c.get("unseen") and c["unseen"]["pinball_ci95"][1] < 0]
    chk["5_no_class_significantly_negative"] = not bad
    return {"checks": chk, "negative_classes": bad, "verdict": "KEEP" if all(chk.values()) else "REJECT"}


def analyze(rows):
    """rows: {symbol: symbol_rows(...)} for the KEPT symbols. -> full results dict."""
    syms = sorted(rows)
    etf = [s for s in ETFS if s in rows]
    stk = [s for s in syms if s not in ETFS]
    months, M = month_means(rows, syms)
    k, cut = global_cut(months)
    res = {"n_months": len(months), "n_develop_months": k, "n_unseen_months": len(months) - k, "first_unseen_month": cut,
           "first_month": months[0], "last_month": months[-1], "pooled": block_summary(M, k), "classes": {}, "per_symbol": {}}
    for name, grp in (("index_etfs", etf), ("stocks", stk)):
        if not grp:
            continue
        mo, Mc = month_means(rows, grp)
        res["classes"][name] = block_summary(Mc, split_months(mo, cut))
        res["classes"][name]["symbols"] = grp
    for s in syms:
        mo, Ms = month_means(rows, [s])
        res["per_symbol"][s] = block_summary(Ms, split_months(mo, cut))
        res["per_symbol"][s]["n_origins"] = int(len(rows[s]["y"]))
    if "QQQ" in rows:
        q = rows["QQQ"]["M"]
        res["qqq_full_history"] = {name: float(np.mean(q[:, CI[c]]) * 100) for name, c in
                                   (("cov90_ref", "c90r"), ("cov90_cand", "c90c"), ("cov50_ref", "c50r"), ("cov50_cand", "c50c"))}
    res["decision"] = decide(res["pooled"], res["classes"])
    return res


# ---------------------------------------------------------------- data + report
def load_all():
    rows, dropped, leak = {}, {}, {}
    for s in ETFS + STOCKS:
        try:
            d = P.load_series(s)
        except P.MTError as e:          # data-access failure: listed as dropped, not replaced
            dropped[s] = f"data: {e}"
            print("dropped", s, dropped[s], flush=True)
            continue
        r = symbol_rows(d)              # any other error is a crash (re-run rule in PREREG)
        if len(r["y"]) < MIN_ORIGINS:
            dropped[s] = f"only {len(r['y'])} usable origins >= {START}"
        else:
            rows[s] = r
            leak[s] = r["leak"]
        print("loaded", s, "dropped: " + dropped[s] if s in dropped else f"{len(rows[s]['y'])} origins, leak {r['leak']}", flush=True)
    return rows, dropped, leak


def _f(x, d=2):
    return f"{x:.{d}f}"


def render(res, dropped, meta):
    pu, pd_ = res["pooled"]["unseen"], res["pooled"]["develop"]
    dec = res["decision"]
    c = dec["checks"]
    leak = res["leak"]
    nchk = sum(v["n_checked"] for v in leak.values())
    mx = max((v["max_abs_diff"] for v in leak.values()), default=0.0)
    L = [f"# Band-calibration test: RESULTS (run {meta['run_utc']})", "",
         f"**Verdict: {dec['verdict']}**" + ("" if dec["verdict"] == "KEEP" else " (predict-v4 stays unchanged)"), "",
         f"Pre-registration: tools/bandcal/PREREG.md, sha256 `{meta['prereg_sha256']}` (verified by run.py before computing).",
         f"mt/predict.py sha256 at run time: `{meta['predict_sha256']}`. Reference = predict-v4 `METHOD` (center mean, cal False); "
         "candidate = the same with cal True (nested scale calibration). Forecast distributions only: no positions, returns or costs. Nothing in mt/ was changed.",
         f"Origins: month-ends {res['first_month']} to {res['last_month']} ({res['n_months']} months); develop = first {res['n_develop_months']} months, "
         f"UNSEEN = last {res['n_unseen_months']} months (from {res['first_unseen_month']}). Symbols kept: {meta['n_kept']} of {len(ETFS) + len(STOCKS)}; "
         f"dropped: {', '.join(f'{k} ({v})' for k, v in dropped.items()) or 'none'}.",
         f"Leak check (truncation test, every {TRUNC_EVERY}th origin plus the last, both methods): {nchk} origin checks, max abs quantile difference {mx:.2g}; "
         "run would have aborted otherwise.", "",
         "## KEEP rule", "", "| # | check | value | pass |", "|---|---|---|---|"]
    L += [f"| 1 | unseen pooled pinball skill CI lower > 0 | {_f(pu['pinball_skill_pct'])}% [{_f(pu['pinball_ci95'][0])}, {_f(pu['pinball_ci95'][1])}] | {c['1_unseen_pinball_ci_lower_gt_0']} |",
          f"| 2 | develop pooled pinball skill > 0 | {_f(pd_['pinball_skill_pct'])}% [{_f(pd_['pinball_ci95'][0])}, {_f(pd_['pinball_ci95'][1])}] | {c['2_develop_pinball_skill_gt_0']} |",
          f"| 3 | unseen cov90 within 90 +/- 3 or >= 2 pts closer | ref {_f(pu['cov90_ref'])} -> cand {_f(pu['cov90_cand'])} | {c['3_unseen_cov90_within_3_or_2pts_closer']} |",
          f"| 4 | unseen cov50 strictly closer to 50 | ref {_f(pu['cov50_ref'])} -> cand {_f(pu['cov50_cand'])} | {c['4_unseen_cov50_closer_to_50']} |",
          f"| 5 | no class significantly negative (unseen) | {', '.join(dec['negative_classes']) or 'none negative'} | {c['5_no_class_significantly_negative']} |", "",
          "## Pooled, and by class", "",
          "Pinball skill is 1 - mean loss(candidate)/mean loss(reference), %, paired month-block bootstrap (block 3, 2000 draws), 95% CI. "
          "Coverage in %. Width = mean band width in % (p95-p05 and p75-p25 of the log-return forecast).", "",
          "| group | period | months | pinball skill % | 95% CI | cov90 ref -> cand | cov50 ref -> cand | width90 ref -> cand | width50 ref -> cand | p50 shift % |",
          "|---|---|---|---|---|---|---|---|---|---|"]

    def row(name, per, b):
        if not b:
            return f"| {name} | {per} | - | - | - | - | - | - | - | - |"
        return (f"| {name} | {per} | {b['n_months']} | {_f(b['pinball_skill_pct'])} | [{_f(b['pinball_ci95'][0])}, {_f(b['pinball_ci95'][1])}] | "
                f"{_f(b['cov90_ref'])} -> {_f(b['cov90_cand'])} | {_f(b['cov50_ref'])} -> {_f(b['cov50_cand'])} | "
                f"{_f(b['width90_ref'])} -> {_f(b['width90_cand'])} | {_f(b['width50_ref'])} -> {_f(b['width50_cand'])} | {_f(b['p50_shift_pct'])} |")
    L.append(row("ALL", "develop", pd_))
    L.append(row("ALL", "unseen", pu))
    for n, b in res["classes"].items():
        L.append(row(n, "develop", b["develop"]))
        L.append(row(n, "unseen", b["unseen"]))
    if "qqq_full_history" in res:
        q = res["qqq_full_history"]
        L += ["", f"QQQ alone, all origins >= {START} (info): cov90 {_f(q['cov90_ref'])} -> {_f(q['cov90_cand'])}; "
              f"cov50 {_f(q['cov50_ref'])} -> {_f(q['cov50_cand'])} (predict-v3 earlier full-history walk-forward reference: 83.1 / 43.4; predict-v4: 86.0 / 47.4)."]
    L += ["", "## PIT calibration (UNSEEN pooled): share of outcomes below each forecast quantile", "",
          "| level | nominal | reference | candidate |", "|---|---|---|---|"]
    for i, qn in enumerate(P.QN):
        L.append(f"| {qn} | {NOMINAL[i]:.0f} | {_f(pu['pit_ref'][i])} | {_f(pu['pit_cand'][i])} |")
    L.append(f"| mean abs deviation | | {_f(pu['pit_mad_ref'])} | {_f(pu['pit_mad_cand'])} |")
    for n, b in res["classes"].items():
        if b["unseen"]:
            u = b["unseen"]
            L.append(f"| {n}: below p05 / p50 / p95 | 5 / 50 / 95 | {_f(u['pit_ref'][0], 1)} / {_f(u['pit_ref'][2], 1)} / {_f(u['pit_ref'][4], 1)} | "
                     f"{_f(u['pit_cand'][0], 1)} / {_f(u['pit_cand'][2], 1)} / {_f(u['pit_cand'][4], 1)} |")
    L += ["", "Log-score skill of the density: not computed (predict produces an empirical sample and no density; none pre-specified).", "",
          "## Per symbol (information only, not part of the rule)", "",
          "| symbol | origins | develop skill % | unseen skill % | unseen 95% CI | unseen cov90 ref -> cand | unseen cov50 ref -> cand |", "|---|---|---|---|---|---|---|"]
    for s, b in res["per_symbol"].items():
        u, dv = b["unseen"], b["develop"]
        L.append(f"| {s} | {b['n_origins']} | {_f(dv['pinball_skill_pct']) if dv else '-'} | {_f(u['pinball_skill_pct']) if u else '-'} | "
                 f"{('[' + _f(u['pinball_ci95'][0]) + ', ' + _f(u['pinball_ci95'][1]) + ']') if u else '-'} | "
                 f"{(_f(u['cov90_ref']) + ' -> ' + _f(u['cov90_cand'])) if u else '-'} | {(_f(u['cov50_ref']) + ' -> ' + _f(u['cov50_cand'])) if u else '-'} |")
    npos = sum(1 for b in res["per_symbol"].values() if b["unseen"] and b["unseen"]["pinball_skill_pct"] > 0)
    nci = sum(1 for b in res["per_symbol"].values() if b["unseen"] and b["unseen"]["pinball_ci95"][0] > 0)
    L += ["", f"Symbols with unseen pinball skill > 0: {npos} of {len(res['per_symbol'])}; with CI lower bound > 0: {nci}.", "",
          "## Trial", "", f"Recorded in the trials ledger as `{meta['trial_signal']}` ({'new entry' if meta['trial_new'] else 'already present, not duplicated'}). "
          "Adoption in mt/predict.py is a separate decision by the project owner; this run changes nothing."]
    return "\n".join(L) + "\n"


def main(folder=HERE, record=True):
    folder = Path(folder)
    sha = verify_prereg(folder)
    if P.METHOD != REF:
        raise SystemExit(f"predict.METHOD is {P.METHOD}, not the pre-registered reference {REF}; refusing to run")
    rows, dropped, leak = load_all()
    res = analyze(rows)
    res["leak"] = leak
    meta = {"run_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "prereg_sha256": sha,
            "predict_sha256": sha256_file(Path(P.__file__)), "n_kept": len(rows), "trial_signal": TRIAL_SIGNAL, "trial_new": False}
    if record:
        meta["trial_new"] = P.record_trial({"timestamp": P._now(), "signal": TRIAL_SIGNAL, "symbol": TRIAL_SYMBOL,
                                            "start": 2010, "cost_bps": None, "cash": None, "verdict": res["decision"]["verdict"],
                                            "note": "band calibration (cal=True) vs predict-v4, PREREG sha256 " + sha[:12]})
    (folder / "results.json").write_text(json.dumps(P._py({"meta": meta, "dropped": dropped, "results": res}), indent=1))
    (folder / "RESULTS.md").write_text(render(res, dropped, meta))
    print((folder / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
