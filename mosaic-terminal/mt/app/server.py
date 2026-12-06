"""Local JSON API + static file server for the Mosaic app. Binds 127.0.0.1 only."""
import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from mt import __version__
from mt import predict as P
from mt.core import MTError

from . import lab

STATIC = Path(__file__).resolve().parent / "static"
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".woff2": "font/woff2", ".woff": "font/woff", ".svg": "image/svg+xml",
        ".json": "application/json; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon", ".txt": "text/plain; charset=utf-8"}
BAR_RANGES = {"1mo": "1d", "3mo": "1d", "6mo": "1d", "1y": "1d", "5y": "1d", "max": "1wk"}
TTL = 60
_cache = {}
_lock = threading.Lock()


def cached(key, fn, ttl=TTL):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    val = fn()
    with _lock:
        _cache[key] = (time.time(), val)
        if len(_cache) > 200:
            for k in sorted(_cache, key=lambda k: _cache[k][0])[:50]:
                _cache.pop(k, None)
    return val


# ---------------------------------------------------------------- endpoint functions (each returns data or raises)
def _build():
    try:
        from mt.cli import build_id
        return build_id()
    except Exception:  # noqa: BLE001
        return "unknown"


def ep_health(q):
    return {"version": __version__, "build": _build(), "data_dir": str(P.data_dir()), "models_dir": str(lab.models_dir())}


def ep_quote(q):
    from mt import market
    syms = [s.strip().upper() for s in (q.get("syms") or "QQQ,SPY").split(",") if s.strip()][:40]
    if not syms:
        raise MTError("syms required")
    return cached(("quote", tuple(syms)), lambda: market.quotes(syms), 10)


def ep_bars(q):
    from mt import market
    sym = (q.get("sym") or "QQQ").upper()
    rng = q.get("range", "1y")
    if rng not in BAR_RANGES:
        raise MTError(f"range must be one of {', '.join(BAR_RANGES)}")

    def go():
        _, b = market.bars(sym, rng, BAR_RANGES[rng], ttl=60)
        return {"sym": sym, "dates": [x["t"].strftime("%Y-%m-%d") for x in b], "close": [round(float(x["c"]), 4) for x in b],
                "source": "Yahoo Finance chart API (unofficial; can be delayed ~15 min)", "as_of": b[-1]["t"].strftime("%Y-%m-%d") if b else None}
    return cached(("bars", sym, rng), go)


def ep_s1(q):
    from mt import mosaic

    def go():
        s = dict(mosaic.compute_s1(False))
        s.pop("_closes", None)
        return s
    return cached(("s1",), go)


def ep_positions(q):
    from mt import market, mosaic, positions as pos

    def go():
        raw = mosaic.load_holdings()
        origin = str(mosaic.HOLDINGS_FILE) if raw is not None else None
        if raw is None:
            raw, origin = dict(pos.S1_DEFAULT), "s1-default"
        s1 = dict(mosaic.compute_s1(False))
        s1.pop("_closes", None)
        syms = sorted({"QQQ", "SPY"} | set(pos._parse(raw)[0]))
        quotes = market.quotes(syms)
        bars_map = {s: market.bars(s, "1y", "1d", ttl=30)[1] for s in syms}
        return pos.positions_view(raw, quotes, bars_map, s1, origin=origin)
    return cached(("pos",), go)


def ep_forecast(q):
    from mt import track
    sym = (q.get("sym") or "QQQ").upper()
    h = int(q.get("h", 21))
    if not 1 <= h <= 252:
        raise MTError("h must be 1..252")

    def go():
        mth = dict(P.METHOD)
        d = P.attach_iv(P.load_series(sym), mth)
        try:
            tr = P.cached_eval(d, h, 5, mth)
        except MTError as e:
            tr = None
            d["warnings"].append(f"track record unavailable: {e}")
        out = P._py(P.forecast(d, h, tr, mth))
        out["record"] = track.lookup(sym)
        return out
    return cached(("fc", sym, h), go)


def ep_risk(q):
    from mt import risk
    sym = (q.get("sym") or "QQQ").upper()
    return cached(("risk", sym), lambda: P._py(risk.risk_report(sym)))


def ep_models(q):
    return lab.list_models()


