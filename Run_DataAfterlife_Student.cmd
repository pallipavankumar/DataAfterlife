@echo off
cd /d "%~dp0"
title DataAfterlife - Dataset Recovery
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\launch-student.ps1"
if errorlevel 1 pause
