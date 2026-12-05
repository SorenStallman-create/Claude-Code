"""Insider protocol I1 runner. Spec: tools/insider/PROTOCOL_I1.md (locked by PROTOCOL_I1.sha256). Run ONCE: python tools/insider/run_i1.py
Needs the event table (`mt insider-data build`) and Yahoo prices. Writes tools/insider/results_I1.json + RESULTS_I1.md and records 4 trials."""
import datetime as dt
import hashlib
import json
import math
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from mt import insiderdata as I          # noqa: E402
from mt import predict as P              # noqa: E402
from mt.core import MTError, get_json    # noqa: E402
from mt.market import YF, _norm          # noqa: E402

H, H2 = 21, 63
WIN = 30                                  # calendar days: cluster window and one-event-per-ticker suppression
SLICE = 400                               # calendar days of history handed to asof_view
SPLIT = 0.6
MAX_POS = 20
LARGE_RANK, ADV_N = 150, 60
COST_LARGE, COST_SMALL = 10.0, 25.0       # bp per side
ALPHA_FAMILY = 0.05 / 4
CI_LO, CI_HI = 100 * ALPHA_FAMILY / 2, 100 * (1 - ALPHA_FAMILY / 2)   # 0.625 / 99.375
B, BLOCK, SEED = 2000, 3, 11
MIN_UNSEEN, MIN_PT = 100, 1.0
A_INS, A_VAL = 3, 100_000.0
B_VAL, B_PCT, B_PCT_MINVAL = 250_000.0, 0.01, 50_000.0
C_INS, C_NET = 3, 1_000_000.0
D_DRAW, D_BARS = 0.20, 252
SIGNALS = {"I-A": "cluster buy", "I-B": "CEO/CFO buy", "I-C": "discretionary net selling (avoid flag)", "I-D": "buy after 20% drawdown"}
SIGN = {"I-A": 1.0, "I-B": 1.0, "I-C": -1.0, "I-D": 1.0}


def d_ord(s):
    return dt.date.fromisoformat(s).toordinal()


def d_iso(o):
    return dt.date.fromordinal(o).isoformat()


# ================================================================== signals (pure functions of the event table)
def _val(r):
    if r["price"] is None or r["price"] <= 0 or r["shares"] is None or r["shares"] <= 0:
        return None
    return r["value"] if r["value"] else r["shares"] * r["price"]


def _who(r):
    return r["insider_cik"] if r["insider_cik"] is not None else r["insider"]


def ticker_rows(rows):
    """{ticker: [primary-owner P/S rows sorted]}; the only rows any signal reads."""
    out = {}
    for r in rows:
        if r["primary"] and r["code"] in ("P", "S") and r["ticker"]:
            out.setdefault(r["ticker"], []).append(r)
    for v in out.values():
        v.sort(key=I.sort_key)
    return out


def raw_triggers(rows_t):
    """-> {"I-A": [f...], "I-B": [f...], "I-C": [f...]} sorted ISO filing dates on which each condition holds (before any suppression)
    for ONE ticker's rows. Every evaluation uses asof_view(date f) on rows filed <= f only."""
    orig = {I._gkey(r) for r in rows_t if not r["is_amendment"]}
    cand = sorted({r["filing_date"] for r in rows_t if not r["is_amendment"] or I._gkey(r) not in orig})
    out = {"I-A": [], "I-B": [], "I-C": []}
    for f in cand:
        lo = d_iso(d_ord(f) - SLICE)
        view = I.asof_view([r for r in rows_t if lo <= r["filing_date"] <= f], f)
        wlo = d_iso(d_ord(f) - WIN)
        win = [r for r in view if wlo <= r["eff_date"] <= f]
        today = [r for r in win if r["eff_date"] == f]
        P_ = [r for r in win if r["code"] == "P" and _val(r)]
        if any(r["code"] == "P" and _val(r) for r in today):
            if len({_who(r) for r in P_}) >= A_INS and sum(_val(r) for r in P_) >= A_VAL:
                out["I-A"].append(f)
        if _ceo_cfo_buy(today):
            out["I-B"].append(f)
        S_ = [r for r in win if r["code"] == "S" and _val(r) and not (r["plan_10b5_1"] or r["plan_10b5_1_filing"])]
        if any(r["code"] == "S" and _val(r) and not (r["plan_10b5_1"] or r["plan_10b5_1_filing"]) for r in today):
            if len({_who(r) for r in S_}) >= C_INS and sum(_val(r) for r in S_) - sum(_val(r) for r in P_) >= C_NET:
                out["I-C"].append(f)
    return out


