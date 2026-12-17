"""Offline performance and interaction checks for Amon Sûl and classic Mosaic.

Run with Python Playwright, e.g. MT_CHROME=/usr/bin/chromium python tools/bench_amon.py
--runs 7 --json /tmp/results.json. Use --root to measure a separate baseline checkout.
The home prices here are deterministic test inputs, never a live market measurement.
"""
import argparse
from contextlib import contextmanager
from datetime import date, timedelta
from http.client import HTTPConnection
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parents[1]
PATH = "/api/globe/links"
CLOCK = time.perf_counter_ns


def bars(q):
    symbol = q["sym"]
    n = {"3mo": 64, "5y": 1260}.get(q["range"], 252)
    dates = [date(2026, 10, 30) - timedelta(days=i) for i in range(2 * n)]
    days = [d.isoformat() for d in dates if d.weekday() < 5][:n][::-1]
    seed = sum(map(ord, symbol))
    values = [round(100 + seed + i * .02 + 3 * math.sin(.8 * i + seed), 4) for i in range(n)]
    return dict(sym=symbol, dates=days, close=values, stale=False,
                source="Offline timing harness", as_of=days[-1])


@contextmanager
def servers(delay):
    from mt.app import amon_sul, server

    def response(q):
        if q["sym"] == "MDY" and delay[0]:
            time.sleep(delay[0] / 1000)
        return bars(q)

    # Serve through the real request handlers, with no upstream network access.
    def search(q):
        names = {"nvidia": "NVDA", "microsoft": "MSFT"}
        return {"results": [{"sym": names[q["q"]], "name": q["q"]}], "source": "Offline timing harness"}

    routes = server.GET_ROUTES
    server.GET_ROUTES = {"/api/bars": response, PATH: routes[PATH], "/api/search": search}
    try:
        with amon_sul.local_server(0) as origin, server.make_server(0) as classic:
            t = threading.Thread(target=classic.serve_forever, daemon=True)
            t.start()
            try:
                yield origin, f"http://127.0.0.1:{classic.server_port}"
            finally:
                classic.shutdown()
                t.join()
    finally:
        server.GET_ROUTES = routes


def request_times(origin, count):
    conn = HTTPConnection("127.0.0.1", urlsplit(origin).port, timeout=10)
    tag = None
    data = {"links_gzip_ms": [], "links_304_ms": []}
    try:
        for i in range(2 * count + 1):
            stale = i % 2 == 1
            headers = {"Accept-Encoding": "gzip"}
            if stale:
                headers["If-None-Match"] = tag
            start = CLOCK()
            conn.request("GET", PATH, headers=headers)
            r = conn.getresponse()
            body = r.read()
            elapsed = (CLOCK() - start) / 1e6
            assert r.status == (304 if stale else 200) and bool(body) != stale
            if not stale:
                assert r.getheader("Content-Encoding") == "gzip"
            assert tag is None or tag == r.getheader("ETag")
            tag = r.getheader("ETag")
            if i:
                data["links_304_ms" if stale else "links_gzip_ms"].append(elapsed)
    finally:
        conn.close()
    return data


def startup(root):
    # Time both the listener and a first HTTP request including deferred market
    # imports and cache writes. Stub only the upstream feed. Cocoa is excluded.
    code = """
from mt.app.amon_sul import local_server
with local_server(0) as origin:
    print(origin, flush=True)
    from datetime import datetime
    from mt import market
    from urllib.request import urlopen
    import json
    market.bars = lambda *a, **k: ({}, [{"t": datetime(2026, 1, i), "c": 100+i} for i in (5, 6)])
    with urlopen(origin + "/api/bars?sym=QQQ&range=3mo", timeout=5) as response:
        assert json.load(response)["data"]["close"] == [105, 106]
        print("served", flush=True)
"""
    start = CLOCK()
    with subprocess.Popen([sys.executable, "-c", code], cwd=root, stdout=subprocess.PIPE,
                          text=True) as p:
        assert p.stdout.readline().startswith("http://127.0.0.1:")
        bound = (CLOCK() - start) / 1e6
        assert p.stdout.readline().strip() == "served"
        return bound, (CLOCK() - start) / 1e6


INIT = """() => {
  const marks = window.bench = {};
  const watch = (name, selector) => {
    if (marks[name] !== undefined || !document.querySelector(selector)) return;
    marks[name] = performance.now();
    requestAnimationFrame(() => requestAnimationFrame(() => marks[name+'Frame'] = performance.now()));
  };
  new MutationObserver(() => {
    watch('hero', '#home-price');
    watch('complete', '#home-brief[aria-busy="false"] [data-peer="MDY"]');
    watch('classic', '#view [data-body][data-ready]');
    watch('disclosures', '.mx-web [data-pick]');
    watch('chart', '.mk-stage.mk-main');
  }).observe(document, {childList:true, subtree:true, attributes:true,
                        attributeFilter:['aria-busy','data-ready']});
}"""

