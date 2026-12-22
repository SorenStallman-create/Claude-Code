"""The loopback host. Serves the interface and a small JSON API to this computer only.

GET answers never change anything. The two PUT routes write only this person's own files: holdings and SEC contact.
There is no route that could place an order, because none exists."""
import datetime as dt
import json
import mimetypes
import re
import sys
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

from mt.errors import MTError

from . import store

HERE = Path(__file__).resolve().parent
ROOTS = {"static": HERE / "static", "data": HERE / "data"}
PORT = 48871
MAX_BODY = 256 * 1024
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8",
         ".woff2": "font/woff2", ".svg": "image/svg+xml", ".txt": "text/plain; charset=utf-8"}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; font-src 'self'; img-src 'self' data:; "
       "base-uri 'none'; frame-ancestors 'none'; form-action 'none'; object-src 'none'")

_memo, _busy, _lock = {}, {}, threading.Lock()


def memo(key, ttl, fn):
    """One computation per key at a time, shared by everyone waiting for it. Errors are never remembered."""
    while True:
        with _lock:
            hit = _memo.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            wait = _busy.get(key)
            if wait is None:
                _busy[key] = threading.Event()
                break
        wait.wait(90)
    try:
        val = fn()
        with _lock:
            _memo[key] = (time.time(), val)
            if len(_memo) > 400:
                for k in sorted(_memo, key=lambda k: _memo[k][0])[:80]:
                    _memo.pop(k)
        return val
    finally:
        with _lock:
            _busy.pop(key).set()


def _sym(q, name="sym"):
    s = str(q.get(name) or "").strip().upper()
    if not store.SYMBOL.match(s):
        raise MTError("Give a ticker, for example NVDA.")
    return s


def _syms(q):
    out = [s for s in dict.fromkeys(x.strip().upper() for x in str(q.get("syms") or "").split(",")) if store.SYMBOL.match(s)][:store.MAX_POSITIONS]
    if not out:
        raise MTError("Give at least one ticker.")
    return out


def get_status(q):
    from mt import __version__, core
    return {"contact": core.has_sec_contact(), "today": dt.date.today().isoformat(), "file": str(store.path()), "version": __version__}


def get_book(q):
    return store.load()


def get_prices(q):
    from . import history
    s = _sym(q)
    return memo(("prices", s), 300, lambda: history.recent(s))


def get_quotes(q):
    from mt import market
    keep = ("price", "change_pct", "prev_close", "name", "currency", "market_state", "as_of", "stale", "error")
    syms = _syms(q)
    rows = memo(("quotes", tuple(syms)), 20, lambda: [{"sym": s, **{k: r.get(k) for k in keep}} for s, r in zip(syms, market.quotes(syms))])
    return {"quotes": rows, "source": "Yahoo Finance", "as_of": max((r["as_of"] or "" for r in rows), default=None) or None}


def get_who(q):
    from . import funds
    syms = _syms(q)
    return {"who": {s: funds.identity(s) for s in syms}, "source": "SEC ticker lists"}


def _one(module, fn, ttl):
    def route(q):
        import importlib
        s = _sym(q)
        return memo((module, fn, s), ttl, lambda: getattr(importlib.import_module(f"mt.amon.{module}"), fn)(s))
    return route


def get_register(q):
    from . import fineprint
    return memo(("register",), 86400, fineprint.register)


def get_storms(q):
    from . import storms
    return memo(("storms",), 3600, storms.market)


def get_ahead(q):
    from mt.app import server
    today = dt.date.today()
    d = server.ep_calendar({"from": today.isoformat(), "to": (today + dt.timedelta(days=45)).isoformat(), "imp": "high"})
    return {"events": [{k: e.get(k) for k in ("date", "title", "time_et", "source")} for e in d["events"]], "warnings": d["warnings"], "source": d["source"], "as_of": d["as_of"]}


def get_search(q):
    from mt.app import company
    text = str(q.get("q") or "").strip()[:60]
    return {"results": memo(("search", text.lower()), 600, lambda: company.search(text, 8)) if text else [], "source": "Yahoo Finance search"}


GET = {"/api/status": get_status, "/api/book": get_book, "/api/prices": get_prices, "/api/quotes": get_quotes, "/api/who": get_who, "/api/watch": _one("watch", "scan", 600),
       "/api/insiders": _one("watch", "insiders", 3600), "/api/fund": _one("funds", "look_through", 21600), "/api/fineprint": _one("fineprint", "changes", 21600),
       "/api/suppliers": _one("fineprint", "suppliers", 21600), "/api/register": get_register, "/api/storms": get_storms, "/api/storm": _one("storms", "replay", 3600),
       "/api/ahead": get_ahead, "/api/search": get_search}


def put_contact(body):
    out = store.set_contact(body.get("email") if isinstance(body, dict) else None)
    with _lock:
        _memo.clear()
    from . import funds
    funds._reset()
    return out


PUT = {"/api/book": store.save, "/api/contact": put_contact}


