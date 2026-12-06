@echo off
title Court Stenographer Assistant
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found on this computer.
    echo Please ask for help installing Python 3.11+ and try again.
    pause
    exit /b 1
)

python -m app.launcher
if errorlevel 1 (
    echo.
    echo Something went wrong starting Court Stenographer.
    echo Checking required packages...
    python -m pip install -r requirements.txt
    python -m app.launcher
)
pause
