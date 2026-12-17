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

from . import paths, term

UA_BROWSER = "Mozilla/5.0 (X11; Linux x86_64) mosaic-terminal/0.1"
CACHE_DIR = paths.cache_dir()   # MT_CACHE, else per-OS default (mt/paths.py)
_last_sec = [0.0]
SEC_UA_DEFAULT = "mosaic-terminal/0.1 research-tool"


# ---------- user config (config.json) ----------
def config_dir():
    """Per-OS config dir: MT_CONFIG, else %APPDATA%\\mosaic-terminal (Windows) or the home config folder (macOS/Linux); see mt/paths.py."""
    return paths.config_dir()


def config_path():
    return config_dir() / "config.json"


def get_config():
    """The user config dict (never raises; {} when missing or unreadable)."""
    try:
        d = json.loads(paths.read_text(config_path()))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def set_config(key, value):
    """Set one key (value None removes it) and return the new dict. Written as UTF-8 JSON."""
    cfg = get_config()
    if value is None:
        cfg.pop(key, None)
    else:
        cfg[key] = value
    paths.atomic_write_text(config_path(), json.dumps(cfg, indent=2) + "\n")
    return cfg


def sec_user_agent():
    """SEC wants a descriptive UA with a contact. Order: env MT_CONTACT, config.json `contact`, neutral default.
    The contact is only ever sent to sec.gov; it is never printed or logged."""
    contact = (os.environ.get("MT_CONTACT") or str(get_config().get("contact") or "")).strip()
    return f"mosaic-terminal research {contact}" if contact else SEC_UA_DEFAULT


def has_sec_contact():
    return sec_user_agent() != SEC_UA_DEFAULT


UA_SEC = sec_user_agent()  # import-time snapshot, kept for modules that import the name; get() recomputes per call


class MTError(Exception):
    """User-facing error; cli prints message and exits 1. Network errors also carry host, HTTP status and a
    short reason (`rate limited`, `timeout`, `DNS failure` ...) plus a one-line hint, so feeds can show why they failed."""

    def __init__(self, msg="", host=None, status=None, reason=None, hint=None):
        super().__init__(msg)
        self.host, self.status, self.reason, self.hint = host, status, reason, hint


_REASONS = {400: "bad request", 401: "unauthorized", 403: "forbidden", 404: "not found", 429: "rate limited",
            500: "server error", 502: "bad gateway", 503: "service unavailable", 504: "gateway timeout"}


def _host(url):
    from urllib.parse import urlsplit
    return urlsplit(url).hostname or url


def _hint(host, status, reason):
    if host.endswith("sec.gov") and status in (403, 429):
        return "SEC blocks anonymous clients: run  mosaic config contact you@example.com  (or set MT_CONTACT)"
    if status == 429:
        return "rate limited by the source: wait a minute and refresh"
    if status in (401, 403):
        return "source refused the request: try again later, or check VPN/proxy"
    if status and status >= 500:
        return "source is down or busy: retry later"
    if reason in ("timeout", "DNS failure", "connection failed", "TLS error"):
        return "check internet / VPN / proxy / firewall (run  mosaic doctor )"
    return None


def _net_error(url, exc=None, status=None):
    host = _host(url)
    if status is not None:
        reason = _REASONS.get(status) or ("server error" if status >= 500 else "request failed")
        msg = f"HTTP {status} {reason} from {host}"
    else:
        name = type(exc).__name__
        low = str(exc).lower()
        if "timeout" in name.lower() or "timed out" in low:
            reason = "timeout"
        elif "name resolution" in low or "getaddrinfo" in low or "nodename" in low:
            reason = "DNS failure"
        elif "ssl" in name.lower() or "certificate" in low:
            reason = "TLS error"
        else:
            reason = "connection failed"
        msg = f"{reason} reaching {host}"
    return MTError(msg, host=host, status=status, reason=reason, hint=_hint(host, status, reason))


def _cache_path(url, params):
    key = hashlib.sha1((url + json.dumps(params or {}, sort_keys=True)).encode()).hexdigest()
    return CACHE_DIR / key[:2] / key


STALE = {}   # cache path -> mtime of the stale copy that was served because the live fetch failed (this run)
_SRC_NAMES = {"yahoo.com": "Yahoo Finance", "stooq.com": "Stooq", "stlouisfed.org": "FRED", "treasury.gov": "US Treasury",
              "sec.gov": "SEC EDGAR", "bls.gov": "BLS", "cftc.gov": "CFTC"}


def source_name(url):
    h = _host(url)
    for k, v in _SRC_NAMES.items():
        if h.endswith(k):
            return v
    return h


def served_stale(url, params=None):
    """-> mtime (unix) when get(url, params) last served a stale cache copy in this run, else None."""
    return STALE.get(str(_cache_path(url, params)))


