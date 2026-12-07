@echo off
rem Double-click to install or update Mosaic Terminal. No admin rights needed.
rem If Windows says "Windows protected your PC": click More info, then Run anyway.
setlocal
cd /d "%~dp0"
if not exist "mosaic-terminal\pyproject.toml" (
  echo.
  echo This is not the full project folder. If you downloaded a ZIP, right-click it,
  echo choose Extract All, then run this file from the extracted folder.
  echo.
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" echo The install did not finish. Read the message above, fix it, and run this file again.
pause
exit /b %RC%
