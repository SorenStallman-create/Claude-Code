#!/usr/bin/env python3
r"""insider_study.py - a_insider cluster-buy study, implementing a_insider/PROTOCOL.md (locked).

PROTOCOL sha256 51e62c7b60ef9d4f205fe9c7394b72eb7175f87673bf55e0bd4dd8cf2e6df2cc (a_insider/LOCKLOG.txt).
The protocol's rules are not changed here. Where the protocol is silent, or the inputs differ from it,
the choice made is written to results.json under "resolutions", and limits under "caveats".

Run on the PC (Python 3.12, with numpy: pip install numpy):
    python insider_study.py --root "C:\Users\<you>\Desktop\mosaic_fetch"
    python insider_study.py --selftest        (synthetic data in a temp folder, no real files read)

Reads under --root:  out\form4\insider_P.csv, out\prices\<TICKER>.csv (incl. SPY, QQQ), universe_1500.json
Writes under --out (default out\analysis_insider): results.json, insider_trades.csv
Output is ASCII only so the Windows console cannot fail on it.
"""

import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from statistics import NormalDist

import numpy as np

PROTOCOL_SHA256 = "51e62c7b60ef9d4f205fe9c7394b72eb7175f87673bf55e0bd4dd8cf2e6df2cc"
DATA_END = dt.date(2026, 12, 10)          # last common trading date used by the sibling protocols
MASTER_START = dt.date(2009, 11, 1)       # calendar start (lookback for the 20-day dollar volume)
SPLITS = [("DEV", dt.date(2010, 1, 1), dt.date(2018, 12, 31)),
          ("VAL", dt.date(2019, 1, 1), dt.date(2022, 12, 31)),
          ("SPENT_EXTRA", dt.date(2023, 1, 1), DATA_END)]
CLUSTER_DAYS = 13          # buys with transaction date in [D-13, D]
MIN_GROUPS = 3             # distinct insider groups
LOCKOUT_DAYS = 60          # one trigger per issuer per 60 calendar days
MIN_CLUSTER_USD = 100000.0
MIN_PRICE = 2.0
HOLDS = (5, 10, 20)
PRIMARY_H = 20
ACCT_USD = 20000.0
SLOT_USD = 2000.0         # brief: "weekly $ on $20k with max 10 concurrent slots"
K_SLOTS = 10
TAX = 0.2975
SLIP_RT = 0.0002           # 1 bp per side, 2 bp round trip
RT_COST = {"micro": 0.0030, "small": 0.0030, "mid": 0.0010, "large": 0.0010}   # protocol 4
UNKNOWN_RT = 0.0030        # size unknown: reported separately, charged the 30 bp rate
N_TRIALS = 4               # H5, H10, H20 (3) + 10b5-1 sensitivity (1); count at lock was 0
BONF_P = 0.05 / N_TRIALS   # protocol 8: threshold 0.05 / N (applied two-sided)
T_BONF = NormalDist().inv_cdf(1.0 - BONF_P / 2.0)
TARGET_PT = 5.0            # pct points per year, net, pre-tax, vs max(SPY, QQQ)
T_EDGE = 2.0
T_LEAD = 1.5
JUMP_CLOSE = 0.40          # data QC (not a trade rule): a one-day close move above 40% ...
JUMP_ADJ = 0.10            # ... while the adjusted close moves less than 10% = unadjusted split
BUCKETS = ("micro", "small", "mid", "large")
FORM4_COLS = ["filing_date", "issuer_cik", "ticker", "insider_cik", "shares", "price",
              "tx_date", "plan_10b5_1", "accession"]
TRADE_COLS = ["run", "cik", "ticker", "D", "E", "X", "H", "split", "groups", "cluster_usd", "stratum",
              "mcap_now", "cost", "gross", "net", "after_tax", "b1", "ex_b1", "spy", "qqq", "ex_spy",
              "ex_qqq", "adv20"]
SAFE_CHARS = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.")
RESERVED = ({"CON", "PRN", "AUX", "NUL"} | {"COM%d" % i for i in range(1, 10)}
            | {"LPT%d" % i for i in range(1, 10)})

RESOLUTIONS = [
    "Size: universe_1500.json mcap_now (current, not point-in-time) with protocol 2 cut-offs "
    "(micro <300M, small 300M-2B, mid 2B-10B, large >10B). Shares outstanding from companyfacts is not "
    "on the PC, so the protocol 2 point-in-time market cap is not used.",
    "Costs: protocol 4 charges micro and small (under 2B) 30 bp round trip, mid and large 10 bp, plus 2 bp "
    "slippage. The brief's 'micro/small (<$300M)' is read as the protocol's buckets (the locked protocol governs).",
    "Exit: X = E + H - 1 (H trading-day bars counting the entry day), as c_sue2 PROTOCOL_v2 section 4.",
    "Calendar: SPY trading days. E = first SPY trading day strictly after D. A missing ticker open on E or "
    "close on X drops that trade (counted).",
    "Trigger-day price (protocol 3) = close of the last trading day on or before D.",
    "Filter order as written in protocol 3: trigger, then 60-day lockout (applies to triggers), then $100k, "
    "then $2. A trigger less than 60 days after the last kept trigger is dropped; exactly 60 days is kept.",
    "Splits are assigned by trigger date D (signal date), not by entry or exit date.",
    "DEV starts 2010-01-01 (brief). Protocol 6 says 2009, but the Form 4 fetch starts 2010-01-01, so 2009 is not available.",
    "Verdict t-stat = protocol 7 per-trade t vs B1, mean/(sd/sqrt n). Month-clustered t (asked for in the brief) "
    "is reported as supplementary only, because the locked protocol does not use it.",
    "Bonferroni: two-sided p < 0.05/N with N=4. For VAL this needs |t| >= 2.50, which makes the EDGE t>=2.0 rule not binding.",
    "Account view: 10 slots of $2,000 (brief: max 10 concurrent slots). First come by entry E, ties by cluster $ "
    "then ticker. Issuer already held is rejected first. Annualised over the split window (calendar days/365.25), "
    "benchmarks over the same split window. Uncapped per-event $20k figures are shown beside it.",
    "Equal-weighted running portfolio drawdown: cumulative $ on $20k per trade sorted by exit date, as % of $20k.",
    "10b5-1 sensitivity: plan-footnoted buys are removed before cluster formation. H=20 only (one trial).",
    "Data hygiene (not in the locked protocol): non-positive OHLC treated as missing; exact duplicate CSV rows "
    "removed; trades whose hold contains a split-mismatch bar are dropped and counted. Zero expected if the "
    "Yahoo OHLC is split-adjusted.",
    "Benchmark B1: universe names only (no SPY or QQQ), mean of close(X)/open(E)-1, names with no bar on those dates "
    "dropped. Benchmarks carry no cost (as c_sue2), so excess is net of cost against a gross benchmark.",
    "Events with no price file are dropped (funnel no_price_file). Coverage is universe_1500 names only.",
]

