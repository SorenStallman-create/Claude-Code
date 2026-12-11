<#
Mosaic Terminal installer for Windows 10/11. One step, no git, no admin rights, no Python needed.

  Install-Windows.bat            double-click (this is what most people use)
  powershell -ExecutionPolicy Bypass -File install.ps1 [-Yes] [-UseUv] [-NoPath]

  -Yes      no questions (CI, scripts)
  -UseUv    always use uv's own Python instead of a Python already on this PC
  -NoPath   do not add the mosaic command folder to your PATH

It finds Python 3.10+ (or installs `uv`, which downloads its own Python into your user folder), builds
<this folder>\.venv, installs mosaic-terminal into it, and puts mosaic.cmd in %USERPROFILE%\.mosaic\bin
(added to your USER PATH, no admin). Safe to run again: it upgrades in place.
#>
[CmdletBinding()]
param(
    [switch]$Yes,
    [switch]$NoPath,
    [switch]$UseUv
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
$env:PYTHONUTF8 = '1'
if ($env:MOSAIC_FORCE_UV -eq '1') { $UseUv = $true }

$Root = $PSScriptRoot
$Pkg = Join-Path $Root 'mosaic-terminal'
$Venv = Join-Path $Root '.venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'
$BinDir = Join-Path $env:USERPROFILE '.mosaic\bin'
$Log = Join-Path ([IO.Path]::GetTempPath()) ('mosaic-install-' + [Guid]::NewGuid().ToString('N').Substring(0, 8) + '.log')
$Total = 6
$script:Uv = $null

function Step([int]$n, [string]$text) { Write-Host ''; Write-Host "[$n/$Total] $text" -ForegroundColor Cyan }
function Info([string]$text) { Write-Host "    $text" }
function Warn([string]$text) { Write-Host "    Note: $text" -ForegroundColor Yellow }
function Fail([string]$text, [string[]]$help) {
    Write-Host ''
    Write-Host "ERROR: $text" -ForegroundColor Red
    foreach ($h in $help) { Write-Host "  $h" }
    exit 1
}

# Run a program, keep its noisy output in $Log, show the last lines only on failure. Returns $true on success.
function Run-Logged([string]$Exe, [string[]]$ArgList) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $Exe @ArgList 2>&1
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $old }
    $out | Out-File -FilePath $Log -Append -Encoding utf8
    if ($code -ne 0) {
        Write-Host "    --- last lines of $Log ---" -ForegroundColor Yellow
        $out | Select-Object -Last 15 | ForEach-Object { Write-Host "    $_" }
        return $false
    }
    return $true
}

function Test-Python([string]$exe) {
    if (-not $exe -or -not (Test-Path -LiteralPath $exe)) { return $false }
    if ($exe -like '*\WindowsApps\*') { return $false }   # the Microsoft Store stub opens the Store instead of running Python
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $exe -c "import sys, venv, ensurepip; sys.exit(0 if sys.version_info >= (3, 10) else 1)" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false } finally { $ErrorActionPreference = $old }
}

function Find-Python {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $py = Get-Command py -ErrorAction SilentlyContinue
        if ($py) {
            foreach ($v in '3.13', '3.12', '3.11', '3.10') {
                $p = (& $py.Source "-$v" -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1)
                if ($LASTEXITCODE -eq 0 -and (Test-Python $p)) { return $p }
            }
        }
        foreach ($n in 'python', 'python3') {
            foreach ($c in (Get-Command $n -All -ErrorAction SilentlyContinue)) {
                if ($c.CommandType -eq 'Application' -and (Test-Python $c.Source)) { return $c.Source }
            }
        }
    } finally { $ErrorActionPreference = $old }
    return $null
}

function Find-Uv {
    $cands = @()
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { $cands += $cmd.Source }
    $cands += (Join-Path $env:USERPROFILE '.local\bin\uv.exe')
    $cands += (Join-Path $env:USERPROFILE '.cargo\bin\uv.exe')
    if ($env:LOCALAPPDATA) { $cands += (Join-Path $env:LOCALAPPDATA 'uv\bin\uv.exe') }
    foreach ($c in $cands) { if ($c -and (Test-Path -LiteralPath $c)) { return $c } }
    return $null
}

