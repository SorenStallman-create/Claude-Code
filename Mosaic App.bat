@echo off
rem Double-click to open the Mosaic app (run Install-Windows.bat first). Opens its own window; no console stays open.
rem Use "Mosaic App.bat --browser" for the old browser-window fallback.
setlocal
cd /d "%~dp0"
set "MOSAIC_PYW=%CD%\.venv\Scripts\pythonw.exe"
if not exist "%MOSAIC_PYW%" (
  echo Mosaic is not installed yet. Double-click Install-Windows.bat first.
  pause
  exit /b 1
)
start "" "%MOSAIC_PYW%" -m mt app %*
