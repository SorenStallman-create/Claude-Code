"""mt next: automated 1-day relative-move predictor (tournament rule p11) with a leak-proof forward ledger. Read-only.

Rule = tournament trader p11 (2026-12-10): lead-lag across correlated peers. Each name's K=20 nearest peers (by correlation of
market-residual, vol-normalised returns over the last W=120 sessions) are found using data up to the as-of close only; score = weighted
peer move on the last session minus the name's own move on that session (a name that lagged its close peers tends to catch up).
Higher score = expected to beat the universe median over the NEXT session. Quintile 5 = highest score.
Validation: sealed test on ~500 names, rank IC 0.015, t about 6 (weak but real). NOT tradeable after costs and tax. Live universe
here is the ~119 large caps of `mt drops`/`mt screen`, so peers are fewer than in the test. The market direction itself has no skill.

  mt next [--json]            today's scores, quintiles, expected side of the universe median
  mt next log                 append today's scores to $MT_DATA/next_ledger.jsonl (idempotent per as_of)
  mt next score               score matured entries against the next close (rank IC, top-quintile beats median); writes next_track.json.
                              Entries logged at or after the target session opened (09:30 New York) are excluded as late.
  mt next status [--json]     the track record so far (what the app shows)

`--json` keys (stable): asof, source, universe, universe_n, universe_total, rule, evidence, market_direction, tradeable, validation,
rows[{sym, score, rank, quintile, expected_vs_median}], warnings, retrieved_utc.
"""
import datetime as dt
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import paths
from . import predict as P
from .core import MTError, PURPLE, color, emit, table
from .drops import load_closes
from .screen import resolve_universe
from .tz import eastern

EVIDENCE = "UNPROVEN forward until 60 scored days"
MARKET_LINE = "no skill (base rate)"
RULE = "p11 peer-relative vol-normalised 1-day reversal (lead-lag, K=20 peers, W=120)"
VALIDATION = ("sealed test (about 500 names): rank IC 0.015, t about 6; weak but real. NOT tradeable after costs and tax. "
              "Live universe is about 119 large caps, so peers are fewer than in the test; survivorship-biased.")
SOURCE = "Yahoo Finance daily closes (split-adjusted, not dividend-adjusted)"
W, K = 120, 20
MIN_NAMES = 50
MIN_COVER = 0.9
TARGET_DAYS = 60


# ------------------------------------------------------------------ the rule (pure)
def p11_scores(ret):
    """ret: (N, >=W) simple daily returns, last column = the as-of session. -> length-N score array (NaN where undefined).
    Port of tournament p11 (traders/p11.py) with H=1, W=120, K=20, MIX=1. Uses only the columns it is given."""
    R = np.asarray(ret, float)[:, -W:]
    ok = np.isfinite(R).all(1) & (np.abs(R).sum(1) > 0)
    if ok.sum() < MIN_NAMES:
        return np.full(R.shape[0], np.nan)
    R = R[ok]
    R = R - R.mean(0, keepdims=True)                    # remove the common market move each day
    sd = R.std(1, ddof=1)
    good = sd > 1e-8
    Z = np.zeros_like(R)
    Z[good] = R[good] / sd[good, None]
    C = (Z @ Z.T) / W
    np.fill_diagonal(C, -np.inf)
    C[:, ~good] = -np.inf
    k = min(K, C.shape[0] - 2)
    peers = np.argpartition(-C, k, axis=1)[:, :k]
    w = np.clip(np.take_along_axis(C, peers, axis=1), 0, None)
    ws = w.sum(1, keepdims=True)
    ws[ws == 0] = np.nan
    w = w / ws
    y = R[:, -1]
    yz = np.where(good, y / np.where(good, sd, 1.0), 0.0)
    score = (w * yz[peers]).sum(1) - yz
    score = np.where(good & np.isfinite(score), score, np.nan)
    out = np.full(np.asarray(ret).shape[0], np.nan)
    out[ok] = score
    return out


