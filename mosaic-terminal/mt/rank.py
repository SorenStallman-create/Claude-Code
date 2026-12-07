"""mt rank: "top stocks by what the engine measures", honest. Ranks the screen universe three ways and prints each score's tested track record.

Commands
  mt rank [--top 10] [--universe all|sp100|ndx|custom] [--symbols A B ..] [--n 100] [--h 21] [--no-eval] [--no-test] [--fresh] [--json]

SCORES (fixed, pre-registered 2026-12-05 BEFORE anything was run; never re-tuned)
  calm      lowest forecast vol (predict.py blend, h=21) among names whose OWN walk-forward vol forecast has verified skill
            (QLIKE skill 95% CI lower bound > 0) AND whose 90% band coverage is within 90 +/- 3. Everything else is not eligible.
  qual_risk screen composite (screen.py, default weights) divided by forecast vol (higher = better).
  composite plain screen composite (screen.py). Its tag is the screen-test skill tag.
  Per name: vol forecast, 21d p05/p50/p95, p_drop10, ES5/vol (expected shortfall of the 5% tail over the h-day vol; approximated from the
  density bins), own track record {vol_skill_pct, ci, coverage_90, n}. Direction is never claimed anywhere.

TEST of calm and qual_risk (walk-forward, same machinery as `mt screen-test`: month-end, top-quintile equal weight, 10 bp/side,
  unseen = last 40%, PASS = excess vs equal-weight universe >= +1.0 pt/yr AND bootstrap p < 0.05 AND develop > 0 AND unseen IC > 0).
  The signal tested is point-in-time: calm = -(blend vol at t) and qual_risk = composite z / blend vol at t, where blend vol = 50/50 variance of
  EWMA(0.94) and 1y realized, the live vol model. LIMIT: the skill/coverage ELIGIBILITY GATE of calm cannot be replayed point-in-time, so the
  test covers the ungated low-vol quintile only. Each trial is counted in $MT_DATA/trials.jsonl (family `rank:`; Bonferroni p = p x family size).
  Also reported: ratio of the top quintile's realized monthly vol to the equal-weight universe's (what calm is actually for; not part of the bar).
  Tags: tested = PASS and Bonferroni p < 0.05; weak = PASS before Bonferroni; no-edge = test ran and failed; UNPROVEN = test not run/infeasible.
  Survivorship bias of the screen universe applies (current large caps).

`mt rank --json` keys: as_of, universe, universe_n, h, scores{calm|qual_risk|composite: {tag, definition, test{...}|null, eligible_n, rows[{rank,
  symbol, score, tag, vol_ann_pct, p05_pct, p50_pct, p95_pct, p_drop10_pct, es5_to_vol, track{vol_skill_pct, vol_skill_ci_pct, coverage_90_pct, n},
  vol_verified, composite}]}}, bottom_line, warnings, source, retrieved_utc
"""
import datetime as dt
import json
import math
import sys

import numpy as np

from . import core
from . import predict as P
from . import screen as S
from .core import MTError, color, emit, header, table, PURPLE

VERSION = "rank-v1"
MAX_N = 100
SCORES = ("calm", "qual_risk", "composite")
DEFS = {"calm": "lowest forecast vol among names with verified vol skill (CI>0) and 90% coverage in 87-93",
        "qual_risk": "screen composite / forecast vol (higher = better)",
        "composite": "plain screen composite"}


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def es5_to_vol(dens, vol_ann_pct, h):
    """Expected shortfall of the lowest 5% mass of the h-day return density (pct), over |that| / h-day vol. Approximate: bin midpoints."""
    try:
        e, c = np.asarray(dens["edges_pct"], float), np.asarray(dens["counts"], float)
        c = c * (dens.get("mass_in_range") or 1.0)
        lo = (1.0 - float(c.sum())) / 2 if c.sum() < 1 else 0.0       # mass outside the plotted range, split evenly (approximation)
        need, acc, tot = 0.05, lo, lo * e[0]
        for k in range(len(c)):
            take = min(c[k], need - acc)
            if take <= 0:
                break
            tot += take * (e[k] + e[k + 1]) / 2
            acc += take
        sd_h = vol_ann_pct * math.sqrt(h / 252.0)
        return float(-(tot / acc) / sd_h) if acc > 0 and sd_h > 0 else None
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def vol_ok(track):
    """The calm gate. -> (verified, why)."""
    if not track:
        return False, "no track record"
    ci = track.get("vol_skill_ci_pct")
    c90 = track.get("coverage_90_pct")
    if not ci or c90 is None:
        return False, "no track record"
    if not ci[0] > 0:
        return False, f"vol skill CI {ci[0]:+.1f}..{ci[1]:+.1f} includes 0"
    if abs(c90 - 90) > 3:
        return False, f"90% coverage {c90:.1f} outside 87-93"
    return True, "ok"


