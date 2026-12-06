# Install Mosaic Terminal

One download, one double-click. You do not need git, Homebrew, admin rights, a GitHub token, or Python (the installer fetches its own if yours is missing or too old).

## Fastest way: one line (no download, no git, no brew, no token)

**Mac** (open Terminal, paste, press Return):

```
curl -fsSL https://raw.githubusercontent.com/sorenstallman-create/claude-code/claude/project-thread-fspb99/get-mosaic.sh | bash
```

**Windows** (open PowerShell, paste, press Return):

```
irm https://raw.githubusercontent.com/sorenstallman-create/claude-code/claude/project-thread-fspb99/get-mosaic.ps1 | iex
```

This installs (or updates) into `~/Claude-Code` (Windows: `%USERPROFILE%\Claude-Code`), keeps your `holdings.json`, and puts **Mosaic** on your Desktop (Mac: `~/Applications/Mosaic.app`; Windows: Desktop and Start Menu). Double-click it: the app opens in its own native window (not a browser) and quits when you close the window. Press `?` in the app for keyboard shortcuts. If the native window cannot start, `mosaic app` prints why and falls back to a Chrome/Edge window; `mosaic app --browser` forces that.

**Try the app branch before it is merged** (same thing, with the branch named):

```
curl -fsSL https://raw.githubusercontent.com/sorenstallman-create/claude-code/claude/project-thread-sxwm4v/get-mosaic.sh | MOSAIC_BRANCH=claude/project-thread-sxwm4v bash
```

```
$env:MOSAIC_BRANCH='claude/project-thread-sxwm4v'; irm https://raw.githubusercontent.com/sorenstallman-create/claude-code/claude/project-thread-sxwm4v/get-mosaic.ps1 | iex
```

(The script is fetched from the branch too, so it carries the Desktop launcher.) The ZIP route below still works if you prefer it.

## Mac (ZIP route)

1. **Download.** In your browser, sign in to GitHub and open the project page. If you were told a branch name, pick it in the branch drop-down. Click the green **Code** button, then **Download ZIP**.
2. **Unpack.** Open your Downloads folder and double-click the ZIP. Drag the new folder somewhere permanent (for example Documents). Do not delete it later: the program runs from this folder.
3. **Install.** Open the folder and double-click **Install-Mac.command**.
   - If macOS says it "cannot be opened because Apple cannot check it": **right-click** the file, choose **Open**, then click **Open** again. On macOS 15 (Sequoia) and newer the right-click trick is gone: click **Done**, open **System Settings > Privacy & Security**, scroll down, click **Open Anyway** next to Install-Mac.command, and enter your Mac password.
   - If it says "permission denied" or opens in a text editor (ZIP files can lose the executable flag): open **Terminal** (press Cmd+Space, type `Terminal`, press Return), type `bash ` (with a space after it), drag **install.sh** from the folder into the Terminal window, and press Return.
4. **Wait** until you see `Done. Type  mosaic  (or double-click Mosaic).` The first run takes a few minutes. Then double-click **Mosaic.command**, or open a new Terminal window and type `mosaic`.

## Windows 10 / 11

1. **Download.** In your browser, sign in to GitHub and open the project page (pick the branch you were told about). Click the green **Code** button, then **Download ZIP**.
2. **Unpack.** Right-click the ZIP in Downloads, choose **Extract All...**, then **Extract**. Open the new folder. (Do not run anything from inside the ZIP window: it will fail.)
3. **Install.** Double-click **Install-Windows.bat**.
   - If a blue **Windows protected your PC** box appears (SmartScreen): click **More info**, then **Run anyway**.
   - You do not need "Run as administrator", and you do not need to change any PowerShell settings: the installer starts PowerShell with the execution policy bypassed for this one script only. (If you run `install.ps1` by hand and see "running scripts is disabled", use `powershell -ExecutionPolicy Bypass -File .\install.ps1`.)
4. **Wait** until you see `Done. Type  mosaic  (or double-click Mosaic).` Then double-click **Mosaic.bat**, or open a **new** Windows Terminal / PowerShell / Command Prompt window and type `mosaic`. A new window is needed once so Windows picks up the new command.

For the best look on Windows use **Windows Terminal** (built into Windows 11; free in the Microsoft Store for Windows 10). Details: `mosaic-terminal/docs/WINDOWS.md`.

## Daily use

| Type | What it does |
|---|---|
| `mosaic` | open the dashboard (demo data automatically when you are offline) |
| `mosaic app` | the native app window (also the **Mosaic** icon / `Mosaic App.command` / `Mosaic App.bat`; `--dry-run` shows the backend) |
| `mosaic demo` | dashboard on frozen demo data |
| `mosaic doctor` | checklist of everything that can go wrong, with a one-line fix for each; add `--verify` to cross-check the data sources |
| `mosaic claude` | Claude Code with the mt-terminal plugin (needs Claude Code installed; see below) |
| `mosaic update` | update (see the box at the end) |
| `mosaic config contact you@example.com` | tell SEC who you are; SEC refuses anonymous clients, and filings / insider / 13F panels need it |
| `mosaic schedule on` | optional, off by default: every weekday at 16:40 New York time (after the US close) log the forward forecast and screen ledgers and score the matured ones, so evidence accumulates by itself. `mosaic schedule status` shows the next and last run, `mosaic schedule off` removes it, `mosaic schedule run` does the job once now |
| `mosaic q SPY QQQ` | anything else goes straight to `mt` (quotes, charts, filings, ...) |

