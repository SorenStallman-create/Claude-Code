"""Exercise Amon Sûl with controlled responses and real loopback hosts. No network feeds."""
import argparse
import os
import sys
import tempfile
import threading

from bench_amon import HERE, bars, servers


def check_home(page, origin, server, *, delayed, fail=False):
    release = threading.Event()
    requested = []
    prices = bars({"sym": "QQQ", "range": "3mo"})
    prices["close"][-1] = 123.45
    server._disk_save(("bars", "QQQ", "3mo"), prices)

    def respond(q):
        if q.get("saved"):
            requested.append(q["sym"])
            return server.ep_bars(q)
        if q["sym"] == delayed:
            if not release.wait(20) or fail:
                raise server.MTError("Deliberately unavailable")
        return bars(q)

    server.GET_ROUTES["/api/bars"] = respond
    try:
        page.goto(origin + "/vnext/", wait_until="commit")
        page.wait_for_selector('#home-brief[aria-busy=true] [data-pending-peers]')
        assert not page.locator("[data-peer],.h-empty,.h-missing").count()
        assert not page.locator('link[href$="/markets.css"],link[href$="/map.css"]').count()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if delayed == "QQQ":
            assert "Stale QQQ" in page.inner_text(".h-state")
            assert "123.45" in page.inner_text("#home-price") and requested == ["QQQ"]
            assert page.evaluate("sessionStorage.getItem('mosaic.vnext.market./api/bars?sym=QQQ&range=3mo')") is None
        else:
            assert "Checking peers" in page.inner_text(".h-state")
            assert "123.45" not in page.inner_text("#home-price")
        period = page.locator('button[data-period="5"]')
        period.focus()
        period.press("Enter")
        assert period.get_attribute("aria-pressed") == "true"
    finally:
        release.set()
    page.wait_for_selector('#home-brief[aria-busy=false] .h-watch')
    assert not page.locator("[data-pending-peers]").count()
    assert period.get_attribute("aria-pressed") == "true"
    if fail:
        assert "Refresh failed" in page.inner_text(".h-state")
        assert "123.45" in page.inner_text("#home-price")
        assert not page.locator("[data-peer],.h-empty").count()
    else:
        assert "Latest daily bars" in page.inner_text(".h-state")
        assert "123.45" not in page.inner_text("#home-price")
        assert page.locator("[data-peer]").count() == 4
        if delayed != "QQQ":
            assert period.evaluate("el=>document.activeElement===el")


def check_routes(page, origin, server):
    server.GET_ROUTES["/api/bars"] = bars
    page.goto(origin + "/vnext/#about")
    page.wait_for_selector("#vnext-content h1")
    page.evaluate("location.hash='graphs'")
    page.wait_for_function("""() => {
        const a = document.querySelector('.a-atlas[data-ready=true]');
        const world = a?.querySelector('.a-earth');
        const summary = a?.querySelector('.a-totals')?.textContent;
        return world?.width>200 && summary?.includes('74') && summary?.includes('2,900')
          && a.querySelector('.a-volume')?.textContent.includes('1,605')
          && world.getContext('2d').getImageData(world.width>>1,world.height>>1,1,1).data[3]>0;
    }""")
    for route, selector in [("web", ".mx-web [data-pick]"), ("globe", ".mx-star"),
                            ("chart/QQQ", ".mk-stage.mk-main"), ("overview", "#home-price")]:
        page.evaluate("value=>location.hash=value", route)
        page.wait_for_selector(selector, state="attached")
    for name in ("markets", "map"):
        assert page.locator(f'link[href$="/{name}.css"]').evaluate("el=>!!el.sheet")
    page.goto(origin + "/vnext/#chart/QQQ")
    page.wait_for_selector(".mk-stage.mk-main")


def check_search(page, origin, server):
    release = threading.Event()

    def search(q):
        if q["q"] == "nvidia":
            release.wait(15)
        return {"results": [{"name": "From provider", "sym": "LAST" if q["q"] == "nvidia" else "MORE"}]}

    server.GET_ROUTES["/api/search"] = search
    page.goto(origin + "/vnext/#about")
    page.click("#vnext-jump")
    box = page.locator("#vnext-search")
    try:
        with page.expect_request("**/api/search?q=nvidia"):
            box.fill("nvidia")
            page.wait_for_selector('#vnext-results b:text-is("NVDA")')
        box.fill("microsoft")
        page.wait_for_selector('#vnext-results b:text-is("MSFT")')
        page.wait_for_selector('#vnext-results b:text-is("MORE")')
        with page.expect_response("**/api/search?q=nvidia"):
            release.set()
    finally:
        release.set()
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    text = page.inner_text("#vnext-results")
    assert "MSFT" in text and "LAST" not in text and "NVDA" not in text
    box.fill("")
    assert "MSFT" not in page.inner_text("#vnext-results")
    page.keyboard.press("Escape")
    paths = []
    page.on("request", lambda r: paths.append(r.url))
    page.goto(origin + "/vnext/?replay=1#overview")
    page.wait_for_selector("#home-brief [role=alert]")
    page.click("#vnext-jump")
    with page.expect_response("**/api/vnext_archive/search?q=nvidia"):
        page.fill("#vnext-search", "nvidia")
    assert "NVDA" not in page.inner_text("#vnext-results")
    assert not any("/api/" in path and "/api/vnext_archive/" not in path for path in paths)
    assert not any(path.endswith("/globe-data.js") for path in paths)


def main():
    from playwright.sync_api import sync_playwright
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", choices=("chromium", "webkit"), default="chromium")
    args = parser.parse_args()
    sys.path.insert(0, str(HERE))
    with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
        os.environ.update(MT_CONFIG=d, MT_DATA=d, MT_CACHE=d, MT_NO_AUTOLOG="1", MT_NO_PREWARM="1")
        from mt.app import server
        opts = {}
        if args.browser == "chromium" and os.environ.get("MT_CHROME"):
            opts["executable_path"] = os.environ["MT_CHROME"]
        browser = getattr(pw, args.browser).launch(**opts)
        errors = []
        try:
            with servers([0]) as (origin, web):
                for test, host, width, kwargs in [
                    (check_home, origin, 1440, dict(delayed="MDY")),
                    (check_home, web, 390, dict(delayed="QQQ")),
                    (check_home, origin, 390, dict(delayed="QQQ", fail=True)),
                    (check_routes, origin, 1440, {}),
                    (check_search, origin, 1440, {}),
                ]:
                    with browser.new_context(viewport={"width": width, "height": 900},
                                             reduced_motion="reduce") as ctx:
                        page = ctx.new_page()
                        page.on("pageerror", lambda e: errors.append(str(e)))
                        page.set_default_timeout(12000)
                        test(page, host, server, **kwargs)
                        assert not errors, errors
                        print(args.browser, test.__name__, width, kwargs, "OK", flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
