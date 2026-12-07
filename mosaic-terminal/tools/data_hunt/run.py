"""Data hunt for the 21d vol/tail forecast. Pre-registered in PREREG.md. Run: python tools/data_hunt/run.py"""
import datetime as dt, json, math, sys, os, re, pickle
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import numpy as np, requests
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mt import predict as P
from mt.core import get, get_json

H = 21
SYMS = "AAPL MSFT NVDA AMZN GOOGL META JPM BAC XOM CVX JNJ PFE UNH PG KO WMT HD CAT BA DIS INTC CSCO PEP MRK TXN".split()
CACHE = Path(os.environ.get("DH_CACHE", "/tmp/dh_cache")); CACHE.mkdir(exist_ok=True)
UA = {"User-Agent": "mosaic-terminal research (data-hunt)"}
KEEP_Q = (0.835, 99.165)


# ---------------- data
def cik_map():
    j = get_json("https://www.sec.gov/files/company_tickers.json", ttl=7 * 86400, sec=True)
    return {v["ticker"]: int(v["cik_str"]) for v in j.values()}


def earn_dates(cik):
    """8-K filing dates with Item 2.02 (sorted np datetime64[D])."""
    out = []
    def rows(j):
        for f, it, d in zip(j["form"], j["items"], j["filingDate"]):
            if f == "8-K" and "2.02" in str(it).split(","):
                out.append(d)
    j = get_json(f"https://data.sec.gov/submissions/CIK{cik:010d}.json", ttl=86400, sec=True)
    rows(j["filings"]["recent"])
    for fl in j["filings"].get("files", []):
        rows(get_json("https://data.sec.gov/submissions/" + fl["name"], ttl=86400, sec=True))
    return np.array(sorted(set(out)), dtype="datetime64[D]")


def finra_day(d):
    f = CACHE / f"sv{d}.json"
    if f.exists():
        return json.loads(f.read_text())
    r = requests.get(f"https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d}.txt", timeout=30)
    if r.status_code != 200:
        f.write_text("{}"); return {}
    out = {}
    for ln in r.text.splitlines()[1:]:
        p = ln.split("|")
        if len(p) >= 5 and p[1] in SYMS and float(p[4] or 0) > 0:
            out[p[1]] = float(p[2]) / float(p[4])
    f.write_text(json.dumps(out)); return out


def short_ratios(dates):
    ds = [str(x).replace("-", "") for x in dates if x >= np.datetime64("2019-01-01")]
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(finra_day, ds))
    return {np.datetime64(f"{d[:4]}-{d[4:6]}-{d[6:]}"): r for d, r in zip(ds, res)}


# ---------------- features
def expected_flag(dates, ed, h):
    """F[s]=1 if expected next earnings date (prior-year same quarter +364d, else last+91d; filings dated <= s only) is in (s, s+h bars]."""
    n = len(dates); F = np.zeros(n); Fo = np.zeros(n)
    for s in range(n):
        d0 = dates[s]
        hi = dates[min(s + h, n - 1)]
        known = ed[ed <= d0]
        if len(known) == 0:
            continue
        cands = known + np.timedelta64(364, "D")
        cands = cands[cands > d0]
        exp = cands[cands <= hi + np.timedelta64(0, "D")]
        if len(exp):
            F[s] = 1
        elif len(known) and known[-1] + np.timedelta64(91, "D") <= hi and known[-1] + np.timedelta64(91, "D") > d0 and not len(cands):
            F[s] = 1
        Fo[s] = float(np.any((ed > d0) & (ed <= hi)))      # oracle diagnostic (not tradable)
    return F, Fo


def expanding_ols(X, y, h, min_obs=500):
    n, k = X.shape
    ok = np.isfinite(X).all(1) & np.isfinite(y)
    Xz = np.where(ok[:, None], X, 0.0); yz = np.where(ok, y, 0.0)
    A = np.cumsum(Xz[:, :, None] * Xz[:, None, :], 0); b = np.cumsum(Xz * yz[:, None], 0); cnt = np.cumsum(ok)
    out = np.full(n, np.nan)
    i = np.arange(h, n); s = i - h; g = (cnt[s] >= min_obs) & np.isfinite(X[i]).all(1)
    i, s = i[g], s[g]
    if len(i):
        As = A[s] + 1e-8 * np.eye(k)
        coef = np.linalg.solve(As, b[s][:, :, None])[:, :, 0]
        out[i] = (X[i] * coef).sum(1)
    return out


