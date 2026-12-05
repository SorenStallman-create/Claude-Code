"""mt screen: automatic, ranked stock screener + the honest cross-sectional test of its factors + a forward ledger.

Commands
  mt screen [--top 20] [--universe all|sp100|ndx|custom] [--symbols A B ..] [--factors a,b] [--weights mom=1,quality=1]
            [--min-adv-usd 20e6] [--no-test] [--json]            rank the universe as of the last settled close
  mt screen log [--top 20]                                       append today's ranking to $MT_DATA/screen_ledger.jsonl (idempotent per as_of)
  mt screen score                                                score matured ledger entries (21 trading days) vs universe and SPY
  mt screen-test [--start 2010] [--rebalance monthly] [--json]   walk-forward cross-sectional test of every factor and the composite

THE RANKING IS DESCRIPTIVE. Earlier walk-forward studies in this project (top-N stock picks, smart money, insiders, macro/trend)
found no edge beyond S1. Every `mt screen` run therefore carries the SKILL tag of the cached `mt screen-test`; a ranking whose
test says NO-EDGE is a sort order, not a forecast.

FACTORS (fixed, pre-registered 2026-12-04 before any test was run; raw value -> cross-sectional z, winsorized at +-3 after a 5-robust-sigma pre-clip, higher = better)
  mom12_1  adj close[t-21] / adj close[t-252] - 1                       12-1 month total return
  trend    ln(px / SMA200) + 0.05 * sign(SMA50 - SMA200)                price vs 200d mean plus 50>200 flag
  lowvol   -(stdev of 252 daily log returns) * sqrt(252)                low realized vol
  rev1m    -(adj close[t] / adj close[t-21] - 1)                        1-month reversal; tested separately, default weight 0
  quality  mean of z(gross profit TTM / total assets) and z(operating income TTM / revenue TTM), re-standardized
  growth   revenue TTM / revenue TTM one year earlier - 1
  value    mean of z(net income TTM / market cap) and z(FCF TTM / market cap), re-standardized; FCF = op. cash flow - capex
           market cap = settled close x shares (10-K/10-Q cover count, else weighted diluted shares), shares re-expressed in today's
           split units (Yahoo closes are split-adjusted). Multi-class filers (GOOGL, META) have no cover count in companyfacts and
           use weighted diluted shares.
  Fundamentals come ONLY from SEC XBRL companyfacts rows whose `filed` date <= the as-of date (point-in-time; restated values
  that were filed later are not used). Missing facts drop that factor for that name and set the NOFUND flag.
  Composite = weighted mean of the z's a name has (>= 2 needed). Default weights = equal weight of the factors that PASSED the
  unseen test AND survived Bonferroni (tag `tested`), else equal weight of the six (mom12_1 trend lowvol quality growth value; rev1m = 0). The skill tag always belongs to
  the pre-registered six-factor equal-weight composite (selection-free), never to a composite chosen on unseen data.

TEST (`screen-test`): at each month-end t rank on data <= t, hold the equal-weight top quintile (and decile) for the next month.
  Benchmarks: equal-weight universe of the SAME scored names (gross, frictionless: a conservative hurdle) and SPY. Costs 10 bp per
  side on the actual traded weights (weights drift between rebalances). Rank IC = Spearman, t-stat on non-overlapping months,
  IC information ratio = mean/stdev of monthly IC. Develop = first 60% of valid months, unseen = last 40%.
  PASS (on UNSEEN only) = top-quintile excess over the equal-weight universe after costs >= +1.0 pt/yr (CAGR difference) AND
  one-sided stationary-block-bootstrap p < 0.05 (3-month blocks, 2000 draws) AND develop excess > 0 AND unseen IC > 0.
  Trials are counted in $MT_DATA/trials.jsonl (family `screen:`); Bonferroni p = p x trials shown beside every verdict.
  Tag: tested = PASS and Bonferroni-adjusted p < 0.05; weak = PASS before Bonferroni only; no-edge otherwise.
  SURVIVORSHIP BIAS: the universe is a hard-coded list of CURRENT large caps. Names that later fell out of the index (or died) are
  absent, so past winners are over-represented: momentum, trend and growth results are inflated, equal-weight universe returns are
  inflated. No numeric haircut is applied; a PASS here would still need re-testing on point-in-time constituents.

`mt screen --json` (stable keys; the UI reads it)
  as_of, universe, universe_n (names ranked), universe_total, rows[{symbol, name, rank, score, factors{mom12_1,trend,lowvol,quality,
  growth,value[,rev1m]} (z or null), price, vol_ann_pct, ret_1m_pct, dd_pct, warnings[], flags[], adv_usd}], weights{factor: w},
  skill{tag: no-edge|weak|tested, ic, icir, spread_pct_yr (top-minus-bottom quintile), excess_pct_yr (top quintile vs equal-weight
  universe after costs), p, p_bonferroni, n_months, oos: true, survivorship_bias: true}, warnings, source, retrieved_utc
"""
import bisect
import datetime as dt
import hashlib
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import core
from . import predict as P
from . import paths
from .core import MTError, PURPLE, color, emit, get_json, table
from .market import YF, _norm

VERSION = "screen-v1"
SOURCE = "Yahoo Finance daily bars (adj close = total return) + SEC EDGAR XBRL companyfacts (point-in-time, filed <= as-of)"
PX_START = 1136073600            # 2006-01-01 UTC: warm-up for the 252-day lookbacks before a 2009-2010 test start
PX_TTL = 12 * 3600
FACTS_TTL = 3 * 86400
FACTS_MIN_FILED = dt.date(2009, 6, 1).toordinal()
CLIP = 3.0
MIN_FACTORS = 2                  # factors a name needs for a composite score
MIN_NAMES = 20                   # smallest cross-section scored in a month
MIN_COVER = 0.5                  # share of priced names that must carry a fundamentals factor for the month to count
COST_BPS = 10.0                  # per side, on traded weight
SPLIT = 0.6
ALPHA = 0.05
MIN_EXCESS_PT = 1.0
STALE_MAX_GAP = 5                # calendar days a bar may lag the grid before the name is dropped
FUND_STALE_DAYS = 200            # latest revenue period older than this at the as-of date -> fundamentals dropped
TECH = ("mom12_1", "trend", "lowvol", "rev1m")
FUND = ("quality", "growth", "value")
FACTORS = ("mom12_1", "trend", "lowvol", "quality", "growth", "value", "rev1m")
SCORE_FACTORS = ("mom12_1", "trend", "lowvol", "quality", "growth", "value")
SHORT = {"mom12_1": "MOM", "trend": "TRD", "lowvol": "LVL", "quality": "QLT", "growth": "GRW", "value": "VAL", "rev1m": "REV"}
ALIASES = {"mom": "mom12_1", "mom12_1": "mom12_1", "momentum": "mom12_1", "trend": "trend", "lowvol": "lowvol", "vol": "lowvol",
           "lvl": "lowvol", "rev1m": "rev1m", "rev": "rev1m", "reversal": "rev1m", "quality": "quality", "qual": "quality",
           "growth": "growth", "grow": "growth", "value": "value", "val": "value"}

# ----------------------------------------------------------------------------------------------- universe
# CURRENT-constituent lists (hard-coded, as of late 2026): SURVIVORSHIP-BIASED by construction. Foreign filers without 10-K XBRL
# (ASML, AZN, PDD, ARM; BNY = the former BK) and BRK-B (multi-class share count) are left out on purpose; GOOG is left out (GOOGL stands for Alphabet).
SP100 = ("AAPL ABBV ABT ACN ADBE AIG AMD AMGN AMT AMZN AVGO AXP BA BAC BKNG BLK BMY BNY C CAT CL CMCSA COF COP COST CRM CSCO CVS CVX "
         "DE DHR DIS DUK EMR FDX GD GE GILD GM GOOGL GS HD HON IBM INTC INTU ISRG JNJ JPM KO LIN LLY LMT LOW MA MCD MDLZ MDT MET "
         "META MMM MO MRK MS MSFT NEE NFLX NKE NOW NVDA ORCL PEP PFE PG PLTR PM PYPL QCOM RTX SBUX SCHW SO SPG T TGT TMO TMUS TSLA "
         "TXN UBER UNH UNP UPS USB V VZ WFC WMT XOM").split()