CAVEATS = [
    "Coverage and survivorship: prices exist only for universe_1500 (current listings). Insider buys in names "
    "delisted or acquired since 2010 cannot be priced and are dropped. This biases results upward. Read funnel.no_price_file.",
    "Size strata use today's market cap, not market cap at entry. This changes only the cost (10 vs 30 bp) and the "
    "B1 pool, not which events are selected. Names that grew are charged too little cost.",
    "B1 is the equal-weight mean of current universe names in the bucket, not of all listed stocks.",
    "Form 4 tickers are matched to today's Yahoo symbols. Ticker reuse or renames can attach another company's prices.",
    "Dates are EDGAR file_date (filing day), not acceptance time. Protocol 10 says the same-day rule is conservative to one trading day.",
    "Price returns only (dividends excluded). No glitch filter, because the locked protocol has none. Check the split-mismatch count.",
    "SPENT_EXTRA (2023-26) is an extra look only and is not used in the verdict.",
]


# ----------------------------------------------------------------- helpers

def safe_name(sym):
    """Same file-name rule as mosaic_pc_fetch.py."""
    s = "".join(c if c in SAFE_CHARS else "_" for c in sym)
    if s.upper() in RESERVED:
        s = "x_" + s
    return s or "_empty"


def price_path(root, sym):
    return os.path.join(root, "out", "prices", safe_name(sym) + ".csv")


def ticker_candidates(tk):
    t = (tk or "").strip().upper()
    out = []
    for c in (t, t.replace("/", "."), t.replace(".", "-"), t.replace("/", "-")):
        if c and c not in out:
            out.append(c)
    return out


def parse_date(s):
    if s is None:
        return None
    s = str(s).strip()[:10]
    if not s:
        return None
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        return None


def to_float(s):
    if s is None:
        return None
    s = str(s).strip().replace(",", "")
    if not s:
        return None
    try:
        x = float(s)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def pos(x):
    """Non-positive or missing price becomes NaN."""
    return x if (x is not None and x > 0) else float("nan")


def bucket_of(mcap):
    if mcap is None or not mcap > 0:
        return None
    if mcap < 300e6:
        return "micro"
    if mcap < 2e9:
        return "small"
    if mcap <= 10e9:
        return "mid"
    return "large"


def split_of(d):
    for name, a, b in SPLITS:
        if a <= d <= b:
            return name
    return None


def fnum(x):
    return float("nan") if x is None else float(x)


def pct(x):
    return None if (x is None or not math.isfinite(float(x))) else round(100.0 * float(x), 4)


def clean(o):
    """JSON-safe copy: NaN/inf -> None, numpy scalars -> python, dates -> ISO strings."""
    if isinstance(o, dict):
        return {str(k): clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, np.generic):
        o = o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if isinstance(o, dt.date):
        return o.isoformat()
    return o


def weekdays(a, b):
    out = []
    d = a
    while d <= b:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


# ----------------------------------------------------------------- loading

def load_universe(root):
    with open(os.path.join(root, "universe_1500.json"), encoding="utf-8") as f:
        rows = json.load(f)
    uni = {}
    for r in rows:
        s = str(r.get("symbol", "")).strip().upper()
        if not s or s in uni:
            continue
        m = r.get("mcap_now")
        uni[s] = float(m) if isinstance(m, (int, float)) else None   # current, not point-in-time
    return uni


def load_buys(path, cnt):
    """One record per non-derivative P row (form 4 only, as fetched). Exact duplicate rows are removed."""
    seen = set()
    by_issuer = {}
    with open(path, newline="", encoding="utf-8") as f:
        for raw in csv.DictReader(f):
            cnt["rows_read"] += 1
            joined = "|".join((raw.get(c) or "") for c in FORM4_COLS)
            digest = hashlib.blake2b(joined.encode("utf-8"), digest_size=16).digest()
            if digest in seen:
                cnt["exact_duplicate_rows"] += 1
                continue
            seen.add(digest)
            f_date = parse_date(raw.get("filing_date"))
            t_date = parse_date(raw.get("tx_date"))
            cik = str(raw.get("issuer_cik") or "").strip()
            ins = str(raw.get("insider_cik") or "").strip()
            if f_date is None:
                cnt["no_filing_date"] += 1
                continue
            if t_date is None:
                cnt["no_tx_date"] += 1
                continue
            if not cik:
                cnt["no_issuer_cik"] += 1
                continue
            if not ins:
                cnt["no_insider_cik"] += 1
                continue
            shares = to_float(raw.get("shares"))
            price = to_float(raw.get("price"))
            usd = shares * price if (shares is not None and price is not None and shares > 0 and price > 0) else 0.0
            if usd == 0.0:
                cnt["usd_missing_or_zero"] += 1
            by_issuer.setdefault(cik, []).append({
                "f": f_date, "t": t_date, "g": ins, "usd": usd,
                "plan": str(raw.get("plan_10b5_1") or "").strip() == "1",
                "tk": str(raw.get("ticker") or "").strip().upper()})
            cnt["buy_rows_kept"] += 1
    cnt["issuers"] = len(by_issuer)
    return by_issuer


def read_dates(path):
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = parse_date(row.get("date"))
            if d is not None and MASTER_START <= d <= DATA_END:
                out.append(d)
    return sorted(set(out))


def load_symbol(path, midx, T):
    o = np.full(T, np.nan)
    c = np.full(T, np.nan)
    a = np.full(T, np.nan)
    v = np.full(T, np.nan)
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = parse_date(row.get("date"))
            t = midx.get(d) if d is not None else None
            if t is None:
                continue
            o[t] = pos(to_float(row.get("open")))
            c[t] = pos(to_float(row.get("close")))
            a[t] = pos(to_float(row.get("adjclose")))
            vv = to_float(row.get("volume"))
            v[t] = vv if (vv is not None and vv >= 0) else float("nan")
    return o, c, a, v


