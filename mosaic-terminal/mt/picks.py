"""mt picks: the weekly pick ledger (mt/app/picks.py build()) as a terse table. Read-only, paper only, always UNPROVEN."""
import datetime as dt

from .core import MTError, PURPLE, color, emit, table
from .app import picks as P

_SIGNED = {"AHEAD": "+", "BEHIND": "-", "LEVEL": ""}


def _pct(x):
    return "-" if x is None else f"{x:+.2f}%"


def _pts(p):
    """vs-QQQ cell: signed points plus the status word; PENDING when there is no price to compare."""
    if p.get("vs_qqq_pts") is None or p.get("status") not in _SIGNED:
        return "PENDING"
    return f"{p['vs_qqq_pts']:+.2f} {p['status']}"


def _score_line(h, s):
    if s.get("status") == "matured":
        return (f"  +{h}d: picks {s['picks_pct']:+.2f}% vs QQQ {s['qqq_pct']:+.2f}% / SPY {s['spy_pct']:+.2f}% "
                f"-> excess {s['excess_qqq_pts']:+.2f} pts QQQ, {s['excess_spy_pts']:+.2f} pts SPY (n={s['n']})")
    return f"  +{h}d: PENDING (matures {s.get('matures', '?')})"


def _evidence_line(ev):
    parts = []
    for h, v in ev["horizons"].items():
        mean = "-" if v["mean_excess_qqq_pts"] is None else f"{v['mean_excess_qqq_pts']:+.2f}"
        parts.append(f"+{h}d {v['matured']}/{ev['min_batches']} batches, mean excess {mean} pts, t {v['t'] if v['t'] is not None else '-'}")
    return "; ".join(parts)


def render(o):
    print(color(f"MT PICKS  as of {o['as_of'] or 'n/a'} close  (vs QQQ since entry; paper only)", PURPLE, bold=True))
    if not o["batches"]:
        print("no picks found")
    for b in o["batches"]:
        print()
        print(f"Batch {b['pick_date']}{' (latest)' if b['latest'] else ''}  avg {_pct(b['avg_pct'])}  QQQ {_pct(b['qqq_pct'])}  SPY {_pct(b['spy_pct'])}")
        rows = [{"sym": p["ticker"], "date": p["pick_date"], "px": "-" if p["price"] is None else f"{p['price']:.2f}",
                 "ret": _pct(p["ret_pct"]), "vs": _pts(p)} for p in b["picks"]]
        table(rows, [("sym", "TICKER"), ("date", "ENTRY"), ("px", "PRICE"), ("ret", "SINCE ENTRY"), ("vs", "VS QQQ PTS")], right=("px", "ret", "vs"))
        for p in b["picks"]:
            if p["why"]:
                print(f"  {p['ticker']} why: {p['why']}")
            if p["risk"]:
                print(f"  {p['ticker']} risk: {p['risk']}")
        print("Scorecard (equal weight, close of pick date):")
        for h in P.HORIZONS:
            print(_score_line(h, b["score"][str(h)]))
    print()
    print(f"Evidence: {o['caveat']}")
    print("Scorecard so far: " + _evidence_line(o["evidence"]))
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | picks file: {o['origin']} | as of {o['as_of'] or 'n/a'} | retrieved {o['retrieved_utc']}")


def compute(show_all=False):
    try:
        o = P.build()
    except (MTError, OSError) as e:
        o = {"batches": [], "evidence": P.evidence([]), "caveat": P.EVIDENCE, "origin": "none", "as_of": None,
             "warnings": [f"picks unavailable ({e})"], "source": "Yahoo Finance daily closes", "rule": ""}
    if not show_all:
        o["batches"] = o["batches"][:1]
    o["retrieved_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return o


def cmd_picks(a):
    emit(a, compute(a.all), render)


def register(sub):
    p = sub.add_parser("picks", help="weekly pick ledger vs QQQ since entry + +5/+10d scorecard (latest batch; UNPROVEN, paper only)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--all", action="store_true", help="every batch, not just the latest")
    p.set_defaults(func=cmd_picks)