Inside the dashboard: `1`-`9` switch tabs, `r` refreshes, `q` quits.

**Claude Code** is separate and optional. `mosaic claude` tells you the official one-line install command if it is missing and never installs it for you. You need a Claude account to log in. Official instructions: <https://code.claude.com/docs/en/setup>.

## Connect Claude Code to Mosaic (optional)

Any Claude Code session can read Mosaic (S1 state, holdings, scorecard, quotes, backtests, forecasts, risk) and write to the decision journal through a local MCP server. It never places orders. Register it once:

- Mac: `claude mcp add mosaic -- ~/Claude-Code/.venv/bin/mt mcp`
- Windows: `claude mcp add mosaic -- "%USERPROFILE%\Claude-Code\.venv\Scripts\mt.exe" mcp`

Inside this repo the checked-in `.mcp.json` already registers it (needs `mt` on PATH). Also `mt journal add|list` from a terminal.

## Automatic daily ledger (optional)

`mosaic schedule on` sets up one job that runs Monday to Friday at 16:40 New York time, converted to your computer's clock. It runs `mt forecast log` for SPY, QQQ, IWM, your holdings (`holdings.json`) and your watchlist, then `mt screen log`, then scores whatever has matured, and appends one summary line to `schedule.log` in the mosaic data folder (`~/.local/share/mosaic-terminal`; Windows `%LOCALAPPDATA%\mosaic-terminal`). Logging the same day twice never duplicates. If the network is down the job exits quietly and the next run catches up.

- **Mac:** a launchd agent `~/Library/LaunchAgents/com.mosaic.terminal.log.plist` (your user only, no admin). The Mac must be awake at that time (launchd runs a missed job when it wakes). `mosaic schedule off` removes it.
- **Windows:** a Task Scheduler task `MosaicTerminalLog` (runs while you are logged on; best effort, not tested on every Windows version).
- **Linux:** mosaic prints a crontab line for you to add; it never edits your crontab.
- The clock time is fixed when you turn it on. If your time zone does not change its clocks on the same dates as New York, the run drifts by an hour for part of the year: run `mosaic schedule on` again after a clock change.
- It never places orders, stores credentials, or uses `sudo`. Turn off: `mosaic schedule off`.

## If something goes wrong

Run `mosaic doctor` and read the `fix:` lines. The common ones:

- **"Python too old" / `python3` is 3.9 on a Mac**: nothing to do. The installer uses its own Python 3.12 (downloaded with `uv`, into your home folder, no admin).
- **`git clone` asks for a password or says authentication failed**: skip git. The repository is private and a token is not a username; the ZIP download above avoids all of it.
- **`mosaic: command not found`**: open a **new** terminal window. Still missing? Run the installer again (safe), or use the double-click files.
- **Some panels show errors**: they list the reason and a hint. SEC panels: set the contact (table above). `mosaic doctor` shows which websites your network blocks (VPN, school or work Wi-Fi).
- **Boxes or question marks instead of symbols**: use Windows Terminal, or run `MT_GLYPHS=blocks mosaic` (Windows: `set MT_GLYPHS=blocks` first).

## Update

**One step (no git, no token):** double-click **update.command** (Mac) or **Update-Windows.bat**. It downloads the latest of the configured branch (default `claude/project-thread-fspb99`; change it by putting another branch name in a file called `update-branch` in this folder, or set `MOSAIC_BRANCH`), copies it over this folder, keeps `holdings.json` and your ledgers, reinstalls only if the dependencies changed, and prints the version and commit. If the repository is private and the download is refused, download the ZIP in your browser once and run the update again: it uses the newest `claude-code*.zip` in Downloads.

Manual alternative: if the folder came from a ZIP: download the new ZIP, extract it, and run **Install-Mac.command** / **Install-Windows.bat** from the new folder (running it again is safe and upgrades in place; your settings live outside the folder and are kept). If you used git: `mosaic update`.

## Uninstall

Double-click **Uninstall-Mac.command** or **Uninstall-Windows.bat**, then delete the folder. This removes the `mosaic` command and the private environment. Your settings and caches (`~/.config/mosaic-terminal`, `~/.cache/mosaic-terminal`; Windows: `%APPDATA%` and `%LOCALAPPDATA%` `\mosaic-terminal`) stay until you delete them.

## What the installer touches

Only your own home folder: `<folder>/.venv`, a small `mosaic` launcher (`~/.local/bin` on Mac/Linux, `%USERPROFILE%\.mosaic\bin` on Windows) and a marked block in `~/.zshrc` / `~/.zprofile` / `~/.bashrc` (Windows: your user PATH) so the command is found. If it has to install Python it first installs `uv` from astral.sh into `~/.local/bin`. It never uses `sudo`, never asks for a password, and never handles credentials or places orders.