def build_context(root, uni, buys):
    mdates = read_dates(price_path(root, "SPY"))
    T = len(mdates)
    midx = {d: i for i, d in enumerate(mdates)}
    cand = set(uni) | {"SPY", "QQQ"}
    for tk in {b["tk"] for lst in buys.values() for b in lst if b["tk"]}:
        cand.update(ticker_candidates(tk))
    cols = sorted(c for c in cand if os.path.exists(price_path(root, c)))
    colmap = {c: j for j, c in enumerate(cols)}
    S = len(cols)
    OPEN = np.full((T, S), np.nan)
    CLOSE = np.full((T, S), np.nan)
    VOL = np.full((T, S), np.nan)
    FLAG = np.zeros((T, S), dtype=bool)
    for c, j in colmap.items():
        o, cl, adj, v = load_symbol(price_path(root, c), midx, T)
        OPEN[:, j] = o
        CLOSE[:, j] = cl
        VOL[:, j] = v
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            rc = cl[1:] / cl[:-1] - 1.0
            ra = adj[1:] / adj[:-1] - 1.0
            FLAG[1:, j] = (np.abs(rc) > JUMP_CLOSE) & (np.abs(ra) < JUMP_ADJ)
    bkt_of_col = [bucket_of(uni[c]) if c in uni else None for c in cols]
    univ_cols = {b: np.array([j for j, c in enumerate(cols) if c in uni and bkt_of_col[j] == b], dtype=int)
                 for b in BUCKETS}
    return {"T": T, "mdates": mdates, "mord": np.array([d.toordinal() for d in mdates], dtype=np.int64),
            "OPEN": OPEN, "CLOSE": CLOSE, "VOL": VOL, "FLAG": FLAG, "colmap": colmap, "cols": cols,
            "bkt_of_col": bkt_of_col, "univ_cols": univ_cols, "spy": colmap["SPY"], "qqq": colmap["QQQ"],
            "uni": uni}


# ----------------------------------------------------------------- protocol 3: cluster triggers

def find_triggers(by_issuer, drop_plan, cnt):
    """Protocol 3. drop_plan=True removes plan-footnoted buys before clustering (sensitivity)."""
    trigs = []
    for cik, buys0 in by_issuer.items():
        buys = [b for b in buys0 if not (drop_plan and b["plan"])]
        if not buys:
            continue
        buys.sort(key=lambda b: (b["f"], b["t"]))
        last_kept = None
        for D in sorted(set(b["f"] for b in buys)):
            lo = D - dt.timedelta(days=CLUSTER_DAYS)
            win = [b for b in buys if b["f"] <= D and lo <= b["t"] <= D]
            groups = set(b["g"] for b in win)
            if len(groups) < MIN_GROUPS:
                continue
            cnt["triggers_raw"] += 1
            if last_kept is not None and (D - last_kept).days < LOCKOUT_DAYS:
                cnt["triggers_lockout"] += 1
                continue
            last_kept = D
            seen_f = [b for b in buys if b["f"] <= D and b["tk"]]
            tk = max(seen_f, key=lambda b: b["f"])["tk"] if seen_f else ""
            trigs.append({"cik": cik, "D": D, "groups": len(groups), "tk": tk,
                          "usd": float(sum(b["usd"] for b in win))})
    return trigs


# ----------------------------------------------------------------- protocol 4 and 5: trades

def bench_window(ctx, a, b, col):
    """Open on first SPY/QQQ day >= a, close on last day <= b. Returns the return or None."""
    mord = ctx["mord"]
    i0 = int(np.searchsorted(mord, a.toordinal(), side="left"))
    i1 = int(np.searchsorted(mord, b.toordinal(), side="right")) - 1
    if i0 < 0 or i1 >= ctx["T"] or i0 > i1:
        return None
    o = ctx["OPEN"][i0, col]
    c = ctx["CLOSE"][i1, col]
    if not (np.isfinite(o) and np.isfinite(c)):
        return None
    return float(c / o - 1.0)


def build_trades(trigs, ctx, holds, run, cnt):
    T = ctx["T"]
    mdates, mord = ctx["mdates"], ctx["mord"]
    OPEN, CLOSE, VOL, FLAG = ctx["OPEN"], ctx["CLOSE"], ctx["VOL"], ctx["FLAG"]
    colmap, bkt_of_col, univ_cols = ctx["colmap"], ctx["bkt_of_col"], ctx["univ_cols"]
    spy, qqq, uni = ctx["spy"], ctx["qqq"], ctx["uni"]
    out = []
    for tr in trigs:
        D = tr["D"]
        if tr["usd"] < MIN_CLUSTER_USD:
            cnt["size_below_100k"] += 1
            continue
        col = None
        for c in ticker_candidates(tr["tk"]):
            if c in colmap:
                col = colmap[c]
                break
        if col is None:
            cnt["no_price_file"] += 1
            continue
        iD = int(np.searchsorted(mord, D.toordinal(), side="right")) - 1
        if iD < 0:
            cnt["before_price_data"] += 1
            continue
        cD = CLOSE[iD, col]
        if not np.isfinite(cD):
            cnt["price_missing_on_D"] += 1
            continue
        if cD < MIN_PRICE:
            cnt["price_below_2"] += 1
            continue
        E = iD + 1
        if E >= T:
            cnt["entry_after_data_end"] += 1
            continue
        oE = OPEN[E, col]
        if not np.isfinite(oE):
            cnt["entry_open_missing"] += 1
            continue
        sp = split_of(D)
        if sp is None:
            cnt["outside_all_splits"] += 1
            continue
        cnt["events_" + sp] += 1
        bkt = bkt_of_col[col]
        cost = (RT_COST[bkt] if bkt else UNKNOWN_RT) + SLIP_RT
        lo = max(0, iD - 19)
        dv = CLOSE[lo:iD + 1, col] * VOL[lo:iD + 1, col]
        dv = dv[np.isfinite(dv)]
        adv = float(np.median(dv)) if dv.size >= 5 else float("nan")
        sym = ctx["cols"][col]
        for H in holds:
            X = E + H - 1
            if X >= T:
                cnt["not_matured_H%d" % H] += 1
                continue
            cX = CLOSE[X, col]
            if not np.isfinite(cX):
                cnt["exit_missing_H%d" % H] += 1
                continue
            if FLAG[E + 1:X + 1, col].any():
                cnt["split_mismatch_H%d" % H] += 1
                continue
            sO, sX = OPEN[E, spy], CLOSE[X, spy]
            qO, qX = OPEN[E, qqq], CLOSE[X, qqq]
            if not np.all(np.isfinite(np.array([sO, sX, qO, qX]))):
                cnt["bench_missing_H%d" % H] += 1
                continue
            b1 = None
            if bkt:
                uc = univ_cols[bkt]
                with np.errstate(divide="ignore", invalid="ignore"):
                    r = CLOSE[X, uc] / OPEN[E, uc] - 1.0
                r = r[np.isfinite(r)]
                if r.size == 0:
                    cnt["b1_missing_H%d" % H] += 1
                    continue
                b1 = float(np.mean(r))
            gross = float(cX / oE - 1.0)
            net = gross - cost
            at = net - TAX * max(net, 0.0)
            spy_r = float(sX / sO - 1.0)
            qqq_r = float(qX / qO - 1.0)
            out.append({
                "run": run, "cik": tr["cik"], "ticker": sym, "D": D, "E": mdates[E], "X": mdates[X], "H": H,
                "split": sp, "groups": tr["groups"], "cluster_usd": tr["usd"], "stratum": bkt or "unknown",
                "mcap_now": uni.get(sym), "cost": cost, "gross": gross, "net": net, "after_tax": at,
                "b1": b1, "ex_b1": (net - b1) if b1 is not None else None,
                "spy": spy_r, "qqq": qqq_r, "ex_spy": net - spy_r, "ex_qqq": net - qqq_r, "adv20": adv})
            cnt["trades_H%d" % H] += 1
    return out


