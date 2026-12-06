"""Range-volatility test for the 21d forecast. Pre-registered in PREREG.md (sha256 in PREREG.sha256). Run ONCE: python3 tools/rangevol/run.py

Reference = predict-v4 (`predict.METHOD`) on the OHLC series; candidates = same method with the daily variance proxy r^2 replaced by Parkinson,
Garman-Klass or a Yang-Zhang-style proxy inside both legs of the vol blend. Forecast distributions only. Nothing in mt/ is modified.
Writes results.json and RESULTS.md next to this file.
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
sys.path.insert(0, str(HERE))
from mt import predict as P  # noqa: E402
import ohlc  # noqa: E402

H = 21
START = "2010-01-01"
ETFS = ["QQQ", "SPY", "IWM"]
STOCKS = ("CMI GD NOC ADP MMC AFL WM ETN PH DUK AEP NEE SYY CLX ROST TJX TROW STT CAG SJM HRL KR FAST BAX ZBH LH EIX ED NSC CSX").split()
MIN_ORIGINS = 36
DRAWS, BLOCK, SEED = 2000, 3, 13
REF = {"vol": "blend", "cal": False, "tail": "emp", "center": "mean"}
CANDS = ["parkinson", "garman_klass", "yz_style"]
METHODS = ["ref"] + CANDS
K_YZ = 0.34 / (1.34 + 1.0)
TRUNC_EVERY = 5
RV_FLOOR = 1e-8
M_TRIALS = 3
ALPHA_B = 0.05 / M_TRIALS           # two-sided Bonferroni: 98.33% interval
LO_B, HI_B = 100 * ALPHA_B / 2, 100 * (1 - ALPHA_B / 2)
NOMINAL = np.array([5.0, 25.0, 50.0, 75.0, 95.0])
LN2 = math.log(2.0)

assert len(STOCKS) == 30 and len(set(STOCKS)) == 30
assert abs(K_YZ - 0.1453) < 1e-4


def _used_symbols():
    """Tickers already present in tools/*/PREREG.md|PROTOCOL*.md, tools/data_hunt and tools/*/run.py symbol constants (best effort)."""
    txt = ""
    for p in HERE.parent.glob("*/*"):
        if p.suffix in (".md", ".py") and p.parent.name != "rangevol":
            txt += p.read_text(errors="ignore") + "\n"
    return set(re.findall(r"\b[A-Z]{1,5}\b", txt))


_u = _used_symbols()
_clash = sorted(set(STOCKS) & _u)
assert not _clash, f"holdout stocks appear in earlier study files: {_clash}"


# ---------------------------------------------------------------- pre-registration integrity
def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def verify_prereg(folder=HERE):
    want = (Path(folder) / "PREREG.sha256").read_text().split()[0]
    got = sha256_file(Path(folder) / "PREREG.md")
    if want != got:
        raise SystemExit(f"PREREG.md does not match PREREG.sha256 ({got} != {want}); refusing to run")
    return got


# ---------------------------------------------------------------- variance proxies (adjusted prices)
def proxies(d):
    """dict name -> daily variance proxy array (x[0] = 0), plus 'r2'. Uses bar i and bar i-1 only."""
    n = len(d["dates"])
    o, h, l, c = np.log(d["o"]), np.log(d["h"]), np.log(d["l"]), np.log(d["adj"])
    ov = np.full(n, 0.0)
    ov[1:] = o[1:] - c[:-1]
    cc = c - o
    u, dn = h - o, l - o
    rs = u * (u - cc) + dn * (dn - cc)
    x = {"parkinson": (h - l) ** 2 / (4 * LN2),
         "garman_klass": 0.5 * (h - l) ** 2 - (2 * LN2 - 1) * cc ** 2,
         "yz_style": ov ** 2 + K_YZ * cc ** 2 + (1 - K_YZ) * rs}
    r = np.full(n, np.nan)
    r[1:] = c[1:] - c[:-1]
    r2 = np.where(np.isnan(r), 0.0, r * r)
    for k in x:
        x[k][0] = 0.0
    x["r2"] = r2
    return x


def with_proxy(prep, x, h=H):
    """Copy of an fhs_prepare dict with ev, rv, sig, Y rebuilt from the daily variance proxy x (same code path as fhs_prepare, vol='blend')."""
    n, r = prep["n"], prep["r"]
    ev = np.full(n, np.nan)
    if n > 26:
        v = float(np.mean(x[1:26]))
        ev[25] = v
        for i in range(26, n):
            v = P.LAM * v + (1 - P.LAM) * x[i]
            ev[i] = v
    cs2 = np.cumsum(x)
    rv = np.full(n, np.nan)
    if n > P.MIN_HIST:
        rv[P.MIN_HIST:] = (cs2[P.MIN_HIST:] - cs2[:-P.MIN_HIST]) / P.MIN_HIST
    sig = np.sqrt(0.5 * ev + 0.5 * rv)
    Y = np.full(n, np.nan)
    if n > h:
        S = prep["csr"][h:] - prep["csr"][:-h]
        with np.errstate(invalid="ignore", divide="ignore"):
            Y[:n - h] = S / (sig[:n - h] * math.sqrt(h))
    out = dict(prep)
    out.update({"ev": ev, "rv": rv, "sig": sig, "Y": Y, "cntY": np.cumsum(~np.isnan(Y)), "oos": {}, "xcs": cs2})
    return out


def build_preps(d, h=H):
    base = P.fhs_prepare(d, h, "blend")
    x = proxies(d)
    preps = {"ref": base}
    ident = with_proxy(base, x["r2"], h)
    err = max(float(np.nanmax(np.abs(ident["sig"] - base["sig"]))), float(np.nanmax(np.abs(ident["Y"] - base["Y"]))))
    if not (err < 1e-12 and np.array_equal(np.isnan(ident["Y"]), np.isnan(base["Y"]))):
        raise SystemExit(f"IDENTITY CHECK FAILED: rebuild with r^2 differs from fhs_prepare by {err:.3g}; run aborted")
    for k in CANDS:
        preps[k] = with_proxy(base, x[k], h)
    return preps, x, err


# ---------------------------------------------------------------- pure metric functions
def pinball_sum(y, Q):
    y = np.asarray(y, float)[:, None]
    tau = np.asarray(P.LEVELS)[None, :]
    e = y - np.asarray(Q, float)
    return np.maximum(tau * e, (tau - 1) * e).sum(1)


def qlike(rv, f):
    z = np.maximum(np.asarray(rv, float), RV_FLOOR) / np.asarray(f, float)
    return z - np.log(z) - 1.0


COLS = ([f"L_{m}" for m in METHODS] + [f"Q_{m}" for m in METHODS] + [f"c90_{m}" for m in METHODS] + [f"c50_{m}" for m in METHODS]
        + [f"w90_{m}" for m in METHODS] + [f"bp05_{m}" for m in METHODS] + [f"bp95_{m}" for m in METHODS])
CI = {n: i for i, n in enumerate(COLS)}


def origin_metrics(y, Qs, F, RV):
    y = np.asarray(y, float)
    v = {}
    for m in METHODS:
        Q = np.asarray(Qs[m], float)
        v[f"L_{m}"] = pinball_sum(y, Q)
        v[f"Q_{m}"] = qlike(RV, F[m])
        v[f"c90_{m}"] = ((y >= Q[:, 0]) & (y <= Q[:, 4])).astype(float)
        v[f"c50_{m}"] = ((y >= Q[:, 1]) & (y <= Q[:, 3])).astype(float)
        v[f"w90_{m}"] = (Q[:, 4] - Q[:, 0]) * 100.0
        v[f"bp05_{m}"] = (y < Q[:, 0]).astype(float)
        v[f"bp95_{m}"] = (y < Q[:, 4]).astype(float)
    return np.column_stack([v[c] for c in COLS]).reshape(len(y), len(COLS))


def symbol_rows(d, h=H, start=START):
    preps, x, ident = build_preps(d, h)
    base = preps["ref"]
    orgs = [t for t in P.origins_monthly(d, h, 5, base) if d["dates"][t] >= np.datetime64(start)]
    lc, cs2r = base["lc"], np.cumsum(x["r2"])
    Qs = {m: [] for m in METHODS}
    F = {m: [] for m in METHODS}
    y, RV = [], []
    for t in orgs:
        for m in METHODS:
            pm = preps[m]
            if not (pm["cntY"][t - h] == base["cntY"][t - h] and np.isfinite(pm["sig"][t]) and pm["sig"][t] > 0):
                raise SystemExit(f"ABORT: {d['symbol']} {m} has a non-finite/zero sig or different window count at origin {d['dates'][t]}")
            f = P.forecast_at(pm, t, h, REF)
            Qs[m].append(f["qlog"])
            Ys = pm["Y"][:t - h + 1]
            Ys = Ys[~np.isnan(Ys)]
            F[m].append(h * pm["sig"][t] ** 2 * float(np.var(Ys)))
        y.append(lc[t + h] - lc[t])
        RV.append(cs2r[t + h] - cs2r[t])
    Qs = {m: np.array(v).reshape(-1, 5) for m, v in Qs.items()}
    F = {m: np.array(v) for m, v in F.items()}
    y, RV = np.array(y), np.array(RV)
    # truncation (leak) test
    idx = sorted(set(range(0, len(orgs), TRUNC_EVERY)) | {len(orgs) - 1}) if orgs else []
    worst = 0.0
    for i in idx:
        t = orgs[i]
        dt_ = ohlc.slice_ohlc(d, t + 1)
        pt = build_preps(dt_, h)[0]
        for m in METHODS:
            worst = max(worst, float(np.max(np.abs(P.forecast_at(pt[m], t, h, REF)["qlog"] - Qs[m][i]))))
    if not worst < 1e-9:
        raise SystemExit(f"LOOK-AHEAD: forecast from bars <= t differs from the full-series forecast by {worst:.3g}; run aborted, nothing written")
    ratio = {k: float(np.mean(x[k][1:]) / np.mean(x["r2"][1:])) for k in CANDS}
    return {"dates": d["dates"][orgs] if orgs else np.array([], dtype="datetime64[D]"), "y": y, "Qs": Qs,
            "M": origin_metrics(y, Qs, F, RV) if len(y) else np.zeros((0, len(COLS))),
            "leak": {"n_checked": len(idx), "max_abs_diff": worst, "identity_err": ident}, "scale_ratio": ratio}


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


def global_cut(months, frac=0.6):
    k = int(round(frac * len(months)))
    return k, months[k]


def skill_ci(a, b, idx, lo, hi):
    """skill = (1 - mean a / mean b)*100 over month rows; a = candidate, b = reference."""
    sk = (1 - a[idx].mean(1) / b[idx].mean(1)) * 100
    return [float(np.percentile(sk, lo)), float(np.percentile(sk, hi))]


def boot_stats(Mm, idx):
    out = {"n_months": int(len(Mm))}
    Lr, Qr = Mm[:, CI["L_ref"]], Mm[:, CI["Q_ref"]]
    out["ref"] = {"mean_loss": float(Lr.mean()), "mean_qlike": float(Qr.mean()), "cov90": float(Mm[:, CI["c90_ref"]].mean() * 100),
                  "cov50": float(Mm[:, CI["c50_ref"]].mean() * 100), "width90": float(Mm[:, CI["w90_ref"]].mean()),
                  "below_p05": float(Mm[:, CI["bp05_ref"]].mean() * 100), "below_p95": float(Mm[:, CI["bp95_ref"]].mean() * 100)}
    for m in CANDS:
        Lc, Qc = Mm[:, CI[f"L_{m}"]], Mm[:, CI[f"Q_{m}"]]
        out[m] = {"pinball_skill_pct": float((1 - Lc.mean() / Lr.mean()) * 100),
                  "pinball_ci95": skill_ci(Lc, Lr, idx, 2.5, 97.5), "pinball_ci_bonf": skill_ci(Lc, Lr, idx, LO_B, HI_B),
                  "qlike_skill_pct": float((1 - Qc.mean() / Qr.mean()) * 100),
                  "qlike_ci95": skill_ci(Qc, Qr, idx, 2.5, 97.5), "qlike_ci_bonf": skill_ci(Qc, Qr, idx, LO_B, HI_B),
                  "mean_loss": float(Lc.mean()), "mean_qlike": float(Qc.mean()),
                  "cov90": float(Mm[:, CI[f"c90_{m}"]].mean() * 100), "cov50": float(Mm[:, CI[f"c50_{m}"]].mean() * 100),
                  "width90": float(Mm[:, CI[f"w90_{m}"]].mean()),
                  "below_p05": float(Mm[:, CI[f"bp05_{m}"]].mean() * 100), "below_p95": float(Mm[:, CI[f"bp95_{m}"]].mean() * 100)}
    return out


def block_summary(M, k, B=DRAWS):
    out = {}
    for name, sl in (("develop", slice(0, k)), ("unseen", slice(k, len(M)))):
        Mi = M[sl]
        out[name] = None if len(Mi) < 3 else boot_stats(Mi, P.boot_idx(len(Mi), B, BLOCK, SEED))
    return out


def decide(pooled, m):
    u, dv = pooled["unseen"], pooled["develop"]
    rc, cc = u["ref"]["cov90"], u[m]["cov90"]
    chk = {"1_unseen_pinball_bonf_ci_lower_gt_0": bool(u[m]["pinball_ci_bonf"][0] > 0),
           "2_develop_pinball_skill_gt_0": bool(dv[m]["pinball_skill_pct"] > 0),
           "3_unseen_cov90_in_87_93_or_closer_than_ref": bool((87 <= cc <= 93) or abs(cc - 90) < abs(rc - 90)),
           "4_unseen_qlike_skill_gt_0": bool(u[m]["qlike_skill_pct"] > 0)}
    return {"checks": chk, "verdict": "KEEP" if all(chk.values()) else "REJECT"}


def analyze(rows):
    syms = sorted(rows)
    etf = [s for s in ETFS if s in rows]
    stk = [s for s in syms if s not in ETFS]
    months, M = month_means(rows, syms)
    k, cut = global_cut(months)
    res = {"n_months": len(months), "n_develop_months": k, "n_unseen_months": len(months) - k, "first_unseen_month": cut,
           "first_month": months[0], "last_month": months[-1], "pooled": block_summary(M, k), "classes": {}, "per_symbol": {}}
    for name, grp in (("index_etfs", etf), ("stocks", stk)):
        if grp:
            mo, Mc = month_means(rows, grp)
            res["classes"][name] = block_summary(Mc, split_months(mo, cut))
            res["classes"][name]["symbols"] = grp
    for s in syms:
        mo, Ms = month_means(rows, [s])
        res["per_symbol"][s] = block_summary(Ms, split_months(mo, cut))
        res["per_symbol"][s]["n_origins"] = int(len(rows[s]["y"]))
        res["per_symbol"][s]["scale_ratio"] = rows[s]["scale_ratio"]
    res["decision"] = {m: decide(res["pooled"], m) for m in CANDS}
    res["scale_ratio_mean"] = {m: float(np.mean([rows[s]["scale_ratio"][m] for s in syms])) for m in CANDS}
    return res


# ---------------------------------------------------------------- data + report
def load_all():
    rows, dropped, leak, nodrop = {}, {}, {}, {}
    for s in ETFS + STOCKS:
        try:
            d = ohlc.load_ohlc(s)
        except ohlc.MTError as e:
            dropped[s] = f"data: {e}"
            print("dropped", s, dropped[s], flush=True)
            continue
        nodrop[s] = d["n_dropped_none_ohl"]
        r = symbol_rows(d)
        if len(r["y"]) < MIN_ORIGINS:
            dropped[s] = f"only {len(r['y'])} usable origins >= {START}"
        else:
            rows[s] = r
            leak[s] = r["leak"]
        print("loaded", s, "dropped: " + dropped[s] if s in dropped else f"{len(rows[s]['y'])} origins, leak {r['leak']}", flush=True)
    return rows, dropped, leak, nodrop


def _f(x, d=2):
    return f"{x:.{d}f}"


def render(res, dropped, meta):
    pu, pd_ = res["pooled"]["unseen"], res["pooled"]["develop"]
    leak = res["leak"]
    nchk = sum(v["n_checked"] for v in leak.values())
    mx = max((v["max_abs_diff"] for v in leak.values()), default=0.0)
    L = [f"# Range-volatility test: RESULTS (run {meta['run_utc']})", "",
         "**Verdicts: " + "; ".join(f"{m} {res['decision'][m]['verdict']}" for m in CANDS) + "**"
         + (" (predict-v4 stays unchanged)" if all(res['decision'][m]['verdict'] == 'REJECT' for m in CANDS) else ""), "",
         f"Pre-registration: tools/rangevol/PREREG.md, sha256 `{meta['prereg_sha256']}` (verified by run.py). mt/predict.py sha256 at run time: `{meta['predict_sha256']}`. "
         "Forecast distributions only; nothing in mt/ changed. Reference = predict-v4 on the same OHLC bars.",
         f"Origins: month-ends {res['first_month']} to {res['last_month']} ({res['n_months']} months); develop = first {res['n_develop_months']}, UNSEEN = last {res['n_unseen_months']} (from {res['first_unseen_month']}). "
         f"Symbols kept {meta['n_kept']} of {len(ETFS) + len(STOCKS)}; dropped: {', '.join(f'{k} ({v})' for k, v in dropped.items()) or 'none'}. Bars dropped for missing OHL: {sum(meta['n_none_ohl'].values())}.",
         f"Leak checks: truncation test {nchk} origin checks x 4 methods, max abs quantile diff {mx:.2g}; identity (rebuild with r^2 = fhs_prepare) max err {max(v['identity_err'] for v in leak.values()):.2g}. Either would have aborted the run.",
         f"Decisive CI for pinball is the Bonferroni {100 - 100 * ALPHA_B:.2f}% interval (3 trials); 95% shown too. Mean proxy/r^2 level ratio (info): "
         + ", ".join(f"{m} {res['scale_ratio_mean'][m]:.2f}" for m in CANDS) + ".", "",
         "## KEEP rule per candidate (unseen pooled unless stated)", "",
         "| candidate | unseen pinball skill % [98.33% CI] | [95% CI] | develop skill % | cov90 ref -> cand | unseen QLIKE skill % [98.33% CI] | checks 1/2/3/4 | verdict |", "|---|---|---|---|---|---|---|---|"]
    for m in CANDS:
        u, dv, dc = pu[m], pd_[m], res["decision"][m]
        ck = dc["checks"]
        L.append(f"| {m} | {_f(u['pinball_skill_pct'])} [{_f(u['pinball_ci_bonf'][0])}, {_f(u['pinball_ci_bonf'][1])}] | [{_f(u['pinball_ci95'][0])}, {_f(u['pinball_ci95'][1])}] | "
                 f"{_f(dv['pinball_skill_pct'])} | {_f(pu['ref']['cov90'])} -> {_f(u['cov90'])} | {_f(u['qlike_skill_pct'])} [{_f(u['qlike_ci_bonf'][0])}, {_f(u['qlike_ci_bonf'][1])}] | "
                 f"{'/'.join('Y' if v else 'N' for v in ck.values())} | {dc['verdict']} |")
    L += ["", "## Coverage and width (pooled, %)", "", "| method | period | cov90 | cov50 | below p05 | below p95 | width90 | mean pinball sum | mean QLIKE |", "|---|---|---|---|---|---|---|---|---|"]
    for per, b in (("develop", pd_), ("unseen", pu)):
        for m in ["ref"] + CANDS:
            v = b[m]
            L.append(f"| {m} | {per} | {_f(v['cov90'])} | {_f(v['cov50'])} | {_f(v['below_p05'])} | {_f(v['below_p95'])} | {_f(v['width90'])} | {v['mean_loss']:.5f} | {v['mean_qlike']:.4f} |")
    L += ["", "## By class (information only): unseen pinball skill % [95% CI] / QLIKE skill %", "", "| class | " + " | ".join(CANDS) + " |", "|---|" + "---|" * len(CANDS)]
    for n, b in res["classes"].items():
        u = b["unseen"]
        L.append(f"| {n} | " + " | ".join(f"{_f(u[m]['pinball_skill_pct'])} [{_f(u[m]['pinball_ci95'][0])}, {_f(u[m]['pinball_ci95'][1])}] / {_f(u[m]['qlike_skill_pct'])}" for m in CANDS) + " |")
    npos = {m: sum(1 for b in res["per_symbol"].values() if b["unseen"] and b["unseen"][m]["pinball_skill_pct"] > 0) for m in CANDS}
    L += ["", "Symbols with unseen pinball skill > 0 (of %d): " % len(res["per_symbol"]) + ", ".join(f"{m} {npos[m]}" for m in CANDS) + ". Per-symbol detail in results.json.",
          "", "No trial was written to the owner's ledger from this directory (PREREG). Adoption, if any KEEP, is the owner's decision."]
    return "\n".join(L) + "\n"


def main(folder=HERE):
    folder = Path(folder)
    sha = verify_prereg(folder)
    if P.METHOD != REF:
        raise SystemExit(f"predict.METHOD is {P.METHOD}, not the pre-registered reference {REF}; refusing to run")
    rows, dropped, leak, nodrop = load_all()
    res = analyze(rows)
    res["leak"] = leak
    meta = {"run_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "prereg_sha256": sha,
            "predict_sha256": sha256_file(Path(P.__file__)), "n_kept": len(rows), "n_none_ohl": nodrop, "k_yz": K_YZ,
            "bonferroni_percentiles": [LO_B, HI_B]}
    (folder / "results.json").write_text(json.dumps(P._py({"meta": meta, "dropped": dropped, "results": res}), indent=1))
    (folder / "RESULTS.md").write_text(render(res, dropped, meta))
    print((folder / "RESULTS.md").read_text())


if __name__ == "__main__":
    main()