def _ceo_cfo_buy(today):
    groups = {}
    for r in today:
        if r["code"] == "P" and _val(r) and (r["is_ceo"] or r["is_cfo"]):
            groups.setdefault((_who(r), r["accession"]), []).append(r)
    for g in groups.values():
        tot = sum(_val(r) for r in g)
        if tot >= B_VAL:
            return True
        if tot >= B_PCT_MINVAL:
            sub = {}
            for r in g:
                sub.setdefault((r["security"], r["direct"]), []).append(r)
            for s in sub.values():
                bought = sum(r["shares"] for r in s)
                last = max(s, key=lambda r: (r["trans_date"], r["owned_after"] if r["owned_after"] is not None else -1))
                if last["owned_after"] is None:
                    continue
                before = last["owned_after"] - bought
                if before <= 0 or bought / before >= B_PCT:
                    return True
    return False


def suppress(dates, days=WIN):
    """Keep a date only if it is more than `days` calendar days after the last KEPT date."""
    out = []
    for f in sorted(dates):
        if not out or d_ord(f) - d_ord(out[-1]) > days:
            out.append(f)
    return out


def all_triggers(rows):
    """-> {ticker: {"I-A": [...], "I-B": [...], "I-C": [...]}} raw triggers."""
    return {t: raw_triggers(v) for t, v in ticker_rows(rows).items()}


# ================================================================== prices
def load_ohlcv(sym):
    """Yahoo daily bars: dates, adj open, adj close, close, volume (same endpoint/params/cache as predict.load_series)."""
    s = _norm(sym)
    j = get_json(YF.format(s), {"period1": P.HIST_START, "period2": 2000000000, "interval": "1d"}, ttl=P.HIST_TTL)
    d = P.parse_chart(j)
    res = j["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", 0)
    q = res["indicators"]["quote"][0]
    day = lambda t: (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + off)).date()
    om, vm = {}, {}
    for t, o, v in zip(res["timestamp"], q.get("open") or [], q.get("volume") or []):
        k = day(t)
        if o is not None:
            om[k] = float(o)
        if v is not None:
            vm[k] = float(v)
    dd = [x.astype(dt.date) for x in d["dates"]]
    op = np.array([om.get(k, np.nan) for k in dd])
    return {"dates": d["dates"], "aopen": op * d["adj"] / d["close"], "aclose": d["adj"], "close": d["close"],
            "volume": np.array([vm.get(k, np.nan) for k in dd])}


def build_world(tickers, bench="SPY", progress=None):
    """Aligned matrices on the benchmark's calendar. -> dict(dates, tickers, AO, AC, DV (close x volume), SPY_AO, errors)."""
    errors, ser = {}, {}

    def one(s):
        try:
            return s, load_ohlcv(s), None
        except (MTError, KeyError, ValueError, IndexError, TypeError) as e:
            return s, None, str(e)
    with ThreadPoolExecutor(8) as ex:
        for k, (s, d, e) in enumerate(ex.map(one, list(dict.fromkeys([bench] + list(tickers))))):
            if d is None:
                errors[s] = e
            else:
                ser[s] = d
            if progress and k % 100 == 0:
                progress(f"prices {k}")
    if bench not in ser:
        raise MTError(f"benchmark {bench}: {errors.get(bench)}")
    return align(ser, [t for t in tickers if t in ser], bench, errors)