function Ensure-Uv {
    $script:Uv = Find-Uv
    if ($script:Uv) { return }
    Info 'Installing uv (a small Python manager from Astral) into your user folder ...'
    $env:UV_NO_MODIFY_PATH = '1'
    $hostExe = (Get-Process -Id $PID).Path
    $null = Run-Logged $hostExe @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', 'irm https://astral.sh/uv/install.ps1 | iex')
    $script:Uv = Find-Uv
    if (-not $script:Uv) {
        Fail 'Could not install uv (needs internet access to astral.sh).' @(
            'Check your internet connection / VPN / proxy, then run Install-Windows.bat again.',
            'Or install Python 3.12 from https://www.python.org/downloads/ (no admin needed for "Install just for me") and run it again.')
    }
}

function Test-Venv {
    if (-not (Test-Path -LiteralPath $VPy)) { return $false }
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $VPy -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" *> $null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false } finally { $ErrorActionPreference = $old }
}

function New-VenvPython([string]$py) { return (Run-Logged $py @('-m', 'venv', $Venv)) }
function New-VenvUv { Ensure-Uv; return (Run-Logged $script:Uv @('venv', '--python', '3.12', $Venv)) }

function Install-Pkg {
    $old = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    & $VPy -m pip --version *> $null
    $hasPip = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = $old
    if ($hasPip) {
        $null = & $VPy -m pip install --upgrade pip *>> $Log
        return (Run-Logged $VPy @('-m', 'pip', 'install', '--upgrade', '-e', $Pkg))
    }
    Ensure-Uv
    return (Run-Logged $script:Uv @('pip', 'install', '--python', $VPy, '--upgrade', '-e', $Pkg))
}

# ---------------------------------------------------------------- 1. sanity
Step 1 'Checking the folder'
if (-not (Test-Path -LiteralPath (Join-Path $Pkg 'pyproject.toml'))) {
    Fail 'This is not the full project folder (mosaic-terminal\pyproject.toml is missing).' @(
        'If you downloaded a ZIP: right-click it > Extract All, then open the extracted folder and run Install-Windows.bat from there.',
        'Do not run it from inside the ZIP window.')
}
Info "Folder: $Root"
# Files from a downloaded ZIP carry a "from the internet" mark that makes Windows ask again for each script.
Get-ChildItem -LiteralPath $Root -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notlike '*\.venv\*' -and $_.FullName -notlike '*\node_modules\*' } |
    Unblock-File -ErrorAction SilentlyContinue
if (-not $Yes) {
    Info "This installs Mosaic Terminal into $Root\.venv and adds a 'mosaic' command."
    Info 'It needs no admin rights and changes nothing outside your user folder.'
    try { $null = Read-Host '    Press Enter to continue (Ctrl-C to cancel)' } catch { }
}

# ---------------------------------------------------------------- 2. python
Step 2 'Looking for Python 3.10 or newer'
$Mode = 'python'
$Py = $null
if ($UseUv) {
    $Mode = 'uv'; Info "Using uv's own Python (-UseUv)."
} else {
    $Py = Find-Python
    if ($Py) {
        $ver = (& $Py --version 2>&1 | Select-Object -First 1)
        Info "Found $ver at $Py"
    } else {
        $Mode = 'uv'
        Info 'No suitable Python on this PC. That is fine:'
        Info 'uv will download its own private copy into your user folder. No admin rights needed.'
    }
}

# ---------------------------------------------------------------- 3. venv
Step 3 'Creating the private environment (.venv)'
if (Test-Venv) {
    Info ("Reusing the existing .venv (" + (& $VPy --version 2>&1) + ')')
} else {
    if (Test-Path -LiteralPath $Venv) { Remove-Item -LiteralPath $Venv -Recurse -Force -ErrorAction SilentlyContinue }
    if ($Mode -eq 'python') {
        if (-not (New-VenvPython $Py)) {
            Warn 'That Python could not make a virtual environment; switching to uv.'
            if (Test-Path -LiteralPath $Venv) { Remove-Item -LiteralPath $Venv -Recurse -Force -ErrorAction SilentlyContinue }
            $Mode = 'uv'
        }
    }
    if ($Mode -eq 'uv') {
        if (-not (New-VenvUv)) { Fail 'Could not create the environment.' @('Run Install-Windows.bat again; if it repeats, send the text above to whoever helps you.') }
    }
    Info ("Created $Venv (" + (& $VPy --version 2>&1) + ')')
}

