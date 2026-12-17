from pathlib import Path
import platform

here = Path(SPECPATH).resolve()
root = here.parents[1]
static = root / "mt" / "app" / "static"
assets = []
for p in sorted((static / "vnext").iterdir()):
    if p.is_file() and p.stem not in {"ideas", "track"} and (p.name == "index.html" or p.suffix in {".js", ".css", ".svg", ".png"}):
        assets.append((str(p), "mt/app/static/vnext"))
for name in ("util.js", "fan.js", "titlebar.js", "globe.js", "globe-data.js", "globe-world.js", "globe.css"):
    p = static / name
    if p.is_file():
        assets.append((str(p), "mt/app/static"))
for p in sorted((static / "fonts").glob("*.woff2")):
    assets.append((str(p), "mt/app/static/fonts"))
for name in ("globe_links.json", "globe_companies.csv"):
    p = root / "mt" / "app" / "data" / name
    if not p.is_file():
        raise RuntimeError(f"Public Atlas reference is missing: {name}")
    assets.append((str(p), "mt/app/data"))

analysis = Analysis(
    [str(here / "main.py")],
    pathex=[str(root)],
    binaries=[],
    datas=assets,
    hiddenimports=["objc", "Foundation", "AppKit", "WebKit", "PyObjCTools.AppHelper"],
    excludes=["webview", "tkinter", "PyQt5", "PyQt6", "PySide6"],
    noarchive=False,
)
pyz = PYZ(analysis.pure)
executable = EXE(
    pyz, analysis.scripts, [],
    exclude_binaries=True, name="AmonSul",
    debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
    console=False, disable_windowed_traceback=True, target_arch=platform.machine(),
    # PyInstaller's default ad hoc signing is for loader compatibility, not notarization.
    codesign_identity=None,
)
directory = COLLECT(executable, analysis.binaries, analysis.datas,
                    strip=False, upx=False, name="AmonSul")
bundle = BUNDLE(
    directory,
    name="Amon Sûl.app",
    icon=str(here / "amon-sul.icns"),
    bundle_identifier="app.mosaic.amon-sul",
    version="0.1.0",
    info_plist={
        "CFBundleDisplayName": "Amon Sûl",
        "CFBundleName": "Amon Sûl",
        "CFBundleVersion": "1",
        "CFBundleShortVersionString": "0.1.0",
        "LSApplicationCategoryType": "public.app-category.finance",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    },
)