def align(ser, tickers, bench, errors=None):
    D = ser[bench]["dates"]
    T = len(D)
    AO, AC, DV = (np.full((T, len(tickers)), np.nan) for _ in range(3))
    for j, t in enumerate(tickers):
        s = ser[t]
        idx = np.searchsorted(s["dates"], D)
        ok = (idx < len(s["dates"])) & (s["dates"][np.clip(idx, 0, len(s["dates"]) - 1)] == D)
        ii = np.clip(idx, 0, len(s["dates"]) - 1)
        AO[ok, j] = s["aopen"][ii][ok]
        AC[ok, j] = s["aclose"][ii][ok]
        DV[ok, j] = (s["close"][ii] * s["volume"][ii])[ok]
    return {"dates": D, "tickers": list(tickers), "AO": AO, "AC": AC, "DV": DV, "SPY_AO": ser[bench]["aopen"].copy(), "errors": errors or {}}


def adv_matrix(DV, n=ADV_N, min_valid=40):
    """Rolling mean of dollar volume over n bars ending at each row (NaN if fewer than min_valid valid bars)."""
    v = np.where(np.isfinite(DV), DV, 0.0)
    c = np.isfinite(DV).astype(float)
    cs, cc = np.cumsum(v, 0), np.cumsum(c, 0)
    s = cs.copy()
    k = cc.copy()
    s[n:] = cs[n:] - cs[:-n]
    k[n:] = cc[n:] - cc[:-n]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(k >= min_valid, s / np.maximum(k, 1), np.nan)


# ================================================================== events -> returns
def drawdown_ok(world, j, i):
    """close at bar i is >= 20% below the highest adjusted close of the 252 bars ending at i."""
    if i < D_BARS - 1:
        return False
    w = world["AC"][i - D_BARS + 1:i + 1, j]
    if not np.isfinite(w[-1]):
        return False
    return bool(w[-1] <= (1 - D_DRAW) * np.nanmax(w))


def make_events(trig, world, universe_rank_adv=None):
    """Trigger dates -> per-signal event lists (dicts with ticker, filing, entry/exit indices, cost, returns), applying suppression, I-D
    price filter, validity and the same-ticker overlap rule. Returns (events {sig: [..]}, dropped {sig: {reason: n}})."""
    D, AO, AC = world["dates"], world["AO"], world["AC"]
    col = {t: j for j, t in enumerate(world["tickers"])}
    adv = adv_matrix(world["DV"]) if universe_rank_adv is None else universe_rank_adv
    dates_o = np.array([x.astype(dt.date).toordinal() for x in D])
    T = len(D)
    ev, dropped = {k: [] for k in SIGNALS}, {k: {} for k in SIGNALS}
    spy = world["SPY_AO"]
    for t, tr in trig.items():
        j = col.get(t)
        if j is None:
            for k in SIGNALS:
                n = len(suppress(tr["I-A"] + tr["I-B"] if k == "I-D" else tr[k]))
                if n:
                    dropped[k]["no_price_series"] = dropped[k].get("no_price_series", 0) + n
            continue
        lists = {"I-A": suppress(tr["I-A"]), "I-B": suppress(tr["I-B"]), "I-C": suppress(tr["I-C"])}
        dd = [f for f in sorted(set(tr["I-A"]) | set(tr["I-B"])) if drawdown_ok(world, j, int(np.searchsorted(dates_o, d_ord(f), side="right")) - 1)]
        lists["I-D"] = suppress(dd)
        for k, fl in lists.items():
            last_exit = -1
            for f in fl:
                fo = d_ord(f)
                i = int(np.searchsorted(dates_o, fo, side="right")) - 1          # last bar on or before the filing date
                e = i + 1                                                          # first bar strictly after it (bars are the SPY calendar)
                if i < 0 or dates_o[i] > fo:
                    e = 0
                if e + H >= T:
                    dropped[k]["unmatured"] = dropped[k].get("unmatured", 0) + 1
                    continue
                x = e + H
                if not (np.isfinite(AO[e, j]) and np.isfinite(AO[x, j]) and np.isfinite(spy[e]) and np.isfinite(spy[x])):
                    dropped[k]["no_valid_open"] = dropped[k].get("no_valid_open", 0) + 1
                    continue
                if e < last_exit:
                    dropped[k]["overlaps_previous_hold"] = dropped[k].get("overlaps_previous_hold", 0) + 1
                    continue
                last_exit = x
                a = adv[i] if i >= 0 else None
                large = False
                if a is not None and np.isfinite(a[j]):
                    valid = a[np.isfinite(a)]
                    large = int((valid > a[j]).sum()) < LARGE_RANK                # rank (1 = largest) <= 150
                side = COST_LARGE if large else COST_SMALL
                r = AO[x, j] / AO[e, j] - 1
                rs = spy[x] / spy[e] - 1
                with np.errstate(invalid="ignore"):
                    br = AO[x] / AO[e] - 1
                ew = float(np.nanmean(br)) if np.isfinite(br).any() else float("nan")
                x2 = e + H2
                r63 = rs63 = ew63 = float("nan")
                if x2 < T and np.isfinite(AO[x2, j]) and np.isfinite(spy[x2]):
                    r63, rs63 = AO[x2, j] / AO[e, j] - 1, spy[x2] / spy[e] - 1
                    with np.errstate(invalid="ignore"):
                        b2 = AO[x2] / AO[e] - 1
                    ew63 = float(np.nanmean(b2)) if np.isfinite(b2).any() else float("nan")
                ev[k].append({"ticker": t, "filing": f, "e": e, "x": x, "entry": d_iso(int(dates_o[e])), "exit": d_iso(int(dates_o[x])),
                              "large": bool(large), "rt_cost": 2 * side / 1e4, "ret": float(r), "spy": float(rs), "ew": ew,
                              "ret63": float(r63), "spy63": float(rs63), "ew63": ew63})
    for k in ev:
        ev[k].sort(key=lambda z: (z["filing"], z["ticker"]))
    return ev, dropped


