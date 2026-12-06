"""OHLC loader for tools/rangevol (predict.load_series keeps only close/adj). Same Yahoo chart URL and parameters as predict.load_series.

Series = predict.parse_chart(j) (close/adj, drops None closes and the unsettled bar), then restricted to bars whose open/high/low are all
present (None bars dropped). O/H/L are adjusted by adj/close (same factor as the close), so an adjusted bar is consistent with the adj returns
that predict uses. High/low are repaired to contain open and close (high=max(h,o,c), low=min(l,o,c)); no bar is dropped for that.
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from mt import predict as P  # noqa: E402
from mt.core import MTError, get_json  # noqa: E402
from mt.market import YF, _norm  # noqa: E402


def parse_ohlc(j, now=None):
    d = P.parse_chart(j, now=now)
    res = j["chart"]["result"][0]
    off = res["meta"].get("gmtoffset", 0)
    q = res["indicators"]["quote"][0]
    import datetime as dt
    rows = {}
    for t, o, h, l in zip(res["timestamp"], q.get("open") or [], q.get("high") or [], q.get("low") or []):
        if o is None or h is None or l is None or o <= 0 or h <= 0 or l <= 0:
            continue
        day = (dt.datetime(1970, 1, 1) + dt.timedelta(seconds=t + off)).date()
        rows[np.datetime64(day, "D")] = (float(o), float(h), float(l))
    keep = np.array([x in rows for x in d["dates"]])
    n_drop = int((~keep).sum())
    out = {k: d[k][keep] for k in ("dates", "close", "adj")}
    out.update({"symbol": d["symbol"], "meta": d["meta"], "warnings": list(d["warnings"]), "n_dropped_none_ohl": n_drop})
    oo = np.array([rows[x] for x in out["dates"]]).reshape(-1, 3)
    f = out["adj"] / out["close"]
    o, h, l = oo[:, 0] * f, oo[:, 1] * f, oo[:, 2] * f
    c = out["adj"]
    out["o"], out["h"], out["l"] = o, np.maximum(h, np.maximum(o, c)), np.minimum(l, np.minimum(o, c))
    return out


def load_ohlc(sym, ttl=P.HIST_TTL):
    s = _norm(sym)
    try:
        j = get_json(YF.format(s), {"period1": P.HIST_START, "period2": 2000000000, "interval": "1d"}, ttl=ttl)
    except MTError as e:
        raise MTError(f"{sym}: no data ({e})")
    try:
        d = parse_ohlc(j)
    except MTError as e:
        raise MTError(f"{sym}: {e}")
    d["symbol"] = d["symbol"] or s
    return d


def slice_ohlc(d, stop):
    out = dict(d)
    for k in ("dates", "close", "adj", "o", "h", "l"):
        out[k] = d[k][:stop]
    return out
