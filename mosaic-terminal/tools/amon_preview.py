"""Build a one-file preview of Amon Sûl: the real page, the made-up sample holdings, and market data saved at build time.

    python tools/amon_preview.py OUT.html        needs: Playwright with Chromium (MT_CHROME to choose one), node with npx (esbuild), a SEC contact

It drives the live app through every page, keeps the answers it asked for, and inlines everything. No personal holdings are read:
the app runs against an empty temporary data folder."""
import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
STATIC = HERE / "mt" / "amon" / "static"
PAGES = ["watch", "holdings", "supply", "storms"]


def record():
    from playwright.sync_api import sync_playwright
    os.environ["MT_DATA"] = tempfile.mkdtemp()
    from mt.amon import api
    routes, quotes, who = {}, {}, {}

    def keep(r):
        u = urlsplit(r.url)
        if not u.path.startswith("/api/") or r.request.method != "GET":
            return
        try:
            e = r.json()
        except Exception:  # noqa: BLE001  a navigation can cut a reply short
            return
        if u.path == "/api/quotes" and e.get("ok"):
            quotes.update({q["sym"]: q for q in e["data"]["quotes"]})
        elif u.path == "/api/who" and e.get("ok"):
            who.update(e["data"]["who"])
        elif u.path not in ("/api/status", "/api/book", "/api/search"):
            routes[unquote(u.path + ("?" + u.query if u.query else ""))] = e
    with api.running(0) as origin, sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=os.environ.get("MT_CHROME"), args=["--no-sandbox"])
        g = b.new_page(viewport={"width": 1400, "height": 900})
        g.on("response", keep)
        g.goto(origin + "/")
        g.click("[data-sample]")
        today = g.evaluate("fetch('/api/status').then(r=>r.json()).then(e=>e.data.today)")
        g.wait_for_selector("[data-seen]", timeout=180000)
        syms = g.evaluate("import('/js/state.js').then(m=>m.symbols())")
        for page in PAGES + [f"company/{s}" for s in syms]:
            g.evaluate("p=>location.hash='#/'+p", page)
            g.wait_for_timeout(1500)
            g.wait_for_load_state("networkidle", timeout=240000)
        b.close()
    return {"as_of": today, "routes": routes, "quotes": quotes, "who": who,
            "files": {n: json.loads((HERE / "mt" / "amon" / "data" / n).read_text(encoding="utf-8")) for n in ("places.json", "land.json")}}


def bundle(shot):
    js = subprocess.run(["npx", "--yes", "esbuild@0.25.5", str(STATIC / "js" / "app.js"), "--bundle", "--format=iife", "--target=es2022", "--charset=utf8"],
                        capture_output=True, text=True, encoding="utf-8", check=True).stdout
    css = (STATIC / "amon.css").read_text(encoding="utf-8")
    for f in ("encode-sans.woff2", "stix-italic.woff2"):
        css = css.replace(f"url(fonts/{f})", "url(data:font/woff2;base64," + base64.b64encode((STATIC / "fonts" / f).read_bytes()).decode() + ")")
    safe = lambda s: s.replace("</", "<\\/")  # noqa: E731
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    drop = [ln for ln in page.splitlines() if 'rel="icon"' in ln or 'rel="preload"' in ln]
    for ln in drop:
        page = page.replace(ln + "\n", "")
    page = page.replace('<link rel="stylesheet" href="amon.css">', "<style>" + css + "</style>")
    data = safe(json.dumps(shot, ensure_ascii=False, separators=(",", ":")))
    return page.replace('<script type="module" src="js/app.js"></script>', "<script>globalThis.AMON_SNAPSHOT=" + data + "</script>\n<script>" + safe(js) + "</script>")


if __name__ == "__main__":
    out = Path(sys.argv[1])
    shot = record()
    bad = [k for k, e in shot["routes"].items() if not e.get("ok")]
    out.write_text(bundle(shot), encoding="utf-8")
    print(f"{out}  {out.stat().st_size / 1e6:.2f} MB, {len(shot['routes'])} saved answers, {len(bad)} sources had none: {bad}")
