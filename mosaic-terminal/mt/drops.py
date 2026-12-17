"""mt drops: market-breadth panic state plus ranked one-day drops among names above their 200-day average. Read-only.

Rule = tournament trader t04 (2026-12-10): biggest 1-day drop, only in names whose last close is above their 200d mean
(negative drops only, at most K=20). Breadth = share of the universe more than 10% under its own 60-session high.
Evidence: NO EDGE FOUND (tournament p1_panic). The ranking is a sort order, not a forecast and not a recommendation.

`mt drops --json` (stable keys; the app's "Best drops" page reads it; every ratio is a FRACTION, -0.034 = -3.4%)
  asof, source, universe, universe_n, universe_total, breadth_panic, state (CALM <15%, STRESS 15-30%, PANIC >30%), evidence,
  rows[{sym, drop_1d, drop_5d, off_20d_high, above_200d, vol_60d (annualized stdev of 60 daily log returns), rank}], warnings, retrieved_utc
"""
import datetime as dt
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import predict as P
from .core import MTError, PURPLE, color, emit, get_json, table
from .market import YF, _norm
from .screen import resolve_universe

EVIDENCE = "UNPROVEN: no edge found (tournament 2026-12-10, p1_panic)"
SOURCE = "Yahoo Finance daily closes (split-adjusted, not dividend-adjusted)"
RULE = ("Rule (t04): largest 1-day drops among large-cap names whose last close is above their 200-day average, max 20. "
        "Panic = share of the universe more than 10% under its 60-session high: CALM <15%, STRESS 15-30%, PANIC >30%. "
        "A sort order, not a forecast or a recommendation.")
K = 20                      # t04: at most 20 names
MA_LEN, HI_LEN, H20, VOL_LEN = 200, 60, 20, 60
CALM_MAX, PANIC_MIN = 0.15, 0.30
BREADTH_DROP = 0.10         # more than 10% under the 60-session high
MIN_NAMES = 20
PX_TTL = 3600


def load_closes(sym, ttl=PX_TTL):
    """-> (dates ndarray[datetime64[D]], close ndarray) for one symbol, newest bar settled. Cached by core.get.
    ttl=0 is a live fetch: no cached copy, and no saved copy when Yahoo is unreachable (the forward ledger needs that)."""
    j = get_json(YF.format(_norm(sym)), {"range": "2y", "interval": "1d"}, ttl=ttl)
    d = P.parse_chart(j, close_only=True)
    return d["dates"], d["close"]


def state_of(frac):
    return "CALM" if frac < CALM_MAX else ("PANIC" if frac > PANIC_MIN else "STRESS")


def analyze(series, top=K, universe="all", total=None):
    """series: {sym: (dates, close)} -> result dict. Pure function (no network); names whose last bar is not the
    modal last date are dropped as stale, names with < 201 bars are dropped."""
    warns = []
    last = Counter(str(v[0][-1]) for v in series.values() if len(v[0]))
    if not last:
        raise MTError("no price data")
    asof = last.most_common(1)[0][0]
    stale = sorted(s for s, v in series.items() if str(v[0][-1]) != asof)
    short = sorted(s for s, v in series.items() if str(v[0][-1]) == asof and len(v[1]) < MA_LEN + 1)
    if stale:
        warns.append(f"dropped {len(stale)} stale name(s) (last bar != {asof}): {' '.join(stale[:10])}")
    if short:
        warns.append(f"dropped {len(short)} name(s) with < {MA_LEN + 1} bars: {' '.join(short[:10])}")
    ok = {s: v[1] for s, v in series.items() if s not in stale and s not in short}
    if len(ok) < MIN_NAMES:
        raise MTError(f"only {len(ok)} names with usable data (need >= {MIN_NAMES})")
    under, rows = 0, []
    for s, c in ok.items():
        c = np.asarray(c, float)
        if c[-1] < (1 - BREADTH_DROP) * c[-HI_LEN:].max():
            under += 1
        if not c[-1] > c[-MA_LEN:].mean():
            continue
        d1 = c[-1] / c[-2] - 1
        if not np.isfinite(d1) or d1 >= 0:
            continue
        lr = np.diff(np.log(c[-(VOL_LEN + 1):]))
        rows.append({"sym": s, "drop_1d": d1, "drop_5d": c[-1] / c[-6] - 1, "off_20d_high": c[-1] / c[-H20:].max() - 1,
                     "above_200d": True, "vol_60d": float(lr.std(ddof=1) * np.sqrt(252))})
    rows.sort(key=lambda r: (r["drop_1d"], r["sym"]))
    rows = rows[:max(1, min(int(top), K))]
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    frac = under / len(ok)
    return {"asof": asof, "source": SOURCE, "universe": universe, "universe_n": len(ok), "universe_total": total or len(series),
            "breadth_panic": frac, "state": state_of(frac), "evidence": EVIDENCE, "rows": rows, "warnings": warns}


def compute(top=K, universe="all", symbols=None, loader=None):
    loader = loader or load_closes
    label, syms = resolve_universe(universe, symbols)
    series, errs = {}, {}

    def one(s):
        try:
            return s, loader(s), None
        except (MTError, KeyError, ValueError, IndexError) as e:
            return s, None, str(e)
    with ThreadPoolExecutor(8) as ex:
        for s, v, e in ex.map(one, syms):
            if v is None:
                errs[s] = e
            else:
                series[s] = v
    out = analyze(series, top, label, len(syms))
    if errs:
        out["warnings"].append(f"{len(errs)} symbol(s) failed to load: {' '.join(list(errs)[:10])}")
    out["warnings"].append("universe is the hard-coded current large-cap list used by `mt screen` (not all 500 S&P members); survivorship-biased")
    out["retrieved_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return P._py(out)


def _pct(x):
    return "-" if x is None else f"{x * 100:+.1f}%"


def render(o):
    print(color(f"MT DROPS  as of {o['asof']} close  breadth {o['breadth_panic'] * 100:.1f}% of {o['universe_n']} names >10% under 60d high  "
                f"STATE: {o['state']}", PURPLE, bold=True))
    print(f"states: CALM <15%, STRESS 15-30%, PANIC >30%  |  rule (t04): largest 1-day drops among names above their 200d average, max {K}")
    print(f"Evidence: {o['evidence']}. A sort order, not a forecast or a recommendation.")
    rows = [{"rank": r["rank"], "sym": r["sym"], "d1": _pct(r["drop_1d"]), "d5": _pct(r["drop_5d"]), "off": _pct(r["off_20d_high"]),
             "a200": "ABOVE" if r["above_200d"] else "BELOW", "vol": f"{r['vol_60d'] * 100:.0f}%"} for r in o["rows"]]
    if rows:
        table(rows, [("rank", "#"), ("sym", "SYM"), ("d1", "1D"), ("d5", "5D"), ("off", "OFF 20D HI"), ("a200", "200D"), ("vol", "VOL60")],
              right=("rank", "d1", "d5", "off", "vol"))
    else:
        print("no name above its 200d average fell on the last session")
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o['asof']} | retrieved {o['retrieved_utc']}")


def cmd_drops(a):
    emit(a, compute(a.top, a.universe, a.symbols), render)


def register(sub):
    p = sub.add_parser("drops", help="breadth panic state + ranked 1-day drops among names above their 200d average (t04 rule; UNPROVEN)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--top", type=int, default=K, help=f"rows (max {K})")
    p.add_argument("--universe", default="all", choices=["all", "sp100", "ndx", "custom"])
    p.add_argument("--symbols", nargs="+", help="custom universe (implies --universe custom)")
    p.set_defaults(func=cmd_drops)