def score(e, sig, kind="net", bench="spy", h=21):
    """Event score: +excess for buy signals, -excess for the avoid flag I-C; minus round-trip cost when kind == net."""
    r, b = (e["ret"], e[bench]) if h == 21 else (e["ret63"], e[("spy63" if bench == "spy" else "ew63")])
    s = SIGN[sig] * (r - b)
    return s - e["rt_cost"] if kind == "net" else s


def split(events):
    """DEVELOP = filing dates before the filing date of event index round(0.6 N); UNSEEN = the rest. -> (develop, unseen, split_date)."""
    n = len(events)
    if n == 0:
        return [], [], None
    k = min(n - 1, int(round(SPLIT * n)))
    sd = events[k]["filing"]
    return [e for e in events if e["filing"] < sd], [e for e in events if e["filing"] >= sd], sd


def month_index(entry_dates):
    ms = [(int(s[:4]), int(s[5:7])) for s in entry_dates]
    lo, hi = min(ms), max(ms)
    nm = (hi[0] - lo[0]) * 12 + hi[1] - lo[1] + 1
    return np.array([(m[0] - lo[0]) * 12 + m[1] - lo[1] for m in ms]), nm, lo


def boot_mean(scores, entry_dates):
    """Month-block bootstrap (P.boot_idx, mean block 3, 2000 draws) of the mean score. -> dict(mean, lo, hi, p)."""
    sc = np.asarray(scores, float)
    mi, nm, _ = month_index(entry_dates)
    S = np.bincount(mi, weights=sc, minlength=nm)
    N = np.bincount(mi, minlength=nm).astype(float)
    idx = P.boot_idx(nm, B, BLOCK, SEED)
    num, den = S[idx].sum(1), N[idx].sum(1)
    with np.errstate(invalid="ignore", divide="ignore"):
        dm = num / den
    dm = dm[np.isfinite(dm)]
    obs = float(sc.mean())
    p = (1 + int(np.sum(dm - obs >= obs))) / (B + 1)
    return {"mean": obs, "lo": float(np.percentile(dm, CI_LO)), "hi": float(np.percentile(dm, CI_HI)), "p": float(p), "months": int(nm)}