# ----------------------------------------------------------------- statistics

def t_stat(x):
    x = np.asarray(x, dtype=float)
    n = x.size
    if n < 2:
        return float("nan")
    sd = float(np.std(x, ddof=1))
    if not sd > 0:
        return float("nan")
    return float(np.mean(x) / (sd / math.sqrt(n)))


def p_two(t):
    if t is None or not math.isfinite(t):
        return float("nan")
    return 2.0 * (1.0 - NormalDist().cdf(abs(t)))


def month_t(rows, key):
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["D"].year, r["D"].month)].append(r[key])
    means = [float(np.mean(v)) for v in by.values()]
    M = len(means)
    if M < 2:
        return float("nan")
    sd = float(np.std(means, ddof=1))
    return float(np.mean(means) / (sd / math.sqrt(M))) if sd > 0 else float("nan")


def account(rows, a, b, ctx):
    """Protocol 7 and the brief: $20k account, 10 slots of $2,000, first come by entry."""
    days = (b - a).days + 1
    weeks = days / 7.0
    years = days / 365.25
    A = sorted(rows, key=lambda r: (r["E"], -r["cluster_usd"], r["ticker"]))
    open_pos, acc, rej_dup, rej_cap = [], [], 0, 0
    for r in A:
        open_pos = [p for p in open_pos if p[0] >= r["E"]]     # X < E frees the slot
        if any(p[1] == r["cik"] for p in open_pos):
            rej_dup += 1
            continue
        if len(open_pos) >= K_SLOTS:
            rej_cap += 1
            continue
        open_pos.append((r["X"], r["cik"]))
        acc.append(r)
    out = {"n_accepted": len(acc), "rej_duplicate": rej_dup, "rej_capacity": rej_cap}
    if not acc:
        return out
    pnl = np.array([SLOT_USD * r["net"] for r in acc])
    pnl_at = np.array([SLOT_USD * r["after_tax"] for r in acc])
    tot = float(pnl.sum())
    ann = 100.0 * tot / years / ACCT_USD
    ann_at = 100.0 * float(pnl_at.sum()) / years / ACCT_USD
    spy_r = bench_window(ctx, a, b, ctx["spy"])
    qqq_r = bench_window(ctx, a, b, ctx["qqq"])
    spy_ann = 100.0 * spy_r / years if spy_r is not None else float("nan")
    qqq_ann = 100.0 * qqq_r / years if qqq_r is not None else float("nan")
    best = max(spy_ann, qqq_ann) if (math.isfinite(spy_ann) and math.isfinite(qqq_ann)) else float("nan")
    wk = collections.defaultdict(float)
    for r, p in zip(acc, pnl):
        wk[r["X"].isocalendar()[:2]] += float(p)
    cum = np.cumsum([wk[k] for k in sorted(wk)])
    eq = ACCT_USD + np.concatenate([[0.0], cum])
    mdd = 100.0 * float(np.min(eq / np.maximum.accumulate(eq) - 1.0))
    adv = np.array([r["adv20"] for r in acc], dtype=float)
    adv = adv[np.isfinite(adv)]
    out.update({
        "weekly_usd_per_20k": round(tot / weeks, 2),
        "weekly_usd_per_20k_after_tax": round(float(pnl_at.sum()) / weeks, 2),
        "annual_pct_pre_tax": round(ann, 3),
        "annual_pct_after_tax": round(ann_at, 3),
        "spy_annual_pct": round(spy_ann, 3) if math.isfinite(spy_ann) else None,
        "qqq_annual_pct": round(qqq_ann, 3) if math.isfinite(qqq_ann) else None,
        "alpha_vs_max_pt": round(ann - best, 3) if math.isfinite(best) else None,
        "alpha_vs_spy_pt": round(ann - spy_ann, 3) if math.isfinite(spy_ann) else None,
        "alpha_vs_qqq_pt": round(ann - qqq_ann, 3) if math.isfinite(qqq_ann) else None,
        "alpha_vs_b1_pt": round(100.0 * sum(SLOT_USD * r["ex_b1"] for r in acc) / years / ACCT_USD, 3),
        "maxdd_weekly_pct": round(mdd, 3),
        "median_adv20_usd": round(float(np.median(adv)), 0) if adv.size else None,
        "p10_adv20_usd": round(float(np.percentile(adv, 10)), 0) if adv.size else None,
    })
    return out


