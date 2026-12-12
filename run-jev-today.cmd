@echo off
rem Compatibility entry point. Production now uses local Kev only.
call "%~dp0run-kimeru-today.cmd" %*
exit /b %errorlevel%
