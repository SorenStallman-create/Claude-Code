#!/usr/bin/env python3
"""Repeatable UI benchmark for the Mosaic app (Playwright + the preinstalled Chromium, mock mode).

Starts the real app server (mt.app.server, prewarm off) and loads /index.html?mock=1#VIEW so the numbers show the
client and the static-file path (gzip, ETag, Cache-Control) and not Yahoo/SEC latency.
Per view, cold (empty storage and HTTP cache) and warm (same browser profile, reload):
  first_ms   time until the view shows data          fresh_ms  no skeleton, nothing in flight, no 'updating' note
  nodes      DOM element count after settling         heap_kb   JS heap after a forced GC (CDP)
  longtasks  count / total ms of >50 ms main-thread tasks from navigation start until settled
  api        fetches to /api/* or mock/*.json         static / bytes   static requests and encoded bytes over the wire
Usage: python tools/bench_ui.py [--runs 3] [--views a,b] [--json out.json] [--md]
"""
import argparse, json, os, statistics, subprocess, sys, time, socket, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALL = ["overview", "chart", "forecast", "scout", "globe", "picks", "scorecard", "check", "about", "sees", "flow", "web", "graphs"]
CHROME = os.environ.get("MT_CHROME") or next((str(p) for p in sorted(Path(os.environ.get("PLAYWRIGHT_BROWSERS_PATH", "/opt/pw-browsers")).glob("chromium-*/chrome-linux*/chrome"))), None)

INIT = """(() => {
  const P = window.__p = { first: null, fresh: null, inflight: 0, api: 0, lt: [], t: 0 };
  const f = window.fetch;
  window.fetch = function (u) { const s = String(u && u.url || u); if (/\\/api\\/|mock\\/.*\\.json/.test(s)) P.api++; P.inflight++; return f.apply(this, arguments).finally(() => { P.inflight--; setTimeout(check, 0); }); };
  try { new PerformanceObserver((l) => { for (const e of l.getEntries()) P.lt.push(e.duration); }).observe({ type: 'longtask', buffered: true }); } catch (e) {}
  let ft = 0;
  function check() {
    const v = document.querySelector('#view'); if (!v) return;
    const now = performance.now(), skel = v.querySelector('.skel');
    const px = v.querySelector('#ch-px'), pxt = px && px.textContent.trim();
    const ready = v.querySelector('[data-body][data-ready]') || v.querySelector('canvas') || (pxt && pxt !== '—');
    const panels = v.querySelector('.panel, .gl-wrap');
    if (P.first == null && (ready || (panels && !skel))) P.first = now;
    const upd = [...v.querySelectorAll('[data-src]')].some((e) => /updating|refreshing/.test(e.textContent));
    if (P.first != null && P.fresh == null && !skel && P.inflight === 0 && !upd) {
      if (!ft) ft = setTimeout(() => { ft = 0; if (!document.querySelector('#view .skel') && P.inflight === 0 && P.fresh == null) P.fresh = performance.now() - 80; }, 80);
    } else if (ft) { clearTimeout(ft); ft = 0; }
  }
  new MutationObserver(check).observe(document, { subtree: true, childList: true, characterData: true, attributes: true });
  setInterval(check, 20);
})();"""

def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

def start_server():
    port = free_port()
    env = dict(os.environ, MT_NO_PREWARM="1", MT_DATA=str(ROOT / ".bench_data"), MT_CACHE=str(ROOT / ".bench_data"))
    p = subprocess.Popen([sys.executable, "-c", f"from mt.app import server; server.serve(port={port}, open_window=False)"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try: urllib.request.urlopen(f"http://127.0.0.1:{port}/index.html", timeout=1).read(); break
        except Exception: time.sleep(0.15)
    return p, port

def measure(ctx, base, view):
    page = ctx.new_page()
    cdp = ctx.new_cdp_session(page)
    cdp.send("Performance.enable")
    page.add_init_script(INIT)
    page.goto(f"{base}/index.html?mock=1#{view}", wait_until="commit")
    deadline = time.time() + 6
    while time.time() < deadline:
        p = page.evaluate("window.__p || {}")
        if p.get("fresh") is not None: break
        time.sleep(0.03)
    time.sleep(0.7)  # let idle work (prefetch, animations) show up in long tasks / api counts
    p = page.evaluate("window.__p")
    nodes = page.evaluate("document.getElementsByTagName('*').length")
    cdp.send("HeapProfiler.collectGarbage")
    heap = next(m["value"] for m in cdp.send("Performance.getMetrics")["metrics"] if m["name"] == "JSHeapUsedSize")
    res = page.evaluate("performance.getEntriesByType('resource').filter(r => !/\\/api\\/|mock\\//.test(r.name)).map(r => [r.encodedBodySize, r.transferSize])")
    wire = page.evaluate("performance.getEntriesByType('resource').reduce((a, r) => a + r.transferSize, 0) + (performance.getEntriesByType('navigation')[0]?.transferSize || 0)")
    out = dict(first_ms=p["first"], fresh_ms=p["fresh"], nodes=nodes, heap_kb=heap / 1024, longtasks=len(p["lt"]), longtask_ms=sum(p["lt"]), api=p["api"], static=len(res) + 1, bytes_kb=wire / 1024)
    page.close()
    return out

def med(rows, k):
    v = [r[k] for r in rows if r[k] is not None]
    return statistics.median(v) if v else None

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--runs", type=int, default=3); ap.add_argument("--views", default=",".join(ALL)); ap.add_argument("--json"); ap.add_argument("--md", action="store_true")
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    srv, port = start_server(); base = f"http://127.0.0.1:{port}"
    res = {}
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch(executable_path=CHROME, args=["--enable-precise-memory-info"])
            for v in a.views.split(","):
                cold, warm = [], []
                for _ in range(a.runs):
                    ctx = br.new_context(viewport={"width": 1440, "height": 900})
                    cold.append(measure(ctx, base, v)); time.sleep(0.2)
                    warm.append(measure(ctx, base, v))
                    ctx.close()
                res[v] = {k: {m: med(rows, m) for m in rows[0]} for k, rows in (("cold", cold), ("warm", warm))}
                print(v, {k: (round(res[v]["cold"][k]) if res[v]["cold"][k] is not None else None) for k in ("first_ms", "fresh_ms", "nodes")}, file=sys.stderr)
            br.close()
    finally:
        srv.terminate()
    if a.json: Path(a.json).write_text(json.dumps(res, indent=1))
    f = lambda x: "-" if x is None else str(round(x))
    cols = ["first_ms", "fresh_ms", "nodes", "heap_kb", "longtasks", "longtask_ms", "api", "static", "bytes_kb"]
    print("| view | run | " + " | ".join(cols) + " |"); print("|---|---|" + "---|" * len(cols))
    for v, d in res.items():
        for k in ("cold", "warm"): print(f"| {v} | {k} | " + " | ".join(f(d[k][c]) for c in cols) + " |")

main()