# ---------------------------------------------------------------- 4. install
Step 4 'Installing Mosaic Terminal (a minute or two the first time)'
Info 'Downloading and installing packages ...'
if (-not (Install-Pkg)) {
    if ($Mode -eq 'python') {
        Warn 'pip failed; retrying with uv.'
        Remove-Item -LiteralPath $Venv -Recurse -Force -ErrorAction SilentlyContinue
        $Mode = 'uv'
        if (-not ((New-VenvUv) -and (Install-Pkg))) {
            Fail 'Installation failed.' @('Check your internet connection / VPN / proxy and run Install-Windows.bat again (safe to re-run).')
        }
    } else {
        Fail 'Installation failed.' @('Check your internet connection / VPN / proxy and run Install-Windows.bat again (safe to re-run).')
    }
}
$ErrorActionPreference = 'Continue'
& $VPy -c 'import mt, textual, rich, requests, numpy, pypdf, tzdata' *> $null
$importOk = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = 'Stop'
if (-not $importOk) { Fail 'Installed, but the program cannot start.' @('Run Install-Windows.bat again; if it repeats, send the text above to whoever helps you.') }
# Every mt command module must have loaded (a missing dependency would otherwise only show up as "invalid choice").
$ErrorActionPreference = 'Continue'
$mtStatus = (& (Join-Path $Venv 'Scripts\mt.exe') --version 2>&1 | Out-String)
$ErrorActionPreference = 'Stop'
if ($mtStatus -match '(?m)^modules skipped: (?!none)') {
    Write-Host $mtStatus
    Fail 'Installed, but some mt modules failed to load (see above).' @(
        'If the message says a module is missing, your download is older than the branch: download the ZIP again and run Install-Windows.bat again.',
        'Otherwise run Install-Windows.bat again; if it repeats, send the text above to whoever helps you.')
}
Info 'Installed.'

# ---------------------------------------------------------------- 5. launcher on PATH
Step 5 "Adding the 'mosaic' command"
New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
$exe = Join-Path $Venv 'Scripts\mosaic.exe'
$cmdText = "@echo off`r`nrem Mosaic Terminal launcher (written by install.ps1)`r`n`"$exe`" %*`r`n"
$oem = [Text.Encoding]::GetEncoding([Globalization.CultureInfo]::CurrentCulture.TextInfo.OEMCodePage)   # cmd reads .cmd files in the OEM page
[IO.File]::WriteAllText((Join-Path $BinDir 'mosaic.cmd'), $cmdText, $oem)
Info "Wrote $BinDir\mosaic.cmd"

$pathChanged = $false
if (-not $NoPath) {
    $envKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $false)
    $raw = ''
    if ($envKey) { $raw = [string]$envKey.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames); $envKey.Close() }
    $want = $BinDir.TrimEnd('\')
    $have = $false
    foreach ($e in ($raw -split ';')) {
        if ($e -and [Environment]::ExpandEnvironmentVariables($e).TrimEnd('\') -ieq $want) { $have = $true }
    }
    if (-not $have) {
        $new = if ($raw) { $raw.TrimEnd(';') + ';' + $BinDir } else { $BinDir }
        [Environment]::SetEnvironmentVariable('Path', $new, 'User')
        $pathChanged = $true
        Info "Added $BinDir to your user PATH."
    } else {
        Info 'The command folder is already on your PATH.'
    }
    if (($env:Path -split ';') -notcontains $BinDir) { $env:Path = $env:Path + ';' + $BinDir }
}

# Desktop + Start Menu shortcuts: Mosaic (pythonw, no console window) and Update Mosaic, both with the Mosaic icon
try {
    $pyw = Join-Path $Root '.venv\Scripts\pythonw.exe'
    $ico = Get-ChildItem -Path (Join-Path $Root '.venv\Lib\site-packages\mt\app\static\icon\icon.ico'), (Join-Path $Root 'mosaic-terminal\mt\app\static\icon\icon.ico') -ErrorAction SilentlyContinue | Select-Object -First 1
    if (Test-Path -LiteralPath $pyw) {
        $sh = New-Object -ComObject WScript.Shell
        $upd = Join-Path $Root 'update.ps1'
        $psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $dirs = @([Environment]::GetFolderPath('Desktop'), (Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs'))
        foreach ($d in $dirs) {
            if ($d -and (Test-Path -LiteralPath $d)) {
                $lnk = $sh.CreateShortcut((Join-Path $d 'Mosaic.lnk'))
                $lnk.TargetPath = $pyw
                $lnk.Arguments = '-m mt app'
                $lnk.WorkingDirectory = $Root
                $lnk.Description = 'Mosaic'
                if ($ico) { $lnk.IconLocation = $ico.FullName }
                $lnk.Save()
                $u = $sh.CreateShortcut((Join-Path $d 'Update Mosaic.lnk'))
                $u.TargetPath = $psExe
                $u.Arguments = "-NoProfile -ExecutionPolicy Bypass -Command `"& '$upd'; Read-Host 'Finished. Press Enter to close'`""
                $u.WorkingDirectory = $Root
                $u.Description = 'Update Mosaic to the latest version'
                if ($ico) { $u.IconLocation = $ico.FullName }
                $u.Save()
                Info "Put 'Mosaic' and 'Update Mosaic' in $d"
            }
        }
        $old = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Mosaic App.lnk'
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Force }
    }
} catch { Warn "Could not create the shortcuts: $($_.Exception.Message)" }

