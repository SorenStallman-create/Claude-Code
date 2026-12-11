#!/usr/bin/env python3
r"""sue_study_long.py - PEAD/SUE backtest: c_sue2 backtest_v2.py re-pointed at the PC price files.

Implements c_sue2/PROTOCOL_v2.md as amended by PROTOCOL_v3_long.md (the v3 file is the lock; its sha256
is logged before any run). Changed from backtest_v2.py: the period windows (DEV 2011-2018, VAL 2019-2022,
SPENT_EXTRA 2023-2026), the price source (out\prices\<TICKER>.csv from mosaic_pc_fetch.py), the trial
count (N = 30 + 6 = 36), and one data QC rule (split-mismatch bars). The trade logic is unchanged.

Usage (PC, Python 3.12, pip install pandas numpy):
    python sue_study_long.py --root "C:\Users\<you>\Desktop\mosaic_fetch" --events "C:\...\events_sue_xbrl.csv"
    python sue_study_long.py --root "..." --events "..." --out "C:\...\out\analysis_sue_v3"
    python sue_study_long.py --root "..." --events "..." --mode v1check     (join check, not a trial)
    python sue_study_long.py --selftest                                       (synthetic data only)
--events defaults to <root>\events_sue_xbrl.csv. Output is ASCII only.
"""

import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import os
import shutil
import sys
import tempfile
from statistics import NormalDist

import numpy as np
import pandas as pd

COST = 0.0032            # micro_small: 30 bp round trip + 2 bp slippage (1 bp/side), protocol v2 section 7
TAX = 0.2975
TERM_PEN = 0.30          # terminal-name penalty (v2 section 6)
HOLDS = (5, 20, 40)
K_SLOTS = 10
SLOT_USD = 2000.0
ACCT_USD = 20000.0
MCAP_MICRO = 300e6
MIN_CUT_N = 100
WINDOWS = {"DEV": (dt.date(2011, 1, 1), dt.date(2018, 12, 31)),          # v3 section 1
           "VAL": (dt.date(2019, 1, 1), dt.date(2022, 12, 31)),
           "SPENT_EXTRA": (dt.date(2023, 1, 1), dt.date(2026, 12, 10))}
LAST_DATE = dt.date(2026, 12, 10)
TERM_ORD = LAST_DATE.toordinal()
N_PRIOR = 30             # v1 24 + v2 6 (v2 section 10)
N_V3_CELLS = 6           # the same six micro_small cells, re-run on the v3 windows (v3 section 9)
N_TRIALS = N_PRIOR + N_V3_CELLS                      # 36
T_STAR = NormalDist().inv_cdf(1 - 0.05 / (2 * N_TRIALS))
SPLIT_JUMP = 0.40        # v3 section 3b (data QC): one-bar close move > 40% ...
SPLIT_ADJ = 0.10         # ... with the adjusted close moving < 10% = unadjusted split
TRADE_COLS = ["sym", "cik", "day0", "E", "X", "H", "conf", "sue", "cut", "mcap", "gross", "net",
              "after_tax", "ex_spy", "ex_qqq", "bench_spy", "bench_qqq", "pen", "adv", "month", "dup_sym_day0"]

RESOLUTIONS = [
    "Events: events_sue_xbrl.csv used as is (v2 rule). 504 (symbol, day0) keys have 765 extra rows with a "
    "different period_end. v2 did not dedupe them and v3 does not either. The count is reported as dup_sym_day0.",
    "Prices: out\\prices\\<TICKER>.csv (Yahoo daily). open, high, low, close and volume are used. adjclose is not used "
    "for returns (price returns, as v2). Bars after 2026-12-10 are dropped.",
    "Benchmark and cost: unchanged from v2 (SPY/QQQ open at E to close at X, no cost; trade cost 32 bp).",
    "Cut: unchanged. The trailing P90 needs 100 events in the prior 365 days, so DEV starts when the cut first exists "
    "(events begin 2010-10-28; the first cut is in mid-2011).",
]


