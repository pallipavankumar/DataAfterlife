@echo off
cd /d "%~dp0"
title DataAfterlife - Live Database
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch.ps1"
if errorlevel 1 (
    echo.
    echo Startup stopped. Review the message above. You can still use the offline student workspace.
    pause
)

