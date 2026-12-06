@echo off
rem Double-click to open the Mosaic desktop app (run Install-Windows.bat first).
rem Keep this window open while you use the app; close it to quit.
setlocal
cd /d "%~dp0"
set "MOSAIC_EXE=%CD%\.venv\Scripts\mosaic.exe"
if not exist "%MOSAIC_EXE%" (
  echo Mosaic is not installed yet. Double-click Install-Windows.bat first.
  pause
  exit /b 1
)
"%MOSAIC_EXE%" app %*
if errorlevel 1 (
  echo.
  echo Mosaic app stopped. Try:  mosaic doctor
  pause
)
