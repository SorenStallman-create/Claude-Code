"""Scout and Best drops: two read-only views of ONE pass over the screen universe (mt.screen). No new data sources.
Scout = the screen composite order (NO-EDGE out of sample, see CLAUDE.md) plus trend, drawdown, forecast band and a risk-sized position hint.
Drops = a simple explicit dip rule on the same data. Neither is a forecast and neither is advice."""
import math

import numpy as np

from mt import predict as P
from mt import screen as S
from mt.core import MTError

from . import tracker

EVIDENCE = "Ranked screen, unproven; sizing/risk checks only"
DROPS_TAG = "dip list, unproven"
DROPS_RULE = ("Rule: S&P 100 + Nasdaq-100 names at least 5% below their 52-week high AND (close above the 200-day average OR fundamentals "
              "z-score above 0, mean of quality, growth, value); the 8 deepest drops. Survivorship-biased universe. Not a forecast.")
DROP_MIN_PCT, DROPS_N, RISK_PCT, STOP_FLOOR = 5.0, 8, 1.0, 5.0
FUND_F = ("quality", "growth", "value")


def _sma200(close):
    return float(np.mean(close[-200:])) if len(close) >= 200 else None


def _reason(factors):
    z = sorted(((k, v) for k, v in (factors or {}).items() if v is not None and k != "rev1m"), key=lambda kv: -kv[1])
    if not z:
        return "no factor scores"
    top = [f"{S.SHORT.get(k, k)} {v:+.1f}" for k, v in z[:2] if v > 0]
    low = z[-1]
    return ("strong " + ", ".join(top) if top else "no strong factor") + (f"; weak {S.SHORT.get(low[0], low[0])} {low[1]:+.1f}" if low[1] < 0 else "")


def _sizing(vol_ann_pct, account):
    """Max-1%-account-loss rule: size = 1% of account / stop distance. Stop = 1 sigma of the 21-day move (vol forecast), floor 5%."""
    stop = max(STOP_FLOOR, (vol_ann_pct or 0) * math.sqrt(21 / 252))
    out = {"stop_pct": round(stop, 1), "size_pct_of_account": round(min(100.0, RISK_PCT / stop * 100), 1), "usd": None, "rule": "1% of account / stop distance"}
    if account:
        out["usd"] = round(min(account, RISK_PCT / 100 * account / (stop / 100)))
    return out


def _after_tax():
    st, lt = tracker.ST_RATE, tracker.LT_RATE
    return f"+10% pre-tax nets +{10 * (1 - st):.1f}% if sold within 1y, +{10 * (1 - lt):.1f}% after 1y (VA + federal est.)"


def compute(world, scr, account=None, h=21):
    """world/scr from mt.screen (scr = compute_screen(...)). -> {scout: [...], drops: [...], ...}. Pure given its inputs."""
    rows = scr["_all_rows"]
    ser = world["series"]
    enriched = []
    for r in rows:
        d = ser.get(r["symbol"])
        if d is None or len(d["close"]) < 2:
            continue
        c = d["close"]
        sma = _sma200(c)
        fz = [v for k, v in r["factors"].items() if k in FUND_F and v is not None]
        enriched.append({"symbol": r["symbol"], "name": r["name"], "price": r["price"], "dd_pct": r["dd_pct"], "score": r["score"], "factors": r["factors"],
                         "chg_1d_pct": P._r((c[-1] / c[-2] - 1) * 100, 2), "above_200d": None if sma is None else bool(c[-1] > sma),
                         "trend": "n/a" if sma is None else ("above 200d" if c[-1] > sma else "below 200d"),
                         "fund_z": P._r(float(np.mean(fz)), 2) if fz else None, "vol_ann_pct": r["vol_ann_pct"], "flags": r["flags"]})
    scout = []
    for r in enriched[:20]:
        band, vol = None, r["vol_ann_pct"]
        try:
            f = P.forecast(ser[r["symbol"]], h)
            q = f["quantiles_pct"]
            band, vol = {"p05_pct": P._r(q["p05"], 1), "p95_pct": P._r(q["p95"], 1), "h": h}, f["vol_ann_pct"]
        except (MTError, KeyError, ValueError, IndexError):
            pass
        scout.append({"rank": len(scout) + 1, "symbol": r["symbol"], "name": r["name"], "score": r["score"], "reason": _reason(r["factors"]),
                      "dd_52w_pct": r["dd_pct"], "trend": r["trend"], "above_200d": r["above_200d"], "price": r["price"], "chg_1d_pct": r["chg_1d_pct"],
                      "vol_ann_pct": vol, "vol_band": band, "evidence": EVIDENCE, "after_tax": _after_tax(), "sizing": _sizing(vol, account),
                      "flags": r["flags"]})
    cand = [r for r in enriched if r["dd_pct"] is not None and r["dd_pct"] <= -DROP_MIN_PCT
            and (r["above_200d"] or (r["fund_z"] is not None and r["fund_z"] > 0))]
    cand.sort(key=lambda r: (r["dd_pct"], r["symbol"]))
    drops = [{"symbol": r["symbol"], "name": r["name"], "drop_pct": r["dd_pct"], "chg_1d_pct": r["chg_1d_pct"], "trend": r["trend"],
              "why": "above 200d" if r["above_200d"] else "fundamentals z %+.1f" % r["fund_z"], "tag": DROPS_TAG} for r in cand[:DROPS_N]]
    skill = scr.get("skill") or {}
    return {"as_of": scr["as_of"], "universe": scr["universe"], "universe_n": scr["universe_n"], "evidence": EVIDENCE,
            "screen_oos_tag": str(skill.get("tag", "no-edge")).upper(), "scout": scout, "drops": drops, "drops_rule": DROPS_RULE, "drops_tag": DROPS_TAG,
            "account_usd": account, "sizing_rule": f"max {RISK_PCT:g}% account loss: size = 1% of account / stop distance; stop = 1 sigma of the {h}-day move, floor {STOP_FLOOR:g}%",
            "warnings": list(scr.get("warnings") or [])[:5], "source": S.SOURCE, "retrieved_utc": scr.get("retrieved_utc")}


def build(account=None, universe="all", h=21):
    label, syms = S.resolve_universe(universe, None)
    world = S.load_world(syms, progress=False)
    tests = S.latest_cached_test(label, world["syms"], 2010)
    weights, wsrc = S.default_weights(tests)
    scr = S.compute_screen(world, label, weights, top=0, tests=tests, weights_source=wsrc)
    return compute(world, scr, account, h)