NDX_EXTRA = "ADI ADP AMAT ANET CDNS CRWD CSX KLAC LRCX MAR MRVL MU NXPI ORLY PANW REGN ROP SNPS VRTX WDAY".split()
# Nasdaq-100 members (current), sp100 overlap included; used by --universe ndx
NDX = ("AAPL ABNB ADBE ADI ADP AEP AMAT AMD AMGN AMZN ANET APP AVGO BKNG BKR CDNS CEG CHTR CMCSA COST CPRT CRWD CSCO CSX DASH DDOG "
       "EA EXC FAST FTNT GEHC GILD GOOGL HON IDXX INTC INTU ISRG KDP KHC KLAC LIN LRCX LULU MAR MDLZ MELI META MNST MRVL MSFT MU "
       "NFLX NVDA NXPI ODFL ORLY PANW PAYX PCAR PEP PLTR PYPL QCOM REGN ROP ROST SBUX SNPS TMUS TSLA TTD TTWO TXN VRTX WDAY XEL").split()
UNIVERSES = {"sp100": tuple(SP100), "ndx": tuple(NDX), "all": tuple(dict.fromkeys(SP100 + NDX_EXTRA))}
UNIVERSE_NOTE = ("CURRENT-constituent list (hard-coded): survivorship-biased. Past index members that were dropped or died are absent, "
                 "so historical winners are over-represented; momentum/trend/growth results are inflated.")


def resolve_universe(kind="all", symbols=None):
    """-> (label, [symbols]). Given symbols always make a custom universe."""
    if symbols:
        syms = list(dict.fromkeys(s.upper().strip().replace(".", "-") for s in symbols if s.strip()))
        return "custom", syms
    if kind == "custom":
        raise MTError("--universe custom needs --symbols A B C ...")
    if kind not in UNIVERSES:
        raise MTError(f"unknown universe {kind!r} (sp100, ndx, all, custom)")
    return kind, list(UNIVERSES[kind])


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _err(msg):
    print(msg, file=sys.stderr, flush=True)


def cache_dir():
    p = Path(core.CACHE_DIR) / "screen"
    p.mkdir(parents=True, exist_ok=True)
    return p


# ================================================================================ cross-sectional primitives
def zscore_cs(x, clip=CLIP):
    """Cross-sectional z (ddof=1) winsorized at +-clip. Non-finite -> NaN; fewer than 3 finite values -> all NaN; zero spread -> 0."""
    x = np.asarray(x, float)
    out = np.full(x.shape, np.nan)
    m = np.isfinite(x)
    if m.sum() < 3:
        return out
    v = x[m]
    med = np.median(v)
    mad = 1.4826 * np.median(np.abs(v - med))
    if mad > 0:                       # pre-winsorize at 5 robust sigmas so one absurd value (a bad XBRL row) cannot own the stdev
        v = np.clip(v, med - 5 * mad, med + 5 * mad)
    sd = v.std(ddof=1)
    out[m] = 0.0 if sd < 1e-12 else np.clip((v - v.mean()) / sd, -clip, clip)
    return out


def combine_components(comps):
    """Quality/value style factor: z each component, average what is available, re-standardize (winsorized)."""
    zs = np.array([zscore_cs(c) for c in comps])
    if zs.size == 0:
        return np.array([])
    cnt = np.isfinite(zs).sum(0)
    avg = np.where(cnt > 0, np.where(np.isfinite(zs), zs, 0.0).sum(0) / np.maximum(cnt, 1), np.nan)
    return zscore_cs(avg)


def composite_score(Z, weights, min_factors=MIN_FACTORS):
    """Z: {factor: array(N)}; weights {factor: w}. Weighted mean over the factors a name has; NaN with < min_factors."""
    N = len(next(iter(Z.values())))
    min_factors = min(min_factors, max(1, sum(1 for w in weights.values() if w)))
    num, den, cnt = np.zeros(N), np.zeros(N), np.zeros(N)
    for f, w in weights.items():
        if not w or f not in Z:
            continue
        ok = np.isfinite(Z[f])
        num += np.where(ok, w * np.where(ok, Z[f], 0.0), 0.0)
        den += np.where(ok, abs(w), 0.0)
        cnt += ok
    with np.errstate(all="ignore"):
        return np.where((cnt >= min_factors) & (den > 0), num / den, np.nan)


def _rank(x):
    u, inv, cnt = np.unique(x, return_inverse=True, return_counts=True)
    avg = np.cumsum(cnt) - (cnt - 1) / 2.0
    return avg[inv]


def spearman(a, b):
    a, b = np.asarray(a, float), np.asarray(b, float)
    if len(a) < 3:
        return float("nan")
    ra, rb = _rank(a) - (len(a) + 1) / 2.0, _rank(b) - (len(b) + 1) / 2.0
    d = math.sqrt(float((ra * ra).sum() * (rb * rb).sum()))
    return float((ra * rb).sum() / d) if d > 0 else float("nan")


# ================================================================================ price-based factors
def tech_raw(A, i):
    """Raw technical factors at row i of the adj-close matrix A (T,N). Uses A[:i+1] ONLY (no look-ahead)."""
    N = A.shape[1]
    out = {k: np.full(N, np.nan) for k in TECH}
    if i < 252:
        return out
    with np.errstate(all="ignore"):
        p = A[i]
        out["mom12_1"] = A[i - 21] / A[i - 252] - 1.0
        s200, s50 = A[i - 199:i + 1].mean(0), A[i - 49:i + 1].mean(0)
        out["trend"] = np.log(p / s200) + 0.05 * np.sign(s50 - s200)
        out["lowvol"] = -np.diff(np.log(A[i - 252:i + 1]), axis=0).std(0, ddof=1) * math.sqrt(252)
        out["rev1m"] = -(p / A[i - 21] - 1.0)
    for k in out:
        out[k] = np.where(np.isfinite(out[k]), out[k], np.nan)
    return out


# ================================================================================ point-in-time fundamentals
def _tags():
    from . import sec
    return {"rev": sec.REV_TAGS, "cogs": sec.COGS_TAGS, "gp": sec.GP_TAGS, "oi": sec.OPINC_TAGS, "ni": sec.NI_TAGS,
            "ocf": sec.OCF_TAGS, "capex": sec.CAPEX_TAGS, "assets": sec.ASSET_TAGS}, sec.FIN_FORMS


SHARE_TAG = "WeightedAverageNumberOfDilutedSharesOutstanding"


def compact_facts(cf, cik=None):
    """Reduce a SEC companyfacts payload to the rows this module needs:
    {"name", "cik", "tags": {tag: [[start_ord|0, end_ord, val, filed_ord], ...] sorted by filed}, "cover": [[end, val, filed, accn]]}."""
    tg, forms = _tags()
    gaap = {}
    for tax in ("ifrs-full", "us-gaap"):
        gaap.update(cf.get("facts", {}).get(tax, {}))

    def rows(node, unit):
        out = []
        for e in (node or {}).get("units", {}).get(unit, []):
            if e.get("form") not in forms or e.get("fp") is None or not e.get("filed") or "end" not in e:
                continue
            try:
                en = dt.date.fromisoformat(e["end"]).toordinal()
                st = dt.date.fromisoformat(e["start"]).toordinal() if e.get("start") else 0
                fl = dt.date.fromisoformat(e["filed"]).toordinal()
            except ValueError:
                continue
            out.append([st, en, e["val"], fl])
        out.sort(key=lambda r: r[3])
        return out
    tags = {}
    for lst in tg.values():
        for t in lst:
            r = rows(gaap.get(t), "USD")
            if r:
                tags[t] = r
    r = rows(gaap.get(SHARE_TAG), "shares")
    if r:
        tags[SHARE_TAG] = r
    cover = []
    for e in ((cf.get("facts", {}).get("dei", {}).get("EntityCommonStockSharesOutstanding") or {}).get("units", {}).get("shares", [])):
        try:
            cover.append([dt.date.fromisoformat(e["end"]).toordinal(), e["val"], dt.date.fromisoformat(e["filed"]).toordinal(), e.get("accn")])
        except (KeyError, ValueError):
            pass
    cover.sort(key=lambda r: r[2])
    return {"name": cf.get("entityName"), "cik": cik if cik is not None else cf.get("cik"), "tags": tags, "cover": cover, "v": 1}


class _Ends:
    """Periods of one XBRL tag known at the as-of date: ends[end_ord][start_ord] = value (latest filed wins)."""
    __slots__ = ("rows", "ptr", "ends")

    def __init__(self, rows):
        self.rows, self.ptr, self.ends = rows, 0, {}

    def advance(self, D):
        r, n = self.rows, len(self.rows)
        while self.ptr < n and r[self.ptr][3] <= D:
            s, e, v, _ = r[self.ptr]
            self.ends.setdefault(e, {})[s] = v
            self.ptr += 1


