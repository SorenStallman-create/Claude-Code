@echo off
rem Double-click to open the Mosaic dashboard (run Install-Windows.bat once first).
setlocal
cd /d "%~dp0"
set "MOSAIC_EXE=%CD%\.venv\Scripts\mosaic.exe"
if not exist "%MOSAIC_EXE%" (
  echo Mosaic is not installed yet. Double-click Install-Windows.bat first.
  pause
  exit /b 1
)
if defined WT_SESSION goto direct
where wt >nul 2>nul
if errorlevel 1 goto classic
start "" wt.exe -d "%CD%" "%MOSAIC_EXE%" %*
exit /b 0
:classic
echo Tip: Windows Terminal gives the best look (free in the Microsoft Store; built into Windows 11).
echo Opening in this classic window; symbols are simplified automatically.
:direct
"%MOSAIC_EXE%" %*
if errorlevel 1 (
  echo.
  echo Mosaic stopped. Try:  mosaic doctor
  pause
)
