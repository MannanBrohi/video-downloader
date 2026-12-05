@echo off
title Video Downloader - build, install and update
cd /d "%~dp0"
mode con cols=112 lines=42 >nul 2>&1
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0build.ps1"
if errorlevel 1 (
    echo.
    echo   Something went wrong - see the message above.
    pause
    exit /b 1
)
exit /b 0