def basket_annual(events, scores):
    """Equal-weight basket, <= 20 open positions, each 1/20 of capital, idle capital = SPY. -> (annual excess pt/yr, taken, years)."""
    order = sorted(range(len(events)), key=lambda i: (events[i]["e"], events[i]["ticker"]))
    open_x, taken = [], []
    for i in order:
        ev = events[i]
        open_x = [x for x in open_x if x > ev["e"]]
        if len(open_x) < MAX_POS:
            open_x.append(ev["x"])
            taken.append(i)
    if not taken:
        return 0.0, 0, 0.0
    first = min(events[i]["entry"] for i in taken)
    last = max(events[i]["exit"] for i in taken)
    years = (d_ord(last) - d_ord(first)) / 365.25
    tot = sum(scores[i] for i in taken) / MAX_POS
    return 100.0 * tot / years, len(taken), years


def summarize(sig, events):
    dev, uns, sd = split(events)
    res = {"label": SIGNALS[sig], "n_eligible": len(events), "split_date": sd}
    sd_ = lambda L, **kw: [score(e, sig, **kw) for e in L]
    res["develop"] = {"n": len(dev), "mean": float(np.mean(sd_(dev))) if dev else None,
                      "gross_mean": float(np.mean(sd_(dev, kind="gross"))) if dev else None,
                      "first": dev[0]["filing"] if dev else None, "last": dev[-1]["filing"] if dev else None}
    u = {"n": len(uns), "first": uns[0]["filing"] if uns else None, "last": uns[-1]["filing"] if uns else None}
    if uns:
        net = sd_(uns)
        bm = boot_mean(net, [e["entry"] for e in uns])
        ann, taken, years = basket_annual(uns, net)
        bm2 = boot_mean(sd_(uns, bench="ew"), [e["entry"] for e in uns])
        v63 = [score(e, sig, h=63) for e in uns if np.isfinite(e["ret63"])]
        v63ew = [score(e, sig, bench="ew", h=63) for e in uns if np.isfinite(e["ret63"]) and np.isfinite(e["ew63"])]
        large = [score(e, sig) for e in uns if e["large"]]
        small = [score(e, sig) for e in uns if not e["large"]]
        u.update({"mean": bm["mean"], "ci_lo": bm["lo"], "ci_hi": bm["hi"], "p": bm["p"], "months": bm["months"],
                  "gross_mean": float(np.mean(sd_(uns, kind="gross"))), "hit_rate_net": float(np.mean(np.array(net) > 0)),
                  "annual_pt": ann, "taken": taken, "years": years, "events_per_year_taken": taken / years if years else None,
                  "vs_ew_mean": bm2["mean"], "vs_ew_ci_lo": bm2["lo"], "vs_ew_ci_hi": bm2["hi"], "vs_ew_p": bm2["p"],
                  "d63_n": len(v63), "d63_mean": float(np.mean(v63)) if v63 else None, "d63_vs_ew_mean": float(np.mean(v63ew)) if v63ew else None,
                  "large_n": len(large), "large_mean": float(np.mean(large)) if large else None,
                  "small_n": len(small), "small_mean": float(np.mean(small)) if small else None,
                  "mean_rt_cost": float(np.mean([e["rt_cost"] for e in uns])),
                  "by_year": {y: {"n": sum(1 for e in uns if e["entry"][:4] == y), "mean": float(np.mean([score(e, sig) for e in uns if e["entry"][:4] == y]))}
                              for y in sorted({e["entry"][:4] for e in uns})}})
    res["unseen"] = u
    res["conditions"] = verdict_conditions(res)
    res["verdict"] = "KEEP" if all(res["conditions"].values()) else "NO-EDGE OOS"
    return res


def verdict_conditions(res):
    u, d = res["unseen"], res["develop"]
    return {"n_unseen>=100": u["n"] >= MIN_UNSEEN, "unseen_mean>0": bool(u.get("mean") is not None and u["mean"] > 0),
            "ci98.75_lo>0": bool(u.get("ci_lo") is not None and u["ci_lo"] > 0), "develop_mean>0": bool(d["mean"] is not None and d["mean"] > 0),
            "annual>=1.0pt": bool(u.get("annual_pt") is not None and u["annual_pt"] >= MIN_PT)}


