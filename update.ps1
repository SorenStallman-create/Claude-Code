<#
Mosaic Terminal one-step updater for Windows. No git, no tokens.
  Update-Windows.bat    double-click   (or: powershell -ExecutionPolicy Bypass -File update.ps1 [-Zip file.zip])
Branch: env MOSAIC_BRANCH, else first line of .\update-branch, else the default below. Repo: env MOSAIC_REPO.
Keeps .venv, .git, holdings.json, update-branch. Settings and ledgers live outside this folder and are not touched.
If the repo is private (download gets 404) it uses the newest claude-code*.zip in your Downloads folder.
#>
param([string]$Zip = '')
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
$Root = $PSScriptRoot
$Branch = $env:MOSAIC_BRANCH
if (-not $Branch -and (Test-Path (Join-Path $Root 'update-branch'))) { $Branch = (Get-Content (Join-Path $Root 'update-branch') -TotalCount 1).Trim() }
if (-not $Branch) { $Branch = 'HEAD' }   # HEAD = the repository's main (default) branch
if ($Branch -like 'claude/project-thread-*' -and -not $env:MOSAIC_BRANCH) { $Branch = 'HEAD' }   # a leftover update-branch pointing at an old work branch -> the default branch (merged work lives there)
$Ref = if ($Branch -eq 'HEAD') { 'HEAD' } else { "refs/heads/$Branch" }
$Repo = if ($env:MOSAIC_REPO) { $env:MOSAIC_REPO } else { 'sorenstallman-create/claude-code' }
$Url = if ($env:MOSAIC_ZIP_URL) { $env:MOSAIC_ZIP_URL } else { "https://github.com/$Repo/archive/$Ref.zip" }
$Tmp = Join-Path ([IO.Path]::GetTempPath()) ('mosaic-update-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $Tmp | Out-Null
function Version($r) { $f = Join-Path $r 'mosaic-terminal\mt\__init__.py'; if (Test-Path $f) { ((Select-String -Path $f -Pattern '__version__\s*=\s*"([^"]+)"').Matches | Select-Object -First 1).Groups[1].Value } else { '?' } }
function PpHash { $f = Join-Path $Root 'mosaic-terminal\pyproject.toml'; if (Test-Path $f) { (Get-FileHash $f).Hash } else { '' } }
try {
    if (-not (Test-Path (Join-Path $Root 'mosaic-terminal\pyproject.toml'))) { throw "$Root is not the project folder." }
    Write-Host "Mosaic update: branch $Branch"
    $oldVer = Version $Root; $oldPp = PpHash
    if (-not $Zip) {
        $Zip = Join-Path $Tmp 'latest.zip'
        Write-Host "Downloading $Url"
        try { Invoke-WebRequest -Uri $Url -OutFile $Zip -UseBasicParsing -TimeoutSec 180 }
        catch {
            Write-Host '  No direct download (the repository is probably private).'
            $dl = if ($env:MOSAIC_DOWNLOADS) { $env:MOSAIC_DOWNLOADS } else { Join-Path $env:USERPROFILE 'Downloads' }
            $found = Get-ChildItem -Path $dl -Filter 'claude-code*.zip' -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
            if (-not $found) {
                throw "Could not fetch the update automatically.`n  1. In your browser open https://github.com/$Repo and pick branch '$Branch'.`n  2. Code > Download ZIP (saved to Downloads as claude-code-*.zip).`n  3. Run this update again: it picks up the newest claude-code*.zip by itself."
            }
            $Zip = $found.FullName
            Write-Host "Using the newest downloaded ZIP: $Zip"
        }
    }
    $x = Join-Path $Tmp 'x'
    Expand-Archive -Path $Zip -DestinationPath $x -Force
    $pp = Get-ChildItem -Path $x -Recurse -Filter pyproject.toml | Where-Object { $_.Directory.Name -eq 'mosaic-terminal' } | Select-Object -First 1
    if (-not $pp) { throw 'The ZIP does not contain mosaic-terminal\ (wrong download?).' }
    $src = $pp.Directory.Parent.FullName
    Write-Host "Copying files into $Root (keeping holdings.json, .venv, your settings)"
    & robocopy $src $Root /E /XD .venv .git node_modules data /XF holdings.json update-branch /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE)" }
    $venvPy = Join-Path $Root '.venv\Scripts\python.exe'
    if (-not (Test-Path $venvPy) -or $oldPp -ne (PpHash)) {
        Write-Host 'Dependencies changed (or first run): running the installer'
        & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Root 'install.ps1') -Yes
        if ($LASTEXITCODE -ne 0) { throw 'the installer failed; read the message above and run update again.' }
    } else { Write-Host 'Dependencies unchanged: no reinstall needed' }
    $commit = ''
    try { $zf = [IO.Compression.ZipFile]::OpenRead($Zip); $commit = $zf.Comment; $zf.Dispose() } catch { }
    Write-Host ''
    Write-Host ("Updated: version $oldVer -> " + (Version $Root) + ", branch $Branch, commit " + $(if ($commit) { $commit } else { 'unknown (browser ZIP)' }))
    $m = Join-Path $Root '.venv\Scripts\mosaic.exe'
    if (Test-Path $m) { Write-Host ''; Write-Host '== mosaic doctor =='; & $m doctor }
    exit 0
} catch {
    Write-Host ''; Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red; exit 1
} finally { Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue }
