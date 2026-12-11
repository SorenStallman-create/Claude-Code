<#
Removes what install.ps1 added: %USERPROFILE%\.mosaic (the mosaic command), its entry in your USER PATH, and <folder>\.venv.
Keeps this folder, uv, and your data (%APPDATA%\mosaic-terminal, %LOCALAPPDATA%\mosaic-terminal).
  powershell -ExecutionPolicy Bypass -File uninstall.ps1
#>
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
$BinDir = Join-Path $env:USERPROFILE '.mosaic\bin'

$envKey = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $false)
$raw = ''
if ($envKey) { $raw = [string]$envKey.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames); $envKey.Close() }
$keep = @()
foreach ($e in ($raw -split ';')) {
    if ($e -and [Environment]::ExpandEnvironmentVariables($e).TrimEnd('\') -ine $BinDir.TrimEnd('\')) { $keep += $e }
}
if ($keep.Count -ne @($raw -split ';' | Where-Object { $_ }).Count) {
    [Environment]::SetEnvironmentVariable('Path', ($keep -join ';'), 'User')
    Write-Host "Removed $BinDir from your user PATH."
}
$mosaicHome = Join-Path $env:USERPROFILE '.mosaic'
if (Test-Path -LiteralPath $mosaicHome) { Remove-Item -LiteralPath $mosaicHome -Recurse -Force; Write-Host "Removed $mosaicHome" }
$venv = Join-Path $Root '.venv'
if (Test-Path -LiteralPath $venv) { Remove-Item -LiteralPath $venv -Recurse -Force; Write-Host "Removed $venv" }
foreach ($lnkApp in @((Join-Path ([Environment]::GetFolderPath('Desktop')) 'Mosaic App.lnk'), (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Mosaic.lnk'), (Join-Path (Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs') 'Mosaic.lnk'), (Join-Path ([Environment]::GetFolderPath('Desktop')) 'Update Mosaic.lnk'), (Join-Path (Join-Path ([Environment]::GetFolderPath('StartMenu')) 'Programs') 'Update Mosaic.lnk'))) { if (Test-Path -LiteralPath $lnkApp) { Remove-Item -LiteralPath $lnkApp -Force; Write-Host "Removed $lnkApp" } }
Write-Host 'Kept: your settings and cache in %APPDATA%\mosaic-terminal and %LOCALAPPDATA%\mosaic-terminal.'
Write-Host 'Delete the Mosaic folder yourself to finish. Done.'