# ================================================================== run
def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def pct(x, d=2):
    return "-" if x is None else f"{100 * x:+.{d}f}%"


def render_md(res):
    m = res["meta"]
    L = [f"# Insider protocol I1 results (run {m['run_utc']})", "",
         f"Protocol: tools/insider/PROTOCOL_I1.md, sha256 `{m['protocol_sha256']}` (matches PROTOCOL_I1.sha256: {m['protocol_hash_ok']}). Runner tools/insider/run_i1.py sha256 `{m['runner_sha256']}`. Run once.",
         "", f"Universe: {m['universe_n']} tickers (current S&P 500 union Nasdaq-100, as of {m['universe_asof']}); **survivorship-biased** (current constituents applied to 2014-2026; "
         f"excess vs SPY is biased upward, so a pass would be inflated, a fail is not rescued by it).",
         f"Insider data: SEC Insider Transactions Data Sets {m['first_filing']} .. {m['last_filing']} ({m['n_filings']:,} Form 4/4A filings, {m['n_rows']:,} lines). "
         f"Tickers unmapped to an issuer CIK: {len(m['unmapped'])} ({', '.join(m['unmapped']) or 'none'}). Mapped but no Form 4 filings (foreign filers, spin-offs, other share classes): "
         f"{len(m['mapped_no_rows'])} ({', '.join(m['mapped_no_rows']) or 'none'}). Tickers with no Yahoo price series: {len(m['price_errors'])} ({', '.join(m['price_errors']) or 'none'}). "
         f"Price data to {m['last_price_bar']}.", "",
         "Net excess = (stock - SPY) open-to-open over 21 trading days from the next-day open after the Form 4 filing date, minus round-trip costs (20 bp large / 50 bp otherwise); "
         "I-C is scored as -(excess) - cost (avoid flag). Bonferroni alpha 0.0125, CI = 98.75% month-block bootstrap.", "",
         "| signal | n dev / unseen | dev mean | unseen mean (net) | 98.75% CI | p (1-sided) | gross | annualised | verdict |", "|---|---|---|---|---|---|---|---|---|"]
    for k, s in res["signals"].items():
        u, d = s["unseen"], s["develop"]
        if u["n"]:
            L.append(f"| {k} {s['label']} | {d['n']} / {u['n']} | {pct(d['mean'])} | {pct(u['mean'])} | [{pct(u['ci_lo'])}, {pct(u['ci_hi'])}] | {u['p']:.3f} | "
                     f"{pct(u['gross_mean'])} | {u['annual_pt']:+.2f} pt/yr | **{s['verdict']}** |")
        else:
            L.append(f"| {k} {s['label']} | {d['n']} / 0 | - | - | - | - | - | - | **{s['verdict']}** |")
    L += ["", "KEEP needs all of: >= 100 unseen events, unseen mean > 0, CI lower bound > 0, develop mean > 0, annualised >= +1.0 pt/yr. Conditions met per signal:", ""]
    for k, s in res["signals"].items():
        L.append(f"- {k}: " + ", ".join(f"{c}={'yes' if v else 'NO'}" for c, v in s["conditions"].items()))
    L += ["", "## Detail (secondary, not deciding)", ""]
    for k, s in res["signals"].items():
        u, d = s["unseen"], s["develop"]
        L.append(f"### {k} {s['label']}")
        L.append(f"- eligible events {s['n_eligible']} (develop {d['n']} {d['first']}..{d['last']}; unseen {u['n']} {u['first']}..{u['last']}; split {s['split_date']}); "
                 f"dropped before the split: {json.dumps(res['dropped'][k])}")
        if u["n"]:
            L.append(f"- unseen: mean net {pct(u['mean'])}, gross {pct(u['gross_mean'])}, hit rate (net>0) {u['hit_rate_net']:.0%}, mean round-trip cost {100 * u['mean_rt_cost']:.2f}%, "
                     f"annualised {u['annual_pt']:+.2f} pt/yr from {u['taken']} taken events over {u['years']:.1f} years ({u['events_per_year_taken']:.1f}/yr, cap {MAX_POS} positions)")
            L.append(f"- vs equal-weight same-universe basket: mean {pct(u['vs_ew_mean'])}, CI [{pct(u['vs_ew_ci_lo'])}, {pct(u['vs_ew_ci_hi'])}], p {u['vs_ew_p']:.3f}")
            L.append(f"- 63-day hold (n={u['d63_n']}, overlaps allowed): mean net vs SPY {pct(u['d63_mean'])}, vs basket {pct(u['d63_vs_ew_mean'])}")
            L.append(f"- cost buckets: large n={u['large_n']} mean {pct(u['large_mean'])}; other n={u['small_n']} mean {pct(u['small_mean'])}")
            L.append("- by entry year: " + ", ".join(f"{y} n={v['n']} {pct(v['mean'], 1)}" for y, v in u["by_year"].items()))
        L.append("")
    L += ["## Trials", f"Trials in the shared ledger after this run: {res['meta']['ledger_trials']} distinct (4 added by I1; Bonferroni within I1 is 0.0125; across the whole ledger the multiplicity is larger).", ""]
    return "\n".join(L)