ACTION = """async ([hash, selector]) => {
  const start = performance.now();
  location.hash = hash;
  while (!document.querySelector(selector)) {
    if (performance.now() - start > 5000) throw Error('Failed navigation to ' + hash);
    await new Promise(requestAnimationFrame);
  }
  await new Promise(requestAnimationFrame);
  return performance.now() - start;
}"""


SEARCH = """async classic => {
  if (!classic) document.querySelector('#vnext-jump').click();
  const box = document.querySelector(classic ? '#gsearch' : '#vnext-search');
  const list = document.querySelector(classic ? '#gres' : '#vnext-results');
  box.focus();
  const times = {};
  for (const [name,code,key] of [['nvidia','NVDA','first'],['microsoft','MSFT','second']]) {
    const start = performance.now();
    const found = new Promise((resolve,reject) => {
      const timer = setTimeout(() => reject(Error('Missing search result ' + code)),3000);
      const watch = new MutationObserver(() => {
        if (![...list.querySelectorAll('b')].some(e => e.textContent.trim() === code)) return;
        watch.disconnect(); clearTimeout(timer);
        times[key+'Match'] = performance.now() - start;
        requestAnimationFrame(() => requestAnimationFrame(resolve));
      });
      watch.observe(list, {childList:true,subtree:true});
    });
    box.value = name; box.dispatchEvent(new Event('input', {bubbles:true}));
    await found;
    times[key+'MatchFrame'] = performance.now() - start;
  }
  return times;
}"""


def measure(browser, url, view, *, reload=False, actions=False):
    rows = {}
    with browser.new_context(viewport={"width": 1440, "height": 940}) as ctx:
        p = ctx.new_page()
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)))
        p.add_init_script("(" + INIT + ")()")
        for kind in (["cold", "warm"] if reload else ["cold"]):
            if kind == "cold":
                p.goto(url, wait_until="commit")
            else:
                p.reload(wait_until="commit")
            try:
                p.wait_for_function("key => window.bench?.[key+'Frame'] > 0", arg=view, timeout=7000)
            except Exception as exc:
                raise RuntimeError((url, errors, p.locator("body").inner_text()[-500:])) from exc
            marks = p.evaluate("window.bench")
            rows[kind] = marks
            if view == "complete":
                assert p.locator("#home-brief [data-peer]").count() == 4
                assert str(bars({"sym": "QQQ", "range": "3mo"})["close"][-1])[:5] in p.locator("#home-price").inner_text()
                if actions and kind == "warm":
                    for name, route, selector in [
                        ("toChart", "chart/QQQ", ".mk-stage.mk-main"),
                        ("toWeb", "web", ".mx-web [data-pick]"),
                        ("toHome", "overview", "#home-price"),
                        ("backChart", "chart/QQQ", ".mk-stage.mk-main"),
                    ]:
                        marks[name] = p.evaluate(ACTION, [route, selector])
            if kind == "warm" and (actions or view == "classic"):
                marks.update(p.evaluate(SEARCH, view == "classic"))
            if errors:
                raise RuntimeError(errors)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--delay", type=int, default=1000, help="Slow-peer delay in ms")
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--server-only", action="store_true")
    a = parser.parse_args()
    root = a.root.resolve()
    sys.path.insert(0, str(root))
    samples, delay = {}, [0]
    with tempfile.TemporaryDirectory() as d:
        os.environ.update(MT_CONFIG=d, MT_DATA=d, MT_CACHE=d, MT_NO_AUTOLOG="1", MT_NO_PREWARM="1")
        samples["host_ms"], samples["host_bars_ms"] = zip(*(startup(root) for _ in range(a.runs)))
        with servers(delay) as (origin, classic):
            samples.update(request_times(origin, max(a.runs * 3, 12)))
            if not a.server_only:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    opts = {}
                    if a.browser == "chromium" and os.environ.get("MT_CHROME"):
                        opts["executable_path"] = os.environ["MT_CHROME"]
                    browser = getattr(pw, a.browser).launch(**opts)
                    print(a.browser, browser.version)
                    try:
                        for i in range(a.runs):
                            for key, url, view in [
                                ("amon", origin + "/vnext/", "complete"),
                                ("slow", origin + "/vnext/", "complete"),
                                ("web", classic + "/vnext/", "complete"),
                                ("classic", classic + "/?mock=1#overview", "classic"),
                            ]:
                                delay[0] = a.delay if key == "slow" else 0
                                rows = measure(browser, url, view, reload=key != "slow", actions=key == "amon")
                                for kind, marks in rows.items():
                                    for metric, value in marks.items():
                                        samples.setdefault(f"{key}_{kind}_{metric}_ms", []).append(value)
                    finally:
                        browser.close()
    for metric, values in samples.items():
        print(f"{metric:32s} {statistics.median(values):9.3f}")
    if a.json:
        a.json.write_text(json.dumps(samples, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