def quintiles(scores):
    """1..5 by ascending score (5 = highest = expected to beat the median). NaN -> 0."""
    s = np.asarray(scores, float)
    q = np.zeros(len(s), int)
    idx = np.where(np.isfinite(s))[0]
    order = idx[np.argsort(s[idx], kind="stable")]
    for pos, i in enumerate(order):
        q[i] = pos * 5 // len(order) + 1
    return q


def analyze(series, universe="all", total=None):
    """series: {sym: (dates, close)} -> result dict. Pure function: only bars up to the modal last date are used."""
    warns = []
    last = Counter(str(v[0][-1]) for v in series.values() if len(v[0]))
    if not last:
        raise MTError("no price data")
    asof = last.most_common(1)[0][0]
    stale = sorted(s for s, v in series.items() if str(v[0][-1]) != asof)
    if stale:
        warns.append(f"dropped {len(stale)} stale name(s) (last bar != {asof}): {' '.join(stale[:10])}")
    fresh = {s: v for s, v in series.items() if s not in stale}
    cnt = Counter(str(d) for v in fresh.values() for d in v[0][-(W + 40):])
    ref = sorted(d for d, c in cnt.items() if c >= MIN_COVER * len(fresh))[-(W + 1):]
    if len(ref) < W + 1:
        raise MTError(f"only {len(ref)} common sessions (need {W + 1})")
    syms, rows = [], []
    for s, (dts, c) in sorted(fresh.items()):
        m = dict(zip((str(d) for d in dts[-(W + 40):]), np.asarray(c, float)[-(W + 40):]))
        if all(d in m for d in ref):
            px = np.array([m[d] for d in ref])
            if np.isfinite(px).all() and (px > 0).all():
                syms.append(s)
                rows.append(px)
    gone = len(fresh) - len(syms)
    if gone:
        warns.append(f"dropped {gone} name(s) with missing sessions in the last {W + 1} common days")
    if len(syms) < MIN_NAMES:
        raise MTError(f"only {len(syms)} names with usable data (need >= {MIN_NAMES})")
    px = np.array(rows)
    sc = p11_scores(px[:, 1:] / px[:, :-1] - 1)
    q = quintiles(sc)
    fin = np.isfinite(sc)
    if not fin.any():
        raise MTError("no scores computed")
    med = float(np.median(sc[fin]))
    order = sorted((i for i in range(len(syms)) if fin[i]), key=lambda i: (-sc[i], syms[i]))
    out_rows = [{"sym": syms[i], "score": float(sc[i]), "rank": r, "quintile": int(q[i]),
                 "expected_vs_median": "ABOVE" if sc[i] > med else "BELOW"} for r, i in enumerate(order, 1)]
    return {"asof": asof, "source": SOURCE, "universe": universe, "universe_n": int(fin.sum()), "universe_total": total or len(series),
            "rule": RULE, "evidence": EVIDENCE, "market_direction": MARKET_LINE, "tradeable": False, "validation": VALIDATION,
            "rows": out_rows, "warnings": warns}


def compute(universe="all", symbols=None, loader=None):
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
    if not series and errs:       # nothing loaded: name the cause (a network message lets the daily job retry)
        raise MTError(f"no price data ({next(iter(errs.values()))})")
    out = analyze(series, label, len(syms))
    if errs:
        out["warnings"].append(f"{len(errs)} symbol(s) failed to load: {' '.join(list(errs)[:10])}")
    out["warnings"].append("universe is the hard-coded current large-cap list (about 119 names, not 500): fewer peers than in the sealed test; survivorship-biased")
    out["retrieved_utc"] = _now()
    return P._py(out)


def _now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_closes_live(sym):
    """Prices for the forward ledger (log and score): a live fetch, never a saved copy. A cached copy can hold today's bar
    from before the close, and a saved copy from days ago would log a prediction after its target session had closed."""
    return load_closes(sym, ttl=0)


# ------------------------------------------------------------------ forward ledger
def ledger_path():
    paths.ensure_data_dir()
    return paths.data_dir() / "next_ledger.jsonl"


def track_path():
    return paths.data_dir() / "next_track.json"


