"""C1 pre-registered run (see PREREG.md). Reference = predict-v4 METHOD; candidate = vol iv + center mean."""
import json, sys
import numpy as np
from mt import predict as P

REF = dict(P.METHOD)                       # v4: vol blend, center mean
CAND = dict(P.METHOD, vol="iv")            # C1
SYMS = ["SPY", "IWM", "QQQ"]
B, DRAWS, SEED = 3, 2000, 7

def run(sym, m):
    d = P.attach_iv(P.load_series(sym), m)
    return P.evaluate(d, h=21, min_years=5, n_boot=2000, seed=SEED, method=m, arrays=True)

def block_idx(n, draws, block, seed):
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(n / block))
    starts = rng.integers(0, max(n - block + 1, 1), size=(draws, nb))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(draws, -1)
    return np.minimum(idx[:, :n], n - 1)

out = {}
for s in SYMS:
    r, c = run(s, REF), run(s, CAND)
    if c["method"]["vol"] != "iv":
        out[s] = {"skipped": "iv not attached"}; continue
    a, b = r["_arrays"], c["_arrays"]
    n = len(a["orgs"]); assert np.array_equal(a["orgs"], b["orgs"])
    cut = int(round(0.6 * n))
    dq = a["qlike"] - b["qlike"]          # positive = C1 better
    dp = a["pinball"] - b["pinball"]
    ddev = slice(0, cut); dun = slice(cut, n)
    idx = block_idx(n - cut, DRAWS, B, SEED) + cut
    bp = dp[idx].mean(1)
    lo, hi = np.percentile(bp, [2.5, 97.5])
    cov = lambda arr, nom: float(np.mean(arr)) * 100
    out[s] = {
        "n": int(n), "cut_origin": int(cut),
        "develop_qlike_gain": float(dq[ddev].mean()),
        "unseen_qlike_gain": float(dq[dun].mean()),
        "unseen_pinball_gain": float(dp[dun].mean()),
        "unseen_pinball_gain_ci": [float(lo), float(hi)],
        "unseen_cov90_ref": cov(a["in90"][dun], 0.9), "unseen_cov90_c1": cov(b["in90"][dun], 0.9),
        "unseen_cov50_ref": cov(a["in50"][dun], 0.5), "unseen_cov50_c1": cov(b["in50"][dun], 0.5),
    }
# pooled rule
pos_pin = sum(1 for s in SYMS if out[s].get("unseen_pinball_gain_ci", [-1])[0] > 0)
pool_dev = float(np.mean([out[s]["develop_qlike_gain"] for s in SYMS if "n" in out[s]]))
pool_cov90 = float(np.mean([out[s]["unseen_cov90_c1"] for s in SYMS if "n" in out[s]]))
pool_cov50 = float(np.mean([out[s]["unseen_cov50_c1"] for s in SYMS if "n" in out[s]]))
rule = {
    "develop_qlike_pooled_gain_pos": pool_dev > 0,
    "unseen_pinball_ci_lo_gt0_on_>=2_of_3": pos_pin >= 2,
    "cov90_within_3": abs(pool_cov90 - 90) <= 3,
    "cov50_within_5": abs(pool_cov50 - 50) <= 5,
}
rule["KEEP"] = all(rule.values())
out["_rule"] = rule
json.dump(out, open("results.json", "w"), indent=1, default=float)
for s in SYMS:
    o = out[s]
    if "n" in o:
        print(s, "dev_qlike %+.4f unseen_qlike %+.4f unseen_pin %+.4f CI[%+.4f,%+.4f] cov90 %.1f->%.1f cov50 %.1f->%.1f" % (
            o["develop_qlike_gain"], o["unseen_qlike_gain"], o["unseen_pinball_gain"], *o["unseen_pinball_gain_ci"],
            o["unseen_cov90_ref"], o["unseen_cov90_c1"], o["unseen_cov50_ref"], o["unseen_cov50_c1"]))
print("RULE", json.dumps(rule))
