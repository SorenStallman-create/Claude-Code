"""Example Mosaic model plugin. Copy it, rename it, change signal(). Files in <data_dir>/models/*.py show up in the app Lab."""
import numpy as np

NAME = "Trend + vol cap"
DESCRIPTION = "Fully invested above the 200-day average, scaled down when 21-day realized vol exceeds 25%, cash otherwise"
SYMBOL = "QQQ"


def signal(d):
    """d["dates"] datetime64[D]; d["close"] price; d["adj"] total-return adjusted close.
    Return target exposure per bar (0..1.5, NaN while warming up). Bar t may use data up to and including bar t;
    the engine trades it at the next bar (lag 1), so never shift or peek forward yourself."""
    a = np.asarray(d["adj"], float)
    n = len(a)
    out = np.full(n, np.nan)
    if n < 201:
        return out
    cs = np.cumsum(np.insert(a, 0, 0.0))
    sma = np.full(n, np.nan)
    sma[199:] = (cs[200:] - cs[:-200]) / 200.0
    r = np.full(n, np.nan)
    r[1:] = a[1:] / a[:-1] - 1.0
    vol = np.full(n, np.nan)
    for i in range(21, n):
        vol[i] = np.std(r[i - 20:i + 1], ddof=1) * np.sqrt(252)
    trend = a > sma
    scale = np.clip(0.25 / np.where(vol > 0, vol, np.nan), 0.0, 1.0)
    scale = np.where(np.isnan(scale), 1.0, scale)
    ok = ~np.isnan(sma)
    out[ok] = np.where(trend[ok], scale[ok], 0.0)
    return out
