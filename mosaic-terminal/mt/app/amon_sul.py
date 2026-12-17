"""The separate Amon Sûl native desktop host. Classic never enters this module."""
from __future__ import annotations

import argparse
import faulthandler
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
import os
from pathlib import Path, PurePosixPath
from socketserver import TCPServer
import sys
from threading import Thread, Timer, main_thread
from urllib.parse import urlsplit

NAME = "Amon Sûl"
ID = "app.mosaic.amon-sul"
PORT = 48871  # Stable origin for this app's WebKit preferences; never joins an existing server.
ENTRY = "/vnext/"
API = frozenset({
    "/api/bars", "/api/quote", "/api/search", "/api/forecast",
    "/api/globe/links", "/api/globe/groups",
    "/api/globe/companies", "/api/globe/batch", "/api/company",
})
SHARED = frozenset({
    "util.js", "fan.js", "titlebar.js", "globe.js", "globe-data.js",
    "globe.css", "globe-world.js", "aurora-ink.svg",
})


class NativeWindowError(RuntimeError):
    """The standalone app failed to open, without falling back to a browser."""


def configure_storage(home=None):
    """Set app-only paths before the old engine imports or reads user state."""
    home = Path.home() if home is None else Path(home)
    support = home / "Library" / "Application Support" / NAME
    cache = home / "Library" / "Caches" / ID
    logs = home / "Library" / "Logs" / NAME
    for p in (support, cache, logs):
        p.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.environ.update(MT_CONFIG=str(support / "Settings"), MT_DATA=str(support / "Data"),
                      MT_CACHE=str(cache), MOSAIC_HOME=str(support / "Workspace"),
                      MT_NO_AUTOLOG="1", MT_NO_PREWARM="1")
    return logs / "startup.log"


def allowed_asset(path):
    """Only rewritten vNext assets, shared read-only rendering modules and fonts."""
    if path == ENTRY:
        return True
    p = PurePosixPath(path)
    # Reject encoded separators and dot segments before path normalization.
    if "%" in path or "\\" in path or any(part in (".", "..", "") for part in path[1:].split("/")):
        return False
    if len(p.parts) == 2:
        return p.name in SHARED
    if len(p.parts) != 3:
        return False
    if p.parts[1] == "fonts":
        return p.suffix in (".woff2", ".woff")
    if p.parts[1] != "vnext" or p.stem in {"ideas", "track"}:
        return False
    return p.name == "index.html" or p.suffix in (".js", ".css", ".svg", ".png")


def make_handler():
    from . import server

    class StandaloneHandler(server.Handler):
        server_version = "AmonSul"
        sys_version = ""

        def end_headers(self):
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "connect-src 'self'; font-src 'self'; img-src 'self' data: blob:; "
                "worker-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'; "
                "form-action 'none'; object-src 'none'",
            )
            self.send_header("Referrer-Policy", "no-referrer")
            super().end_headers()

        def log_message(self, _fmt, *args):
            # No symbols, request headers, or private paths in routine startup logs.
            return

        def do_GET(self):
            if not self._host_ok():
                return self._err("Unrecognized local host.", 403)
            origin = self.headers.get("Origin")
            if origin is not None and origin not in {"http://" + h for h in self._origins()}:
                return self._err("Unrecognized local origin.", 403)
            if self.headers.get("Sec-Fetch-Site") == "cross-site":
                return self._err("This workspace only accepts same-origin requests.", 403)
            path = urlsplit(self.path).path
            if path in ("/", "/vnext"):
                return self._send(308, b"", "text/plain", {"Location": ENTRY})
            if path in API or allowed_asset(path):
                return super().do_GET()
            return self._err("Not part of this workspace.", 404)

        def do_POST(self):
            self._err("Read-only workspace.", 405)

        do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_POST

    return StandaloneHandler


