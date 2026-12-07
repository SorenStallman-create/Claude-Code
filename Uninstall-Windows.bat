@echo off
rem Removes the mosaic command and environment (your downloaded folder is kept).
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0uninstall.ps1"
pause
