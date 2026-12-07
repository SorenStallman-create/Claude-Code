# mt on Windows

Install with `Install-Windows.bat` (see `INSTALL.md` at the top of the repo). This page is the reference for how it behaves on Windows.

## What you get
- `mosaic` and `mt` commands (in `<folder>\.venv\Scripts`; `%USERPROFILE%\.mosaic\bin\mosaic.cmd` is on your user PATH).
- Windows 10 1809+ and Windows 11, native (no WSL needed), Python 3.10+ (the installer supplies 3.12 through `uv` when none is found).
- Dependencies installed by default: `requests`, `textual`, `rich`, `pypdf` (reads House PTR PDFs where `pdftotext` is absent) and `tzdata` (Windows has no IANA time-zone database; the ET market clock needs it).

## Terminal
- **Windows Terminal** (`wt`) gives full braille and block glyphs and truecolor. `Mosaic.bat` opens it automatically when it is installed.
- Classic console (conhost) works: `mt` turns on ANSI itself and falls back to block or ASCII glyphs. Force a tier with `MT_GLYPHS=full|blocks|ascii`.
- Output is UTF-8 whatever the console code page. If you still see `?` or boxes: `set PYTHONUTF8=1`, or use Windows Terminal.
- `NO_COLOR=1` or `MT_COLOR=0` turns colors off; `MT_COLOR=1` forces them.

## Where files live
| What | Folder | Override |
|---|---|---|
| config (`config.json`, watchlist) | `%APPDATA%\mosaic-terminal` | `MT_CONFIG` |
| data (ledgers) | `%LOCALAPPDATA%\mosaic-terminal` | `MT_DATA` |
| cache | `%LOCALAPPDATA%\mosaic-terminal\cache` | `MT_CACHE` |

SEC contact: `mosaic config contact you@example.com` (stored in `config.json`; or set `MT_CONTACT`). Without it SEC may answer 403 and the filings, insider and 13F panels show the reason.

## Claude Code
`mosaic claude` starts `claude --plugin-dir <folder>\mosaic-terminal\plugin\mt-terminal` with the venv's `Scripts` folder first on PATH so the plugin finds `mt`. Install Claude Code yourself (PowerShell: `irm https://claude.ai/install.ps1 | iex`; CMD: `curl -fsSL https://claude.ai/install.cmd -o install.cmd && install.cmd && del install.cmd`). Git for Windows is optional.

## Troubleshooting
- Run `mosaic doctor` first; every non-OK line has a fix.
- SmartScreen on the `.bat`: **More info > Run anyway**. The installer then clears the "downloaded from the internet" mark from the other files.
- "running scripts is disabled": use the `.bat` files, or `powershell -ExecutionPolicy Bypass -File .\install.ps1`. Nothing changes your machine-wide policy.
- Antivirus or OneDrive locking files: keep the folder out of OneDrive-synced locations if the install reports access errors.
- Corporate proxy: set `HTTPS_PROXY` before running the installer and `mosaic`.
- Congress panel says no PDF extractor: `pip install pypdf` inside the venv (`.venv\Scripts\pip` or `uv pip install pypdf`), or run the installer again.
- Uninstall: `Uninstall-Windows.bat`, then delete the folder.

## CI
`.github/workflows/ci.yml` runs the offline tests, `mt ui --once --demo` and `mosaic doctor` on windows-latest with Python 3.10 and 3.12, and runs `install.ps1 -Yes` (system Python and `-UseUv`) end to end, including a check that the user PATH gets the launcher folder exactly once.