def _ttm_at(ends, E):
    """Trailing-12-month flow ending exactly at E, from facts known now. Routes: a reported 12M period; or FY + YTD - prior-year YTD."""
    cur = ends.get(E)
    if not cur:
        return None
    for s, v in cur.items():
        if s and 350 <= E - s <= 385:
            return v
    for s, v in cur.items():
        if not s or not (78 <= E - s <= 300):
            continue
        fy = None
        for e2 in range(s - 4, s + 3):
            for s2, v2 in (ends.get(e2) or {}).items():
                if s2 and 350 <= e2 - s2 <= 385:
                    fy = v2
        if fy is None:
            continue
        for e3 in range(E - 372, E - 355):
            for s3, v3 in (ends.get(e3) or {}).items():
                if s3 and abs((e3 - s3) - (E - s)) <= 10 and abs(s3 - (s - 364)) <= 10:
                    return fy + v - v3
    return None


def _ttm_latest(ends):
    for E in sorted(ends, reverse=True)[:10]:
        v = _ttm_at(ends, E)
        if v is not None:
            return E, v
    return None


def _cover_shares(cover, cover_filed, D):
    j = bisect.bisect_right(cover_filed, D) - 1
    if j < 0:
        return None
    end, accn = cover[j][0], cover[j][3]
    vals = {r[1] for r in cover[:j + 1] if r[0] == end and r[3] == accn}
    return end, float(sum(vals))


def _snap(st, D):
    """One fundamentals snapshot at date ordinal D from advanced _Ends state. None if there is no revenue TTM yet."""
    best = None
    for t, en in st["rev"]:
        r = _ttm_latest(en.ends)
        if r and (best is None or (r[0], abs(r[1])) > (best[0], abs(best[1]))):
            best = (r[0], r[1], en)
    if best is None:
        return None
    E, rev, rev_en = best

    def at(key, Eref):
        for t, en in st[key]:
            v = _ttm_at(en.ends, Eref)
            if v is not None:
                return v
        return None
    gp = at("gp", E)
    if gp is None:
        c = at("cogs", E)
        gp = rev - c if c is not None else None
    prev = None                      # same XBRL tag as the current TTM: a different tag can be a sub-line of revenue
    for Ep in sorted((e for e in rev_en.ends if E - 372 <= e <= E - 355), reverse=True):
        prev = _ttm_at(rev_en.ends, Ep)
        if prev is not None:
            break
    assets = None
    for t, en in st["assets"]:
        c = [e for e in en.ends if 0 in en.ends[e] and E - 20 <= e <= E + 20]
        if c:
            assets = en.ends[max(c)][0]
            break
    sh = _cover_shares(st["cover"], st["cover_filed"], D) if st["cover"] else None
    kind = "cover"
    if sh is None or sh[0] < E - 120:     # multi-class filers stopped tagging a cover count: an old one is not today's share count
        c = [(e, -(e - s), v) for t, en in st["shares"] for e, d in en.ends.items() for s, v in d.items() if s and 60 <= e - s <= 380]
        if c:
            e, _, v = max(c)
            sh, kind = (e, float(v)), "wad"
    return {"rev_end": E, "rev": rev, "rev_prev": prev, "gp": gp, "oi": at("oi", E), "ni": at("ni", E), "ocf": at("ocf", E),
            "capex": at("capex", E), "assets": assets, "shares_end": sh[0] if sh else None, "shares": sh[1] if sh else None,
            "shares_kind": kind if sh else None}


def pit_snapshots(comp, dates):
    """Fundamentals known at each date ordinal in `dates` (ascending): only rows with filed <= date. -> list of snapshot|None."""
    tg, _ = _tags()
    st = {k: [(t, _Ends(comp["tags"][t])) for t in lst if t in comp["tags"]] for k, lst in tg.items()}
    st["shares"] = [(SHARE_TAG, _Ends(comp["tags"][SHARE_TAG]))] if SHARE_TAG in comp["tags"] else []
    st["cover"] = comp.get("cover") or []
    st["cover_filed"] = [r[2] for r in st["cover"]]
    ends_lists = [v for k, v in st.items() if k not in ("cover", "cover_filed")]
    out = []
    for D in dates:
        for lst in ends_lists:
            for _, en in lst:
                en.advance(D)
        out.append(_snap(st, D))
    return out


def split_factor(splits, after):
    f = 1.0
    for d, r in splits or ():
        if d > after:
            f *= r
    return f


EMPTY_COMP = {"gpa": float("nan"), "opm": float("nan"), "growth": float("nan"), "ey": float("nan"), "fcfy": float("nan")}


def fund_components(snap, px, D, splits):
    """-> (dict gpa, opm, growth, ey, fcfy as floats or NaN, reason '' | 'stale' | 'none')."""
    out = dict(EMPTY_COMP)
    if snap is None:
        return out, "none"
    if D - snap["rev_end"] > FUND_STALE_DAYS:
        return out, "stale"
    rev = snap["rev"]
    if snap["gp"] is not None and snap["assets"]:
        out["gpa"] = snap["gp"] / snap["assets"]
    if snap["oi"] is not None and rev:
        out["opm"] = snap["oi"] / rev
    if snap["rev_prev"] and snap["rev_prev"] > 0 and rev is not None:
        out["growth"] = rev / snap["rev_prev"] - 1.0
    if snap["shares"] and snap["shares"] > 0 and px and px > 0 and snap["shares_end"] and snap["shares_end"] >= snap["rev_end"] - 120:
        mc = px * snap["shares"] * split_factor(splits, snap["shares_end"])
        if mc > 0:
            if snap["ni"] is not None:
                out["ey"] = snap["ni"] / mc
            if snap["ocf"] is not None and snap["capex"] is not None:
                out["fcfy"] = (snap["ocf"] - abs(snap["capex"])) / mc
    return out, ""


def fund_z(comps):
    """comps: list (N) of component dicts -> {quality, growth, value} z arrays."""
    g = lambda k: np.array([c[k] for c in comps], float)
    return {"quality": combine_components([g("gpa"), g("opm")]), "growth": zscore_cs(g("growth")),
            "value": combine_components([g("ey"), g("fcfy")])}


# ================================================================================ data loading
def load_px(sym, ttl=PX_TTL):
    """Daily series for one symbol: dates, close (split-adj), adj (total return), volume, splits [(date_ord, ratio)], name."""
    s = _norm(sym)
    j = get_json(YF.format(s), {"period1": PX_START, "period2": 2000000000, "interval": "1d", "events": "div,splits"}, ttl=ttl)
    d = P.parse_chart(j)
    res = j["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", 0)
    day = lambda t: (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + off)).date()
    vmap = {}
    for t, v in zip(res.get("timestamp") or [], ((res["indicators"].get("quote") or [{}])[0].get("volume") or [])):
        if v is not None:
            vmap[day(t)] = float(v)
    d["volume"] = np.array([vmap.get(x.astype(dt.date), np.nan) for x in d["dates"]])
    sp = []
    for e in ((res.get("events") or {}).get("splits") or {}).values():
        try:
            sp.append((day(e["date"]).toordinal(), float(e["numerator"]) / float(e["denominator"])))
        except (KeyError, ValueError, ZeroDivisionError):
            pass
    d["splits"] = sorted(sp)
    d["name"] = res["meta"].get("longName") or res["meta"].get("shortName") or sym
    d["symbol"] = sym
    return d


_cik = {}


def cik_map():
    if not _cik:
        from . import sec
        for r in sec._tickers():
            _cik.setdefault(r["ticker"].upper().replace(".", "-"), int(r["cik_str"]))
    return _cik


def _facts_path(sym):
    return cache_dir() / "facts" / f"{sym}.json"


def facts_fresh(sym, ttl=FACTS_TTL):
    p = _facts_path(sym)
    return p.exists() and time.time() - p.stat().st_mtime < ttl


def load_facts(sym, ttl=FACTS_TTL):
    """Compact PIT-ready companyfacts for one ticker (disk cache `ttl` s; fetched paced <= 7 req/s). None if unavailable."""
    p = _facts_path(sym)
    if facts_fresh(sym, ttl):
        try:
            return json.loads(p.read_text(encoding="utf-8-sig"))
        except ValueError:
            pass
    from . import sec
    cik = cik_map().get(sym.upper())
    if cik is None:
        return None
    try:
        txt = sec._sec_get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", ttl=0, timeout=90, retries=2)
    except MTError:
        return None
    comp = compact_facts(json.loads(txt), cik)
    del txt
    p.parent.mkdir(parents=True, exist_ok=True)
    paths.atomic_write_text(p, json.dumps(comp))
    return comp


