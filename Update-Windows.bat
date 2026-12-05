@echo off
rem Double-click to fetch and install the latest Mosaic Terminal over this folder.
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" %*
set "RC=%ERRORLEVEL%"
echo.
if not "%RC%"=="0" echo The update did not finish. Read the message above, fix it, and run this file again.
pause
exit /b %RC%