def _retry_after(r):
    try:
        return min(10.0, max(0.0, float(r.headers.get("Retry-After", ""))))
    except (AttributeError, TypeError, ValueError):
        return 0.0


def _fetch(url, params, h, timeout, retries, sec):
    """One URL with timeouts + retries + backoff (429 honours Retry-After; 401/403/404 are not retried)."""
    last = None
    for i in range(retries + 1):
        if sec:
            wait = 0.13 - (time.time() - _last_sec[0])
            if wait > 0:
                time.sleep(wait)
            _last_sec[0] = time.time()
        extra = 0.0
        try:
            r = requests.get(url, params=params, headers=h, timeout=timeout)
            if r.status_code == 200:
                return r.content.decode("utf-8-sig", errors="replace")
            last = _net_error(url, status=r.status_code)
            if r.status_code in (403, 404, 401, 400):
                break
            extra = _retry_after(r)
        except requests.RequestException as e:
            last = _net_error(url, exc=e)
        except (ValueError, OSError) as e:      # undecodable body, socket-level failures
            last = _net_error(url, exc=e)
        if i < retries:
            time.sleep(max(extra, 0.5 * (2 ** i)))
    raise last or MTError(f"failed: {_host(url)}", host=_host(url))


def _timed_cache_path(p):
    # Do not interpret a pre-upgrade file's write time as a source acquisition time.
    return p.with_name(p.name + ".timed-v1")


def _cache_read(p, timed=False):
    if timed:
        record = json.loads(paths.read_text(p))
        stamp, txt = record["started"], record["text"]
        if type(stamp) not in (int, float) or not 0 < stamp <= time.time() or not isinstance(txt, str):
            raise ValueError("invalid acquisition metadata")
        return txt, stamp
    return paths.read_text(p), p.stat().st_mtime


def get(url, params=None, ttl=0, sec=False, headers=None, timeout=30, retries=2, fallbacks=(), stale_ok=True,
        *, provenance=None, refresh=False, validate=None):
    """GET -> response text. ttl = cache seconds (0 = no cache). sec=True uses the SEC UA + 8 req/s limit.
    fallbacks: alternate URLs tried in order when the primary fails. With ttl set and stale_ok, a failed
    fetch or validation returns the last usable copy (see served_stale / STALE).
    Optional provenance fills cache hit/miss/stale and at (request start in Unix seconds). Such callers
    use a separate cache containing timestamp and response together. refresh bypasses the warm-cache
    check. validate(text, stamp) may raise MTError for unusable data; it is never written to cache."""
    p = _cache_path(url, params)
    timed = provenance is not None
    if timed:
        p = _timed_cache_path(p)
    cache_errors = (OSError, ValueError, TypeError, KeyError, MTError)

    def cache_read(warm):
        # Cheap mtime pre-check for normal callers. Timed cache uses embedded acquisition time.
        if warm and not timed and not 0 <= time.time() - p.stat().st_mtime < ttl:
            return None
        txt, at = _cache_read(p, timed)
        if warm and not 0 <= time.time() - at < ttl:
            return None
        if validate is not None:
            validate(txt, at)
        if timed:
            provenance.update(at=at, cache="hit" if warm else "stale")
        if not warm:
            STALE[str(p)] = at
        return txt

    if ttl and not refresh:
        try:
            cached = cache_read(warm=True)
            if cached is not None:
                return cached
        except cache_errors:
            pass
    h = {"User-Agent": sec_user_agent() if sec else UA_BROWSER, "Accept": "*/*"}
    h.update(headers or {})
    err = None
    for u in (url, *fallbacks):
        try:
            started = time.time()
            txt = _fetch(u, params, h, timeout, retries if u == url else min(retries, 1), sec)
            if validate is not None:
                validate(txt, started)
        except MTError as e:
            err = err or e
            continue
        if ttl:
            try:
                data = json.dumps({"started": started, "text": txt}) if timed else txt
                paths.atomic_write_text(p, data)
            except OSError:       # a cache that cannot be written must never fail the command
                pass
        if timed:
            provenance.update(at=started, cache="miss")
        STALE.pop(str(p), None)
        return txt
    if ttl and stale_ok:
        try:
            return cache_read(warm=False)
        except cache_errors:
            pass
    if err is not None and not err.hint:
        err.hint = "no usable cached copy to fall back on"
    raise err


def get_json(url, params=None, **kw):
    return json.loads(get(url, params, **kw))


def get_bytes(url, params=None, sec=False, timeout=60):
    h = {"User-Agent": sec_user_agent() if sec else UA_BROWSER}
    try:
        r = requests.get(url, params=params, headers=h, timeout=timeout)
    except requests.RequestException as e:
        raise _net_error(url, exc=e)
    if r.status_code != 200:
        raise _net_error(url, status=r.status_code)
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
    on = term.color_policy()
    if on:
        term.enable_vt()      # Windows console: switch ANSI processing on before any raw escape is printed (no-op elsewhere)
    return on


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
