@echo off
rem Update Kimeru and run local Kev for today. Existing tasks need -DisableExistingTasks.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start-kimeru-day.ps1" %*
exit /b %errorlevel%
