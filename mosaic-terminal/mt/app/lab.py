"""Model lab: plugin loading, walk-forward backtest with margin and costs, after-tax lots, leak check.
Statistics (perf, boot_compare, thresholds, trials ledger) come from mt.predict so numbers match `mt backtest`."""
import hashlib
import importlib.util
import inspect
import re
import shutil
import time
from pathlib import Path

import numpy as np

from mt import predict as P
from mt.core import MTError

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE / "example_trend_vol.py"
CAP = 1.5
MIN_UNSEEN_DECISIONS = P.MIN_UNSEEN_DECISIONS   # fewer position changes than this in the unseen period -> INCONCLUSIVE, not FAIL
INCONCLUSIVE_LOSS_PT = 1.0                       # ...unless it already lost to the exposure-matched baseline by more than this
S1_W_QLD = 0.2            # live S1 sleeve: 80% QQQ + 20% QLD when IN
QLD_LEV, QLD_EXPENSE = 2.0, 0.0095
S1_GROSS = (1 - S1_W_QLD) + S1_W_QLD * QLD_LEV   # 1.2 x QQQ gross exposure when IN
MARGIN_RATE = 0.113
TAX_ST, TAX_LT = 0.2975, 0.2075
TAX_METHOD = "avg-cost lots, VA+fed 29.75% short / 20.75% long, losses carried"
BUILTIN = {
    "buyhold": ("Buy & hold", P.SIGNALS["buyhold"][1] if "buyhold" in P.SIGNALS else "always invested (baseline)"),
    "s1": ("S1 (80% QQQ + 20% QLD)", P.SIGNALS["s1"][1] + "; IN = 80% QQQ + 20% QLD (daily rebalanced), OUT = cash. QQQ only"),
    "s1_qqq": ("S1 rule, QQQ only", P.SIGNALS["s1"][1]),
    "trend200": ("Trend 200d", P.SIGNALS["trend200"][1]),
    "mom12_1": ("Momentum 12-1", P.SIGNALS["mom12_1"][1]),
    "rsi2": ("RSI(2) pullback", P.SIGNALS["rsi2"][1]),
}


def models_dir():
    d = P.data_dir() / "models"
    d.mkdir(parents=True, exist_ok=True)
    return d


def slugify(name):
    s = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_")
    return s[:48] or "model"


def ensure_example():
    dst = models_dir() / EXAMPLE.name
    if not dst.exists() and EXAMPLE.exists():
        try:
            shutil.copyfile(EXAMPLE, dst)
        except OSError:
            pass


# ---------------------------------------------------------------- plugins
def _synthetic(n=900):
    r = np.random.default_rng(3).normal(0.0004, 0.01, n)
    dates = np.arange(np.datetime64("2010-01-04"), np.datetime64("2010-01-04") + np.timedelta64(int(n * 1.5), "D"))
    dates = dates[np.array([x.astype("datetime64[D]").astype(object).weekday() < 5 for x in dates])][:n]
    return P.make_series(dates, 100 * np.cumprod(1 + r))