def ep_backtest(q):
    model = q.get("model")
    if not model:
        raise MTError("model required")
    sym = q.get("sym") or None
    start = int(q.get("start", 2000))
    cost = float(q.get("cost_bps", 5))
    cash = {"none": "zero", "off": "zero", "0": "zero", "false": "zero", "1": "tbill", "true": "tbill"}.get(q.get("cash", "tbill"), q.get("cash", "tbill"))
    tax = q.get("tax", "1") not in ("0", "false", "no")
    margin = float(q.get("margin_rate", lab.MARGIN_RATE))
    if cash not in ("tbill", "zero"):
        raise MTError("cash must be tbill or zero")
    if not 0 <= cost <= 500:
        raise MTError("cost_bps must be 0..500")
    mid, _, _, _, tkey = lab.resolve(model)
    f = lab.models_dir() / f"{mid}.py"
    ver = f.stat().st_mtime_ns if f.exists() else 0
    return cached(("bt", mid, ver, sym, start, cost, cash, tax, margin),
                  lambda: lab.run(model, sym, start, cost, cash, margin, tax))


def ep_robust(q):
    from . import robust
    model = q.get("model")
    if not model:
        raise MTError("model required")
    sym = q.get("sym") or None
    start = int(q.get("start", 2000))
    cash = {"none": "zero", "off": "zero", "0": "zero", "false": "zero", "1": "tbill", "true": "tbill"}.get(q.get("cash", "tbill"), q.get("cash", "tbill"))
    if cash not in ("tbill", "zero"):
        raise MTError("cash must be tbill or zero")
    paths = min(int(q.get("paths", robust.DEFAULT_PATHS)), robust.MAX_PATHS)
    mid, _, _, _, _ = lab.resolve(model)
    f = lab.models_dir() / f"{mid}.py"
    ver = f.stat().st_mtime_ns if f.exists() else 0
    return cached(("robust", mid, ver, sym, start, cash, paths), lambda: robust.run(model, sym, start, cash, paths), 6 * 3600)


GET_ROUTES = {"/api/health": ep_health, "/api/quote": ep_quote, "/api/bars": ep_bars, "/api/s1": ep_s1,
              "/api/positions": ep_positions, "/api/forecast": ep_forecast, "/api/risk": ep_risk,
              "/api/models": ep_models, "/api/backtest": ep_backtest, "/api/robust": ep_robust}


def envelope(data):
    env = {"ok": True, "data": data, "warnings": [], "source": None, "as_of": None}
    if isinstance(data, dict):
        env["warnings"] = [w for w in (data.get("warnings") or []) if isinstance(w, str)]
        env["source"] = data.get("source")
        env["as_of"] = data.get("as_of")
    return env


def dispatch_get(path, q):
    if path.startswith("/api/models/") and path.endswith("/code"):
        mid = unquote(path[len("/api/models/"):-len("/code")])
        return {"id": mid, "code": lab.model_code(mid)}
    fn = GET_ROUTES.get(path)
    if fn is None:
        return None
    return fn(q)