def cand_sigma(d, prep, X, h):
    n = prep["n"]; cs2 = prep["cs2"]
    b2 = prep["sig"] ** 2
    yv = np.full(n, np.nan); yv[:n - h] = (cs2[h:] - cs2[:-h]) / h
    y = yv / b2 - 1
    p = expanding_ols(X, y, h)
    p = np.clip(np.where(np.isfinite(p), p, 0.0), -0.5, 2.0)
    return np.sqrt(b2 * (1 + p))


def with_sigma(d, prep, sig):
    q = dict(prep); n = prep["n"]; h = H
    q["sig"] = sig
    Y = np.full(n, np.nan)
    S = prep["csr"][h:] - prep["csr"][:-h]
    with np.errstate(invalid="ignore", divide="ignore"):
        Y[:n - h] = S / (sig[:n - h] * math.sqrt(h))
    q["Y"] = Y; q["cntY"] = np.cumsum(~np.isnan(Y)); q["oos"] = {}
    return q


def run_origins(prep, orgs):
    m = {"vol": "blend", "cal": False, "tail": "emp"}
    cs2, lc = prep["cs2"], prep["lc"]
    ql, pb, i90, i50 = [], [], [], []
    for t in orgs:
        f = P.forecast_at(prep, t, H, m)
        rv = math.sqrt((cs2[t + H] - cs2[t]) / H)
        r = (rv / f["sig_daily"]) ** 2
        ql.append(r - math.log(r) - 1)
        yy = lc[t + H] - lc[t]
        pb.append(P.pinball(yy, f["qlog"]))
        i90.append(f["qlog"][0] <= yy <= f["qlog"][4]); i50.append(f["qlog"][1] <= yy <= f["qlog"][3])
    return np.array(ql), np.array(pb), np.array(i90, float), np.array(i50, float)


def boot_skill(A, B, idx, lo_hi=(2.5, 97.5)):
    """A,B: (n_months,) pooled losses; paired block bootstrap."""
    sk = (1 - A[idx].mean(1) / B[idx].mean(1)) * 100
    return float((1 - A.mean() / B.mean()) * 100), [float(np.percentile(sk, q)) for q in lo_hi]


def main(start_primary="2022-01-01", start_supp="2017-01-01"):
    cm = cik_map()
    D, EV = {}, {}
    for s in SYMS:
        try:
            D[s] = P.load_series(s); EV[s] = earn_dates(cm[s])
        except Exception as e:
            print("DROP", s, e); 
    vix = P.load_series("^VIX"); spy = P.load_series("SPY")
    allds = sorted(set(np.concatenate([d["dates"] for d in D.values()])[np.concatenate([d["dates"] for d in D.values()]) >= np.datetime64("2019-01-01")]))
    SV = short_ratios(allds)
    print("short-volume days with data:", sum(1 for v in SV.values() if v))
    spr = P.log_returns(spy["adj"]); spr2 = np.where(np.isnan(spr), 0, spr * spr)
    spcs = np.cumsum(spr2); sp22 = np.full(len(spy["dates"]), np.nan); sp22[22:] = (spcs[22:] - spcs[:-22]) / 22
    rows = {}   # (cand, sym) -> arrays by origin date
    cands = ("v1", "a", "b", "c", "a_oracle")
    for s, d in D.items():
        prep = P.fhs_prepare(d, H, "blend"); n = prep["n"]; dates = d["dates"]
        b2 = prep["sig"] ** 2
        F, Fo = expected_flag(dates, EV[s], H)
        one = np.ones(n)
        # (b) short ratio feature
        ratio = np.full(n, np.nan)
        for i, dd in enumerate(dates):
            if i == 0: continue
            v = SV.get(dates[i - 1], {}).get(s)           # 1-day lag
            if v is not None: ratio[i] = v
        rs = np.where(np.isnan(ratio), 0, ratio); cr = np.cumsum(rs); cc = np.cumsum(~np.isnan(ratio))
        def rm(w):
            o = np.full(n, np.nan); o[w:] = (cr[w:] - cr[:-w]) / np.maximum(cc[w:] - cc[:-w], 1)
            o[w:][(cc[w:] - cc[:-w]) < w * 0.8] = np.nan; return o
        xb = rm(21) - rm(126)
        # (c) market features aligned
        jv = np.searchsorted(vix["dates"], dates, side="right") - 1; vv = vix["close"][np.clip(jv, 0, None)]
        okv = (jv >= 0) & ((dates - vix["dates"][np.clip(jv, 0, None)]) <= np.timedelta64(4, "D"))
        js = np.searchsorted(spy["dates"], dates, side="right") - 1; sv = sp22[np.clip(js, 0, None)]
        with np.errstate(invalid="ignore", divide="ignore"):
            A = np.where(okv, np.log((vv / 100) ** 2 / 252 / b2), np.nan); B = np.log(sv / b2)
        Xs = {"a": np.column_stack([one, F]), "a_oracle": np.column_stack([one, Fo]), "b": np.column_stack([one, xb]), "c": np.column_stack([one, A, B])}
        preps = {"v1": prep}
        for k, X in Xs.items():
            preps[k] = with_sigma(d, prep, cand_sigma(d, prep, X, H))
        orgs = [t for t in P.origins_monthly(d, H, 5, prep) if dates[t] >= np.datetime64(start_supp)]
        for k, pr in preps.items():
            ql, pbl, c90, c50 = run_origins(pr, orgs)
            rows[(k, s)] = {"dates": dates[orgs], "ql": ql, "pb": pbl, "c90": c90, "c50": c50}
        print("done", s, len(orgs), flush=True)
    return rows