def name_row(sym, d, h, track):
    f = P.forecast(d, h, track)
    tr = f["track_record"] or {}
    ok, why = vol_ok(tr)
    q = f["quantiles_pct"]
    return {"symbol": sym, "vol_ann_pct": f["vol_ann_pct"], "p05_pct": q["p05"], "p50_pct": q["p50"], "p95_pct": q["p95"],
            "p_drop10_pct": f["p_drop10_pct"], "es5_to_vol": P._r(es5_to_vol(f["density"], f["vol_ann_pct"], h), 2),
            "track": {"vol_skill_pct": tr.get("vol_skill_pct"), "vol_skill_ci_pct": tr.get("vol_skill_ci_pct"),
                      "coverage_90_pct": tr.get("coverage_90_pct"), "n": tr.get("n")},
            "vol_verified": ok, "vol_verified_why": why, "as_of": f["as_of"]}


def build_rows(syms, h, do_eval, loader=None, progress=True):
    loader = loader or P.load_series
    rows, errs = {}, {}
    for k, s in enumerate(syms, 1):
        try:
            d = loader(s)
            track = None
            if do_eval:
                try:
                    track = P.cached_eval(d, h, 5)
                except MTError as e:
                    errs[s] = f"track record unavailable: {e}"
            rows[s] = name_row(s, d, h, track)
        except (MTError, KeyError, ValueError, IndexError) as e:
            errs[s] = str(e)
        if progress and k % 10 == 0:
            print(f"  forecasts {k}/{len(syms)}", file=sys.stderr)
    return rows, errs


def order(rows, score):
    """-> list of rows ranked for `score`, with row['score'] set. Pure; inputs: rows with vol_ann_pct, composite, vol_verified."""
    out = []
    for r in rows:
        v, c = r.get("vol_ann_pct"), r.get("composite")
        if score == "calm":
            if not r.get("vol_verified") or not v:
                continue
            s = -v
        elif score == "qual_risk":
            if c is None or not v:
                continue
            s = c / v * 100
        else:
            if c is None:
                continue
            s = c
        out.append({**r, "score": round(float(s), 4)})
    out.sort(key=lambda r: (-r["score"], r["symbol"]))
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


# ================================================================ walk-forward test of calm / qual_risk
def blend_vol_panel(A, ix):
    """Point-in-time blend vol (daily, 50/50 variance of EWMA 0.94 and 1y realized) at rows ix of adj-close matrix A (T,N); NaN if < 252 returns."""
    T, N = A.shape
    with np.errstate(all="ignore"):
        lr = np.diff(np.log(A), axis=0, prepend=np.nan)
    ok = np.isfinite(lr)
    x2 = np.where(ok, lr * lr, 0.0)
    ew = np.full(N, np.nan)
    cs, cn = np.cumsum(x2, 0), np.cumsum(ok, 0)
    want = set(int(i) for i in ix)
    out = {}
    for t in range(T):
        xt, okt = x2[t], ok[t]
        ew = np.where(okt, np.where(np.isfinite(ew), P.LAM * ew + (1 - P.LAM) * xt, xt), ew)
        if t in want:
            a = t - 252
            n = cn[t] - (cn[a] if a >= 0 else 0)
            rv = (cs[t] - (cs[a] if a >= 0 else 0)) / np.maximum(n, 1)
            out[t] = np.where((n >= 250) & np.isfinite(ew), np.sqrt(0.5 * ew + 0.5 * rv), np.nan)
    return np.array([out[int(i)] for i in ix])


