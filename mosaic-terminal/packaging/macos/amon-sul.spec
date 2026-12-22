from pathlib import Path
import platform

here = Path(SPECPATH).resolve()
root = here.parents[1]
amon = root / "mt" / "amon"
assets = []
for folder in ("static", "data"):
    for p in sorted((amon / folder).rglob("*")):
        if p.is_file():
            assets.append((str(p), str(p.parent.relative_to(root))))
links = root / "mt" / "app" / "data" / "globe_links.json"
if not links.is_file():
    raise RuntimeError("The supply register is missing: globe_links.json")
assets.append((str(links), "mt/app/data"))

analysis = Analysis(
    [str(here / "main.py")],
    pathex=[str(root)],
    binaries=[],
    datas=assets,
    hiddenimports=["objc", "Foundation", "AppKit", "WebKit", "PyObjCTools.AppHelper",
                   "mt.amon.watch", "mt.amon.funds", "mt.amon.fineprint", "mt.amon.storms", "mt.amon.history",
                   "mt.predict", "mt.sec", "mt.market", "mt.macro", "mt.read", "mt.app.server", "mt.app.company", "mt.app.tracker"],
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
    version="1.0.0",
    info_plist={
        "CFBundleDisplayName": "Amon Sûl",
        "CFBundleName": "Amon Sûl",
        "CFBundleVersion": "2",
        "CFBundleShortVersionString": "1.0.0",
        "LSApplicationCategoryType": "public.app-category.finance",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        "NSPrincipalClass": "NSApplication",
        "NSAppTransportSecurity": {"NSAllowsLocalNetworking": True},
    },
)