def stats_block(rows, a, b, ctx):
    days = (b - a).days + 1
    weeks = days / 7.0
    years = days / 365.25
    out = {"n": len(rows), "window": [a.isoformat(), b.isoformat()]}
    if not rows:
        return out
    n = len(rows)
    net = np.array([r["net"] for r in rows])
    gross = np.array([r["gross"] for r in rows])
    at = np.array([r["after_tax"] for r in rows])
    exb1 = np.array([r["ex_b1"] for r in rows])
    exspy = np.array([r["ex_spy"] for r in rows])
    exqqq = np.array([r["ex_qqq"] for r in rows])
    t_p = t_stat(exb1)
    # equal-weighted running portfolio: cumulative $ on $20k per trade, sorted by exit date
    srt = sorted(rows, key=lambda r: r["X"])
    cum = np.cumsum([ACCT_USD * r["net"] for r in srt])
    peak = np.maximum.accumulate(np.concatenate([[0.0], cum]))[1:]
    eq_dd = 100.0 * float(np.min((cum - peak) / ACCT_USD))
    adv = np.array([r["adv20"] for r in rows], dtype=float)
    adv = adv[np.isfinite(adv)]
    out.update({
        "mean_gross_pct": pct(np.mean(gross)),
        "mean_net_pct": pct(np.mean(net)),
        "mean_after_tax_pct": pct(np.mean(at)),
        "usd_per_trade_net": round(ACCT_USD * float(np.mean(net)), 2),
        "usd_per_trade_after_tax": round(ACCT_USD * float(np.mean(at)), 2),
        "trades_per_week": round(n / weeks, 3),
        "hit_rate": round(float(np.mean(net > 0)), 3),
        "uncapped_weekly_usd_per_20k": round(ACCT_USD * float(np.sum(net)) / weeks, 2),
        "uncapped_weekly_usd_per_20k_after_tax": round(ACCT_USD * float(np.sum(at)) / weeks, 2),
        "mean_ex_b1_raw": float(np.mean(exb1)),
        "mean_ex_b1_pct": pct(np.mean(exb1)),
        "t_protocol_vs_b1": round(t_p, 4) if math.isfinite(t_p) else None,
        "p_two_sided_protocol": round(p_two(t_p), 6) if math.isfinite(t_p) else None,
        "t_month_clustered_vs_b1_supplementary": round(month_t(rows, "ex_b1"), 4)
        if math.isfinite(month_t(rows, "ex_b1")) else None,
        "mean_ex_spy_pct": pct(np.mean(exspy)),
        "t_plain_vs_spy": round(t_stat(exspy), 4) if math.isfinite(t_stat(exspy)) else None,
        "mean_ex_qqq_pct": pct(np.mean(exqqq)),
        "t_plain_vs_qqq": round(t_stat(exqqq), 4) if math.isfinite(t_stat(exqqq)) else None,
        "maxdd_equal_weight_pct": round(eq_dd, 3),
        "median_adv20_usd": round(float(np.median(adv)), 0) if adv.size else None,
        "p10_adv20_usd": round(float(np.percentile(adv, 10)), 0) if adv.size else None,
        "usd20k_as_pct_of_median_adv": round(100.0 * ACCT_USD / float(np.median(adv)), 4)
        if adv.size and np.median(adv) > 0 else None,
        "account": account(rows, a, b, ctx),
    })
    return out


# ----------------------------------------------------------------- protocol 8: verdict

def verdict(S, prices_ok):
    if not prices_ok:
        return "NOT TESTED", ["SPY or QQQ price file missing, so no verdict"]
    d = S.get("DEV", {}).get("H20", {})
    v = S.get("VAL", {}).get("H20", {})
    if d.get("n", 0) < 2 or v.get("n", 0) < 2:
        return "NOT TESTED", ["fewer than 2 primary (H=20) trades in DEV or VAL"]
    reasons = []
    alpha_d = fnum(d.get("account", {}).get("alpha_vs_max_pt"))
    alpha_v = fnum(v.get("account", {}).get("alpha_vs_max_pt"))
    tgt_d = alpha_d >= TARGET_PT
    tgt_v = alpha_v >= TARGET_PT
    t_v = fnum(v.get("t_protocol_vs_b1"))
    p_v = fnum(v.get("p_two_sided_protocol"))
    m5 = fnum(S.get("VAL", {}).get("H5", {}).get("mean_ex_b1_raw"))
    m10 = fnum(S.get("VAL", {}).get("H10", {}).get("mean_ex_b1_raw"))
    m20 = fnum(v.get("mean_ex_b1_raw"))
    sign_ok = bool(np.sign(m5) == np.sign(m20) == np.sign(m10))
    reasons.append("DEV H20 alpha vs max(SPY,QQQ) %.2f pt/yr (target >= %.1f): %s" % (alpha_d, TARGET_PT, tgt_d))
    reasons.append("VAL H20 alpha vs max(SPY,QQQ) %.2f pt/yr: %s" % (alpha_v, tgt_v))
    reasons.append("VAL H20 protocol t vs B1 = %.3f, p(two-sided) = %.5f, Bonferroni threshold p < %.4f (N=%d, |t| >= %.3f)"
                   % (t_v, p_v, BONF_P, N_TRIALS, T_BONF))
    reasons.append("VAL excess sign H5 %.5f, H10 %.5f, H20 %.5f same sign: %s" % (m5, m10, m20, sign_ok))
    if not (math.isfinite(p_v) and p_v < BONF_P):
        reasons.append("VAL not significant after Bonferroni, so NONE (protocol 8)")
        return "NONE", reasons
    if tgt_d and tgt_v and t_v >= T_EDGE and sign_ok:
        return "EDGE", reasons
    if tgt_d or tgt_v or (T_LEAD <= t_v < T_EDGE):
        return "LEAD", reasons
    return "NONE", reasons


# ----------------------------------------------------------------- run

