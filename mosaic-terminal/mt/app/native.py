"""Native app window (pywebview): Mac WKWebView, Windows Edge WebView2, Linux GTK/Qt. No browser is used.
Everything here is lazy and defensive: any failure raises NativeUnavailable with a one-line reason so server.serve() can fall back."""
import os
import sys
from pathlib import Path

ICON_DIR = Path(__file__).resolve().parent / "static" / "icon"
APP_NAME = "Mosaic"
APP_ID = "Mosaic.Terminal.App"
BG = "#0A0A0B"


class NativeUnavailable(Exception):
    pass


def _webview():
    try:
        import webview
    except Exception as e:  # noqa: BLE001  (ImportError, or a missing GUI toolkit surfacing at import)
        raise NativeUnavailable(f"pywebview is not usable ({type(e).__name__}: {e}); pip install pywebview") from e
    return webview


def _webview2_present():
    if os.name != "nt":
        return True
    try:
        import winreg
        guid = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
        for hive, sub in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node" + guid[8:]), (winreg.HKEY_LOCAL_MACHINE, guid), (winreg.HKEY_CURRENT_USER, guid)):
            try:
                with winreg.OpenKey(hive, sub) as k:
                    if winreg.QueryValueEx(k, "pv")[0] not in ("", "0.0.0.0"):
                        return True
            except OSError:
                continue
        return False
    except Exception:  # noqa: BLE001
        return True   # cannot tell; let pywebview try


def backend():
    """-> (name, detail) for the GUI backend that would be used; raises NativeUnavailable if none."""
    _webview()
    if sys.platform == "darwin":
        try:
            import objc  # noqa: F401
            import WebKit  # noqa: F401
        except Exception as e:  # noqa: BLE001
            raise NativeUnavailable(f"pyobjc WebKit missing ({e}); pip install pyobjc-framework-WebKit") from e
        return "cocoa", "system WKWebView"
    if os.name == "nt":
        if not _webview2_present():
            raise NativeUnavailable("Edge WebView2 runtime not found; install it from https://developer.microsoft.com/microsoft-edge/webview2/")
        try:
            import clr  # noqa: F401
        except Exception as e:  # noqa: BLE001
            raise NativeUnavailable(f"pythonnet missing ({e}); pip install pythonnet") from e
        return "edgechromium", "Edge WebView2"
    for mod, name in (("gi", "gtk"), ("qtpy", "qt")):
        try:
            __import__(mod)
            return name, "GTK WebKit" if name == "gtk" else "Qt WebEngine"
        except Exception:  # noqa: BLE001
            continue
    raise NativeUnavailable("no GTK or Qt toolkit found (install python3-gi + WebKit2GTK, or pip install 'pywebview[qt]')")


# ---------------------------------------------------------------- platform polish
def _prepare_process():
    if sys.platform == "darwin":
        try:
            from Foundation import NSBundle, NSProcessInfo
            NSProcessInfo.processInfo().setProcessName_(APP_NAME)
            info = NSBundle.mainBundle().infoDictionary()
            info["CFBundleName"] = APP_NAME
            info["CFBundleDisplayName"] = APP_NAME
        except Exception:  # noqa: BLE001
            pass
    elif os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:  # noqa: BLE001
            pass


def _mac_dock_and_dark():
    try:
        from AppKit import NSApplication, NSAppearance, NSImage
        from PyObjCTools import AppHelper

        def apply():
            app = NSApplication.sharedApplication()
            img = NSImage.alloc().initWithContentsOfFile_(str(ICON_DIR / "icon-1024.png"))
            if img:
                app.setApplicationIconImage_(img)
            dark = NSAppearance.appearanceNamed_("NSAppearanceNameDarkAqua")
            if dark:
                app.setAppearance_(dark)
        AppHelper.callAfter(apply)
    except Exception:  # noqa: BLE001
        pass


def _win_icon_and_dark(window):
    try:
        import ctypes
        form = window.native
        from System.Drawing import Icon
        form.Icon = Icon(str(ICON_DIR / "icon.ico"))
        hwnd = form.Handle.ToInt64()
        val = ctypes.c_int(1)
        for attr in (20, 19):   # DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 20H1+, older builds used 19)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:  # noqa: BLE001
        pass


def open_window(url, storage_path=None):
    """Create the window and block until it is closed. Raises NativeUnavailable if it cannot start."""
    wv = _webview()
    backend()
    _prepare_process()
    try:
        win = wv.create_window(APP_NAME, url, width=1440, height=900, min_size=(1100, 700), background_color=BG)
        if os.name == "nt":
            try:                                   # cosmetic only: never let icon/dark-title hookup stop the window
                win.events.shown += lambda: _win_icon_and_dark(win)
            except Exception:
                pass
        start = (lambda: _mac_dock_and_dark()) if sys.platform == "darwin" else None
        kw = {"private_mode": False}
        if storage_path:
            Path(storage_path).mkdir(parents=True, exist_ok=True)
            kw["storage_path"] = str(storage_path)
        if os.name == "nt":
            kw["gui"] = "edgechromium"
        icon = ICON_DIR / "icon-1024.png"
        if sys.platform.startswith("linux") and icon.exists():
            kw["icon"] = str(icon)
        wv.start(start, **kw)
    except NativeUnavailable:
        raise
    except Exception as e:  # noqa: BLE001
        raise NativeUnavailable(f"window failed to start ({type(e).__name__}: {e})") from e