def walk_forward(world, label, start=2010, n_boot=2000, record=True):
    """Test calm (ungated low-vol quintile) and qual_risk with screen.cs_test. -> {calm: res, qual_risk: res} (res has tag, p_bonferroni, vol_ratio)."""
    syms, bench = world["syms"], world["bench"]
    pan = S.build_panel(world["series"], bench, syms)
    grid, A = pan["grid"], pan["A"]
    flags = P.month_end_flags(grid)
    years = grid.astype("datetime64[Y]").astype(int) + 1970
    ix = [int(i) for i in np.where(flags & (np.arange(len(grid)) >= 252) & (years >= max(int(start), 2009)))[0]]
    if len(ix) < 24:
        raise MTError(f"only {len(ix)} month-ends from {start}; need >= 24")
    M, N = len(ix), len(syms)
    Z = S.factor_panels(world, ix, pan)
    V = blend_vol_panel(A, ix)
    R = np.full((M, N), np.nan)
    sp = np.full(M, np.nan)
    for m in range(M - 1):
        with np.errstate(all="ignore"):
            R[m] = A[ix[m + 1]] / A[ix[m]] - 1.0
        sp[m] = bench["adj"][ix[m + 1]] / bench["adj"][ix[m]] - 1.0
    comp = np.array([S.composite_score({f: Z[f][m] for f in S.SCORE_FACTORS}, {f: 1.0 for f in S.SCORE_FACTORS}) for m in range(M - 1)])
    sig = {"calm": -V[:-1], "qual_risk": comp / V[:-1]}
    kw = dict(spy=sp[:-1], universe_n=int(np.isfinite(R[:-1]).sum(1).max()), n_boot=n_boot, keep=True)
    res = {k: S.cs_test(sig[k], R[:-1], **kw) for k in sig}
    if record:
        for k, r in res.items():
            u = r["unseen"] if r.get("valid") else {}
            P.record_trial({"timestamp": _now(), "signal": f"rank:{k}:Q5", "symbol": f"uni:{label}:{N}", "start": int(start), "cost_bps": S.COST_BPS,
                            "cash": "monthly", "unseen_excess_vs_matched_pt": P._r(u.get("excess_pt_yr"), 3), "p": P._r(u.get("p"), 4),
                            "verdict": r.get("verdict", "N/A")})
    ntr = max(1, len(rank_trials()))
    for k, r in res.items():
        rec = r.pop("rec", None)
        r.pop("months", None)
        if r.get("valid"):
            r["p_bonferroni"] = min(1.0, r["unseen"]["p"] * ntr)
            r["tag"] = S.tag_for(r, ntr)
            kk = r["split_index"]
            top, ew = np.array(rec["top_g"]), np.array(rec["ew"])
            r["vol_ratio_unseen"] = float(top[kk:].std(ddof=1) / ew[kk:].std(ddof=1)) if len(top[kk:]) > 2 else None
        else:
            r["tag"] = "UNPROVEN"
    return {"results": res, "trials": ntr, "first_month": str(grid[ix[0]]), "last_month": str(grid[ix[-2]]), "start": int(start)}


def rank_trials():
    return {P._tkey(r) for r in P.read_trials() if str(r.get("signal", "")).startswith("rank:")}


def test_summary(r, trials):
    if not r or not r.get("valid"):
        return None
    u = r["unseen"]
    return {"excess_pct_yr": P._r(u["excess_pt_yr"], 2), "p": P._r(u["p"], 4), "p_bonferroni": P._r(r.get("p_bonferroni"), 4), "ic": P._r(u["ic"], 3),
            "n_months": u["n"], "develop_excess_pct_yr": P._r(r["develop"]["excess_pt_yr"], 2), "vol_ratio_unseen": P._r(r.get("vol_ratio_unseen"), 2),
            "trials": trials, "verdict": r["verdict"], "oos": True, "survivorship_bias": True,
            "gate_replayed": False}


# ================================================================ assemble
def assemble(rows, tests, screen_skill, top, as_of, label, h, warnings, do_eval=True):
    """rows: per-name dicts (with composite). tests: walk_forward() output or None. -> output dict."""
    scores = {}
    for sc in SCORES:
        full = order(rows.values() if isinstance(rows, dict) else rows, sc)
        if sc == "composite":
            tag = (screen_skill or {}).get("tag", "UNPROVEN") if screen_skill else "UNPROVEN"
            tag = {"no-edge": "no-edge", "weak": "weak", "tested": "tested"}.get(tag, "UNPROVEN")
            tst = {"excess_pct_yr": (screen_skill or {}).get("excess_pct_yr"), "p": P._r((screen_skill or {}).get("p"), 4),
                   "p_bonferroni": P._r((screen_skill or {}).get("p_bonferroni"), 4), "ic": (screen_skill or {}).get("ic"),
                   "n_months": (screen_skill or {}).get("n_months"), "source": "mt screen-test", "oos": True} if screen_skill else None
        elif tests and sc in tests["results"] and tests["results"][sc].get("valid"):
            tag, tst = tests["results"][sc]["tag"], test_summary(tests["results"][sc], tests["trials"])
        else:
            tag, tst = "UNPROVEN", None
        scores[sc] = {"tag": tag, "definition": DEFS[sc], "test": tst, "eligible_n": len(full),
                      "rows": [{**r, "tag": tag} for r in full[:top]]}
    beat = [k for k, v in scores.items() if v["tag"] in ("tested", "weak")]
    if beat:
        bl = ("Passed the walk-forward bar: " + ", ".join(f"{k} ({scores[k]['tag']})" for k in beat)
              + ". Survivorship-biased universe: read as an upper bound. Direction is not claimed.")
    else:
        bl = ("Nothing here beat plain vol / equal-weight in the walk-forward test (or was not tested): these are sort orders by measured risk, "
              "not forecasts of return. Direction is not claimed.")
    if not do_eval:
        warnings = warnings + ["--no-eval: no walk-forward track records, so the calm gate is empty"]
    return {"as_of": as_of, "universe": label, "universe_n": len(rows), "h": h, "scores": scores, "bottom_line": bl, "version": VERSION,
            "warnings": warnings, "source": P.YAHOO_SRC + " + SEC EDGAR XBRL (screen composite)", "retrieved_utc": _now()}