def summarize(rows, start, B=2000):
    out = {}
    syms = sorted({s for _, s in rows})
    for k in ("a", "b", "c", "a_oracle"):
        # months available for all symbols
        months = None
        tab = {}
        for s in syms:
            r0, r1 = rows[("v1", s)], rows[(k, s)]
            for i, dd in enumerate(r0["dates"]):
                if dd >= np.datetime64(start):
                    m = str(dd)[:7]
                    tab.setdefault(m, []).append((r0["ql"][i], r1["ql"][i], r0["pb"][i], r1["pb"][i], r0["c90"][i], r1["c90"][i], r0["c50"][i], r1["c50"][i]))
        ms = sorted(tab); M = np.array([np.mean(tab[m], 0) for m in ms])
        n = len(ms); cut = int(round(n * 0.6))
        res = {"n_months": n, "n_unseen_months": n - cut}
        for nm, sl in (("develop", slice(0, cut)), ("unseen", slice(cut, n))):
            Mi = M[sl]; nn = len(Mi)
            idx = P.boot_idx(nn, B, 3, 13)
            sk, ci = boot_skill(Mi[:, 1], Mi[:, 0], idx, KEEP_Q)
            sk95, ci95 = boot_skill(Mi[:, 1], Mi[:, 0], idx)
            pk, pci = boot_skill(Mi[:, 3], Mi[:, 2], idx)
            res[nm] = {"qlike_skill_pct": sk, "ci95": ci95, "ci_bonf": ci, "pinball_skill_pct": pk, "pinball_ci95": pci,
                       "cov90_v1": 100 * Mi[:, 4].mean(), "cov90_cand": 100 * Mi[:, 5].mean(),
                       "cov50_v1": 100 * Mi[:, 6].mean(), "cov50_cand": 100 * Mi[:, 7].mean()}
        u, dv = res["unseen"], res["develop"]
        res["keep"] = bool(u["ci_bonf"][0] > 0 and dv["qlike_skill_pct"] > 0 and abs(u["cov90_cand"] - 90) <= 3 and u["pinball_skill_pct"] >= 0)
        out[k] = res
    return out


if __name__ == "__main__":
    rows = main()
    pickle.dump(rows, open(CACHE / "rows.pkl", "wb"))
    out = {"primary_2022": summarize(rows, "2022-01-01"), "supp_2017": summarize(rows, "2017-01-01")}
    print(json.dumps(P._py(out), indent=1))
    json.dump(P._py(out), open(CACHE / "result.json", "w"), indent=1)
