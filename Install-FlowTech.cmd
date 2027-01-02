@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Setup flowtech %*
set "code=%errorlevel%"
echo.
if not defined KOBRA_NO_PAUSE pause
exit /b %code%