def safe_name(sym):
    """Same file-name rule as mosaic_pc_fetch.py."""
    ok = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")
    s = "".join(c if c in ok else "_" for c in sym)
    if s.upper() in ({"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)}
                     | {"LPT%d" % i for i in range(1, 10)}):
        s = "x_" + s
    return s or "_empty"


def price_path(root, sym):
    return os.path.join(root, "out", "prices", safe_name(sym) + ".csv")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def num(x):
    try:
        v = float(str(x).replace(",", "")) if x is not None and str(x).strip() != "" else float("nan")
    except ValueError:
        v = float("nan")
    return v


def parse_date(s):
    try:
        return dt.date.fromisoformat(str(s).strip()[:10])
    except ValueError:
        return None


def weekdays(a, b):
    out = []
    d = a
    while d <= b:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def load_events(path):
    ev, blank = [], 0
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if not (r["sue"] or "").strip():
                blank += 1
                continue
            ev.append(dict(sym=r["symbol"].strip().upper(), cik=r["cik"], day0=dt.date.fromisoformat(r["day0_filed"]),
                           sue=float(r["sue"]), sh=float(r["shares_out"]) if r["shares_out"] else None))
    ev.sort(key=lambda e: (e["day0"], e["sym"]))
    return ev, blank


def read_symbol(path):
    """Daily bars up to LAST_DATE, one row per date (last row wins), sorted by date."""
    by_day = {}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            d = parse_date(r.get("date"))
            if d is None or d > LAST_DATE:
                continue
            by_day[d.toordinal()] = (num(r.get("open")), num(r.get("high")), num(r.get("low")),
                                     num(r.get("close")), num(r.get("adjclose")), num(r.get("volume")))
    if not by_day:
        return None
    ks = sorted(by_day)
    arr = np.array([by_day[k] for k in ks], dtype=float)
    return dict(ord=np.array(ks, dtype=np.int64), o=arr[:, 0], h=arr[:, 1], l=arr[:, 2],
                c=arr[:, 3], adj=arr[:, 4], v=arr[:, 5])


def load_prices_pc(root, syms):
    px, missing = {}, []
    for s in sorted(syms):
        p = price_path(root, s)
        d = read_symbol(p) if os.path.exists(p) else None
        if d is None:
            missing.append(s)
            continue
        px[s] = d
    return px, missing


def clean_nonpositive(s):
    # v2 section 3: non-positive or missing OHLC -> NaN
    for k in ("o", "h", "l", "c"):
        with np.errstate(invalid="ignore"):
            s[k] = np.where(s[k] > 0, s[k], np.nan)
    return s


def apply_glitch(s):
    # v2 section 3: a > 50% spike that reverts to within 25% of the pre-spike close on the next bar
    c = s["c"]
    n = len(c)
    m = np.zeros(n, bool)
    if n >= 3:
        with np.errstate(all="ignore"):
            r_t = c[1:n - 1] / c[0:n - 2] - 1.0
            rev = c[2:n] / c[0:n - 2] - 1.0
            m[1:n - 1] = (np.abs(r_t) > 0.5) & (np.abs(rev) < 0.25)
    for k in ("o", "h", "l", "c"):
        s[k] = np.where(m, np.nan, s[k])
    s["n_glitch"] = int(m.sum())
    return s


def split_flags(s):
    """v3 section 3b (data QC, not a trade rule): bar t is flagged when the close moves > 40% but the
    adjusted close moves < 10%. That pattern is an unadjusted split. Trades whose hold contains a flag are dropped."""
    c, a = s["c"], s["adj"]
    n = len(c)
    m = np.zeros(n, bool)
    if n >= 2:
        with np.errstate(all="ignore"):
            rc = c[1:] / c[:-1] - 1.0
            ra = a[1:] / a[:-1] - 1.0
            m[1:] = (np.abs(rc) > SPLIT_JUMP) & (np.abs(ra) < SPLIT_ADJ)
    s["split_flag"] = m
    s["n_split"] = int(m.sum())
    return s


def truncate(s, start_ord):
    k = int(np.searchsorted(s["ord"], start_ord, side="left"))
    return {kk: (vv[k:] if isinstance(vv, np.ndarray) else vv) for kk, vv in s.items()}


def trailing_cuts(events):
    # v2 section 4: P90 (numpy linear) of SUE over events with day0 in [day0-365, day0-1]; needs >= 100
    days = np.array([e["day0"].toordinal() for e in events], dtype=np.int64)
    sues = np.array([e["sue"] for e in events], dtype=float)
    cuts = [None] * len(events)
    for i in range(len(events)):
        d = days[i]
        lo = int(np.searchsorted(days, d - 365, side="left"))
        hi = int(np.searchsorted(days, d, side="left"))
        if hi - lo >= MIN_CUT_N:
            cuts[i] = float(np.percentile(sues[lo:hi], 90))
    return cuts


def monthly_cuts(events):
    # v1 rule, used only in mode v1check
    grp = collections.defaultdict(list)
    for e in events:
        grp[(e["day0"].year, e["day0"].month)].append(e["sue"])
    return {k: float(np.percentile(v, 90)) for k, v in grp.items() if len(v) >= 10}


def bench_ret(b, dE, dX):
    bi = int(np.searchsorted(b["ord"], dE, side="right")) - 1
    bx = int(np.searchsorted(b["ord"], dX, side="right")) - 1
    if bi < 0 or bx < 0:
        return None
    o = b["o"][bi]
    c = b["c"][bx]
    if not (np.isfinite(o) and np.isfinite(c)) or o <= 0:
        return None
    return float(c / o - 1.0)


def build_trades(events, cuts, px, mode):
    spy, qqq = px["SPY"], px["QQQ"]
    mcut = monthly_cuts(events) if mode == "v1check" else None
    drops = collections.Counter()
    funnel = collections.Counter()
    recs = []
    dup_count = collections.Counter((e["sym"], e["day0"]) for e in events)
    for i, e in enumerate(events):
        d0 = e["day0"]
        if mode == "v3":
            if not any(a <= d0 <= b for a, b in WINDOWS.values()):
                continue
            cut = cuts[i]
            if cut is None:
                drops["cut_insufficient_events"] += 1
                continue
        else:
            if d0 < dt.date(2024, 1, 2):
                continue
            cut = mcut.get((d0.year, d0.month))
            if cut is None:
                drops["v1_month_lt10"] += 1
                continue
        s = px.get(e["sym"])
        if s is None:
            drops["no_price_series"] += 1
            continue
        dord = s["ord"]
        n = len(dord)
        c = s["c"]
        v = s["v"]
        i0 = int(np.searchsorted(dord, d0.toordinal(), side="right")) - 1
        if i0 < 3:
            drops["i0_lt3"] += 1
            continue
        E = i0 + 1
        if E >= n:
            drops["entry_beyond_last_bar"] += 1
            continue
        oE = s["o"][E]
        if not (np.isfinite(oE) and oE > 0):
            drops["entry_open_nan"] += 1
            continue
        if mode == "v3" and oE < 2.0:
            drops["entry_price_lt_2"] += 1
            continue
        if e["sh"] is None or e["sh"] <= 0:
            drops["no_shares"] += 1
            continue
        mcap = e["sh"] * oE
        stratum = "micro_small" if mcap < MCAP_MICRO else ("small_mid" if mcap < 2e9 else "mid_large")
        funnel["in_scope_" + stratum] += 1
        if stratum != "micro_small":
            continue
        if e["sue"] < cut:
            continue
        funnel["topdecile_micro_with_prices"] += 1
        with np.errstate(all="ignore"):
            car = float(c[i0] / c[i0 - 3] - 1.0)
        conf = bool(car > 0)
        lo = max(0, i0 - 19)
        dv = c[lo:i0 + 1] * v[lo:i0 + 1]
        adv = float(np.nanmedian(dv)) if np.isfinite(dv).sum() >= 5 else float("nan")
        dE = int(dord[E])
        dup = int(dup_count[(e["sym"], d0)] > 1)
        for H in HOLDS:
            X = E + H - 1
            pen = False
            if X <= n - 1:
                if not np.isfinite(c[X]):
                    drops["exit_close_nan_H%d" % H] += 1
                    continue
                exit_px = float(c[X])
                dX = int(dord[X])
                xi = X
            else:
                if mode == "v1check":
                    drops["v1_beyond_end_H%d" % H] += 1
                    continue
                fin = np.where(np.isfinite(c))[0]
                if dord[-1] < TERM_ORD and len(fin):
                    j = int(fin[-1])
                    exit_px = (1 - TERM_PEN) * float(c[j])
                    dX = int(dord[j])
                    pen = True
                    xi = j
                else:
                    drops["not_matured_H%d" % H] += 1
                    continue
            if mode == "v3" and s["split_flag"][E + 1:xi + 1].any():
                drops["split_mismatch_H%d" % H] += 1
                continue
            rs = bench_ret(spy, dE, dX)
            rq = bench_ret(qqq, dE, dX)
            if rs is None or rq is None:
                drops["bench_missing_H%d" % H] += 1
                continue
            gross = exit_px / float(oE) - 1.0
            net = gross - COST
            recs.append(dict(sym=e["sym"], cik=e["cik"], day0=d0.isoformat(), E=dt.date.fromordinal(dE).isoformat(),
                             X=dt.date.fromordinal(dX).isoformat(), H=H, conf=conf, sue=e["sue"], cut=cut,
                             mcap=mcap, gross=gross, net=net, after_tax=net - TAX * max(net, 0.0),
                             ex_spy=net - rs, ex_qqq=net - rq, bench_spy=rs, bench_qqq=rq, pen=pen, adv=adv,
                             month=d0.strftime("%Y-%m"), dup_sym_day0=dup))
    return pd.DataFrame(recs, columns=TRADE_COLS), drops, funnel


def month_t(df, col):
    g = df.groupby("month")[col].mean()
    M = len(g)
    if M < 2:
        return float("nan")
    sd = float(g.std(ddof=1))
    return float(g.mean() / (sd / np.sqrt(M))) if sd > 0 else float("nan")


def cell_stats(tr):
    if len(tr) == 0:
        return {"n": 0}
    mm = tr.groupby("month")["net"].mean().values
    eq = np.cumprod(1 + mm)
    peak = np.maximum.accumulate(eq)
    return dict(n=int(len(tr)), months=int(tr["month"].nunique()),
                mean_gross_pct=round(100 * float(tr.gross.mean()), 3),
                mean_net_pct=round(100 * float(tr.net.mean()), 3),
                mean_after_tax_pct=round(100 * float(tr.after_tax.mean()), 3),
                hit=round(float((tr.net > 0).mean()), 3),
                ex_spy_pct=round(100 * float(tr.ex_spy.mean()), 3), t_spy=round(month_t(tr, "ex_spy"), 3),
                ex_qqq_pct=round(100 * float(tr.ex_qqq.mean()), 3), t_qqq=round(month_t(tr, "ex_qqq"), 3),
                maxdd_monthly_cohorts_pct=round(100 * float(np.min(eq / peak - 1)), 2),
                penalised=int(tr.pen.sum()), dup_sym_day0=int(tr.dup_sym_day0.sum()),
                median_adv_usd=round(float(np.nanmedian(tr.adv)), 0))


def account(tr, spy, qqq):
    # v2 section 9: 10 slots x $2,000, first come by E (ties: SUE desc, symbol); duplicate check first
    if len(tr) == 0:
        return {"n_accepted": 0}
    rows = tr.to_dict("records")
    rows.sort(key=lambda t: (t["E"], -t["sue"], t["sym"]))
    open_pos = []
    acc = []
    rej_dup = 0
    rej_cap = 0
    for t in rows:
        open_pos = [p for p in open_pos if p[0] >= t["E"]]
        if any(p[1] == t["sym"] for p in open_pos):
            rej_dup += 1
            continue
        if len(open_pos) >= K_SLOTS:
            rej_cap += 1
            continue
        open_pos.append((t["X"], t["sym"]))
        acc.append(t)
    A = pd.DataFrame(acc)
    minE = min(A["E"])
    maxX = max(A["X"])
    d_minE = dt.date.fromisoformat(minE)
    d_maxX = dt.date.fromisoformat(maxX)
    W = (d_maxX - d_minE).days / 365.25
    pnl = SLOT_USD * A["net"].to_numpy()
    pnl_at = SLOT_USD * A["after_tax"].to_numpy()
    A["pnl"] = pnl
    annual_usd = float(pnl.sum()) / W
    annual_pct = 100 * annual_usd / ACCT_USD
    at_pct = 100 * float(pnl_at.sum()) / W / ACCT_USD
    spy_tot = bench_ret(spy, d_minE.toordinal(), d_maxX.toordinal())
    qqq_tot = bench_ret(qqq, d_minE.toordinal(), d_maxX.toordinal())
    spy_ann = 100 * spy_tot / W
    qqq_ann = 100 * qqq_tot / W
    wk = A.assign(wk=[dt.date.fromisoformat(x).isocalendar()[:2] for x in A["X"]]).groupby("wk")["pnl"].sum().sort_index()
    eq = ACCT_USD + np.concatenate([[0.0], np.cumsum(wk.values)])
    mdd = 100 * float(np.min(eq / np.maximum.accumulate(eq) - 1))
    return dict(n_accepted=int(len(A)), rej_duplicate=rej_dup, rej_capacity=rej_cap,
                first_entry=minE, last_exit=maxX, years=round(W, 3),
                annual_usd=round(annual_usd, 1), weekly_usd_per_20k=round(annual_usd / 52.18, 2),
                annual_pct_pre_tax=round(annual_pct, 2), annual_pct_after_tax=round(at_pct, 2),
                spy_annual_pct=round(spy_ann, 2), qqq_annual_pct=round(qqq_ann, 2),
                alpha_vs_spy_pt=round(annual_pct - spy_ann, 2), alpha_vs_qqq_pt=round(annual_pct - qqq_ann, 2),
                alpha_vs_better_pt=round(annual_pct - max(spy_ann, qqq_ann), 2),
                maxdd_weekly_pct=round(mdd, 2), hit_accepted=round(float((A["net"] > 0).mean()), 3),
                mean_net_accepted_pct=round(100 * float(A["net"].mean()), 3),
                penalised_accepted=int(A["pen"].sum()),
                median_adv_usd=round(float(np.nanmedian(A["adv"])), 0),
                p10_adv_usd=round(float(np.nanpercentile(A["adv"], 10)), 0))


def verdict(res):
    # v2 section 11 (unchanged rules), on the primary cells H=20, confirm off/on
    out = {}
    for cname in ("H20_confirm_off", "H20_confirm_on"):
        V = res["VAL"][cname]
        D = res["DEV"][cname]
        S = res["SPENT_EXTRA"][cname]
        vs, ds, ss = V["stats"], D["stats"], S["stats"]
        va, sa = V["account"], S["account"]
        edge = (va.get("alpha_vs_better_pt", -1e9) >= 5.0 and vs.get("t_spy", 0) >= T_STAR
                and vs.get("t_qqq", 0) >= T_STAR
                and ds.get("ex_spy_pct", -1) > 0 and ds.get("ex_qqq_pct", -1) > 0
                and sa.get("alpha_vs_better_pt", -1e9) >= 0)

        def lead_ok(st):
            return (st.get("ex_spy_pct", -1) > 0 and st.get("ex_qqq_pct", -1) > 0
                    and st.get("t_spy", 0) >= 2 and st.get("t_qqq", 0) >= 2)
        lead = (not edge) and (lead_ok(vs) or lead_ok(ds))
        out[cname] = "EDGE" if edge else ("LEAD" if lead else "NONE")
    order = {"EDGE": 2, "LEAD": 1, "NONE": 0}
    out["overall"] = max([out["H20_confirm_off"], out["H20_confirm_on"]], key=lambda x: order[x])
    out["T_STAR"] = round(T_STAR, 4)
    out["N_TRIALS"] = N_TRIALS
    return out


def run(root, events_path, out_dir, mode):
    events, blank = load_events(events_path)
    syms = {e["sym"] for e in events} | {"SPY", "QQQ"}
    px, missing = load_prices_pc(root, syms)
    os.makedirs(out_dir, exist_ok=True)
    base = {"protocol": "PROTOCOL_v3_long.md (amends c_sue2 PROTOCOL_v2.md)", "mode": mode,
            "N_TRIALS": N_TRIALS, "N_PRIOR": N_PRIOR, "N_V3_CELLS": N_V3_CELLS, "T_STAR": round(T_STAR, 4),
            "windows": {k: [a.isoformat(), b.isoformat()] for k, (a, b) in WINDOWS.items()},
            "events_rows": len(events), "events_sue_blank_dropped": blank,
            "price_files_missing": len(missing), "missing_symbols_first20": missing[:20],
            "sha256": {"events": sha256_file(events_path), "script": sha256_file(os.path.abspath(__file__))},
            "resolutions": RESOLUTIONS}
    if "SPY" not in px or "QQQ" not in px:
        res = dict(base, verdict="NOT TESTED", reason="SPY or QQQ price file missing")
        with open(os.path.join(out_dir, "v3_results.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, default=str)
        return res, pd.DataFrame(columns=TRADE_COLS)
    if mode == "v1check":
        for k in list(px.keys()):
            px[k] = split_flags(px[k])
        start = dt.date(2024, 1, 2).toordinal()
        pxt = {k: truncate(px[k], start) for k in px}
        trades, drops, funnel = build_trades(events, None, pxt, "v1check")
        t = trades[trades["H"] == 20] if len(trades) else trades
        res = dict(base, all_micro_H20=cell_stats(t), drops=dict(drops), funnel=dict(funnel))
        with open(os.path.join(out_dir, "v1check_results.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, default=str)
        return res, trades
    for k in list(px.keys()):
        px[k] = split_flags(apply_glitch(clean_nonpositive(px[k])))
    glitch_total = int(sum(px[k]["n_glitch"] for k in px))
    split_total = int(sum(px[k]["n_split"] for k in px))
    cuts = trailing_cuts(events)
    trades, drops, funnel = build_trades(events, cuts, px, "v3")
    res = dict(base)
    for w, (a, b) in WINDOWS.items():
        res[w] = {}
        tw = trades[(trades["day0"] >= a.isoformat()) & (trades["day0"] <= b.isoformat())]
        for H in HOLDS:
            for conf in (False, True):
                cname = "H%d_confirm_%s" % (H, "on" if conf else "off")
                tc = tw[tw["H"] == H]
                if conf:
                    tc = tc[tc["conf"].astype(bool)]
                res[w][cname] = dict(stats=cell_stats(tc), account=account(tc, px["SPY"], px["QQQ"]))
    res["verdict"] = verdict(res)
    res["glitch_bars_removed"] = glitch_total
    res["split_mismatch_bars_flagged"] = split_total
    res["funnel"] = dict(funnel)
    res["drops"] = dict(drops)
    trades.to_csv(os.path.join(out_dir, "v3_trades.csv"), index=False)
    with open(os.path.join(out_dir, "v3_results.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1, default=str)
    return res, trades


def print_summary(res):
    if res.get("verdict") == "NOT TESTED" and "reason" in res:
        print("NOT TESTED: %s" % res["reason"])
        return
    if res.get("mode") == "v1check":
        print("v1check (join check, not a trial): all micro_small H20 %s" % res["all_micro_H20"])
        return
    print("sue_study_long | N_trials %d | T* (two-sided, Bonferroni) = %.3f | events %d (blank SUE dropped %d)"
          % (res["N_TRIALS"], res["T_STAR"], res["events_rows"], res["events_sue_blank_dropped"]))
    print("%-12s %-18s %6s %9s %9s %9s %9s %8s %8s" % ("window", "cell", "n", "net%", "ex_spy%", "t_spy",
                                                       "ex_qqq%", "t_qqq", "acct_alpha"))
    for w in ("DEV", "VAL", "SPENT_EXTRA"):
        label = w if w != "SPENT_EXTRA" else "SPENT*"
        for cname in ("H20_confirm_off", "H20_confirm_on"):
            st = res[w][cname]["stats"]
            acc = res[w][cname]["account"]
            print("%-12s %-18s %6s %9s %9s %9s %9s %8s %8s" % (label, cname, st.get("n", 0), st.get("mean_net_pct"),
                                                             st.get("ex_spy_pct"), st.get("t_spy"),
                                                             st.get("ex_qqq_pct"), st.get("t_qqq"),
                                                             acc.get("alpha_vs_better_pt")))
    print("* SPENT_EXTRA is an extra look only, not validation.")
    print("VERDICT (primary H20): confirm_off=%s confirm_on=%s overall=%s"
          % (res["verdict"]["H20_confirm_off"], res["verdict"]["H20_confirm_on"], res["verdict"]["overall"]))
    print("funnel: %s | drops: %s" % (res["funnel"], res["drops"]))


# ----------------------------------------------------------------- selftest (synthetic data only)

def make_synthetic(root, seed=20261211):
    import random
    rng = random.Random(seed)
    days = weekdays(dt.date(2009, 6, 1), LAST_DATE)
    os.makedirs(os.path.join(root, "out", "prices"), exist_ok=True)
    syms = ["S%02d" % i for i in range(60)] + ["ZZZ"]

    def write(sym, flat=False, last=None):
        p = 10.0
        rows = []
        for d in days:
            if last is not None and d > last:
                break
            if flat:
                o = c = 10.0
            else:
                o = p * (1 + rng.gauss(0, 0.005))
                c = max(o * (1 + rng.gauss(0, 0.02)), 0.05)
            rows.append([d.isoformat(), round(o, 4), round(max(o, c) * 1.01, 4), round(min(o, c) * 0.99, 4),
                         round(c, 4), round(c, 4), int(1e6 * rng.uniform(0.5, 2))])
            p = c
        with open(price_path(root, sym), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["date", "open", "high", "low", "close", "adjclose", "volume"])
            w.writerows(rows)

    for s in syms:
        if s == "ZZZ":
            write(s, flat=True, last=dt.date(2019, 6, 28))
        else:
            write(s)
    write("SPY")
    write("QQQ")
    ev_rows = []
    for si, s in enumerate(syms[:-1]):
        for k in range(64):
            d0 = dt.date(2010, 11, 1) + dt.timedelta(days=91 * k)
            if d0 > dt.date(2026, 11, 30):
                break
            sh = "" if rng.random() < 0.05 else "%d" % int(rng.uniform(5e6, 60e6))
            ev_rows.append([s, str(1000 + si), "x", "nasdaq", "", d0.isoformat(), "", "", "", "%.4f" % rng.gauss(0, 1), "", sh])
    ev_rows.append(["ZZZ", "9999", "x", "nasdaq", "", "2019-06-10", "", "", "", "10.0", "", "10000000"])
    path = os.path.join(root, "events_sue_xbrl.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "cik", "stratum", "exchange", "period_end", "day0_filed", "eps_metric", "eps",
                    "eps_lag", "sue", "n_diffs", "shares_out"])
        w.writerows(ev_rows)
    return path


def selftest():
    from statistics import NormalDist as ND
    tmp = tempfile.mkdtemp(prefix="sue_selftest_")
    try:
        ev_path = make_synthetic(tmp)
        out_dir = os.path.join(tmp, "out", "analysis_sue_v3")
        res, trades = run(tmp, ev_path, out_dir, "v3")
        assert res["N_TRIALS"] == 36 and abs(res["T_STAR"] - ND().inv_cdf(1 - 0.05 / 72)) < 1e-3, res["T_STAR"]
        assert res["verdict"]["overall"] in ("EDGE", "LEAD", "NONE"), res["verdict"]
        assert len(trades) > 0
        days = pd.to_datetime(trades["day0"]).dt.date
        inwin = [any(a <= d <= b for a, b in WINDOWS.values()) for d in days]
        assert all(inwin), "trade outside v3 windows"
        assert (days >= dt.date(2011, 1, 1)).all()
        assert res["DEV"]["H20_confirm_off"]["stats"]["n"] > 0 and res["VAL"]["H20_confirm_off"]["stats"]["n"] > 0
        zz = trades[(trades["sym"] == "ZZZ") & (trades["H"] == 20)]
        assert len(zz) == 1 and bool(zz["pen"].iloc[0]), zz
        # independent recomputation of a few trades straight from the CSV files
        checked = 0
        for _, t in trades.head(40).iterrows():
            if t["sym"] == "ZZZ":
                continue
            rows = list(csv.DictReader(open(price_path(tmp, t["sym"]), newline="", encoding="utf-8")))
            dates = [r["date"] for r in rows]
            i0 = max(i for i, d in enumerate(dates) if d <= t["day0"])
            E_i = i0 + 1
            assert dates[E_i] == t["E"], (t["sym"], dates[E_i], t["E"])
            X_i = E_i + int(t["H"]) - 1
            assert dates[X_i] == t["X"]
            gross = float(rows[X_i]["close"]) / float(rows[E_i]["open"]) - 1.0
            assert abs(gross - t["gross"]) < 1e-9, (gross, t["gross"])
            assert abs(t["net"] - (t["gross"] - 0.0032)) < 1e-12
            checked += 1
            if checked >= 5:
                break
        assert checked >= 3
        # penalised ZZZ exit = 0.7 x last close
        rowsz = list(csv.DictReader(open(price_path(tmp, "ZZZ"), newline="", encoding="utf-8")))
        last_close = float(rowsz[-1]["close"])
        assert abs(zz["gross"].iloc[0] - (0.7 * last_close / 10.0 - 1.0)) < 1e-9, (zz["gross"].iloc[0], last_close)
        assert os.path.exists(os.path.join(out_dir, "v3_results.json"))
        assert os.path.exists(os.path.join(out_dir, "v3_trades.csv"))
        res1, _ = run(tmp, ev_path, out_dir, "v1check")
        assert "all_micro_H20" in res1
        print("selftest OK (synthetic data only: %d v3 trades, %d micro_small H20 in DEV+VAL)"
              % (len(trades), int(((trades["H"] == 20)).sum())))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="c_sue2 backtest_v2 re-pointed at the PC prices (protocol v3_long).")
    ap.add_argument("--root", help=r"folder holding out\prices and universe_1500.json, e.g. Desktop\mosaic_fetch")
    ap.add_argument("--events", help=r"events_sue_xbrl.csv (default: <root>\events_sue_xbrl.csv)")
    ap.add_argument("--out", help=r"output folder (default <root>\out\analysis_sue_v3)")
    ap.add_argument("--mode", choices=["v3", "v1check"], default="v3")
    ap.add_argument("--selftest", action="store_true", help="synthetic data only")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.root:
        ap.error("--root is required")
    ev = a.events or os.path.join(a.root, "events_sue_xbrl.csv")
    if not os.path.exists(ev):
        print("Cannot find the events file: %s" % ev)
        return 1
    out_dir = a.out or os.path.join(a.root, "out", "analysis_sue_v3")
    res, _ = run(a.root, ev, out_dir, a.mode)
    print_summary(res)
    print("written: %s" % out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
