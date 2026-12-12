@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\verify-update.ps1" %*
exit /b %errorlevel%
