"""Past market falls, replayed on what someone holds now.

Each path is what one share did, dividends included, from the S&P 500's peak to its low. A company that had not listed yet
is stood in for by the market's daily returns times its beta, compounded, and is always labelled as a stand-in."""
import numpy as np

from mt.errors import MTError

from . import history

MARKET = "SPY"
STORMS = [
    ("dotcom", "Dot-com collapse", "2000-03-24", "2002-10-09"),
    ("gfc", "Financial crisis", "2007-10-09", "2009-03-09"),
    ("rates18", "Rate scare of 2018", "2018-09-20", "2018-12-24"),
    ("covid", "Covid crash", "2020-02-19", "2020-03-23"),
    ("infl22", "Inflation year", "2022-01-03", "2022-10-12"),
    ("tariff25", "Tariff shock", "2025-02-19", "2025-04-08"),
]
POINTS = 90
BETA_RANGE = (0.0, 3.0)     # for stand-ins only: a measured beta outside this says more about noise than about risk


def _window(d, start, end):
    i = int(np.searchsorted(d["dates"], np.datetime64(start), side="right")) - 1
    j = int(np.searchsorted(d["dates"], np.datetime64(end), side="right")) - 1
    return i, j


def _picks(n):
    """Which sessions to send to the screen. The first and last are always kept exactly."""
    return np.unique(np.linspace(0, n - 1, min(n, POINTS)).round().astype(int))


def market():
    d = history.load(MARKET)
    out = []
    for sid, name, start, end in STORMS:
        i, j = _window(d, start, end)
        if i < 0:
            continue
        rel = d["adj"][i:j + 1] / d["adj"][i]
        after = np.nonzero(d["adj"][j:] >= d["adj"][i])[0]
        back = str(d["dates"][j + int(after[0])]) if len(after) else None
        k = _picks(len(rel))
        out.append({"id": sid, "name": name, "start": str(d["dates"][i]), "end": str(d["dates"][j]), "recovered": back, "sessions": int(j - i),
                    "at": [int(x) for x in k], "dates": [str(d["dates"][i + x]) for x in k], "path": [round(float(rel[x]), 5) for x in k]})
    return {"storms": out, "source": history.SOURCE + ", dividends included", "as_of": str(d["dates"][-1])}


def replay(sym):
    """One ticker through every storm, on the same sessions as the market's path."""
    sym = sym.upper()
    m = history.load(MARKET)
    d = m if sym == MARKET else history.load(sym)
    b = 1.0 if sym == MARKET else history.beta(d, m)
    out = {}
    for sid, _, start, end in STORMS:
        i, j = _window(m, start, end)
        if i < 0:
            continue
        days = m["dates"][i:j + 1]
        k = _picks(len(days))
        real = d["dates"][0] <= days[0]
        if real:
            at = np.searchsorted(d["dates"], days, side="right") - 1
            rel = d["adj"][at] / d["adj"][at[0]]
        elif b is not None:
            w = m["adj"][i:j + 1]
            daily = np.clip(b, *BETA_RANGE) * (w[1:] / w[:-1] - 1)
            rel = np.concatenate([[1.0], np.cumprod(1 + np.maximum(daily, -0.95))])
        else:
            out[sid] = None
            continue
        out[sid] = {"path": [round(float(rel[x]), 5) for x in k], "end": round(float(rel[-1]), 5), "real": bool(real)}
    if not any(out.values()):
        raise MTError(f"{sym}: too little history to replay.")
    return {"sym": sym, "beta": None if b is None else round(b, 2), "since": str(d["dates"][0]), "storms": out,
            "source": history.SOURCE + ", dividends included", "as_of": str(d["dates"][-1])}