def run_study(root, out_dir):
    cnt_in = collections.Counter()
    buys = load_buys(os.path.join(root, "out", "form4", "insider_P.csv"), cnt_in)
    uni = load_universe(root)
    prices_ok = os.path.exists(price_path(root, "SPY")) and os.path.exists(price_path(root, "QQQ"))
    cnt = collections.Counter()
    cnt_s = collections.Counter()
    S, sens, unknown_block, by_stratum = {}, {}, {}, {}
    trades, trades_s = [], []
    n_cols, T = 0, 0
    if prices_ok:
        ctx = build_context(root, uni, buys)
        n_cols, T = len(ctx["cols"]), ctx["T"]
        trigs = find_triggers(buys, False, cnt)
        trades = build_trades(trigs, ctx, HOLDS, "primary", cnt)
        trigs_s = find_triggers(buys, True, cnt_s)
        trades_s = build_trades(trigs_s, ctx, (PRIMARY_H,), "no_10b5_1", cnt_s)
        known = [t for t in trades if t["stratum"] != "unknown"]
        unknown = [t for t in trades if t["stratum"] == "unknown"]
        for name, a, b in SPLITS:
            b = min(b, DATA_END)
            S[name] = {}
            for H in HOLDS:
                rows = [t for t in known if t["split"] == name and t["H"] == H]
                S[name]["H%d" % H] = stats_block(rows, a, b, ctx)
            rows_s = [t for t in trades_s if t["stratum"] != "unknown" and t["split"] == name]
            sens[name] = stats_block(rows_s, a, b, ctx)
            ur = [t for t in unknown if t["split"] == name and t["H"] == PRIMARY_H]
            unknown_block[name] = {"n": len(ur),
                                   "mean_net_pct_at_30bp": pct(np.mean([t["net"] for t in ur])) if ur else None,
                                   "mean_ex_spy_pct": pct(np.mean([t["ex_spy"] for t in ur])) if ur else None,
                                   "hit": round(float(np.mean([t["net"] > 0 for t in ur])), 3) if ur else None}
        for name in ("DEV", "VAL", "SPENT_EXTRA"):
            by_stratum[name] = {}
            for bk in BUCKETS:
                rows = [t for t in known if t["split"] == name and t["H"] == PRIMARY_H and t["stratum"] == bk]
                by_stratum[name][bk] = {"n": len(rows),
                                        "mean_net_pct": pct(np.mean([t["net"] for t in rows])) if rows else None,
                                        "mean_ex_b1_pct": pct(np.mean([t["ex_b1"] for t in rows])) if rows else None}
        verdict_name, reasons = verdict(S, True)
    else:
        verdict_name, reasons = verdict({}, False)
    res = {
        "study": "a_insider cluster buys (protocol a_insider/PROTOCOL.md)",
        "protocol_sha256": PROTOCOL_SHA256,
        "run_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "data_end": DATA_END.isoformat(),
        "n_trials": N_TRIALS,
        "trial_variants": ["H5", "H10", "H20", "10b5-1 sensitivity (H20)"],
        "bonferroni_p_two_sided": BONF_P,
        "bonferroni_t": round(T_BONF, 4),
        "funnel_input": dict(cnt_in),
        "funnel_primary": dict(cnt),
        "funnel_no_10b5_1": dict(cnt_s),
        "price_columns_loaded": n_cols,
        "master_trading_days": T,
        "universe_names": len(uni),
        "splits": S,
        "sensitivity_no_10b5_1": sens,
        "size_unknown_reported_separately_H20": unknown_block,
        "by_stratum_H20": by_stratum,
        "verdict": verdict_name,
        "verdict_reasons": reasons,
        "resolutions": RESOLUTIONS,
        "caveats": CAVEATS,
    }
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(clean(res), f, indent=1)
    with open(os.path.join(out_dir, "insider_trades.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=TRADE_COLS, extrasaction="ignore")
        w.writeheader()
        for t in trades + trades_s:
            row = clean(t)
            w.writerow({k: ("" if row.get(k) is None else row.get(k)) for k in TRADE_COLS})
    return res, trades, trades_s


def print_summary(res):
    p = print
    fp = res["funnel_primary"]
    p("insider_study | protocol sha256 %s... | data end %s | N_trials %d | Bonferroni p<%.4f (|t|>=%.3f)"
      % (PROTOCOL_SHA256[:12], res["data_end"], res["n_trials"], res["bonferroni_p_two_sided"], res["bonferroni_t"]))
    p("buy rows kept %s, exact dups removed %s, issuers %s | triggers raw %s, lockout %s | size<100k %s | "
      "no price file %s | price<2 %s" % (res["funnel_input"].get("buy_rows_kept", 0),
                                         res["funnel_input"].get("exact_duplicate_rows", 0),
                                         res["funnel_input"].get("issuers", 0), fp.get("triggers_raw", 0),
                                         fp.get("triggers_lockout", 0), fp.get("size_below_100k", 0),
                                         fp.get("no_price_file", 0), fp.get("price_below_2", 0)))
    p("%-12s %-4s %6s %9s %9s %10s %11s %10s %10s %8s %8s %6s %8s"
      % ("split", "H", "n", "net%", "at%", "$/trade", "wk$(unc)", "acct wk$", "acct ann%", "a_max", "t_B1", "hit", "maxDD%"))
    for name in ("DEV", "VAL", "SPENT_EXTRA"):
        label = name if name != "SPENT_EXTRA" else "SPENT*"
        for H in HOLDS:
            s = res["splits"].get(name, {}).get("H%d" % H, {"n": 0})
            if not s.get("n"):
                p("%-12s H%-3d %6d" % (label, H, 0))
                continue
            acc = s.get("account", {})
            p("%-12s H%-3d %6d %9s %9s %10s %11s %10s %10s %8s %8s %6s %8s"
              % (label, H, s["n"], s.get("mean_net_pct"), s.get("mean_after_tax_pct"), s.get("usd_per_trade_net"),
                 s.get("uncapped_weekly_usd_per_20k"), acc.get("weekly_usd_per_20k"), acc.get("annual_pct_pre_tax"),
                 acc.get("alpha_vs_max_pt"), s.get("t_protocol_vs_b1"), s.get("hit_rate"),
                 acc.get("maxdd_weekly_pct")))
    p("* SPENT_EXTRA is an extra look only (protocol 6), not used in the verdict.")
    p("sensitivity, no 10b5-1 buys, H20: DEV n=%s alpha=%s | VAL n=%s alpha=%s"
      % (res["sensitivity_no_10b5_1"].get("DEV", {}).get("n"),
         res["sensitivity_no_10b5_1"].get("DEV", {}).get("account", {}).get("alpha_vs_max_pt"),
         res["sensitivity_no_10b5_1"].get("VAL", {}).get("n"),
         res["sensitivity_no_10b5_1"].get("VAL", {}).get("account", {}).get("alpha_vs_max_pt")))
    p("VERDICT: %s" % res["verdict"])
    for r in res["verdict_reasons"]:
        p("  - " + r)
    p("results: see results.json (funnel, resolutions, caveats). Coverage is universe_1500 names only.")


# ----------------------------------------------------------------- selftest (synthetic data only)

def _write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def _add_wd(d, k):
    n = 0
    while n < k:
        d += dt.timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return d


def make_synthetic_root(root):
    days = weekdays(dt.date(2009, 11, 2), DATA_END)
    E_A = dt.date(2010, 3, 8)
    X20_A = _add_wd(E_A, 19)
    E_J = dt.date(2010, 9, 6)
    split_J = _add_wd(E_J, 3)
    uni = [("AAA", 150e6), ("BBB", 150e6), ("CCC", 150e6), ("DDD", 150e6), ("EEE", 150e6), ("FFF", 150e6),
           ("GGG", 150e6), ("HHH", 150e6), ("III", 150e6), ("JJJ", 150e6), ("SSS", 1e9), ("MMM", 5e9),
           ("LLL", 20e9)]
    with open(os.path.join(root, "universe_1500.json"), "w", encoding="utf-8") as f:
        json.dump([{"symbol": s, "name": s, "exchange": "nasdaq", "stratum": "x", "mcap_now": m, "cik": 1}
                   for s, m in uni], f)
    # symbol -> (price function of date -> (open, close, adjclose), last bar date or None)
    spec = {
        "AAA": (lambda d: (10.0, 12.0 if d == X20_A else 10.0, 12.0 if d == X20_A else 10.0), None),
        "BBB": (lambda d: (10.0, 10.0, 10.0), None),
        "CCC": (lambda d: (1.5, 1.5, 1.5), None),
        "EEE": (lambda d: (10.0, 10.0, 10.0), None),
        "FFF": (lambda d: (10.0, 10.0, 10.0), dt.date(2010, 5, 14)),
        "GGG": (lambda d: (10.0, 10.0, 10.0), None),
        "HHH": (lambda d: (10.0, 10.0, 10.0), None),
        "III": (lambda d: (10.0, 9.0 if d == X20_A else 10.0, 9.0 if d == X20_A else 10.0), None),
        "JJJ": (lambda d: (10.0 if d < split_J else 2.5, 10.0 if d < split_J else 2.5, 10.0), None),
        "SSS": (lambda d: (10.0, 10.0, 10.0), None),
        "MMM": (lambda d: (10.0, 10.0, 10.0), None),
        "LLL": (lambda d: (10.0, 10.0, 10.0), None),
    }
    for sym, (fn, last) in spec.items():
        rows = []
        for d in days:
            if last is not None and d > last:
                break
            o, c, a = fn(d)
            rows.append([d.isoformat(), o, c, c, c, a, 1000000])
        _write_csv(price_path(root, sym), ["date", "open", "high", "low", "close", "adjclose", "volume"], rows)
    for sym in ("SPY", "QQQ"):
        _write_csv(price_path(root, sym), ["date", "open", "high", "low", "close", "adjclose", "volume"],
                   [[d.isoformat(), 100.0, 100.0, 100.0, 100.0, 100.0, 1000000] for d in days])
    buys = []

    def add(f, t, iss, tk, ins, sh, px, plan="0"):
        buys.append([f, iss, tk, ins, str(sh), str(px), t, plan, "ACC-%s-%s-%s" % (iss, ins, f)])

    add("2010-03-01", "2010-02-25", "0000000101", "AAA", "0000009001", 20000, 3.0)
    add("2010-03-02", "2010-02-26", "0000000101", "AAA", "0000009002", 20000, 3.0)
    add("2010-03-05", "2010-03-03", "0000000101", "AAA", "0000009003", 20000, 3.0)
    buys.append(list(buys[-1]))                                       # exact duplicate row
    add("2010-03-01", "2010-02-25", "0000000102", "BBB", "0000009011", 1000, 10.0)   # $30k in total
    add("2010-03-02", "2010-02-26", "0000000102", "BBB", "0000009012", 1000, 10.0)
    add("2010-03-05", "2010-03-03", "0000000102", "BBB", "0000009013", 1000, 10.0)
    add("2010-03-01", "2010-02-25", "0000000103", "CCC", "0000009021", 200000, 1.0)  # price 1.5 on D
    add("2010-03-02", "2010-02-26", "0000000103", "CCC", "0000009022", 200000, 1.0)
    add("2010-03-05", "2010-03-03", "0000000103", "CCC", "0000009023", 200000, 1.0)
    add("2010-03-01", "2010-02-25", "0000000104", "DDD", "0000009031", 20000, 3.0)  # no price file
    add("2010-03-02", "2010-02-26", "0000000104", "DDD", "0000009032", 20000, 3.0)
    add("2010-03-05", "2010-03-03", "0000000104", "DDD", "0000009033", 20000, 3.0)
    for f, t, ins in [("2010-04-02", "2010-04-01", "9101"), ("2010-04-03", "2010-04-01", "9102"),
                      ("2010-04-05", "2010-04-02", "9103"), ("2010-05-04", "2010-05-03", "9104"),
                      ("2010-05-05", "2010-05-03", "9105"), ("2010-05-06", "2010-05-04", "9106"),
                      ("2010-06-29", "2010-06-28", "9107"), ("2010-06-29", "2010-06-28", "9108"),
                      ("2010-07-01", "2010-06-29", "9109")]:
        add(f, t, "0000000105", "EEE", "0000" + ins, 20000, 3.0)      # clusters 1, 2 (lockout), 3
    add("2010-05-05", "2010-05-03", "0000000106", "FFF", "0000009201", 20000, 3.0)
    add("2010-05-06", "2010-05-04", "0000000106", "FFF", "0000009202", 20000, 3.0)
    add("2010-05-07", "2010-05-05", "0000000106", "FFF", "0000009203", 20000, 3.0)
    add("2010-08-02", "2010-07-30", "0000000107", "GGG", "0000009301", 20000, 3.0, "0")
    add("2010-08-03", "2010-07-30", "0000000107", "GGG", "0000009302", 20000, 3.0, "1")  # 10b5-1 plan
    add("2010-08-04", "2010-08-02", "0000000107", "GGG", "0000009303", 20000, 3.0, "0")
    add("2010-09-01", "2010-08-30", "0000000108", "JJJ", "0000009401", 20000, 3.0)
    add("2010-09-02", "2010-08-31", "0000000108", "JJJ", "0000009402", 20000, 3.0)
    add("2010-09-03", "2010-09-01", "0000000108", "JJJ", "0000009403", 20000, 3.0)
    add("2010-10-01", "2010-09-29", "0000000109", "SSS", "0000009501", 20000, 3.0)
    add("2010-10-04", "2010-10-01", "0000000109", "SSS", "0000009502", 20000, 3.0)
    add("2010-10-05", "2010-10-01", "0000000109", "SSS", "0000009503", 20000, 3.0)
    add("2010-11-02", "2010-10-29", "0000000110", "MMM", "0000009601", 20000, 3.0)
    add("2010-11-03", "2010-10-29", "0000000110", "MMM", "0000009602", 20000, 3.0)
    add("2010-11-04", "2010-11-01", "0000000110", "MMM", "0000009603", 20000, 3.0)
    add("2010-12-01", "2010-11-26", "0000000111", "LLL", "0000009701", 20000, 3.0)
    add("2010-12-02", "2010-11-26", "0000000111", "LLL", "0000009702", 20000, 3.0)
    add("2010-12-03", "2010-12-01", "0000000111", "LLL", "0000009703", 20000, 3.0)
    _write_csv(os.path.join(root, "out", "form4", "insider_P.csv"), FORM4_COLS, buys)
    return {"E_A": E_A, "X20_A": X20_A}


def selftest():
    tmp = tempfile.mkdtemp(prefix="insider_selftest_")
    try:
        os.makedirs(os.path.join(tmp, "out", "form4"), exist_ok=True)
        os.makedirs(os.path.join(tmp, "out", "prices"), exist_ok=True)
        info = make_synthetic_root(tmp)
        res, trades, trades_s = run_study(tmp, os.path.join(tmp, "out", "analysis_insider"))
        fp, fs = res["funnel_primary"], res["funnel_no_10b5_1"]
        assert res["funnel_input"]["exact_duplicate_rows"] == 1, res["funnel_input"]
        # raw triggers: A,B,C,D (4) + E (3) + F,G,J,S,M,L (6) = 13; the lockout drops E's second one
        assert fp["triggers_raw"] == 13 and fp["triggers_lockout"] == 1, fp
        assert fp["size_below_100k"] == 1, fp                                 # B
        assert fp["price_below_2"] == 1, fp                                   # C
        assert fp["no_price_file"] == 1, fp                                   # D
        assert fp.get("events_VAL", 0) == 0 and fp["events_DEV"] == 9, fp    # A,E1,E3,F,G,J,S,M,L
        assert fp["exit_missing_H20"] == 1 and fp["exit_missing_H10"] == 1, fp  # FFF beyond its last bar
        assert fp["split_mismatch_H5"] == 1 and fp["split_mismatch_H20"] == 1, fp  # JJJ split inside hold
        # sensitivity drops G's plan-footnoted buy, so G has only 2 groups: 12 raw triggers, no GGG event
        assert fs["triggers_raw"] == 12, fs
        h20 = [t for t in trades if t["H"] == 20]
        by = {(t["ticker"], t["D"]): t for t in h20}
        assert len(h20) == 7, sorted((t["ticker"], str(t["D"])) for t in h20)
        a = by[("AAA", info["E_A"] - dt.timedelta(days=3))]                   # D = 2010-03-05
        assert a["E"] == info["E_A"] and a["X"] == info["X20_A"], (a["E"], a["X"])
        assert abs(a["gross"] - 0.2) < 1e-9, a["gross"]
        assert abs(a["cost"] - 0.0032) < 1e-12 and a["stratum"] == "micro", a
        assert abs(a["net"] - 0.1968) < 1e-9 and abs(a["after_tax"] - 0.1968 * (1 - 0.2975)) < 1e-9, a
        assert abs(a["cluster_usd"] - 180000.0) < 1e-6 and a["groups"] == 3, a
        assert abs(a["b1"] - 0.1 / 9.0) < 1e-12, a["b1"]        # AAA +20%, III -10%, nine micro names
        assert abs(a["ex_b1"] - (0.1968 - 0.1 / 9.0)) < 1e-9, a["ex_b1"]
        s_small = [t for t in h20 if t["ticker"] == "SSS"][0]
        m_mid = [t for t in h20 if t["ticker"] == "MMM"][0]
        l_large = [t for t in h20 if t["ticker"] == "LLL"][0]
        assert abs(s_small["cost"] - 0.0032) < 1e-12 and s_small["stratum"] == "small", s_small
        assert abs(m_mid["cost"] - 0.0012) < 1e-12 and m_mid["stratum"] == "mid", m_mid
        assert abs(l_large["cost"] - 0.0012) < 1e-12 and l_large["stratum"] == "large", l_large
        assert not any(t["ticker"] == "GGG" for t in trades_s if t["H"] == 20), "plan buys must be excluded"
        assert any(t["ticker"] == "GGG" for t in trades if t["H"] == 20)
        assert any(t["ticker"] == "FFF" and t["H"] == 5 for t in trades)
        assert res["splits"]["VAL"]["H20"]["n"] == 0
        assert res["verdict"] == "NOT TESTED", res["verdict"]                  # no VAL trades
        assert os.path.exists(os.path.join(tmp, "out", "analysis_insider", "results.json"))
        # verdict logic on hand-made numbers (protocol 8)
        def blk(n, alpha, t, p, m):
            return {"n": n, "t_protocol_vs_b1": t, "p_two_sided_protocol": p, "mean_ex_b1_raw": m,
                    "account": {"alpha_vs_max_pt": alpha}}
        good = {"DEV": {"H20": blk(60, 6.0, 1.0, 0.3, 0.01), "H5": blk(60, 1, 1, 0.3, 0.01),
                        "H10": blk(60, 1, 1, 0.3, 0.01)},
                "VAL": {"H20": blk(60, 7.0, 3.0, 0.0027, 0.02), "H5": blk(60, 1, 1, 0.3, 0.01),
                        "H10": blk(60, 1, 1, 0.3, 0.01)}}
        assert verdict(good, True)[0] == "EDGE", verdict(good, True)
        weak = {k: dict(v) for k, v in good.items()}
        weak["VAL"] = dict(good["VAL"]); weak["VAL"]["H20"] = blk(60, 7.0, 2.2, 0.028, 0.02)
        assert verdict(weak, True)[0] == "NONE", verdict(weak, True)          # fails Bonferroni
        lead = {"DEV": {"H20": blk(60, 1.0, 1.0, 0.3, 0.01)},
                "VAL": {"H20": blk(60, 6.0, 2.6, 0.0093, 0.02), "H5": blk(60, 1, 1, 0.3, 0.02),
                        "H10": blk(60, 1, 1, 0.3, 0.02)}}
        assert verdict(lead, True)[0] == "LEAD", verdict(lead, True)         # target met in VAL only
        assert verdict(good, False)[0] == "NOT TESTED"
        assert bucket_of(299e6) == "micro" and bucket_of(300e6) == "small" and bucket_of(10e9) == "mid"
        assert bucket_of(10e9 + 1) == "large" and bucket_of(None) is None
        assert safe_name("CON") == "x_CON" and safe_name("BRK/B") == "BRK_B"
        assert ticker_candidates("BRK/B")[:2] == ["BRK/B", "BRK.B"]
        print("selftest OK (synthetic data only: %d trades H20, %d sensitivity)" % (len(h20), len(trades_s)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="a_insider cluster-buy study (protocol locked).")
    ap.add_argument("--root", help=r"folder holding out\ and universe_1500.json, e.g. Desktop\mosaic_fetch")
    ap.add_argument("--out", help="output folder (default <root>\\out\\analysis_insider)")
    ap.add_argument("--selftest", action="store_true", help="run on synthetic data only")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.root:
        ap.error("--root is required (the folder that holds out and universe_1500.json)")
    csv_path = os.path.join(a.root, "out", "form4", "insider_P.csv")
    if not os.path.exists(csv_path):
        print("Cannot find %s. Run mosaic_pc_fetch.py --form4 first." % csv_path)
        return 1
    if not os.path.exists(os.path.join(a.root, "universe_1500.json")):
        print("Cannot find universe_1500.json in %s" % a.root)
        return 1
    out_dir = a.out or os.path.join(a.root, "out", "analysis_insider")
    res, _, _ = run_study(a.root, out_dir)
    print_summary(res)
    print("written: %s" % out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