class Handler(BaseHTTPRequestHandler):
    server_version = "Mosaic"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):
        if os.environ.get("MOSAIC_APP_LOG"):
            sys.stderr.write("app: " + fmt % a + "\n")

    # --- plumbing
    def _send(self, code, body, ctype, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, code=200):
        body = json.dumps(P._py(obj), default=str, allow_nan=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8")

    def _err(self, msg, code=200):
        self._json({"ok": False, "error": str(msg)}, code)

    def _origins(self):
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host_ok(self):
        return (self.headers.get("Host") or "") in self._origins()

    # --- verbs
    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            if not self._host_ok():
                return self._err("bad Host header", 403)
            u = urlparse(self.path)
            if u.path.startswith("/api/"):
                q = {k: v[-1] for k, v in parse_qs(u.query).items()}
                try:
                    data = dispatch_get(u.path, q)
                except Exception as e:  # noqa: BLE001  app errors never become a traceback page
                    return self._err(_msg(e))
                if data is None:
                    return self._err("unknown endpoint", 404)
                return self._json(envelope(data))
            return self._static(u.path)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:  # noqa: BLE001
            try:
                self._err(_msg(e))
            except Exception:  # noqa: BLE001
                pass

    def do_POST(self):
        try:
            if not self._host_ok():
                return self._err("bad Host header", 403)
            if self.headers.get("X-Mosaic") != "1":
                return self._err("missing X-Mosaic header", 403)
            origin = self.headers.get("Origin")
            if origin is not None and origin not in {"http://" + h for h in self._origins()}:
                return self._err("bad Origin", 403)
            u = urlparse(self.path)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 1_000_000:
                return self._err("body too large", 413)
            raw = self.rfile.read(n) if n else b""
            if u.path != "/api/models":
                return self._err("unknown endpoint", 404)
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
                name, code = str(body.get("name", "")).strip(), body.get("code")
                if not name or not isinstance(code, str) or not code.strip():
                    raise MTError("body must be {name, code}")
                row = lab.add_plugin_code(name, code)
                with _lock:
                    _cache.clear()
                return self._json(envelope(row))
            except Exception as e:  # noqa: BLE001
                return self._err(_msg(e))
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _static(self, path):
        rel = unquote(path).lstrip("/") or "index.html"
        f = (STATIC / rel).resolve()
        try:
            f.relative_to(STATIC.resolve())
        except ValueError:
            return self._err("not found", 404)
        if f.is_dir():
            f = f / "index.html"
        if not f.is_file():
            if rel == "index.html":
                return self._send(404, b"Mosaic UI files are missing (mt/app/static/index.html)", "text/plain; charset=utf-8")
            return self._err("not found", 404)
        ext = f.suffix.lower()
        ctype = MIME.get(ext) or mimetypes.guess_type(str(f))[0] or "application/octet-stream"
        cc = "no-store" if ext == ".html" else ("public, max-age=86400" if ext == ".woff2" else "no-cache")
        self._send(200, f.read_bytes(), ctype, {"Cache-Control": cc})


def _msg(e):
    if isinstance(e, MTError):
        return str(e)
    if os.environ.get("MOSAIC_APP_DEBUG"):
        traceback.print_exc()
    return f"{type(e).__name__}: {e}"


def make_server(port=8765, host="127.0.0.1"):
    ThreadingHTTPServer.daemon_threads = True
    return ThreadingHTTPServer((host, port), Handler)


# ---------------------------------------------------------------- window launcher
def _browser_candidates():
    if sys.platform == "darwin":
        base = "/Applications"
        return [f"{base}/{n}.app/Contents/MacOS/{n}" for n in ("Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium")]
    if os.name == "nt":
        out = []
        for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            root = os.environ.get(env)
            if root:
                out += [os.path.join(root, r) for r in (r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
                                                       r"BraveSoftware\Brave-Browser\Application\brave.exe")]
        return out
    import shutil
    return [p for p in (shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                                                   "microsoft-edge", "brave-browser")) if p]


def launch_window(url):
    profile = P.data_dir() / "app-profile"
    for exe in _browser_candidates():
        if os.path.exists(exe):
            try:
                subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1440,900"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except OSError:
                continue
    return webbrowser.open(url)


def _already_running(port):
    """True when a Mosaic app server already answers /api/health on this port."""
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        return isinstance(d, dict) and "version" in (d.get("data") if isinstance(d.get("data"), dict) else d)
    except Exception:  # noqa: BLE001
        return False


def serve(port=8765, open_window=True, browser=False, dry_run=False):
    """Native window (pywebview) first; the Chrome/Edge --app path only when --browser is given or the native window cannot start."""
    from . import native
    if dry_run:
        try:
            name, detail = native.backend()
            print(f"dry-run: native window via pywebview/{name} ({detail}); no browser would be used")
        except native.NativeUnavailable as e:
            print(f"dry-run: native window unavailable: {e}\ndry-run: would fall back to the browser --app window")
        return
    try:
        srv = make_server(port)
    except OSError as e:
        if port and _already_running(port):
            url = f"http://127.0.0.1:{port}/"
            print(f"Mosaic app already running at {url}; opening a window to it.", flush=True)
            if open_window:
                if not browser:
                    try:
                        native.open_window(url, P.data_dir() / "webview")
                        return
                    except native.NativeUnavailable as ne:
                        print(f"Native window unavailable: {ne}", flush=True)
                launch_window(url)
            return
        raise MTError(f"cannot bind 127.0.0.1:{port}: {e} (try --port)")
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        if open_window and not browser:
            try:
                print("Mosaic starting (native window).", flush=True)
                native.open_window(url, P.data_dir() / "webview")
                return   # window closed -> quit
            except native.NativeUnavailable as e:
                print(f"Native window unavailable: {e}. Falling back to the browser window.", flush=True)
        print(f"Mosaic app running at {url}  (close this window or press Ctrl-C to quit)", flush=True)
        if open_window:
            launch_window(url)
        while t.is_alive():
            t.join(1)
    except KeyboardInterrupt:
        pass
    finally:
        if t.is_alive():
            srv.shutdown()
        srv.server_close()