def _f(x, d=1, sign=False):
    return "-" if x is None else (f"{x:+.{d}f}" if sign else f"{x:.{d}f}")


def render(o):
    print(color(f"MT RANK  {o['universe']}  as of {o['as_of']}  h={o['h']}d  names {o['universe_n']}", PURPLE, bold=True))
    for sc in SCORES:
        s = o["scores"][sc]
        t = s["test"]
        header(f"{sc.upper()}  [{s['tag']}]  {s['definition']}")
        if t and t.get("excess_pct_yr") is not None:
            extra = f", realized vol vs EW {t['vol_ratio_unseen']:.2f}x" if t.get("vol_ratio_unseen") else ""
            print(f"track record (unseen, {t.get('n_months')} mo): top-quintile excess {t['excess_pct_yr']:+.2f} pt/yr, p={t['p']}, "
                  f"Bonferroni p={t['p_bonferroni']}{extra}")
        else:
            print("track record: UNPROVEN (not tested)")
        if not s["rows"]:
            print(f"(no names eligible: {s['eligible_n']})")
            continue
        table([{"#": r["rank"], "SYM": r["symbol"], "VOL%": _f(r["vol_ann_pct"], 1), "P05%": _f(r["p05_pct"], 1, True), "P50%": _f(r["p50_pct"], 1, True),
                "P95%": _f(r["p95_pct"], 1, True), "DROP10%": _f(r["p_drop10_pct"], 1), "ES/VOL": _f(r["es5_to_vol"], 2),
                "SKILL%": _f(r["track"]["vol_skill_pct"], 0, True), "COV90": _f(r["track"]["coverage_90_pct"], 0), "N": r["track"]["n"] or "-",
                "TAG": r["tag"]} for r in s["rows"]],
              ["#", "SYM", "VOL%", "P05%", "P50%", "P95%", "DROP10%", "ES/VOL", "SKILL%", "COV90", "N", "TAG"],
              right={"#", "VOL%", "P05%", "P50%", "P95%", "DROP10%", "ES/VOL", "SKILL%", "COV90", "N"})
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print("\n" + o["bottom_line"])
    print(f"Source: {o['source']} | as of {o['as_of']} close | retrieved {o['retrieved_utc']}")


def cmd_rank(a):
    label, syms = S.resolve_universe(a.universe, a.symbols)
    syms = syms[:max(1, min(a.n, MAX_N))]
    if len(syms) < 10:
        raise MTError("need >= 10 symbols")
    world = S.load_world(syms)
    syms = world["syms"]
    do_eval = not a.no_eval
    rows, errs = build_rows(syms, a.h, do_eval)
    skill_tests = S.latest_cached_test(label, syms, a.start) if a.no_test else S.get_test(world, label, a.start)
    weights, wsrc = S.default_weights(skill_tests)
    scr = S.compute_screen(world, label, weights, top=0, tests=skill_tests, weights_source=wsrc)
    for r in scr["_all_rows"]:
        if r["symbol"] in rows:
            rows[r["symbol"]]["composite"] = r["score"]
    for r in rows.values():
        r.setdefault("composite", None)
    warns = [f"{k}: {v}" for k, v in sorted(errs.items())] + list(scr["warnings"])
    tests = None
    if not a.no_test:
        try:
            tests = walk_forward(world, label, a.start)
        except MTError as e:
            warns.append(f"walk-forward test skipped: {e}")
    emit(a, P._py(assemble(rows, tests, scr["skill"], a.top, scr["as_of"], label, a.h, warns, do_eval)), render)


def register(sub):
    p = sub.add_parser("rank", help="top stocks by measured vol/quality-risk, each score with its walk-forward tag (tested|weak|no-edge|UNPROVEN)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--top", type=int, default=10)
    p.add_argument("--universe", default="all", choices=["all", "sp100", "ndx", "custom"])
    p.add_argument("--symbols", nargs="+")
    p.add_argument("--n", type=int, default=MAX_N, help=f"cap on names (max {MAX_N})")
    p.add_argument("--h", type=int, default=21, help="forecast horizon, trading days")
    p.add_argument("--start", type=int, default=2010, help="start year of the cross-sectional tests")
    p.add_argument("--no-eval", action="store_true", help="skip per-name walk-forward track records (calm gate stays empty)")
    p.add_argument("--no-test", action="store_true", help="skip the cross-sectional tests (scores become UNPROVEN unless a screen-test is cached)")
    p.set_defaults(func=cmd_rank)