def load_prices(syms, bench_sym="SPY"):
    series, errors = {}, {}

    def px(s):
        try:
            return s, load_px(s), None
        except (MTError, KeyError, ValueError, IndexError) as e:
            return s, None, str(e)
    with ThreadPoolExecutor(8) as ex:
        for s, d, e in ex.map(px, list(dict.fromkeys(list(syms) + [bench_sym]))):
            if d is None:
                errors[s] = e
            else:
                series[s] = d
    if bench_sym not in series:
        raise MTError(f"benchmark {bench_sym}: {errors.get(bench_sym)}")
    return series, errors


def load_world(syms, bench_sym="SPY", progress=True):
    """Fetch everything the screen needs. -> {syms, series, errors, facts, bench}. A failing symbol is dropped with a warning."""
    t0 = time.time()
    series, errors = load_prices(syms, bench_sym)
    syms = [s for s in syms if s in series]
    todo = [s for s in syms if not facts_fresh(s)]
    done = [0]
    lock = threading.Lock()

    def fx(s):
        try:
            c = load_facts(s)
        except Exception as e:                       # one bad filer must not stop a 120-name run
            errors[s + ":facts"] = f"{type(e).__name__}: {e}"
            c = None
        if s in todo:
            with lock:
                done[0] += 1
                if progress and (done[0] % 10 == 0 or done[0] == len(todo)):
                    _err(f"  fundamentals {done[0]}/{len(todo)} fetched from SEC ({time.time() - t0:.0f}s)")
        return s, c
    if progress and todo:
        _err(f"mt screen: fetching SEC companyfacts for {len(todo)} names (paced <= 7 req/s; cached 3 days afterwards)")
    with ThreadPoolExecutor(6) as ex:
        facts = dict(ex.map(fx, syms))
    return {"syms": syms, "series": series, "errors": errors, "facts": facts, "bench": series[bench_sym], "bench_sym": bench_sym}


# ================================================================================ panels
def build_panel(series, bench, syms):
    """Aligned matrices on the benchmark's calendar: A adj close, C close, V volume (exact-date only) + last-bar lag in days per name."""
    grid = bench["dates"]
    T, N = len(grid), len(syms)
    A, C, V = (np.full((T, N), np.nan) for _ in range(3))
    lag = np.full(N, 9999)
    for j, s in enumerate(syms):
        d = series[s]
        dd = d["dates"]
        idx = np.searchsorted(dd, grid, side="right") - 1
        ok = idx >= 0
        gap = np.where(ok, (grid - dd[np.clip(idx, 0, None)]).astype("timedelta64[D]").astype(int), 99999)
        ok &= gap <= STALE_MAX_GAP
        A[ok, j] = d["adj"][idx[ok]]
        C[ok, j] = d["close"][idx[ok]]
        ex = ok & (gap == 0)
        if "volume" in d:
            V[ex, j] = d["volume"][idx[ex]]
        lag[j] = int((grid[-1] - dd[-1]).astype("timedelta64[D]").astype(int))
    return {"grid": grid, "A": A, "C": C, "V": V, "lag": lag, "syms": list(syms)}


def fund_tables(world, syms):
    """Per name: (filed_dates, snapshots) at every filing date >= 2009-06; None if no facts."""
    out = []
    for s in syms:
        comp = (world.get("facts") or {}).get(s)
        if not comp:
            out.append(None)
            continue
        dates = sorted({r[3] for rows in comp["tags"].values() for r in rows if r[3] >= FACTS_MIN_FILED})
        out.append((dates, pit_snapshots(comp, dates)) if dates else None)
    return out


def fund_at(tables, splits, C_row, D):
    """Fund components for every name at date ordinal D (snapshot = latest filing date <= D). -> (components list, reasons list)."""
    comps, why = [], []
    for j, t in enumerate(tables):
        if t is None:
            comps.append(dict(EMPTY_COMP))
            why.append("none")
            continue
        k = bisect.bisect_right(t[0], D) - 1
        c, w = fund_components(t[1][k] if k >= 0 else None, C_row[j], D, splits[j])
        comps.append(c)
        why.append(w)
    return comps, why


# ================================================================================ the cross-sectional test engine
def _cagr(x):
    x = np.asarray(x, float)
    return float(np.prod(1.0 + x) ** (12.0 / len(x)) - 1.0) if len(x) else float("nan")