def load_plugin(path):
    """-> dict(NAME, DESCRIPTION, SYMBOL, signal, code). Raises MTError with the reason on any failure (never anything else)."""
    path = Path(path)
    try:
        code = path.read_text(encoding="utf-8-sig")
        spec = importlib.util.spec_from_file_location(f"mosaic_plugin_{slugify(path.stem)}_{time.time_ns()}", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except BaseException as e:  # noqa: BLE001  plugin code is untrusted: nothing may escape except as a message
        if isinstance(e, KeyboardInterrupt):
            raise
        raise MTError(f"{path.name}: import failed: {type(e).__name__}: {e}")
    fn = getattr(mod, "signal", None)
    if not callable(fn):
        raise MTError(f"{path.name}: must define signal(d)")
    return {"NAME": str(getattr(mod, "NAME", path.stem)), "DESCRIPTION": str(getattr(mod, "DESCRIPTION", "")),
            "SYMBOL": str(getattr(mod, "SYMBOL", "QQQ")).upper(), "signal": fn, "code": code}


def validate_plugin(plug):
    d = _synthetic()
    try:
        out = np.asarray(plug["signal"](d), float)
    except BaseException as e:  # noqa: BLE001
        if isinstance(e, KeyboardInterrupt):
            raise
        raise MTError(f"signal() raised {type(e).__name__}: {e}")
    if out.shape != (len(d["adj"]),):
        raise MTError(f"signal() must return an array of length {len(d['adj'])}, got shape {out.shape}")
    if np.isinf(out).any():
        raise MTError("signal() returned infinite values")
    if np.isnan(out).all():
        raise MTError("signal() returned only NaN")


def _plugin_row(f, plug):
    return {"id": f.stem, "name": plug["NAME"], "description": plug["DESCRIPTION"], "kind": "plugin", "file": str(f),
            "default_symbol": plug["SYMBOL"]}


def list_models():
    ensure_example()
    rows = [{"id": k, "name": n, "description": desc, "kind": "builtin", "file": None, "default_symbol": "QQQ"}
            for k, (n, desc) in BUILTIN.items()]
    for f in sorted(models_dir().glob("*.py")):
        if f.stem.startswith("_") or f.stem in BUILTIN:
            continue
        try:
            rows.append(_plugin_row(f, load_plugin(f)))
        except MTError as e:
            rows.append({"id": f.stem, "name": f.stem, "description": f"BROKEN: {e}", "kind": "plugin", "file": str(f),
                         "default_symbol": "QQQ", "error": str(e)})
    return rows


def add_plugin_code(name, code):
    slug = slugify(name)
    if slug in BUILTIN:
        raise MTError(f"name {name!r} collides with built-in model {slug!r}")
    if "NAME" not in code:
        code += f"\n\nNAME = {str(name)!r}\n"
    tmp = models_dir() / f"_tmp_{time.time_ns()}.py"
    try:
        tmp.write_text(code, encoding="utf-8")
        plug = load_plugin(tmp)
        validate_plugin(plug)
    finally:
        tmp.unlink(missing_ok=True)
    dst = models_dir() / f"{slug}.py"
    dst.write_text(code, encoding="utf-8")
    return _plugin_row(dst, plug)


def add_plugin_file(file):
    p = Path(file)
    if not p.is_file():
        raise MTError(f"no such file: {file}")
    return add_plugin_code(p.stem, p.read_text(encoding="utf-8-sig"))


def resolve(model_id):
    """-> (id, name, signal_fn, default_symbol, trial_key)"""
    if model_id in BUILTIN:
        base = "s1" if model_id == "s1_qqq" else model_id
        fn = P.SIGNALS[base][0] if base in P.SIGNALS else P.sig_buyhold
        return model_id, BUILTIN[model_id][0], fn, "QQQ", model_id
    ensure_example()
    f = models_dir() / f"{slugify(model_id)}.py"
    if not f.exists():
        raise MTError(f"unknown model {model_id!r}")
    plug = load_plugin(f)
    h = hashlib.sha1(plug["code"].encode()).hexdigest()[:8]
    return f.stem, plug["NAME"], plug["signal"], plug["SYMBOL"], f"plugin:{f.stem}:{h}"


def model_code(model_id):
    if model_id in BUILTIN:
        s1f = [P.sig_s1, P.s1_state, P.month_end_flags]
        fns = {"buyhold": [P.sig_buyhold], "s1": s1f, "s1_qqq": s1f, "trend200": [P.sig_trend200, P.sma],
               "mom12_1": [P.sig_mom12_1], "rsi2": [P.sig_rsi2, P.wilder_rsi]}[model_id]
        return "\n\n".join(inspect.getsource(f) for f in fns)
    f = models_dir() / f"{slugify(model_id)}.py"
    if not f.exists():
        raise MTError(f"unknown model {model_id!r}")
    return f.read_text(encoding="utf-8-sig")


# ---------------------------------------------------------------- data
_FRED = {}


def _fred(series_id):
    """FRED series, memoized. Plain requests first (short timeout: some networks reject the SEC-style user agent mt.core
    sends and then stall), then mt.predict.load_fred (disk cache, stale copy when offline)."""
    if series_id in _FRED:
        return _FRED[series_id]
    try:
        import requests
        t = requests.get(P.FRED_URL, params={"id": series_id}, timeout=15).text
        rows = [r.split(",") for r in t.splitlines()[1:] if "," in r]
        rows = [(a, float(b)) for a, b in rows if b not in (".", "")]
        if not rows:
            raise ValueError("empty")
        _FRED[series_id] = (np.array([a for a, _ in rows], dtype="datetime64[D]"), np.array([b for _, b in rows]))
    except Exception:  # noqa: BLE001
        _FRED[series_id] = P.load_fred(series_id)
    return _FRED[series_id]


def load_data(sym, cash_mode):
    """-> (series dict, daily cash-rate array or None). Monkeypatched in tests."""
    d = P.load_series(sym)
    cash = None
    if cash_mode == "tbill":
        fd, fv = _fred("DGS3MO")
        cash = P.fred_asof(d["dates"], fd, fv, strict=True) / 100.0 / 252.0
        cash = np.where(np.isnan(cash), 0.0, cash)
    return d, cash


def load_qld():
    """QLD adjusted-close series (own history from 2006). Monkeypatched in tests."""
    return P.load_series("QLD")


def s1_in_return(d, c, qld, mdaily_unused=None):
    """Daily return of the S1 'IN' sleeve = 0.8*r_QQQ + 0.2*r_QLD, rebalanced daily. -> (return array, n synthetic bars, first real date).
    Real QLD adjusted closes from QLD's first bar; before that synthetic QLD = 2*r_QQQ - (2-1)*cash_daily - 0.95%/252."""
    n = len(d["adj"])
    r = np.full(n, np.nan)
    r[1:] = d["adj"][1:] / d["adj"][:-1] - 1.0
    rq = np.full(n, np.nan)
    first_real = None
    if qld is not None and len(qld["adj"]):
        qd = qld["dates"].astype("datetime64[D]")
        idx = np.searchsorted(qd, d["dates"].astype("datetime64[D]"), side="right") - 1
        qa = np.where(idx >= 0, qld["adj"][np.clip(idx, 0, None)], np.nan)
        rq[1:] = qa[1:] / qa[:-1] - 1.0
        first_real = P._dstr(qd[0])
    synth = np.isnan(rq) & ~np.isnan(r)
    rq = np.where(synth, QLD_LEV * r - (QLD_LEV - 1.0) * c - QLD_EXPENSE / 252.0, rq)
    return (1 - S1_W_QLD) * r + S1_W_QLD * rq, synth, first_real


# ---------------------------------------------------------------- engine
def _lever(held, ret, c, mdaily):
    """Daily return of exposure `held`: idle part earns cash, borrowed part (held > 1) pays the margin rate."""
    return held * ret + np.maximum(1.0 - held, 0.0) * c - np.maximum(held - 1.0, 0.0) * mdaily


def _run_signal(fn, d):
    out = np.asarray(fn(d), float)
    if out.shape != (len(d["adj"]),):
        raise MTError(f"signal() must return an array of length {len(d['adj'])}")
    if np.isinf(out).any():
        raise MTError("signal() returned infinite values")
    return out


def leak_check(fn, d, e, n_samples=24):
    """Re-run the signal on data truncated at sampled bars; the value at the last bar must equal the full-data value there."""
    n = len(e)
    lo = min(260, n // 3)
    idx = np.unique(np.linspace(lo, n - 2, n_samples).astype(int)) if n > lo + 2 else np.array([], int)
    bad = []
    for i in idx:
        try:
            t = _run_signal(fn, P.slice_series(d, int(i) + 1))[-1]
        except Exception as ex:  # noqa: BLE001
            bad.append({"date": P._dstr(d["dates"][i]), "full": P._py(float(e[i])), "truncated": f"error: {type(ex).__name__}: {ex}"})
            continue
        f = e[i]
        if np.isnan(f) and np.isnan(t):
            continue
        if np.isnan(f) or np.isnan(t) or abs(f - t) > 1e-9:
            bad.append({"date": P._dstr(d["dates"][i]), "full": P._py(float(f)), "truncated": P._py(float(t))})
    return {"ok": not bad, "checked": int(len(idx)), "mismatches": bad[:10]}


def _stats(sl, held, ret, c, strat, turn, dts, mdaily, gross=1.0):
    h, r, cc, s, t = held[sl], ret[sl], c[sl], strat[sl], turn[sl]
    w = float(h.mean()) * gross   # exposure-matched baseline: same average gross exposure, held constantly in the benchmark
    em = _lever(w, r, cc, mdaily)
    ps, pb, pe = P.perf(s, dts[sl], cc), P.perf(r, dts[sl], cc), P.perf(em, dts[sl], cc)
    yrs = len(s) / 252.0
    return {"cagr_pct": ps["cagr_pct"], "vol_pct": ps["vol_pct"], "sharpe": ps["sharpe"], "max_dd_pct": ps["max_dd_pct"],
            "time_in_market_pct": float((h > 0).mean() * 100), "trades_per_year": float((t > 0.02).sum() / yrs),
            "bench_cagr_pct": pb["cagr_pct"], "bench_max_dd_pct": pb["max_dd_pct"],
            "excess_vs_bench_pt": ps["cagr_pct"] - pb["cagr_pct"], "excess_vs_matched_pt": ps["cagr_pct"] - pe["cagr_pct"],
            "from": P._dstr(dts[sl][0]), "to": P._dstr(dts[sl][-1]), "n": int(len(s))}, s, em, cc


def _other_bench(osym, sdates, c, dts, k, m, sym, bq, R, warns, cash):
    """Buy & hold of osym (QQQ / SPY) over the same dates. -> (equity series aligned to sdates, per-period stats dict) or None.
    If osym is the model's own symbol, reuse the existing benchmark. Failure to load adds a warning."""
    if osym == sym:
        r = R
    else:
        try:
            od, _ = load_data(osym, "zero")
        except Exception as ex:  # noqa: BLE001  (network / data failure must not kill the run)
            warns.append(f"{osym} benchmark unavailable ({ex}); comparison skipped")
            return None
        px = np.asarray(od["adj"], float)
        j = np.searchsorted(od["dates"], sdates, side="right") - 1
        if (j < 0).any() or (sdates[0] - od["dates"][j[0]]).astype(int) > 7:
            warns.append(f"{osym} history does not cover the test window; comparison skipped")
            return None
        pp = px[j]
        r = pp[1:] / pp[:-1] - 1.0
    out = {}
    for nm, sl in (("develop", slice(0, k)), ("unseen", slice(k, m)), ("full", slice(0, m))):
        pf = P.perf(r[sl], dts[sl], c[sl])
        out[nm] = {"cagr_pct": pf["cagr_pct"], "max_dd_pct": pf["max_dd_pct"]}
    eqo = bq if osym == sym else np.r_[1.0, np.cumprod(1.0 + r)]
    return eqo, out


def after_tax(dates, p, held, ret, c, mdaily, cost_bps, first):
    """Taxable-account simulation. Rebalances to target exposure each bar at the prior close, average-cost lots with a
    weighted entry date (long-term after 365 days), losses netted and carried, tax paid out of equity each Dec 31.
    -> (equity array aligned to dates[first:], tax paid, unrealized-gain tax if liquidated at the end)."""
    n = len(p)
    day = dates.astype("datetime64[D]").astype(np.int64)
    yr = dates.astype("datetime64[Y]").astype(int) + 1970
    E, u, b, ed = 1.0, 0.0, 0.0, 0.0
    eq = np.empty(n - first)
    ys = yl = cs = cl = 0.0     # year realized ST / LT, carried ST / LT losses
    paid = 0.0
    for i in range(first, n):
        pp = p[i - 1]
        tgt = held[i] * E / pp
        du = tgt - u
        if du < -1e-15:
            sold = -du
            gain = sold * (pp - b)
            if day[i - 1] - ed > 365:
                yl += gain
            else:
                ys += gain
            u = tgt
        elif du > 1e-15:
            nu = u + du
            b = (u * b + du * pp) / nu
            ed = (u * ed + du * day[i - 1]) / nu
            u = nu
        E -= cost_bps / 1e4 * abs(du) * pp
        E *= 1.0 + float(_lever(held[i], ret[i], c[i], mdaily))
        if i < n - 1 and yr[i] != yr[i + 1]:
            s, l = ys + cs, yl + cl
            if s < 0 < l:
                l, s = l + s, 0.0
            elif l < 0 < s:
                s, l = s + l, 0.0
            tax = max(s, 0.0) * TAX_ST + max(l, 0.0) * TAX_LT
            cs, cl = min(s, 0.0), min(l, 0.0)
            ys = yl = 0.0
            E -= tax
            paid += tax
        eq[i - first] = E
    unreal = u * (p[-1] - b)
    s, l = ys + cs, yl + cl
    liq_extra = 0.0
    held_days = day[-1] - ed
    if unreal > 0:
        liq_extra = unreal * (TAX_LT if held_days > 365 else TAX_ST)
    return eq, paid, liq_extra


def _dd(eq):
    return eq / np.maximum.accumulate(eq) - 1.0


def _thin(n, k=1500):
    return np.unique(np.linspace(0, n - 1, k).astype(int)) if n > k else np.arange(n)


def _r(x, k=4):
    return None if x is None or not np.isfinite(x) else round(float(x), k)


def run(model_id, sym=None, start=2000, cost_bps=5.0, cash="tbill", margin_rate=MARGIN_RATE, tax=True, data=None, record=True, qld=None):
    mid, name, fn, dsym, tkey = resolve(model_id)
    sym = (sym or dsym).upper()
    if mid == "s1" and sym != "QQQ":
        raise MTError("model s1 (80% QQQ + 20% QLD) is only defined for QQQ; use s1_qqq for other symbols")
    cash = "tbill" if cash == "tbill" else "zero"
    d, cash_arr = data if data is not None else load_data(sym, cash)
    warns = list(d.get("warnings", []))
    n = len(d["adj"])
    c = np.zeros(n) if cash_arr is None else np.asarray(cash_arr, float)
    if cash != "tbill":
        warns.append("cash earns 0% while out (cash=zero): compare with cash=tbill")
    if cost_bps == 0:
        warns.append("cost 0 bp: not a realistic test")
    mdaily = margin_rate / 252.0
    e_full = _run_signal(fn, d)
    e = np.where(np.isnan(e_full), np.nan, np.clip(e_full, 0.0, CAP))
    if np.nanmax(e_full) > CAP + 1e-9:
        warns.append(f"exposure above {CAP} was clipped")
    ret = np.full(n, np.nan)
    ret[1:] = d["adj"][1:] / d["adj"][:-1] - 1.0
    ret_in, p_in, gross = ret, d["adj"], 1.0      # return / price index of what the strategy holds while IN (s1: the blend)
    if mid == "s1":
        gross = S1_GROSS
        if qld is None:
            try:
                qld = load_qld()
            except MTError as ex:
                qld = None
                warns.append(f"QLD history unavailable ({ex}); QLD is synthetic for the whole period")
        ret_in, synth, real_from = s1_in_return(d, c, qld)
        p_in = np.r_[1.0, np.cumprod(1.0 + np.nan_to_num(ret_in[1:]))]
        if synth.any():
            warns.append(f"SYNTHETIC QLD: {P._dstr(d['dates'][synth][0])} to {P._dstr(d['dates'][synth][-1])} ({int(synth.sum())} bars) uses "
                         f"2*r_QQQ - cash - {QLD_EXPENSE * 100:.2f}%/yr expense, not real QLD prices" + (f"; real QLD from {real_from}" if real_from else ""))
        warns.append("IN return = 0.8*r_QQQ + 0.2*r_QLD rebalanced daily (the live sleeve rebalances less often); OUT = cash")
        warns.append(f"exposure-matched baseline uses the strategy's average gross exposure ({S1_GROSS:.1f} x time-in) in QQQ; benchmark = buy & hold QQQ")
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
    m = n - first
    if m < 500:
        raise MTError(f"only {m} valid bars after warm-up; need >= 500 for a two-stage test")
    turn = np.zeros(n)
    turn[first + 1:] = np.abs(np.diff(held[first:]))
    strat_all = _lever(held, ret_in, c, mdaily) - cost_bps / 1e4 * turn
    dts = d["dates"][first:]
    H, R, C, S, T = held[first:], ret[first:], c[first:], strat_all[first:], turn[first:]
    k = int(round(P.SPLIT * m))
    dev, _, _, _ = _stats(slice(0, k), H, R, C, S, T, dts, mdaily, gross)
    uns, us, ue, uc = _stats(slice(k, m), H, R, C, S, T, dts, mdaily, gross)
    full, _, _, _ = _stats(slice(0, m), H, R, C, S, T, dts, mdaily, gross)
    sdates = np.r_[d["dates"][first - 1], dts]
    bq = np.r_[1.0, np.cumprod(1.0 + R)]
    obs = {}
    for osym in ("QQQ", "SPY"):
        ob = _other_bench(osym, sdates, C, dts, k, m, sym, bq, R, warns, cash)
        if ob is None:
            continue
        obs[osym] = ob
        pre = osym.lower()
        for nm, stt in (("develop", dev), ("unseen", uns), ("full", full)):
            stt[pre + "_cagr_pct"] = ob[1][nm]["cagr_pct"]
            stt[pre + "_max_dd_pct"] = ob[1][nm]["max_dd_pct"]
            stt["excess_vs_" + pre + "_pt"] = stt["cagr_pct"] - ob[1][nm]["cagr_pct"]
    bt = P.boot_compare(us, ue, uc, B=2000, block=21, seed=11)
    p = bt["p"]
    ex = uns["excess_vs_matched_pt"]
    leak = leak_check(fn, d, e)
    unseen_dec = int((T[k:] > 0.02).sum())      # position changes (decisions) in the unseen period
    if mid == "buyhold":
        verdict, reason = "BASELINE", "reference only; nothing to test"
    else:
        sign_ok = dev["excess_vs_matched_pt"] > 0
        why = []
        if ex < P.MIN_EXCESS_PT:
            why.append(f"unseen excess {ex:+.2f} pt/yr < +{P.MIN_EXCESS_PT:.1f}")
        if p >= P.ALPHA:
            why.append(f"p={p:.3f} >= {P.ALPHA}")
        if not sign_ok:
            why.append(f"develop-period excess {dev['excess_vs_matched_pt']:+.2f} pt/yr has the wrong sign")
        if not leak["ok"]:
            why.insert(0, f"LOOK-AHEAD LEAK: signal changed on truncated data at {len(leak['mismatches'])} of {leak['checked']} sampled bars")
        if why and leak["ok"] and unseen_dec < MIN_UNSEEN_DECISIONS and ex > -INCONCLUSIVE_LOSS_PT:
            verdict = "INCONCLUSIVE"
            reason = (f"too few trades to judge: {unseen_dec} position changes in unseen period (need {MIN_UNSEEN_DECISIONS}); "
                      f"unseen excess {ex:+.2f} pt/yr over exposure-matched, p={p:.3f}: no power to confirm or reject")
        elif why:
            verdict, reason = "FAIL", ("no edge: " if leak["ok"] else "") + "; ".join(why)
        else:
            verdict, reason = "PASS", f"unseen excess {ex:+.2f} pt/yr over exposure-matched, p={p:.3f}, develop sign holds"
        if mid == "s1":
            reason += f" (matched baseline: QQQ at {S1_GROSS:.1f} x time-in = {uns['time_in_market_pct'] * S1_GROSS / 100:.2f} avg gross exposure in the unseen period)"
    if not leak["ok"]:
        warns.append("LEAK: the signal uses information from the future; results are meaningless")
    if mid != "buyhold" and unseen_dec < MIN_UNSEEN_DECISIONS:
        warns.append(f"only {unseen_dec} position changes in the unseen period: very low power")
    if uns["n"] < 1000:
        warns.append(f"unseen period is only {uns['n']} bars (<4y): low power")
    # trials ledger: every run of a distinct (model version, symbol, start, cost, cash) is one trial
    if mid != "buyhold" and record:
        P.record_trial({"timestamp": P._now(), "signal": tkey, "symbol": sym, "start": start, "cost_bps": cost_bps, "cash": cash,
                        "unseen_excess_vs_matched_pt": _r(ex, 3), "unseen_sharpe": _r(uns["sharpe"], 3), "p": _r(p, 4), "verdict": verdict})
    ntr = max(P.count_trials(), 1)
    mult = P.multiplicity(p, ntr)
    # series
    eq = np.r_[1.0, np.cumprod(1.0 + S)]
    dd, bdd = _dd(eq), _dd(bq)
    expo = np.r_[H[0], H]
    at = None
    at_eq = None
    if tax:
        ate, paid, liq = after_tax(d["dates"], p_in, held, ret_in, c, mdaily, cost_bps, first)
        at_eq = np.r_[1.0, ate]
        yrs = m / 252.0
        cg = lambda v: (v ** (1.0 / yrs) - 1.0) * 100 if v > 0 else -100.0  # noqa: E731
        g = bq[-1] - 1.0
        span = (dts[-1] - sdates[0]).astype(int)
        btax = max(g, 0.0) * (TAX_LT if span > 365 else TAX_ST)
        at = {"cagr_pct": cg(ate[-1]), "bench_cagr_pct": cg(bq[-1] - btax), "tax_paid_pct_of_final": float(paid / ate[-1] * 100),
              "cagr_if_liquidated_pct": cg(ate[-1] - liq), "method": TAX_METHOD}
        for osym, (eqo, _) in obs.items():   # buy & hold taxed once at the end, same treatment as the bench above
            go = eqo[-1] - 1.0
            at[osym.lower() + "_cagr_pct"] = cg(eqo[-1] - max(go, 0.0) * (TAX_LT if span > 365 else TAX_ST))
    yrs_arr = dts.astype("datetime64[Y]").astype(int) + 1970
    yearly = [{"year": int(y), "strat_pct": float((np.prod(1 + S[yrs_arr == y]) - 1) * 100),
               "bench_pct": float((np.prod(1 + R[yrs_arr == y]) - 1) * 100)} for y in np.unique(yrs_arr)]
    mk = dts.astype("datetime64[M]")
    mths = np.unique(mk)
    monthly = {"months": [str(x) for x in mths], "strat_pct": [_r((np.prod(1 + S[mk == x]) - 1) * 100, 3) for x in mths],
               "bench_pct": [_r((np.prod(1 + R[mk == x]) - 1) * 100, 3) for x in mths]}
    ix = _thin(len(eq))
    sd = [P._dstr(x) for x in sdates[ix]]
    L = lambda a: [_r(v, 5) for v in np.asarray(a)[ix]]  # noqa: E731
    res = {"model": {"id": mid, "name": name}, "sym": sym,
           "window": {"first": P._dstr(dts[0]), "last": P._dstr(dts[-1]), "bars": int(m)},
           "params": {"cost_bps": cost_bps, "cash": cash, "margin_rate": margin_rate, "cap": CAP, "lag": 1, "split": P.SPLIT},
           "series": {"dates": sd, "equity": L(eq), "bench": L(bq), "equity_after_tax": L(at_eq) if at_eq is not None else None,
                      "qqq": L(obs["QQQ"][0]) if "QQQ" in obs else None, "spy": L(obs["SPY"][0]) if "SPY" in obs else None,
                      "drawdown": L(np.asarray(dd) * 100), "bench_drawdown": L(np.asarray(bdd) * 100), "exposure": L(expo)},
           "split_date": P._dstr(dts[k]),
           "stats": {"develop": dev, "unseen": uns, "full": full},
           "monthly": monthly, "after_tax": at, "verdict": verdict, "verdict_reason": reason, "p_value": p,
           "power": {"unseen_decisions": unseen_dec, "min_needed": MIN_UNSEEN_DECISIONS},
           "trials": {"n": ntr, "p_bonferroni": mult["p_bonferroni"]},
           "leak_check": leak, "yearly": yearly, "warnings": warns,
           **P.series_provenance(d), "source": P.series_provenance(d)["source"] + (" + FRED DGS3MO" if cash == "tbill" else ""), "as_of": P._dstr(d["dates"][-1])}
    return P._py(res)


backtest = run
