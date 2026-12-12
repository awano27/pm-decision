@echo off
setlocal
if /i not "%~1"=="-SourceRoot" goto usage
if "%~2"=="" goto usage
if not exist "%~dp0kimeru-update.json" goto missing
if not exist "%~dp0kimeru-update.zip" goto missing
set "KIMERU_BRIEF_DELTA=1"
set "KIMERU_POST_KIND_MARK=1"
set "KIMERU_POST_CHECKED=1"
set "KIMERU_MEMORY=1"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\start-kimeru-day.ps1" %*
exit /b %errorlevel%
:usage
echo Live mode posts to Teams. Read START-HERE.txt before starting.
echo Usage: run-review-day.cmd -SourceRoot "C:\path\to\existing\kimeru"
exit /b 2
:missing
echo Missing offline update. Extract the entire ZIP and run verify-update.cmd.
exit /b 2