def envelope(data):
    d = data if isinstance(data, dict) else {}
    return {"ok": True, "data": data, "source": d.get("source"), "as_of": d.get("as_of"), "warnings": d.get("warnings") or []}


def failure(e):
    """Words a person can act on. Never a traceback, never a path from inside the program."""
    if getattr(e, "status", None) in (403, 429) and "sec.gov" in str(getattr(e, "host", "") or ""):
        return {"ok": False, "code": "contact", "error": "The SEC asks every program for a contact email before it answers. Add yours in Settings."}
    if getattr(e, "reason", None) in ("timeout", "DNS failure", "connection failed"):
        return {"ok": False, "code": "offline", "error": "Couldn’t reach the source. Check your connection, then try again."}
    if isinstance(e, MTError):
        return {"ok": False, "code": "source", "error": str(e)[:300]}
    return {"ok": False, "code": "internal", "error": "Something went wrong reading that source. Try again."}


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "AmonSul", "", "HTTP/1.1"

    def log_message(self, *_):
        return      # tickers and paths are private

    def _reply(self, code, body, kind="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(len(body)), "Cache-Control": "no-store", "Content-Security-Policy": CSP, "Referrer-Policy": "no-referrer",
                     "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin", **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _json(self, obj, code=200):
        self._reply(code, json.dumps(obj, allow_nan=False, ensure_ascii=False, default=float).encode("utf-8"))

    def _refuse(self, code, words):
        self.close_connection = True
        self._json({"ok": False, "code": "refused", "error": words}, code)

    def _own(self):
        """Only this computer, and only our own page: blocks DNS rebinding and other sites' requests."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or origin in {"http://" + h for h in hosts}) and self.headers.get("Sec-Fetch-Site") != "cross-site"

    def do_GET(self):
        if not self._own():
            return self._refuse(403, "This page only answers this computer.")
        u = urlsplit(self.path)
        fn = GET.get(u.path)
        if fn:
            try:
                return self._json(envelope(fn({k: v[0] for k, v in parse_qs(u.query).items()})))
            except Exception as e:  # noqa: BLE001  one failing source must not take down the page
                return self._json(failure(e))
        return self._file(u.path)

    do_HEAD = do_GET

    def do_PUT(self):
        fn = PUT.get(urlsplit(self.path).path)
        if not self._own() or self.headers.get("X-Amon") != "1" or self.headers.get("Origin") is None:
            return self._refuse(403, "This page only answers this computer.")
        if fn is None:
            return self._refuse(404, "Not part of Amon Sûl.")
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if not 0 < size <= MAX_BODY:
            return self._refuse(413, "That file is too large.")
        try:
            return self._json(envelope(fn(json.loads(self.rfile.read(size)))))
        except ValueError:
            return self._json({"ok": False, "code": "input", "error": "That couldn’t be read."}, 400)
        except Exception as e:  # noqa: BLE001
            return self._json(failure(e), 400 if isinstance(e, MTError) else 500)

    def do_POST(self):
        self._refuse(405, "Amon Sûl never submits anything.")

    do_DELETE = do_PATCH = do_OPTIONS = do_POST

    def _file(self, path):
        if path in ("", "/"):
            path = "/index.html"
        if not re.fullmatch(r"(/[A-Za-z0-9_-]+)*/[A-Za-z0-9_-]+(\.[a-z0-9]+)+", path):
            return self._refuse(404, "Not part of Amon Sûl.")
        root = ROOTS["data"] if path.startswith("/data/") else ROOTS["static"]
        f = (root / path.removeprefix("/data/").lstrip("/")).resolve()
        if root.resolve() not in f.parents or not f.is_file():
            return self._refuse(404, "Not part of Amon Sûl.")
        kind = TYPES.get(f.suffix) or mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        return self._reply(200, f.read_bytes(), kind)


class PortTaken(RuntimeError):
    pass


@contextmanager
def running(port=PORT, *, probe=lambda _: None):
    """Bind on loopback. A port in use is an error: never join a server we did not start."""
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 64
        allow_reuse_address = sys.platform != "win32"

        def server_bind(self):
            TCPServer.server_bind(self)          # HTTPServer would also do a reverse-DNS lookup we don't need
            self.server_name, self.server_port = self.server_address[:2]
    try:
        srv = Server(("127.0.0.1", port), Handler)
    except OSError as e:
        raise PortTaken("Amon Sûl is already open, or another program is using its port. Close it and try again.") from e
    t = threading.Thread(target=srv.serve_forever, daemon=True, name="AmonSul")
    t.start()
    probe("NUMERIC_LOOPBACK_BOUND")
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}"
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def serve(port=PORT, open_window=True):
    """`mt amon`: works on Windows, macOS and Linux. The macOS app uses its own native window instead."""
    try:
        with running(port) as origin:
            print(f"Amon Sûl is open at {origin}  (Ctrl C to close)", flush=True)
            if open_window:
                from mt.app import server
                server.launch_window(origin + "/")
            while True:
                time.sleep(3600)
    except PortTaken as e:
        raise MTError(str(e)) from e
    except KeyboardInterrupt:
        return 0
