"""Shared plumbing: HTTP (UA, retry, SEC rate limit), disk cache, output helpers.

Every command module does:
    from .core import get, get_json, emit, table, fmt_num, fmt_pct
and registers with `register(sub)` (see cli.py). Commands RETURN data (dicts/lists);
`emit(args, data, render)` prints JSON when --json is set, else calls render(data).
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import requests

UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64) mosaic-terminal/0.1"
# SEC asks for a descriptive UA with contact; set MT_CONTACT to your own email. Never commit it.
UA_SEC = f"mosaic-terminal research {os.environ.get('MT_CONTACT', 'noreply@example.com')}"
CACHE_DIR = Path(os.environ.get("MT_CACHE", Path.home() / ".cache" / "mosaic-terminal"))
_last_sec = [0.0]


class MTError(Exception):
    """User-facing error; cli prints message and exits 1."""


def _cache_path(url, params):
    key = hashlib.sha1((url + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()
    return CACHE_DIR / key[:2] / key


def get(url, params=None, ttl=0, sec=False, headers=None, timeout=30, retries=2):
    """GET -> response text. ttl = cache seconds (0 = no cache). sec=True uses the SEC UA + 8 req/s limit."""
    p = _cache_path(url, params)
    if ttl and p.exists() and time.time() - p.stat().st_mtime < ttl:
        return p.read_text()
    h = {"User-Agent": UA_SEC if sec else UA_BROWSER, "Accept": "*/*"}
    h.update(headers or {})
    last = None
    for i in range(retries + 1):
        if sec:
            wait = 0.13 - (time.time() - _last_sec[0])
            if wait > 0:
                time.sleep(wait)
            _last_sec[0] = time.time()
        try:
            r = requests.get(url, params=params, headers=h, timeout=timeout)
            if r.status_code == 200:
                r.encoding = r.encoding or "utf-8"
                txt = r.content.decode("utf-8-sig", errors="replace")
                if ttl:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(txt)
                return txt
            last = f"HTTP {r.status_code} for {url}"
            if r.status_code in (403, 404, 401):
                break
        except requests.RequestException as e:
            last = f"{type(e).__name__}: {e}"
        time.sleep(0.5 * (i + 1))
    raise MTError(last or f"failed: {url}")


def get_json(url, params=None, **kw):
    return json.loads(get(url, params, **kw))


def get_bytes(url, params=None, sec=False, timeout=60):
    h = {"User-Agent": UA_SEC if sec else UA_BROWSER}
    r = requests.get(url, params=params, headers=h, timeout=timeout)
    if r.status_code != 200:
        raise MTError(f"HTTP {r.status_code} for {url}")
    return r.content


# ---------- output ----------
def emit(args, data, render):
    """--json -> machine output (stable keys, no colors). Otherwise human text via render(data)."""
    if getattr(args, "json", False):
        json.dump(data, sys.stdout, indent=2, default=str)
        sys.stdout.write("\n")
    else:
        render(data)


def fmt_num(x, d=2):
    if x is None:
        return "-"
    a = abs(x)
    for div, s in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if a >= div:
            return f"{x / div:.{d}f}{s}"
    return f"{x:,.{d}f}"


def fmt_pct(x, d=2, sign=True):
    if x is None:
        return "-"
    return f"{x:+.{d}f}%" if sign else f"{x:.{d}f}%"


# ---------- color (display only; JSON and non-TTY output never carry it) ----------
PURPLE = (139, 92, 246)  # accent #8b5cf6
UP = (74, 222, 128)      # soft green #4ade80
DOWN = (248, 113, 113)   # soft red #f87171
_RESET = "\033[0m"


def color_enabled():
    """MT_COLOR=0 off, MT_COLOR=1 forces on; otherwise on only for a TTY with NO_COLOR unset."""
    flag = os.environ.get("MT_COLOR")
    if flag == "0":
        return False
    if flag == "1":
        return True
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def color(text, rgb, bold=False):
    """Wrap text in truecolor ANSI when color is enabled; otherwise return it unchanged."""
    if not color_enabled() or not text:
        return text
    r, g, b = rgb
    return f"\033[{'1;' if bold else ''}38;2;{r};{g};{b}m{text}{_RESET}"


def _num_color(v):
    """Soft green for +N, soft red for -N (a signed number), else None."""
    v = v.strip()
    if len(v) > 1 and v[0] in "+-" and (v[1].isdigit() or v[1] == "."):
        return UP if v[0] == "+" else DOWN
    return None


def table(rows, cols, right=()):
    """rows: list of dicts; cols: list of keys (or (key, header)). Plain aligned text, no deps.
    On a TTY the rule and headers are purple and signed numbers soft green/red (see color())."""
    cols = [(c, c) if isinstance(c, str) else c for c in cols]
    cells = [[str(r.get(k, "")) if r.get(k) is not None else "-" for k, _ in cols] for r in rows]
    widths = [max([len(h)] + [len(c[i]) for c in cells]) for i, (_, h) in enumerate(cols)]
    def line(vals, paint=None):
        out = []
        for i, v in enumerate(vals):
            rgb = paint(v) if paint else None
            shown = color(v, rgb) if rgb else v
            pad = " " * (widths[i] - len(v))
            out.append(pad + shown if cols[i][0] in right else shown + pad)
        return "  ".join(out).rstrip()
    print(line([h for _, h in cols], lambda v: PURPLE))
    print(color("  ".join("-" * w for w in widths), PURPLE))
    for c in cells:
        print(line(c, _num_color))


def header(text):
    print("\n" + color(f"== {text} ==", PURPLE, bold=True))