def cs_test(S, R, spy=None, min_names=MIN_NAMES, min_cover=0.0, universe_n=None, cost_bps=COST_BPS, split=SPLIT, n_boot=2000, seed=11,
            block=3, keep=False):
    """Month-by-month cross-sectional test. S (M,N) signals known at t, R (M,N) next-month returns (NaN = unavailable), spy (M,) next-month SPY.
    Top quintile equal-weight vs the equal-weight set of scored names; costs on drifted-weight turnover; verdict on the last 40% only."""
    S, R = np.asarray(S, float), np.asarray(R, float)
    M, N = S.shape
    rec = {k: [] for k in ("ic", "top_g", "top_n", "bot_g", "dec_g", "dec_n", "ew", "spy", "turn", "n")}
    months = []
    w_top = w_dec = None
    for m in range(M):
        s, r = S[m], R[m]
        ok = np.isfinite(s) & np.isfinite(r)
        priced = int(np.isfinite(r).sum())
        need = max(min_names, int(math.ceil(min_cover * (universe_n or priced))))
        if ok.sum() < need:
            w_top = w_dec = None
            continue
        idx = np.where(ok)[0]
        sv, rv = s[idx], r[idx]
        order = np.lexsort((idx, -sv))
        n = len(idx)
        k5, k10 = max(1, n // 5), max(1, n // 10)
        legs = {}
        for name, k, prev in (("top", k5, w_top), ("dec", k10, w_dec)):
            sel = idx[order[:k]]
            w = np.zeros(N)
            w[sel] = 1.0 / k
            trade = np.abs(w - (prev if prev is not None else 0.0)).sum()
            g = float(r[sel].mean())
            drift = np.zeros(N)
            drift[sel] = (1.0 / k) * (1.0 + r[sel]) / (1.0 + g)
            legs[name] = (g, g - cost_bps / 1e4 * trade, drift, 0.5 * trade if prev is not None else float("nan"))
        w_top, w_dec = legs["top"][2], legs["dec"][2]
        rec["ic"].append(spearman(sv, rv))
        rec["top_g"].append(legs["top"][0])
        rec["top_n"].append(legs["top"][1])
        rec["bot_g"].append(float(r[idx[order[-k5:]]].mean()))
        rec["dec_g"].append(legs["dec"][0])
        rec["dec_n"].append(legs["dec"][1])
        rec["ew"].append(float(rv.mean()))
        rec["spy"].append(float(spy[m]) if spy is not None else float("nan"))
        rec["turn"].append(legs["top"][3])
        rec["n"].append(n)
        months.append(m)
    V = len(months)
    out = {"n_months": V, "months": months, "min_names": min_names}
    if V < 12:
        out.update({"valid": False, "reason": f"only {V} scored months (< 12)"})
        return out
    rec = {k: np.array(v, float) for k, v in rec.items()}
    k = int(round(split * V))

    def period(a, b, with_p):
        sl = slice(a, b)
        n = b - a
        ic = rec["ic"][sl]
        ic = ic[np.isfinite(ic)]
        sd = float(ic.std(ddof=1)) if len(ic) > 2 else float("nan")
        top_c, ew_c = _cagr(rec["top_n"][sl]), _cagr(rec["ew"][sl])
        d = {"n": n, "ic": float(ic.mean()) if len(ic) else None,
             "ic_t": float(ic.mean() / (sd / math.sqrt(len(ic)))) if sd > 0 else None, "icir": float(ic.mean() / sd) if sd > 0 else None,
             "excess_pt_yr": (top_c - ew_c) * 100, "spread_pt_yr": float(np.mean(rec["top_g"][sl] - rec["bot_g"][sl]) * 12 * 100),
             "top_cagr_pct": top_c * 100, "ew_cagr_pct": ew_c * 100, "decile_excess_pt_yr": (_cagr(rec["dec_n"][sl]) - ew_c) * 100,
             "hit_pct": float(np.mean(rec["top_n"][sl] > rec["ew"][sl]) * 100),
             "turnover_pct_mo": float(np.nanmean(rec["turn"][sl]) * 100) if np.isfinite(rec["turn"][sl]).any() else None,
             "gross_excess_pt_yr": (_cagr(rec["top_g"][sl]) - ew_c) * 100, "vs_spy_pt_yr": None, "p": None}
        sp = rec["spy"][sl]
        if np.isfinite(sp).all():
            d["vs_spy_pt_yr"] = (top_c - _cagr(sp)) * 100
        if with_p:
            d["p"] = P.boot_compare(rec["top_n"][sl], rec["ew"][sl], B=n_boot, block=block, seed=seed, ppy=12)["p"] if n >= 12 else 1.0
        return d
    dev, uns, full = period(0, k, False), period(k, V, True), period(0, V, True)
    why = []
    if uns["excess_pt_yr"] < MIN_EXCESS_PT:
        why.append(f"unseen excess {uns['excess_pt_yr']:+.2f} pt/yr < +{MIN_EXCESS_PT:.1f}")
    if uns["p"] >= ALPHA:
        why.append(f"p={uns['p']:.3f} >= {ALPHA}")
    if not dev["excess_pt_yr"] > 0:
        why.append(f"develop excess {dev['excess_pt_yr']:+.2f} pt/yr has the wrong sign")
    if not (uns["ic"] or 0) > 0:
        why.append("unseen IC <= 0")
    if keep:
        out["rec"] = {k: v.tolist() for k, v in rec.items()}
    out.update({"valid": True, "develop": dev, "unseen": uns, "full": full, "split_index": k, "pass": not why,
                "verdict": "PASS" if not why else "FAIL", "reasons": why, "avg_names": float(rec["n"].mean())})
    return out


def tag_for(res, n_trials):
    """tested = PASS and Bonferroni survivor; weak = PASS only before Bonferroni; no-edge otherwise."""
    if not res.get("valid") or not res.get("pass"):
        return "no-edge"
    return "tested" if min(1.0, res["unseen"]["p"] * max(1, n_trials)) < ALPHA else "weak"


# ================================================================================ trials
def screen_trials():
    return {P._tkey(r) for r in P.read_trials() if str(r.get("signal", "")).startswith("screen:")}


def record_screen_trial(factor, label, start, res):
    u = res["unseen"] if res.get("valid") else {}
    return P.record_trial({"timestamp": _now(), "signal": f"screen:{factor}:Q5", "symbol": label, "start": start, "cost_bps": COST_BPS,
                           "cash": "monthly", "unseen_excess_vs_matched_pt": P._r(u.get("excess_pt_yr"), 3), "p": P._r(u.get("p"), 4),
                           "verdict": res.get("verdict", "N/A")})


# ================================================================================ full test over a loaded world
def factor_panels(world, ix, pan=None):
    """Z-score panels (M,N) per factor at the row indices ix. Every row uses data <= that row only."""
    syms = world["syms"]
    pan = pan or build_panel(world["series"], world["bench"], syms)
    grid, A, C = pan["grid"], pan["A"], pan["C"]
    N, M = len(syms), len(ix)
    tables = fund_tables(world, syms)
    splits = [world["series"][s].get("splits") or [] for s in syms]
    Z = {f: np.full((M, N), np.nan) for f in FACTORS}
    for m, i in enumerate(ix):
        raw = tech_raw(A, i)
        for f in TECH:
            Z[f][m] = zscore_cs(raw[f])
        comps, _ = fund_at(tables, splits, C[i], int(grid[i].astype(dt.date).toordinal()))
        for f, z in fund_z(comps).items():
            Z[f][m] = z
    return Z


def build_test(world, label, start=2010, rebalance="monthly", n_boot=2000, record=True):
    if rebalance != "monthly":
        raise MTError("only --rebalance monthly is implemented")
    syms, bench = world["syms"], world["bench"]
    pan = build_panel(world["series"], bench, syms)
    grid, A = pan["grid"], pan["A"]
    N = len(syms)
    flags = P.month_end_flags(grid)
    years = grid.astype("datetime64[Y]").astype(int) + 1970
    ix = [int(i) for i in np.where(flags & (np.arange(len(grid)) >= 252) & (years >= max(int(start), 2009)))[0]]
    if len(ix) < 24:
        raise MTError(f"only {len(ix)} month-ends available from {start}; need >= 24")
    M = len(ix)
    Z = factor_panels(world, ix, pan)
    R = np.full((M, N), np.nan)
    sp = np.full(M, np.nan)
    for m in range(M - 1):
        with np.errstate(all="ignore"):
            R[m] = A[ix[m + 1]] / A[ix[m]] - 1.0
        sp[m] = bench["adj"][ix[m + 1]] / bench["adj"][ix[m]] - 1.0
    S_ = {f: Z[f][:-1] for f in FACTORS}
    S_["composite"] = np.array([composite_score({f: Z[f][m] for f in SCORE_FACTORS}, {f: 1.0 for f in SCORE_FACTORS}) for m in range(M - 1)])
    kw = dict(spy=sp[:-1], universe_n=int(np.isfinite(R[:-1]).sum(1).max()), n_boot=n_boot)
    res = {f: cs_test(S_[f], R[:-1], min_cover=(MIN_COVER if f in FUND else 0.0), **kw) for f in list(FACTORS) + ["composite"]}
    if record:
        for f in list(FACTORS) + ["composite"]:
            record_screen_trial(f, f"uni:{label}:{N}", int(start), res[f])
    ntr = max(len(screen_trials()), len(res))
    for f, r in res.items():
        if r.get("valid"):
            r["first_month"], r["last_month"] = str(grid[ix[r["months"][0]]]), str(grid[ix[r["months"][-1]]])
            r["p_bonferroni"] = min(1.0, r["unseen"]["p"] * ntr)
            r["tag"] = tag_for(r, ntr)
    # survivors = pass the unseen test AND survive Bonferroni; passed_unseen = pass before the correction (weak)
    sel = [f for f in SCORE_FACTORS if res[f].get("tag") == "tested"]
    weak = [f for f in SCORE_FACTORS if res[f].get("tag") == "weak"]
    surv = None
    if sel:
        surv = cs_test(np.array([composite_score({f: Z[f][m] for f in sel}, {f: 1.0 for f in sel}) for m in range(M - 1)]), R[:-1], **kw)
        if surv.get("valid"):
            surv["first_month"], surv["p_bonferroni"] = str(grid[ix[surv["months"][0]]]), min(1.0, surv["unseen"]["p"] * ntr)
    for r in list(res.values()) + ([surv] if surv else []):
        r.pop("months", None)
    comp = res["composite"]
    skill = {"tag": comp.get("tag", "no-edge"), "composite": "all6 equal weight (pre-registered)", "oos": True, "survivorship_bias": True}
    if comp.get("valid"):
        u = comp["unseen"]
        skill.update({"ic": u["ic"], "icir": u["icir"], "spread_pct_yr": u["spread_pt_yr"], "excess_pct_yr": u["excess_pt_yr"], "p": u["p"],
                      "p_bonferroni": comp["p_bonferroni"], "n_months": u["n"]})
    else:
        skill.update({"ic": None, "icir": None, "spread_pct_yr": None, "excess_pct_yr": None, "p": None, "p_bonferroni": None, "n_months": 0})
    return {"version": VERSION, "universe": label, "universe_n": N, "start": int(start), "rebalance": rebalance, "cost_bps_per_side": COST_BPS,
            "as_of": str(grid[-1]), "first_month": str(grid[ix[0]]), "last_month": str(grid[ix[-2]]), "n_months": M - 1,
            "factors": {f: res[f] for f in FACTORS}, "composite": comp, "survivor_composite": surv, "survivors": sel, "weak": weak,
            "trials": {"screen_trials": len(screen_trials()), "bonferroni_n": ntr, "all_trials_ledger": P.count_trials()},
            "skill": skill, "survivorship_bias": True,
            "notes": [UNIVERSE_NOTE,
                      "benchmark = equal-weight of the same scored names, gross of costs; the strategy pays 10 bp/side on drifted-weight turnover",
                      "fundamental factors count only in months where >= 50% of priced names carry the factor (SEC XBRL starts ~2009-2011 and "
                      "TTM growth needs two years of facts), so their tests start later; see the `from` column",
                      "no numeric haircut for survivorship is applied; where it inflates momentum/trend/growth results, read any PASS as an upper bound"],
            "source": SOURCE, "retrieved_utc": _now(), "warnings": [f"{k}: {v}" for k, v in sorted(world["errors"].items())]}


def _key(label, syms, start):
    return hashlib.sha1((VERSION + label + ",".join(sorted(syms)) + str(start)).encode()).hexdigest()[:10]


def test_cache_path(label, syms, start):
    return cache_dir() / "tests" / f"test_{label}_{start}_{_key(label, syms, start)}_{dt.date.today().isoformat()}.json"


def latest_cached_test(label, syms, start):
    c = sorted((cache_dir() / "tests").glob(f"test_{label}_{start}_{_key(label, syms, start)}_*.json"))
    if not c:
        return None
    try:
        t = json.loads(c[-1].read_text(encoding="utf-8-sig"))
        t["_cache_date"] = c[-1].stem[-10:]
        return t
    except ValueError:
        return None


def get_test(world, label, start=2010, fresh=False, n_boot=2000):
    p = test_cache_path(label, world["syms"], start)
    if p.exists() and not fresh:
        t = json.loads(p.read_text(encoding="utf-8-sig"))
    else:
        t = P._py(build_test(world, label, start, n_boot=n_boot))
        p.parent.mkdir(parents=True, exist_ok=True)
        paths.atomic_write_text(p, json.dumps(t))
    t["_cache_date"] = dt.date.today().isoformat()
    return t


# ================================================================================ the screen
def parse_weights(spec):
    out = {}
    for part in [x for x in str(spec).replace(" ", "").split(",") if x]:
        k, _, v = part.partition("=")
        f = ALIASES.get(k.lower())
        if f is None:
            raise MTError(f"unknown factor {k!r} in --weights (mom trend lowvol quality growth value rev1m)")
        try:
            out[f] = float(v) if v else 1.0
        except ValueError:
            raise MTError(f"bad weight {part!r} (use name=number)")
    return out


def default_weights(test=None):
    """-> (weights, source). Equal weight of the factors that PASSED unseen AND survived Bonferroni; else the six pre-registered factors."""
    w = {f: 0.0 for f in FACTORS}
    surv = [f for f in (test or {}).get("survivors", []) if f in SCORE_FACTORS]
    if surv:
        for f in surv:
            w[f] = 1.0
        return w, "factors that passed the unseen test and Bonferroni: " + ",".join(surv) + " (selected on unseen data: post-hoc, optimistic)"
    for f in SCORE_FACTORS:
        w[f] = 1.0
    return w, ("equal weight of the six pre-registered factors (none passed the unseen test)" if test
               else "equal weight of the six pre-registered factors (no test available)")


def compute_screen(world, label, weights, min_adv=20e6, top=20, tests=None, weights_source="", as_of_index=None):
    """Rank the universe at the last settled close (or at grid row `as_of_index`, used by the leakage tests)."""
    syms = world["syms"]
    pan = build_panel(world["series"], world["bench"], syms)
    grid, A, C, V = pan["grid"], pan["A"], pan["C"], pan["V"]
    i = len(grid) - 1 if as_of_index is None else as_of_index
    N = len(syms)
    D = int(grid[i].astype(dt.date).toordinal())
    warns = [f"{k}: {v}" for k, v in sorted(world["errors"].items())]
    raw = tech_raw(A, i)
    splits = [world["series"][s].get("splits") or [] for s in syms]
    comps, why = fund_at(fund_tables(world, syms), splits, C[i], D)
    with np.errstate(all="ignore"):
        adv = np.nanmean(C[i - 62:i + 1] * V[i - 62:i + 1], axis=0) if i >= 62 else np.full(N, np.nan)
    elig = np.isfinite(A[i]) & np.isfinite(adv) & (adv >= min_adv) & np.isfinite(raw["mom12_1"]) & np.isfinite(raw["lowvol"])
    excluded = []
    for j, s in enumerate(syms):
        if not np.isfinite(A[i, j]):
            excluded.append(f"{s}: no bar within {STALE_MAX_GAP}d of {grid[i]} (stale or delisted)")
        elif not np.isfinite(adv[j]):
            excluded.append(f"{s}: no volume data (ADV unknown)")
        elif adv[j] < min_adv:
            excluded.append(f"{s}: ADV ${adv[j] / 1e6:.1f}M < ${min_adv / 1e6:.0f}M")
        elif not elig[j]:
            excluded.append(f"{s}: under 253 bars of history")
    if excluded:
        warns.append(f"{len(excluded)} excluded: " + "; ".join(excluded[:12]) + (" ..." if len(excluded) > 12 else ""))
    # z-scores are taken over the names that are actually ranked
    Z = {f: zscore_cs(np.where(elig, raw[f], np.nan)) for f in TECH}
    Z.update(fund_z([c if elig[j] else dict(EMPTY_COMP) for j, c in enumerate(comps)]))
    score = composite_score(Z, weights)
    order = sorted([j for j in range(N) if elig[j] and np.isfinite(score[j])], key=lambda j: (-score[j], syms[j]))
    rows = []
    for rank, j in enumerate(order, 1):
        s = syms[j]
        d = world["series"][s]
        wl, flags = [], []
        if pan["lag"][j] > 0:
            flags.append("STALE")
            wl.append(f"STALE: last bar {str(d['dates'][-1])} is {pan['lag'][j]}d behind {grid[i]}")
        miss = [f for f in FUND if not np.isfinite(Z[f][j]) and weights.get(f)]
        if miss:
            flags.append("NOFUND")
            reason = {"none": "no XBRL facts", "stale": f"latest fundamentals > {FUND_STALE_DAYS}d old"}.get(why[j], "incomplete XBRL facts")
            wl.append(f"NOFUND: {','.join(miss)} dropped ({reason})")
        hi = np.nanmax(C[i - 251:i + 1, j]) if i >= 251 else np.nan
        zs = {f: P._r(Z[f][j], 2) for f in SCORE_FACTORS}
        if weights.get("rev1m"):
            zs["rev1m"] = P._r(Z["rev1m"][j], 2)
        rows.append({"symbol": s, "name": d.get("name") or s, "rank": rank, "score": P._r(score[j], 3), "factors": zs,
                     "price": P._r(C[i, j], 2), "vol_ann_pct": P._r(-raw["lowvol"][j] * 100, 1),
                     "ret_1m_pct": P._r((A[i, j] / A[i - 21, j] - 1) * 100, 2), "dd_pct": P._r((C[i, j] / hi - 1) * 100, 1),
                     "warnings": wl, "flags": flags, "adv_usd": P._r(adv[j], 0)})
    skill = dict((tests or {}).get("skill") or {})
    if not skill:
        skill = {"tag": "no-edge", "ic": None, "icir": None, "spread_pct_yr": None, "p": None, "n_months": 0, "status": "not-run"}
        warns.append("SKILL not tested in this run (--no-test and no cached `mt screen-test`): treat as NO-EDGE")
    skill["oos"], skill["survivorship_bias"] = True, True
    return {"as_of": str(grid[i]), "universe": label, "universe_n": len(rows), "universe_total": N, "skill": skill,
            "rows": rows[:top] if top else rows, "weights": {f: weights.get(f, 0.0) for f in FACTORS}, "weights_source": weights_source,
            "warnings": warns, "source": SOURCE, "retrieved_utc": _now(), "min_adv_usd": min_adv,
            "test_cache_date": (tests or {}).get("_cache_date"), "survivors": (tests or {}).get("survivors", []),
            "factor_verdicts": {f: tests["factors"].get(f, {}).get("verdict") for f in FACTORS} if tests else {},
            "_all_rows": rows}


# ================================================================================ forward ledger
def ledger_path():
    paths.ensure_data_dir()
    return P.data_dir() / "screen_ledger.jsonl"


def read_ledger():
    p = ledger_path()
    out = []
    if p.exists():
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def log_ranking(scr, top):
    """Append today's ranking once per (as_of, universe). -> (entry, new)."""
    entry = {"as_of": scr["as_of"], "universe": scr["universe"], "top": int(top), "weights": scr["weights"],
             "skill_tag": scr["skill"].get("tag"), "version": VERSION,
             "ranked": [{"symbol": r["symbol"], "rank": r["rank"], "score": r["score"]} for r in scr["_all_rows"]], "logged_utc": _now()}
    for e in read_ledger():
        if (e["as_of"], e["universe"]) == (entry["as_of"], entry["universe"]):
            return e, False
    paths.append_text(ledger_path(), json.dumps(P._py(entry)) + "\n")
    return entry, True


def _adj_at(d, day, max_gap=STALE_MAX_GAP):
    dd = d["dates"]
    k = int(np.searchsorted(dd, np.datetime64(day), side="right")) - 1
    if k < 0 or int((np.datetime64(day) - dd[k]).astype("timedelta64[D]").astype(int)) > max_gap:
        return None
    return float(d["adj"][k])


def score_ledger(entries, series, bench, h=21, top=None):
    """Score matured entries: equal-weight top-N vs equal-weight universe (the ranked names) vs SPY over h trading bars of the benchmark."""
    rows, pending = [], []
    bd = bench["dates"]
    for e in entries:
        k = int(np.searchsorted(bd, np.datetime64(e["as_of"])))
        if k >= len(bd) or bd[k] != np.datetime64(e["as_of"]):
            pending.append({"as_of": e["as_of"], "reason": "as_of bar not found"})
            continue
        if k + h > len(bd) - 1:
            pending.append({"as_of": e["as_of"], "reason": f"{len(bd) - 1 - k}/{h} bars elapsed"})
            continue
        end = bd[k + h]
        n_top = top or e["top"]
        rets = {}
        for r in e["ranked"]:
            d = series.get(r["symbol"])
            a0, a1 = (_adj_at(d, e["as_of"]), _adj_at(d, end)) if d is not None else (None, None)
            if a0 and a1:
                rets[r["symbol"]] = a1 / a0 - 1.0
        tops = [r["symbol"] for r in e["ranked"][:n_top] if r["symbol"] in rets]
        if len(tops) < max(3, n_top // 2) or len(rets) < 10:
            pending.append({"as_of": e["as_of"], "reason": "too few priced names"})
            continue
        spy = float(bench["adj"][k + h] / bench["adj"][k] - 1.0)
        t, u = float(np.mean([rets[s] for s in tops])), float(np.mean(list(rets.values())))
        rows.append({"as_of": e["as_of"], "end": str(end), "top": len(tops), "top_pct": t * 100, "universe_pct": u * 100, "spy_pct": spy * 100,
                     "excess_vs_universe_pt": (t - u) * 100, "excess_vs_spy_pt": (t - spy) * 100})
    n = len(rows)
    out = {"h": h, "n_matured": n, "n_pending": len(pending), "pending": pending, "rows": rows, "warnings": []}
    if n:
        ex = np.array([r["excess_vs_universe_pt"] for r in rows])
        xs = np.array([r["excess_vs_spy_pt"] for r in rows])
        out.update({"mean_excess_vs_universe_pt": float(ex.mean()), "mean_excess_vs_spy_pt": float(xs.mean()),
                    "hit_vs_universe_pct": float((ex > 0).mean() * 100), "hit_vs_spy_pct": float((xs > 0).mean() * 100),
                    "t_vs_universe": float(ex.mean() / (ex.std(ddof=1) / math.sqrt(n))) if n > 2 and ex.std(ddof=1) > 0 else None})
        indep, last = 0, None
        for r in sorted(rows, key=lambda r: r["as_of"]):
            kk = int(np.searchsorted(bd, np.datetime64(r["as_of"])))
            if last is None or kk - last >= h:
                indep, last = indep + 1, kk
        out["n_independent"] = indep
    if n < 12:
        out["warnings"].append(f"TOO FEW TO CONCLUDE: {n} matured entries (< 12)")
    if n and out["n_independent"] < n:
        out["warnings"].append(f"{n - out['n_independent']} entries start within {h} trading days of another: not independent")
    return out


# ================================================================================ rendering
HEAT_NEUTRAL = (120, 120, 135)
AMBER = (251, 191, 36)


def heat(z, cap=2.0):
    """Display color for a z: dim gray at 0, soft green/red toward +-cap."""
    if z is None or not math.isfinite(z):
        return None
    t = min(1.0, abs(z) / cap)
    tgt = core.UP if z > 0 else core.DOWN
    return tuple(int(HEAT_NEUTRAL[k] + (tgt[k] - HEAT_NEUTRAL[k]) * t) for k in range(3))


def bar(score, width=8, cap=2.0):
    """Width-exact bar of |score| (eighth blocks); the sign is carried by the number and the color."""
    eighths = int(round(min(1.0, abs(score) / cap) * width * 8))
    full, rem = divmod(eighths, 8)
    return ("█" * full + (" ▏▎▍▌▋▊▉"[rem] if rem else "")).ljust(width)[:width]


def _cell(text, width, right, rgb=None, bold=False):
    pad = " " * max(0, width - len(text))
    shown = color(text, rgb, bold) if rgb else text
    return pad + shown if right else shown + pad


def _fnum(x, d=1, sign=True):
    return "-" if x is None or (isinstance(x, float) and not math.isfinite(x)) else (f"{x:+.{d}f}" if sign else f"{x:.{d}f}")


def skill_line(sk):
    tag = {"no-edge": "NO-EDGE", "weak": "WEAK", "tested": "TESTED"}.get(sk.get("tag"), str(sk.get("tag")).upper())
    if sk.get("n_months"):
        body = (f"IC {sk['ic']:+.2f}, spread {sk['spread_pct_yr']:+.1f}pt/yr, excess {sk['excess_pct_yr']:+.1f}pt/yr, p {sk['p']:.2f} "
                f"(Bonf {sk['p_bonferroni']:.2f}), n {sk['n_months']}m, survivorship-biased")
    else:
        body = "not tested, survivorship-biased"
    rgb = core.UP if sk.get("tag") == "tested" else AMBER if sk.get("tag") == "weak" else core.DOWN
    return color(f"SKILL: {tag} OOS", rgb, bold=True) + f" ({body})"


def render_screen(o):
    rows = o["rows"]
    wt = " ".join(f"{SHORT[f].lower()}={o['weights'][f]:g}" for f in FACTORS if o["weights"].get(f))
    print(color(f"MT SCREEN  {o['universe']}  as of {o['as_of']} close  ranked {o['universe_n']}/{o['universe_total']}  ADV>=${o['min_adv_usd'] / 1e6:.0f}M",
                PURPLE, bold=True))
    print(skill_line(o["skill"]) + (f"  [test {o['test_cache_date']}]" if o.get("test_cache_date") else ""))
    print(f"weights {wt} | z = cross-sectional, winsorized +-3 | NOFUND = a fundamentals factor dropped for that name | {o['weights_source']}")
    zf = SCORE_FACTORS
    hdr = ["#", "SYM", "SCORE", ""] + [SHORT[f] for f in zf] + ["PRICE", "VOL%", "1M%", "DD%", "FLAGS"]
    nz = len(zf)
    cells = [[str(r["rank"]), r["symbol"], f"{r['score']:+.2f}", bar(r["score"])]
             + ["-" if r["factors"].get(f) is None else f"{r['factors'][f]:+.1f}" for f in zf]
             + [f"{r['price']:,.2f}", _fnum(r["vol_ann_pct"], 0, False), _fnum(r["ret_1m_pct"], 1), _fnum(r["dd_pct"], 1), " ".join(r["flags"])]
             for r in rows]
    widths = [max([len(hdr[k])] + [len(c[k]) for c in cells]) for k in range(len(hdr))]
    right = {0, 2} | set(range(4, 4 + nz + 4))
    print("  ".join(_cell(h, widths[k], k in right, PURPLE) for k, h in enumerate(hdr)).rstrip())
    print(color("  ".join("-" * w for w in widths), PURPLE))
    for r, c in zip(rows, cells):
        out = []
        for k, v in enumerate(c):
            rgb, b = None, False
            if k == 1:
                rgb, b = (167, 139, 250), True
            elif k in (2, 3):
                rgb = heat(r["score"])
            elif 4 <= k < 4 + nz:
                rgb = heat(r["factors"].get(zf[k - 4]))
            elif k in (len(c) - 2, len(c) - 3) and v != "-":
                rgb = core.UP if v.startswith("+") else core.DOWN
            elif k == len(c) - 1 and v:
                rgb, b = AMBER, True
            out.append(_cell(v, widths[k], k in right, rgb, b))
        print("  ".join(out).rstrip())
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o['as_of']} close | retrieved {o['retrieved_utc']}")


def render_test(t):
    print(color(f"MT SCREEN-TEST  universe {t['universe']} ({t['universe_n']} CURRENT constituents: SURVIVORSHIP-BIASED)  "
                f"{t['first_month']}..{t['last_month']}  {t['n_months']} months  {t['rebalance']}  cost {t['cost_bps_per_side']:g}bp/side", PURPLE, bold=True))
    print("top quintile (equal weight) vs equal-weight universe (gross), after costs; unseen = last 40% of valid months; "
          f"PASS needs excess >= +{MIN_EXCESS_PT:.1f}pt/yr, p < {ALPHA}, develop > 0, IC > 0")
    hdr = ["factor", "from", "nD/nU", "IC.dev", "IC.uns", "t", "ICIR", "ex.dev", "ex.uns", "Q5-Q1", "vsSPY", "dec.ex", "p", "p.bonf", "TO%", "hit%", "verdict"]

    def line(name, r):
        if not r.get("valid"):
            return [name, "-", "-"] + ["-"] * 13 + ["N/A: " + r.get("reason", "")]
        d, u = r["develop"], r["unseen"]
        return [name, r["first_month"][:7], f"{d['n']}/{u['n']}", _fnum(d["ic"], 3), _fnum(u["ic"], 3), _fnum(u["ic_t"], 1), _fnum(u["icir"], 2),
                _fnum(d["excess_pt_yr"], 1), _fnum(u["excess_pt_yr"], 1), _fnum(u["spread_pt_yr"], 1), _fnum(u["vs_spy_pt_yr"], 1),
                _fnum(u["decile_excess_pt_yr"], 1), f"{u['p']:.3f}", f"{r['p_bonferroni']:.2f}", _fnum(u["turnover_pct_mo"], 0, False),
                _fnum(u["hit_pct"], 0, False), r["verdict"] if r["verdict"] != "PASS" else f"PASS/{r.get('tag', '?')}"]
    cells = [line(f + (" (wt 0)" if f == "rev1m" else ""), t["factors"][f]) for f in FACTORS]
    cells.append(line("COMPOSITE all6", t["composite"]))
    if t.get("survivor_composite"):
        cells.append(line("surv (post-hoc)", t["survivor_composite"]))
    widths = [max([len(hdr[k])] + [len(c[k]) for c in cells]) for k in range(len(hdr))]
    right = set(range(1, len(hdr) - 1))
    print("  ".join(_cell(h, widths[k], k in right, PURPLE) for k, h in enumerate(hdr)).rstrip())
    print(color("  ".join("-" * w for w in widths), PURPLE))
    for c in cells:
        out = []
        for k, v in enumerate(c):
            rgb = None
            if k == len(c) - 1:
                rgb = core.UP if v.startswith("PASS") else core.DOWN
            elif k in (3, 4, 7, 8, 9, 10, 11) and v != "-":
                rgb = core.UP if v.startswith("+") else core.DOWN
            out.append(_cell(v, widths[k], k in right, rgb, k == len(c) - 1))
        print("  ".join(out).rstrip())
    tr = t["trials"]
    print(f"trials: {tr['screen_trials']} screen tests in the ledger (Bonferroni x{tr['bonferroni_n']}); {tr['all_trials_ledger']} trials of all kinds in $MT_DATA/trials.jsonl")
    print(skill_line(t["skill"]))
    sv = t["survivors"]
    print("survivors (PASS unseen AND Bonferroni): " + (", ".join(sv) + " (their composite is selected on unseen data: optimistic)" if sv else "none")
          + "; passed unseen only before Bonferroni (weak): " + (", ".join(t.get("weak") or []) or "none"))
    for n in t["notes"]:
        print(f"NOTE: {n}")
    for w in t["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {t['source']} | as of {t['as_of']} close | retrieved {t['retrieved_utc']}")


def render_score(o):
    print(color(f"SCREEN FORWARD LEDGER {ledger_path()}: {o['n_matured']} matured, {o['n_pending']} pending (h={o['h']} trading days)", PURPLE, bold=True))
    if o["rows"]:
        table([{"as_of": r["as_of"], "end": r["end"], "top": f"{r['top']}", "top%": f"{r['top_pct']:+.2f}", "univ%": f"{r['universe_pct']:+.2f}",
                "spy%": f"{r['spy_pct']:+.2f}", "ex.U": f"{r['excess_vs_universe_pt']:+.2f}", "ex.SPY": f"{r['excess_vs_spy_pt']:+.2f}"} for r in o["rows"]],
              ["as_of", "end", "top", "top%", "univ%", "spy%", "ex.U", "ex.SPY"], right={"top", "top%", "univ%", "spy%", "ex.U", "ex.SPY"})
        print(f"mean excess vs universe {o['mean_excess_vs_universe_pt']:+.2f}pt/{o['h']}d (hit {o['hit_vs_universe_pct']:.0f}%), vs SPY "
              f"{o['mean_excess_vs_spy_pt']:+.2f}pt (hit {o['hit_vs_spy_pct']:.0f}%); independent entries {o.get('n_independent')}")
    for p in o["pending"][:10]:
        print(f"pending: {p['as_of']} ({p['reason']})")
    for w in o["warnings"]:
        print(color(f"WARNING: {w}", AMBER))
    print(f"Source: screen ledger + Yahoo Finance settled closes | as of {o.get('as_of')} | retrieved {o['retrieved_utc']}")


# ================================================================================ commands
def cmd_screen(a):
    act = a.action
    top = a.top if a.top is not None else 20
    if act == "score":
        led = read_ledger()
        if not led:
            raise MTError(f"empty ledger {ledger_path()}: run `mt screen log` first")
        series, errors = load_prices(sorted({r["symbol"] for e in led for r in e["ranked"]}))
        bench = series["SPY"]
        out = score_ledger(led, series, bench, top=a.top)
        out.update({"as_of": str(bench["dates"][-1]), "source": "screen ledger + Yahoo Finance settled closes", "retrieved_utc": _now()})
        emit(a, P._py(out), render_score)
        return
    label, syms = resolve_universe(a.universe, a.symbols)
    if len(syms) < 10:
        raise MTError("need >= 10 symbols for a cross-sectional screen")
    world = load_world(syms)
    tests = latest_cached_test(label, world["syms"], a.start) if a.no_test else get_test(world, label, a.start)
    if a.weights or a.factors:
        weights = {f: 0.0 for f in FACTORS}
        for f in [x for x in (a.factors or "").replace(" ", "").split(",") if x]:
            if f.lower() not in ALIASES:
                raise MTError(f"unknown factor {f!r} (mom trend lowvol quality growth value rev1m)")
            weights[ALIASES[f.lower()]] = 1.0
        weights.update(parse_weights(a.weights or ""))
        weights_source = "user override"
    else:
        weights, weights_source = default_weights(tests)
    if not any(weights.values()):
        raise MTError("all weights are zero")
    scr = compute_screen(world, label, weights, a.min_adv_usd, top, tests, weights_source)
    if act == "log":
        entry, new = log_ranking(scr, top)
        scr["ledger"] = {"path": str(ledger_path()), "logged": new, "as_of": entry["as_of"], "top": entry["top"]}
    scr.pop("_all_rows", None)
    out = P._py(scr)

    def render(o):
        render_screen(o)
        if o.get("ledger"):
            print(f"Ledger {o['ledger']['path']}: {'logged' if o['ledger']['logged'] else 'already logged for ' + o['ledger']['as_of']} "
                  f"(top {o['ledger']['top']}). Score later with `mt screen score`.")
    emit(a, out, render)


def cmd_test(a):
    label, syms = resolve_universe(a.universe, a.symbols)
    if len(syms) < 10:
        raise MTError("need >= 10 symbols for a cross-sectional test")
    t = get_test(load_world(syms), label, a.start, fresh=a.fresh, n_boot=a.boot)
    t.pop("_cache_date", None)
    emit(a, t, render_test)


def register(sub):
    p = sub.add_parser("screen", help="ranked stock screener (factor z-scores, SKILL tag from the OOS test); `screen log` / `screen score` = forward ledger")
    p.add_argument("action", nargs="?", choices=["log", "score"], help="log: append today's ranking to the ledger; score: score matured entries")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--top", type=int, default=None, help="rows shown / ledger top-N (default 20)")
    p.add_argument("--universe", default="all", choices=["all", "sp100", "ndx", "custom"])
    p.add_argument("--symbols", nargs="+", help="custom universe (implies --universe custom)")
    p.add_argument("--factors", help="comma list, equal weight: mom,trend,lowvol,quality,growth,value,rev1m")
    p.add_argument("--weights", help="e.g. mom=1,quality=2 (factors not listed get 0)")
    p.add_argument("--min-adv-usd", type=float, default=20e6, help="63-day average dollar volume floor (default 20e6)")
    p.add_argument("--no-test", action="store_true", help="never run the test here; use the latest cached one (tag not-run if none)")
    p.add_argument("--start", type=int, default=2010, help="start year of the test the SKILL tag comes from")
    p.set_defaults(func=cmd_screen)
    q = sub.add_parser("screen-test", help="honest cross-sectional walk-forward test of each factor and the composite (survivorship-biased universe)")
    q.add_argument("--json", action="store_true", help="machine-readable output")
    q.add_argument("--start", type=int, default=2010)
    q.add_argument("--rebalance", default="monthly", choices=["monthly"])
    q.add_argument("--universe", default="all", choices=["all", "sp100", "ndx", "custom"])
    q.add_argument("--symbols", nargs="+")
    q.add_argument("--fresh", action="store_true", help="ignore today's cached test")
    q.add_argument("--boot", type=int, default=2000, help="bootstrap draws")
    q.set_defaults(func=cmd_test)