# Native window needs Edge WebView2 (built into Windows 11 and current Windows 10; install the small per-user runtime if absent)
try {
    $wvKeys = 'HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}', 'HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    $hasWv = $false
    foreach ($k in $wvKeys) { $pv = (Get-ItemProperty -Path $k -Name pv -ErrorAction SilentlyContinue).pv; if ($pv -and $pv -ne '0.0.0.0') { $hasWv = $true } }
    if (-not $hasWv -and -not $env:CI) {
        Info 'Installing the Edge WebView2 runtime (for the app window) ...'
        $wv = Join-Path ([IO.Path]::GetTempPath()) 'MicrosoftEdgeWebview2Setup.exe'
        Invoke-WebRequest -Uri 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' -OutFile $wv -UseBasicParsing
        Start-Process -FilePath $wv -ArgumentList '/silent', '/install' -Wait
        Remove-Item -LiteralPath $wv -Force -ErrorAction SilentlyContinue
    }
} catch { Warn "Could not install WebView2 ($($_.Exception.Message)). The app will open in a browser window instead." }

# ---------------------------------------------------------------- 6. finish
Step 6 'Checking the result'
$ErrorActionPreference = 'Continue'
& $exe version
$verOk = ($LASTEXITCODE -eq 0)
$ErrorActionPreference = 'Stop'
if (-not $verOk) { Fail 'The mosaic command did not start.' @('Run Install-Windows.bat again; if it repeats, send the text above to whoever helps you.') }
Write-Host ''
Write-Host 'Done. Type  mosaic  (or double-click Mosaic).' -ForegroundColor Green
if ($pathChanged) { Write-Host '    Open a NEW Command Prompt / PowerShell / Windows Terminal window first so the command is found.' }
Write-Host '    Desktop app: open "Mosaic" from the Start Menu or your Desktop, or type  mosaic app'
Write-Host '    Other commands: mosaic doctor | mosaic demo | mosaic claude | mosaic update | mosaic schedule'
Write-Host '    Optional (off by default): log the forward forecast ledgers every weekday after the US close:  mosaic schedule on'
# Connect Claude Code to Mosaic (MCP: data, backtests, journal) when Claude Code is installed
$mtExe = Join-Path $Venv 'Scripts\mt.exe'
$claude = Get-Command claude -ErrorAction SilentlyContinue
if ($claude -and (Test-Path -LiteralPath $mtExe)) {
    $ErrorActionPreference = 'Continue'
    & $claude.Source mcp remove mosaic --scope user *> $null
    & $claude.Source mcp add --scope user mosaic -- $mtExe mcp *> $null
    $mcpOk = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = 'Stop'
    if ($mcpOk) { Write-Host '    Claude Code is connected to Mosaic (MCP server "mosaic"). Restart Claude Code to use it.' -ForegroundColor Green }
    else { Write-Host "    Connect Claude Code to Mosaic:  claude mcp add --scope user mosaic -- `"$mtExe`" mcp" }
} else {
    Write-Host "    Connect Claude Code to Mosaic (data, backtests, journal):  claude mcp add --scope user mosaic -- `"$mtExe`" mcp"
}
Remove-Item -LiteralPath $Log -Force -ErrorAction SilentlyContinue
exit 0
