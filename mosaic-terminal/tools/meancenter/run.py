"""Mean-centering test for the 21d forecast. Pre-registered in PREREG.md (sha256 in PREREG.sha256). Run ONCE: python3 tools/meancenter/run.py

Reference = predict-v3 (`predict.METHOD`); candidate = same method with `center="mean"` (the standardized window sums are centered on their mean
instead of their median). Nothing in mt/ is modified. Writes results.json and RESULTS.md next to this file and records one trial in the ledger.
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
ETFS = ["QQQ", "SPY", "IWM"]
STOCKS = "AAPL MSFT NVDA AMZN GOOGL META JPM BAC XOM CVX JNJ PFE UNH PG KO WMT HD CAT BA DIS INTC CSCO PEP MRK TXN".split()
MIN_ORIGINS = 36
DRAWS, BLOCK, SEED = 2000, 3, 13
REF = {"vol": "blend", "cal": False, "tail": "emp"}
CAND = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}
COLS = ["Lr", "Lc", "c90r", "c90c", "c50r", "c50c"] + [f"br{i}" for i in range(5)] + [f"bc{i}" for i in range(5)] + ["dp50"]
CI = {n: i for i, n in enumerate(COLS)}
NOMINAL = np.array([5.0, 25.0, 50.0, 75.0, 95.0])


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
    """Per-origin metric matrix (n, len(COLS)): losses, inside-band flags, below-quantile flags, p50 shift."""
    y = np.asarray(y, float)
    Qr, Qc = np.asarray(Qr, float), np.asarray(Qc, float)
    cols = [pinball_sum(y, Qr), pinball_sum(y, Qc)]
    for Q in (Qr, Qc):
        cols.append(((y >= Q[:, 0]) & (y <= Q[:, 4])).astype(float))
        cols.append(((y >= Q[:, 1]) & (y <= Q[:, 3])).astype(float))
    cols = [cols[0], cols[1], cols[2], cols[4], cols[3], cols[5]]          # Lr Lc c90r c90c c50r c50c
    cols += [(y < Qr[:, i]).astype(float) for i in range(5)] + [(y < Qc[:, i]).astype(float) for i in range(5)]
    cols.append(Qc[:, 2] - Qr[:, 2])
    return np.column_stack(cols)


def symbol_rows(d, h=H, start=START):
    """Walk-forward origins >= start for one series: dict(dates, y, Qr, Qc, M). Every forecast uses only bars <= t (predict.forecast_at)."""
    prep = P.fhs_prepare(d, h, "blend")
    orgs = [t for t in P.origins_monthly(d, h, 5, prep) if d["dates"][t] >= np.datetime64(start)]
    lc = prep["lc"]
    Qr, Qc, y = [], [], []
    for t in orgs:
        Qr.append(P.forecast_at(prep, t, h, REF)["qlog"])
        Qc.append(P.forecast_at(prep, t, h, CAND)["qlog"])
        y.append(lc[t + h] - lc[t])
    Qr, Qc, y = np.array(Qr).reshape(-1, 5), np.array(Qc).reshape(-1, 5), np.array(y)
    return {"dates": d["dates"][orgs] if orgs else np.array([], dtype="datetime64[D]"), "y": y, "Qr": Qr, "Qc": Qc,
            "M": origin_metrics(y, Qr, Qc) if len(y) else np.zeros((0, len(COLS)))}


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
    """Paired block-bootstrap summary of a (n, len(COLS)) month-mean block. Skill and CI in %, coverage in %."""
    Lr, Lc = Mm[:, CI["Lr"]], Mm[:, CI["Lc"]]
    sk = (1 - Lc[idx].mean(1) / Lr[idx].mean(1)) * 100
    out = {"n_months": int(len(Mm)), "pinball_skill_pct": float((1 - Lc.mean() / Lr.mean()) * 100),
           "pinball_ci95": [float(np.percentile(sk, 2.5)), float(np.percentile(sk, 97.5))],
           "mean_loss_ref": float(Lr.mean()), "mean_loss_cand": float(Lc.mean()),
           "p50_shift_pct": float(Mm[:, CI["dp50"]].mean() * 100)}
    for k in ("c90r", "c90c", "c50r", "c50c"):
        v = Mm[:, CI[k]]
        out[f"cov{k[1:3]}_{'ref' if k[-1] == 'r' else 'cand'}"] = float(v.mean() * 100)
        out[f"cov{k[1:3]}_{'ref' if k[-1] == 'r' else 'cand'}_ci95"] = [float(np.percentile(v[idx].mean(1) * 100, 2.5)),
                                                                          float(np.percentile(v[idx].mean(1) * 100, 97.5))]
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
        res["qqq_full_history"] = {k_: float(np.mean(rows["QQQ"]["M"][:, CI[c]]) * 100) for k_, c in
                                   (("cov90_ref", "c90r"), ("cov90_cand", "c90c"), ("cov50_ref", "c50r"), ("cov50_cand", "c50c"))}
    res["decision"] = decide(res["pooled"], res["classes"])
    return res


# ---------------------------------------------------------------- data + report
def load_all():
    rows, dropped = {}, {}
    for s in ETFS + STOCKS:
        try:
            d = P.load_series(s)
            r = symbol_rows(d)
            if len(r["y"]) < MIN_ORIGINS:
                dropped[s] = f"only {len(r['y'])} usable origins >= {START}"
            else:
                rows[s] = r
        except Exception as e:  # reported, not replaced
            dropped[s] = f"{type(e).__name__}: {e}"
        print("loaded", s, "dropped: " + dropped[s] if s in dropped else f"{len(rows[s]['y'])} origins", flush=True)
    return rows, dropped


def _f(x, d=2):
    return f"{x:.{d}f}"


def render(res, dropped, meta):
    pu, pd_ = res["pooled"]["unseen"], res["pooled"]["develop"]
    dec = res["decision"]
    L = [f"# Mean-centering test: RESULTS (run {meta['run_utc']})", "",
         f"**Verdict: {dec['verdict']}**" + ("" if dec["verdict"] == "KEEP" else " (predict-v3 stays unchanged)"), "",
         f"Pre-registration: tools/meancenter/PREREG.md, sha256 `{meta['prereg_sha256']}` (verified by run.py before computing).",
         f"mt/predict.py sha256 at run time: `{meta['predict_sha256']}`. Reference = predict-v3 `METHOD`; candidate = same with center = mean. Nothing in mt/ was changed.",
         f"Origins: month-ends {res['first_month']} to {res['last_month']} ({res['n_months']} months); develop = first {res['n_develop_months']} months, "
         f"UNSEEN = last {res['n_unseen_months']} months (from {res['first_unseen_month']}). Symbols kept: {meta['n_kept']} of 28; "
         f"dropped: {', '.join(f'{k} ({v})' for k, v in dropped.items()) or 'none'}.", "",
         "## KEEP rule", "", "| # | check | value | pass |", "|---|---|---|---|"]
    c = dec["checks"]
    L += [f"| 1 | unseen pooled pinball skill CI lower > 0 | {_f(pu['pinball_skill_pct'])}% [{_f(pu['pinball_ci95'][0])}, {_f(pu['pinball_ci95'][1])}] | {c['1_unseen_pinball_ci_lower_gt_0']} |",
          f"| 2 | develop pooled pinball skill > 0 | {_f(pd_['pinball_skill_pct'])}% [{_f(pd_['pinball_ci95'][0])}, {_f(pd_['pinball_ci95'][1])}] | {c['2_develop_pinball_skill_gt_0']} |",
          f"| 3 | unseen cov90 within 90 +/- 3 or >= 2 pts closer | ref {_f(pu['cov90_ref'])} -> cand {_f(pu['cov90_cand'])} | {c['3_unseen_cov90_within_3_or_2pts_closer']} |",
          f"| 4 | unseen cov50 closer to 50 | ref {_f(pu['cov50_ref'])} -> cand {_f(pu['cov50_cand'])} | {c['4_unseen_cov50_closer_to_50']} |",
          f"| 5 | no class significantly negative (unseen) | {', '.join(dec['negative_classes']) or 'none negative'} | {c['5_no_class_significantly_negative']} |", "",
          "## Pooled, and by class", "",
          "Pinball skill is 1 - mean loss(candidate)/mean loss(reference), %, paired month-block bootstrap (block 3, 2000 draws), 95% CI. Coverage in %.", "",
          "| group | period | months | pinball skill % | 95% CI | cov90 ref | cov90 cand | cov50 ref | cov50 cand | p50 shift % |", "|---|---|---|---|---|---|---|---|---|---|"]

    def row(name, per, b):
        if not b:
            return f"| {name} | {per} | - | - | - | - | - | - | - | - |"
        return (f"| {name} | {per} | {b['n_months']} | {_f(b['pinball_skill_pct'])} | [{_f(b['pinball_ci95'][0])}, {_f(b['pinball_ci95'][1])}] | "
                f"{_f(b['cov90_ref'])} | {_f(b['cov90_cand'])} | {_f(b['cov50_ref'])} | {_f(b['cov50_cand'])} | {_f(b['p50_shift_pct'])} |")
    L.append(row("ALL", "develop", pd_)); L.append(row("ALL", "unseen", pu))
    for n, b in res["classes"].items():
        L.append(row(n, "develop", b["develop"])); L.append(row(n, "unseen", b["unseen"]))
    if "qqq_full_history" in res:
        q = res["qqq_full_history"]
        L += ["", f"QQQ alone, all origins >= {START} (info): cov90 {_f(q['cov90_ref'])} -> {_f(q['cov90_cand'])}; cov50 {_f(q['cov50_ref'])} -> {_f(q['cov50_cand'])} "
              "(earlier full-history walk-forward reference: 83.1 / 43.4)."]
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
          "Any follow-up (for example un-shrinking the drift) is a new trial with a new pre-registration. Adoption in mt/predict.py is a separate decision by Soren."]
    return "\n".join(L) + "\n"


def main(folder=HERE, record=True):
    folder = Path(folder)
    sha = verify_prereg(folder)
    # predict-v4 adopted the candidate (center=mean) after this test; the reference here stays the pre-registered predict-v3 method
    assert {k: v for k, v in P.METHOD.items() if k != "center"} == {k: v for k, v in REF.items() if k != "center"}, "predict.METHOD changed beyond the centering flag"
    rows, dropped = load_all()
    res = analyze(rows)
    meta = {"run_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "prereg_sha256": sha,
            "predict_sha256": sha256_file(Path(P.__file__)), "n_kept": len(rows), "trial_signal": "forecast:meancenter_v1", "trial_new": False}
    if record:
        meta["trial_new"] = P.record_trial({"timestamp": P._now(), "signal": meta["trial_signal"], "symbol": f"{len(rows)}-symbol fresh test",
                                            "start": 2010, "cost_bps": None, "cash": None, "verdict": res["decision"]["verdict"],
                                            "note": "mean-centering vs predict-v3, PREREG sha256 " + sha[:12]})
    (folder / "results.json").write_text(json.dumps(P._py({"meta": meta, "dropped": dropped, "results": res}), indent=1))
    (folder / "RESULTS.md").write_text(render(res, dropped, meta))
    print((folder / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
