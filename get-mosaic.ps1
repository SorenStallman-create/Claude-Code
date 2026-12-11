# One-line install/update (Windows), no GitHub sign-in. Paste in PowerShell:
#   irm https://raw.githubusercontent.com/sorenstallman-create/claude-code/HEAD/get-mosaic.ps1 | iex
$ErrorActionPreference = 'Stop'; $ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch { }
$Repo = if ($env:MOSAIC_REPO) { $env:MOSAIC_REPO } else { 'sorenstallman-create/claude-code' }
$Branch = if ($env:MOSAIC_BRANCH) { $env:MOSAIC_BRANCH } else { 'HEAD' }   # HEAD = the repository's main (default) branch
$Ref = if ($Branch -eq 'HEAD') { 'HEAD' } else { "refs/heads/$Branch" }
$Dest = if ($env:MOSAIC_DIR) { $env:MOSAIC_DIR } else { Join-Path $env:USERPROFILE 'Claude-Code' }
$Tmp = Join-Path ([IO.Path]::GetTempPath()) ('mosaic-get-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $Tmp | Out-Null
Write-Host "Downloading $Repo ($Branch)"
try { Invoke-WebRequest -Uri "https://codeload.github.com/$Repo/zip/$Ref" -OutFile "$Tmp\m.zip" -UseBasicParsing }
catch { throw 'Download failed. If the repository is private this link cannot work; ask Claude.' }
Expand-Archive -Path "$Tmp\m.zip" -DestinationPath "$Tmp\x" -Force
$src = (Get-ChildItem "$Tmp\x" -Directory | Select-Object -First 1).FullName
New-Item -ItemType Directory -Force -Path $Dest | Out-Null
& robocopy $src $Dest /E /XD .venv .git node_modules (Join-Path $src 'data') (Join-Path $Dest 'data') /XF holdings.json update-branch /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copy failed ($LASTEXITCODE)" }
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Dest 'install.ps1') -Yes
Write-Host "`n== mosaic doctor =="
$m = Join-Path $Dest '.venv\Scripts\mosaic.exe'; if (Test-Path $m) { & $m doctor }
Remove-Item -Recurse -Force $Tmp -ErrorAction SilentlyContinue
Write-Host "`nDone. Open a NEW PowerShell window and type: mosaic"