def _read_track():
    """The last `mt next score` record, or {} when it is missing, unreadable or not a JSON object."""
    if not track_path().exists():
        return {}
    try:
        tr = json.loads(paths.read_text(track_path()))
    except (OSError, ValueError):
        return {}
    return tr if isinstance(tr, dict) else {}


def read_ledger():
    p = ledger_path()
    out = []
    if p.exists():
        for line in paths.read_text(p).splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict) and e.get("as_of") and isinstance(e.get("scores"), dict):
                out.append(e)
    return out


def log_entry(o):
    """Append today's scores (idempotent per as_of). -> (entry, newly_logged)."""
    entry = {"as_of": o["asof"], "universe": o["universe"], "n": o["universe_n"], "rule": "p11",
             "scores": {r["sym"]: round(r["score"], 6) for r in o["rows"]}, "logged_utc": _now()}
    if any(e["as_of"] == entry["as_of"] for e in read_ledger()):
        return entry, False
    paths.append_text(ledger_path(), json.dumps(P._py(entry)) + "\n")
    return entry, True


def _opens_utc(day):
    """09:30 New York time on the session date `day` (YYYY-MM-DD), as an aware UTC datetime: when that session opens."""
    y, m, d = (int(x) for x in str(day).split("-"))
    return dt.datetime(y, m, d, 9, 30, tzinfo=eastern()).astimezone(dt.timezone.utc)


def _logged_before(logged_utc, target):
    """True only for a logged_utc stamp strictly before the target session opened. A missing or unreadable stamp is not
    provably before it, so that entry cannot count as a forward prediction."""
    try:
        t = dt.datetime.strptime(str(logged_utc), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return False
    return t < _opens_utc(target)


def _ranks(x):
    x = np.asarray(x, float)
    o = np.argsort(x, kind="stable")
    r = np.empty(len(x))
    r[o] = np.arange(len(x), dtype=float)
    for v in np.unique(x):                              # average ranks for ties
        m = x == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return r


def rank_ic(a, b):
    a, b = _ranks(a), _ranks(b)
    if a.std() == 0 or b.std() == 0:
        return float("nan")
    return float(np.corrcoef(a, b)[0, 1])


def score_entry(e, series):
    """Score one ledger entry against the first session AFTER its as_of. series: {sym: (dates, close)}.
    -> dict; {"late": True, ...} when it was logged at or after that session opened (not a forward prediction); None (not matured).
    The ledger's stored scores are used as logged; prices are read only at as_of and at the next close."""
    a = np.datetime64(e["as_of"])
    nxt = Counter()
    for s in e["scores"]:
        if s in series:
            d = np.asarray(series[s][0])
            i = int(np.searchsorted(d, a, side="right"))
            if i < len(d):
                nxt[str(d[i])] += 1
    if not nxt:
        return None
    nd = nxt.most_common(1)[0][0]
    if not _logged_before(e.get("logged_utc"), nd):          # forward-test rule: logged before the target session opened
        return {"as_of": e["as_of"], "scored_on": nd, "late": True}
    sy, sc, rt = [], [], []
    for s, v in e["scores"].items():
        if s not in series:
            continue
        d, c = np.asarray(series[s][0]), np.asarray(series[s][1], float)
        i, j = np.searchsorted(d, a), np.searchsorted(d, np.datetime64(nd))
        if i < len(d) and d[i] == a and j < len(d) and d[j] == np.datetime64(nd) and c[i] > 0:
            sy.append(s)
            sc.append(v)
            rt.append(c[j] / c[i] - 1)
    if len(sy) < 20:
        return None
    sc, rt = np.array(sc), np.array(rt)
    q = quintiles(sc)
    med = float(np.median(rt))
    top = q == 5
    return {"as_of": e["as_of"], "scored_on": nd, "n": len(sy), "ic": rank_ic(sc, rt), "top_n": int(top.sum()),
            "top_beat_median": int((rt[top] > med).sum()), "top_mean_ret": float(rt[top].mean()),
            "bottom_mean_ret": float(rt[q == 1].mean()), "median_ret": med}


def cumulative(days):
    ics = np.array([d["ic"] for d in days if d.get("ic") is not None and np.isfinite(d["ic"])], float)
    hits, tot = sum(d["top_beat_median"] for d in days), sum(d["top_n"] for d in days)
    n = len(days)
    t = float(ics.mean() / (ics.std(ddof=1) / np.sqrt(len(ics)))) if len(ics) >= 3 and ics.std(ddof=1) > 0 else None
    return {"n_days": n, "mean_ic": float(ics.mean()) if len(ics) else None, "ic_t": t,
            "hit_rate": hits / tot if tot else None, "hit_n": tot, "days_to_60": max(0, TARGET_DAYS - n),
            "verdict": EVIDENCE if n < TARGET_DAYS else "60 scored days reached: read the IC and its t-stat; a hit rate near 50% means no skill"}


def score_all(entries=None, loader=None):
    """Score every matured entry. -> dict (also the content of next_track.json). Raises when no price loads at all, so an
    outage can never turn into an empty record."""
    entries = read_ledger() if entries is None else entries
    if not entries:
        raise MTError(f"empty ledger {ledger_path()}: run `mt next log` first")
    loader = loader or load_closes
    syms = sorted({s for e in entries for s in e["scores"]})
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
    why = next(iter(errs.values()), None)
    if not series:
        raise MTError(f"no prices could be loaded for the ledger's names ({why or 'no data'}): the track record was not changed")
    days, pending, late = [], [], []
    for e in sorted(entries, key=lambda x: x["as_of"]):
        r = score_entry(e, series)
        if r is None:
            pending.append(e["as_of"])
        elif r.get("late"):
            late.append(e["as_of"])
        else:
            days.append(r)
    last = max((str(v[0][-1]) for v in series.values() if len(v[0])), default=None)
    return P._py({"n_logged": len(entries), "n_matured": len(days), "n_pending": len(pending), "n_late": len(late),
                  "pending": pending, "late": late, "days": days, "load_errors": len(errs), "load_error": why,
                  "cumulative": cumulative(days), "evidence": EVIDENCE, "market_direction": MARKET_LINE, "tradeable": False,
                  "validation": VALIDATION, "as_of": last, "source": "next ledger + " + SOURCE, "retrieved_utc": _now()})


def status():
    """Track record for the app: ledger counts + the last `mt next score` result (no network)."""
    led = read_ledger()
    tr = _read_track()
    days = tr.get("days", [])
    cum = tr.get("cumulative") or cumulative(days)
    late = [str(x) for x in (tr.get("late") or [])]
    warns = [] if tr else ["no scored days yet: run `mt next score` after at least one logged day has a later close"]
    if late:
        warns.append(f"{len(late)} entr{'y' if len(late) == 1 else 'ies'} logged on or after the target session opened, excluded "
                     f"from the record (not a forward test): {' '.join(late[:10])}")
    return {"ledger": str(ledger_path()), "n_logged": len(led), "last_logged": max((e["as_of"] for e in led), default=None),
            "n_scored_days": cum["n_days"], "n_pending": max(0, len(led) - cum["n_days"] - len(late)), "n_late": len(late),
            "cumulative": cum, "days": days[-30:],
            "scored_at": tr.get("retrieved_utc"), "evidence": EVIDENCE, "market_direction": MARKET_LINE, "tradeable": False,
            "validation": VALIDATION, "source": "next ledger + " + SOURCE, "as_of": tr.get("as_of"), "warnings": warns}


# ------------------------------------------------------------------ rendering / CLI
def _f(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def render(o):
    print(color(f"MT NEXT  as of {o['asof']} close  1-day relative-move scores for {o['universe_n']} names (next session vs universe median)",
                PURPLE, bold=True))
    print(f"Evidence: {EVIDENCE}.  Market direction: {MARKET_LINE}.")
    print(f"Rule: {RULE}. {VALIDATION}")
    rows = [{"rank": r["rank"], "sym": r["sym"], "score": f"{r['score']:+.2f}", "q": f"Q{r['quintile']}", "exp": r["expected_vs_median"]}
            for r in o["rows"]]
    cols = [("rank", "#"), ("sym", "SYM"), ("score", "SCORE"), ("q", "QUINT"), ("exp", "VS MEDIAN")]
    n = min(10, len(rows) // 2)
    print("Top (expected above the median):")
    table(rows[:n], cols, right=("rank", "score"))
    print("Bottom (expected below the median):")
    table(rows[-n:], cols, right=("rank", "score"))
    print("Full list: --json. Log it with `mt next log`; the daily job (`mosaic schedule on`) logs and scores it automatically.")
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o['asof']} | retrieved {o['retrieved_utc']}")


def render_track(o):
    c = o["cumulative"]
    print(color(f"MT NEXT TRACK RECORD  {o['n_scored_days']} scored days of {TARGET_DAYS} needed ({o['n_logged']} logged, {o['n_pending']} pending)", PURPLE, bold=True))
    print(f"Evidence: {c['verdict']}.  Market direction: {MARKET_LINE}.  Not tradeable after costs and tax.")
    print(f"cumulative: mean rank IC {_f(c['mean_ic'], 4)} (t {_f(c['ic_t'], 2)}), top-quintile beat the median {_f(None if c['hit_rate'] is None else c['hit_rate'] * 100, 1)}% "
          f"of {c['hit_n']} name-days (50% = no skill), {c['days_to_60']} days to go")
    rows = [{"d": d["as_of"], "n": d["n"], "ic": _f(d["ic"], 3), "hit": f"{d['top_beat_median']}/{d['top_n']}",
             "spr": f"{(d['top_mean_ret'] - d['bottom_mean_ret']) * 100:+.2f}%"} for d in o["days"][-15:]]
    if rows:
        table(rows, [("d", "AS OF"), ("n", "N"), ("ic", "RANK IC"), ("hit", "TOP-Q BEAT MED"), ("spr", "Q5-Q1 1D")], right=("n", "ic", "hit", "spr"))
    for w in o["warnings"]:
        print(f"WARNING: {w}")
    print(f"Source: {o['source']} | as of {o['as_of']} | scored {o['scored_at']}")


def cmd_next(a):
    act = getattr(a, "action", None)
    if act == "log":
        o = compute(a.universe, a.symbols, loader=load_closes_live)
        entry, new = log_entry(o)
        o["ledger"] = {"path": str(ledger_path()), "logged": new, "as_of": entry["as_of"], "n": entry["n"]}

        def r(x):
            print(f"Ledger {x['ledger']['path']}: {'logged' if new else 'already logged for ' + x['ledger']['as_of']} ({x['ledger']['n']} names). "
                  "Score later with `mt next score`.")
        emit(a, {k: v for k, v in o.items() if k != "rows"} | {"n_rows": len(o["rows"])}, r)
    elif act == "score":
        out = score_all(loader=load_closes_live)
        prev = _read_track().get("cumulative")
        prev = int(prev.get("n_days") or 0) if isinstance(prev, dict) else 0
        if out["n_matured"] < prev:          # partial outage: fewer days than the last record. Keep the complete one.
            cause = f": {out['load_error']}" if out.get("load_error") else ""
            raise MTError(f"only {out['n_matured']} of the {prev} matured days could be scored (prices incomplete{cause}): "
                          "kept the last record, try again when Yahoo is reachable")
        paths.atomic_write_text(track_path(), json.dumps(out, indent=1))

        def r(x):
            render_track({**status(), "as_of": x["as_of"]})
        emit(a, out, r)
    elif act == "status":
        emit(a, status(), render_track)
    else:
        emit(a, compute(a.universe, a.symbols), render)


def register(sub):
    p = sub.add_parser("next", help="automated 1-day relative-move scores (p11 rule; UNPROVEN) + `log` / `score` / `status` forward track record")
    p.add_argument("action", nargs="?", choices=["log", "score", "status"], help="log today's scores | score matured entries | show track record")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--universe", default="all", choices=["all", "sp100", "ndx", "custom"])
    p.add_argument("--symbols", nargs="+", help="custom universe (implies --universe custom)")
    p.set_defaults(func=cmd_next)