def main():
    pro = HERE / "PROTOCOL_I1.md"
    hashed = (HERE / "PROTOCOL_I1.sha256").read_text().split()[0]
    if sha256(pro) != hashed:
        raise SystemExit("protocol hash mismatch: refusing to run")
    if (HERE / "results_I1.json").exists() and not os.environ.get("I1_FORCE_RERUN_SAME_PROTOCOL"):
        raise SystemExit("results_I1.json exists: the protocol is run ONCE")
    uni = I.load_universe()
    rows = I.read_events()
    meta_t = json.loads(I.meta_file().read_text())
    print("triggers ...", flush=True)
    trig = all_triggers(rows)
    tickers = sorted({u["ticker"] for u in uni})
    print("prices ...", flush=True)
    world = build_world(tickers, progress=lambda m: print(m, flush=True))
    events, dropped = make_events(trig, world)
    signals = {k: summarize(k, events[k]) for k in SIGNALS}
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for k, s in signals.items():
        u = s["unseen"]
        P.record_trial({"timestamp": now, "signal": f"insider:{k}", "symbol": "SP500+NDX100", "start": "2014-01-01", "cost_bps": COST_LARGE,
                        "cash": "excess vs SPY 21d next-open (10bp/side large, 25bp other)", "unseen_excess_vs_matched_pt": round(u["annual_pt"], 3) if u["n"] else None,
                        "unseen_sharpe": None, "p": round(u["p"], 4) if u["n"] else None, "verdict": s["verdict"]})
    res = {"protocol": "I1", "signals": signals, "dropped": dropped, "universe_tickers": tickers,
           "meta": {"run_utc": now, "protocol_sha256": sha256(pro), "protocol_hash_ok": sha256(pro) == hashed, "runner_sha256": sha256(__file__),
                    "universe_n": len(tickers), "universe_asof": json.loads((HERE / "universe.meta.json").read_text())["retrieved"],
                    "first_filing": meta_t["first_filing"], "last_filing": meta_t["last_filing"], "n_filings": meta_t["filings"], "n_rows": meta_t["rows"],
                    "unmapped": meta_t["unmapped"], "mapped_no_rows": meta_t.get("mapped_no_rows", []), "price_errors": sorted(world["errors"]),
                    "last_price_bar": str(world["dates"][-1]), "ledger_trials": P.count_trials(),
                    "survivorship": "current constituents applied to history"}}
    (HERE / "results_I1.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    I.data_path().mkdir(parents=True, exist_ok=True)
    (I.data_path() / "results_I1.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    (HERE / "RESULTS_I1.md").write_text(render_md(res) + "\n")
    for k, s in signals.items():
        u = s["unseen"]
        print(k, s["verdict"], "n_unseen", u["n"], "mean", u.get("mean"), "ci", u.get("ci_lo"), "p", u.get("p"), "ann", u.get("annual_pt"))


if __name__ == "__main__":
    main()