@contextmanager
def local_server(port=PORT, *, probe=lambda _: None):
    """Bind atomically on loopback. A conflict never connects to another app."""
    class LocalServer(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 32
        if os.name == "nt":
            # Match the full server. Windows can otherwise bind a second
            # listener on the same port and send requests to the old host.
            allow_reuse_address = False

        def server_bind(self):
            # HTTPServer's default also does a synchronous reverse-DNS lookup.
            # The app has a numeric loopback origin and needs no network name.
            TCPServer.server_bind(self)
            self.server_name, self.server_port = self.server_address

    probe("BEFORE_READ_ONLY_HOST_IMPORT")
    handler = make_handler()
    probe("READ_ONLY_HOST_IMPORTED")
    try:
        listener = LocalServer(("127.0.0.1", port), handler)
    except OSError as exc:
        raise NativeWindowError("The dedicated local port is unavailable. Close any running Amon Sûl window and try again.") from exc
    probe("NUMERIC_LOOPBACK_BOUND")
    worker = Thread(target=listener.serve_forever, daemon=True, name="AmonSulLoopback")
    worker.start()
    try:
        yield f"http://127.0.0.1:{listener.server_address[1]}"
    finally:
        listener.shutdown()
        listener.server_close()
        worker.join(timeout=2)


def native_window(origin, *, smoke=False, probe=lambda _: None, entry=ENTRY, smoke_fragment="#about", smoke_script=None):
    """Launch Cocoa + WKWebView directly. No Chrome, browser fallback, or JS bridge."""
    probe("IMPORT_COCOA")
    try:
        import objc
        from AppKit import (
            NSApplication, NSApplicationActivationPolicyRegular, NSBackingStoreBuffered,
            NSColor, NSMakeRect, NSMakeSize, NSMenu, NSMenuItem, NSOpenPanel, NSWindow, NSWorkspace,
            NSWindowStyleMaskClosable, NSWindowStyleMaskMiniaturizable,
            NSWindowStyleMaskResizable, NSWindowStyleMaskTitled,
        )
        from Foundation import NSBundle, NSObject, NSTimer, NSURL, NSURLRequest
        from PyObjCTools import AppHelper
        from WebKit import (
            WKNavigationActionPolicyAllow, WKNavigationActionPolicyCancel,
            WKNavigationTypeLinkActivated, WKWebView, WKWebViewConfiguration,
        )
    except ImportError as exc:
        raise NativeWindowError("This build could not load macOS WebKit.") from exc

    probe("COCOA_IMPORTED")
    app = NSApplication.sharedApplication()
    probe("APPLICATION_READY")
    app.setActivationPolicy_(NSApplicationActivationPolicyRegular)
    menu = NSMenu.alloc().init()
    top = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(NAME, None, "")
    product = NSMenu.alloc().initWithTitle_(NAME)
    for text, action, key in ((f"About {NAME}", "orderFrontStandardAboutPanel:", ""),
                               (f"Quit {NAME}", "terminate:", "q")):
        item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(text, action, key)
        item.setTarget_(app)
        product.addItem_(item)
    top.setSubmenu_(product)
    menu.addItem_(top)
    for name, actions in (
        ("Edit", (("Undo", "undo:", "z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"),
                  ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a"))),
        ("Window", (("Close Window", "performClose:", "w"), ("Minimize", "performMiniaturize:", "m"))),
    ):
        top_item = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(name, None, "")
        submenu = NSMenu.alloc().initWithTitle_(name)
        for title, selector, key in actions:
            submenu.addItem_(NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, selector, key))
        top_item.setSubmenu_(submenu)
        menu.addItem_(top_item)
    app.setMainMenu_(menu)

    window = view = None
    outcome = {"ok": False, "content": False}

    def linked_external(action):
        url = action.request().URL()
        if not smoke and action.navigationType() == WKNavigationTypeLinkActivated and url.scheme() == "https":
            # Only explicit clicks on HTTPS references leave this app; startup never does.
            NSWorkspace.sharedWorkspace().openURL_(url)

    # Keep the selector's block ABI deterministic in the frozen app. WebKit
    # dispatches to the delegate's implemented selectors dynamically.
    objc.registerMetaDataForSelector(
        b"NSObject", b"webView:decidePolicyForNavigationAction:decisionHandler:",
        {"retval": {"type": b"v"}, "arguments": {4: {
            "type": b"@?", "callable": {"retval": {"type": b"v"},
                                      "arguments": {0: {"type": b"^v"}, 1: {"type": b"q"}}},
        }}},
    )

    # A web view ignores <input type="file"> unless its app shows the panel itself.
    objc.registerMetaDataForSelector(
        b"NSObject", b"webView:runOpenPanelWithParameters:initiatedByFrame:completionHandler:",
        {"retval": {"type": b"v"}, "arguments": {5: {
            "type": b"@?", "callable": {"retval": {"type": b"v"},
                                      "arguments": {0: {"type": b"^v"}, 1: {"type": b"@"}}},
        }}},
    )

    class AmonSulDelegate(NSObject, protocols=[objc.protocolNamed("NSApplicationDelegate"),
                                                objc.protocolNamed("NSWindowDelegate")]):
        def applicationDidFinishLaunching_(self, _notification):
            nonlocal window, view
            probe("NATIVE_APPLICATION_LAUNCHED")
            window = NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
                NSMakeRect(0, 0, 1440, 900),
                NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable,
                NSBackingStoreBuffered, False,
            )
            probe("WINDOW_CREATED")
            window.setReleasedWhenClosed_(False)
            window.setTitle_(NAME)
            window.setMinSize_(NSMakeSize(720, 540))
            window.setBackgroundColor_(NSColor.colorWithSRGBRed_green_blue_alpha_(.043, .051, .070, 1))
            window.center()
            view = WKWebView.alloc().initWithFrame_configuration_(
                window.contentView().bounds(), WKWebViewConfiguration.alloc().init()
            )
            window.setContentView_(view)
            probe("WKWEBVIEW_CREATED")
            window.setDelegate_(self)
            view.setNavigationDelegate_(self)
            view.setUIDelegate_(self)
            destination = origin + entry + (smoke_fragment if smoke else "")
            view.loadRequest_(NSURLRequest.requestWithURL_(NSURL.URLWithString_(destination)))
            probe("NATIVE_LOAD_REQUESTED")
            window.makeKeyAndOrderFront_(None)
            if not smoke:
                app.activateIgnoringOtherApps_(True)

        def windowWillClose_(self, _notification):
            # This void callback has the same Objective-C ABI on Intel and ARM.
            if smoke and outcome["ok"]:
                probe("NATIVE_WINDOW_CLOSED")
                probe("AMON_SUL_NATIVE_SMOKE_OK")
                os._exit(0)  # Smoke only; the OS releases the ephemeral listener.
            AppHelper.callAfter(app.terminate_, None)

        @objc.typedSelector(b"v@:@@@?")
        def webView_decidePolicyForNavigationAction_decisionHandler_(self, _view, action, handler):
            allowed = False
            try:
                url = str(action.request().URL().absoluteString())
                target = urlsplit(url)
                allowed = f"{target.scheme}://{target.netloc}" == origin
            except Exception as exc:
                probe("NATIVE_POLICY_URL_ERROR " + type(exc).__name__)
            try:
                handler(int(WKNavigationActionPolicyAllow if allowed else WKNavigationActionPolicyCancel))
            except Exception as exc:
                probe("NATIVE_POLICY_HANDLER_ERROR " + type(exc).__name__ + " " + str(exc)[:160])
                raise
            probe("NATIVE_POLICY_ALLOWED" if allowed else "NATIVE_POLICY_CANCELLED")
            if not allowed:
                try:
                    linked_external(action)
                except Exception as exc:
                    probe("NATIVE_EXTERNAL_LINK_ERROR " + type(exc).__name__)

        @objc.typedSelector(b"v@:@@@@?")
        def webView_runOpenPanelWithParameters_initiatedByFrame_completionHandler_(self, _view, _params, _frame, handler):
            chosen = None
            try:
                panel = NSOpenPanel.openPanel()
                panel.setCanChooseDirectories_(False)
                panel.setAllowsMultipleSelection_(False)
                chosen = panel.URLs() if panel.runModal() == 1 else None
            finally:
                handler(chosen)      # WebKit raises if this is never called

        def webView_createWebViewWithConfiguration_forNavigationAction_windowFeatures_(self, _view, _config, action, _features):
            linked_external(action)
            return None

        def webView_didFailProvisionalNavigation_withError_(self, _view, _nav, error):
            if smoke:
                probe("NATIVE_LOAD_ERROR " + str(error.code()))

        def webView_didFinishNavigation_(self, _view, _nav):
            if not smoke:
                return
            probe("NATIVE_NAVIGATION_FINISHED")

            def ready(result, error):
                if error is not None or ID != str(NSBundle.mainBundle().bundleIdentifier()):
                    return
                if result == "content" and not outcome["content"]:
                    outcome["content"] = True
                    probe("NATIVE_CONTENT_OK")
                if result == "atlas" and not outcome["ok"]:
                    outcome["ok"] = True
                    probe("NATIVE_ATLAS_RENDER_OK")
                    AppHelper.callAfter(window.performClose_, None)

            # Exercise the real frontend and its packaged world module before
            # closing. No market feed or user data is needed for this route.
            def inspect(_timer):
                phase = "atlas" if outcome["content"] else "content"
                view.evaluateJavaScript_completionHandler_(
                    smoke_script + "(" + repr(phase) + ")" if smoke_script else """((phase) => {
                        if (!document.title.includes("Amon Sûl") ||
                            !document.querySelector("#vnext-content h1")) return "waiting";
                        if (phase === "content") return location.hash === "#about" ? "content" : "waiting";
                        if (location.hash === "#about") location.hash = "#graphs";
                        const atlas = document.querySelector("#vnext-content .a-atlas[data-ready=true]");
                        const world = atlas?.querySelector(".a-earth");
                        const summary = atlas?.querySelector(".a-totals")?.textContent;
                        const size = atlas?.querySelector(".a-volume")?.textContent;
                        if (world?.width > 200 && size?.includes("1,605") &&
                            summary?.includes("74") && summary?.includes("2,900")) {
                            const g = world.getContext("2d");
                            if (g.getImageData(world.width >> 1, world.height >> 1, 1, 1).data[3]) return "atlas";
                        }
                        return "waiting";
                    })(""" + repr(phase) + ")", ready)
            NSTimer.scheduledTimerWithTimeInterval_repeats_block_(.1, True, inspect)

    delegate = AmonSulDelegate.alloc().init()
    app.setDelegate_(delegate)
    probe("NATIVE_APPKIT_LOOP")
    # The NSApplication owns its event loop. Create and activate WebKit only
    # after AppKit's applicationDidFinishLaunching delegate callback.
    app.run()
    probe("NATIVE_APPKIT_LOOP_RETURNED")
    if smoke and not outcome["ok"]:
        raise NativeWindowError("Native smoke did not verify the expected bundle and rendered WKWebView.")
    return outcome["ok"]


def main(argv=None, *, host=None, window=None):
    parser = argparse.ArgumentParser(prog=NAME)
    parser.add_argument("--native-smoke", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--smoke-result", type=Path, help=argparse.SUPPRESS)
    supplied = sys.argv[1:] if argv is None else argv
    args = parser.parse_args([arg for arg in supplied if not arg.startswith("-psn_")])
    if sys.platform != "darwin":
        raise NativeWindowError("This standalone app requires macOS; no browser was opened.")
    log = configure_storage()
    if args.smoke_result is not None and not args.native_smoke:
        parser.error("--smoke-result is for the native smoke only")
    if args.smoke_result is not None:
        args.smoke_result.touch(mode=0o600, exist_ok=False)

    def probe(mark):
        if not args.native_smoke:
            return
        if args.smoke_result is not None:
            with args.smoke_result.open("a", encoding="utf-8") as f:
                print(mark, file=f)
        try:
            os.write(1, (mark + "\n").encode())
        except OSError:
            pass

    def timed_out():
        probe("NATIVE_SMOKE_TIMEOUT")
        frame = sys._current_frames().get(main_thread().ident)
        for _ in range(12):
            if frame is None:
                break
            probe(f"NATIVE_BLOCKED_AT {frame.f_globals.get('__name__', '?')}"
                  f".{frame.f_code.co_name}:{frame.f_lineno}")
            frame = frame.f_back
        os._exit(1)  # Bound even a stuck Cocoa event loop without killing another process.

    watchdog = Timer(38, timed_out)
    watchdog.daemon = True
    crash_log = None
    if args.native_smoke:
        probe("AMON_SUL_ENTRY")
        if args.smoke_result is not None:
            crash_log = args.smoke_result.open("a", encoding="utf-8")
            faulthandler.enable(file=crash_log, all_threads=True)
        watchdog.start()
    try:
        with (host or local_server)(0 if args.native_smoke else PORT, probe=probe) as origin:
            probe("LOOPBACK_READY")
            native_window(origin, smoke=args.native_smoke, probe=probe, **(window or {}))
        return 0
    except Exception as exc:
        reason = str(exc) if isinstance(exc, NativeWindowError) else f"Native startup failed ({type(exc).__name__})."
        if args.native_smoke:
            probe("NATIVE_EXCEPTION " + type(exc).__name__ + " " + str(exc)[:240])
        with log.open("a", encoding="utf-8") as f:
            print(reason, file=f)
        if not args.native_smoke:
            try:
                from AppKit import NSAlert, NSApplication
                NSApplication.sharedApplication()
                alert = NSAlert.alloc().init()
                alert.setMessageText_(f"{NAME} could not open")
                alert.setInformativeText_(reason + " No browser was launched.")
                alert.runModal()
            except Exception:
                pass
        return 1
    finally:
        watchdog.cancel()
        if crash_log is not None:
            faulthandler.disable()
            crash_log.close()
